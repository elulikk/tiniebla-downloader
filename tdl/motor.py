"""
Tiniebla Downloader - Motor de descargas
========================================
`Gestor` tiene la lista de descargas, decide cuáles arrancan (hasta `simultaneas`), mide velocidades y guarda
todo en descargas.json para seguir donde quedó al volver a abrir. No tiene interfaz: la ventana llama a
`tick()` cada medio segundo y lee los objetos `Descarga`.

Cada descarga corre en su propio hilo:
- HTTP: si el servidor acepta rangos, el archivo se parte en segmentos que bajan en paralelo y escriben en su
  lugar dentro de «nombre.tdpart»; el avance de cada segmento queda guardado, así que pausar y reanudar (aun
  cerrando el programa) sigue desde donde estaba. Al terminar se renombra y, si corresponde, se extrae.
- Video: yt-dlp, que también retoma sus propios .part.
"""
import json
import os
import shutil
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field, fields

import requests

from tdl import extractor, red
from tdl.config import Ajustes, carpeta_datos

COLA, BAJANDO, PAUSADA, LISTA, ERROR, EXTRAYENDO = "cola", "bajando", "pausada", "lista", "error", "extrayendo"
NOMBRES_ESTADO = {COLA: "En cola", BAJANDO: "Bajando", PAUSADA: "Pausada", LISTA: "Terminada",
                  ERROR: "Error", EXTRAYENDO: "Extrayendo"}
ACTIVOS = (BAJANDO, EXTRAYENDO)

BLOQUE = 64 * 1024
MINIMO_POR_SEGMENTO = 2 * 1024 * 1024
REINTENTOS = 5
SEGUNDOS_ENTRE_GUARDADOS = 5


@dataclass
class Descarga:
    url: str
    carpeta: str
    nombre: str = ""
    tipo: str = "http"                 # «http», «video» o «torrent»
    paquete: str = ""
    estado: str = COLA
    detalle: str = ""                  # texto chico debajo del estado (error, «Extraída», …)
    tamanio: int = 0
    bajado: int = 0
    segmentos: list = field(default_factory=list)   # [[inicio, fin, hecho], ...]
    acepta_rangos: bool = False
    extraida_en: str = ""
    plugin: str = ""                   # plugin de tdl/plugins que resuelve el link
    opciones: dict = field(default_factory=dict)    # formato elegido para un video (tdl/videos.py)
    agregada: float = field(default_factory=time.time)
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    # Solo en memoria
    velocidad: float = field(default=0.0, compare=False)
    progreso_extraccion: float = field(default=0.0, compare=False)

    PERSISTENTES = ("url", "carpeta", "nombre", "tipo", "paquete", "estado", "detalle", "tamanio", "bajado",
                    "segmentos", "acepta_rangos", "extraida_en", "plugin", "opciones", "agregada", "id")

    @property
    def ruta(self) -> str:
        return os.path.join(self.carpeta, self.nombre) if self.nombre else ""

    @property
    def ruta_parcial(self) -> str:
        return self.ruta + ".tdpart" if self.nombre else ""

    @property
    def fraccion(self) -> float:
        if self.estado == LISTA:
            return 1.0
        return min(1.0, self.bajado / self.tamanio) if self.tamanio else 0.0

    def a_dict(self) -> dict:
        datos = asdict(self)
        return {k: datos[k] for k in self.PERSISTENTES}

    @classmethod
    def de_dict(cls, datos: dict) -> "Descarga":
        validos = {f.name for f in fields(cls)} & set(cls.PERSISTENTES)
        return cls(**{k: v for k, v in datos.items() if k in validos})


class Detenida(Exception):
    """La descarga se pausó o se quitó mientras corría."""


class Gestor:
    def __init__(self, ajustes: Ajustes):
        self.ajustes = ajustes
        self.descargas: list[Descarga] = []
        self.limitador = red.Limitador(ajustes.limite_kbs)
        self._hilos: dict[str, threading.Thread] = {}
        self._parar: dict[str, threading.Event] = {}
        self._candado = threading.RLock()
        self._medicion: dict[str, tuple[float, int]] = {}
        self._ultimo_guardado = 0.0
        self._cambios = True
        self.al_terminar = None     # callback(descarga) cuando una termina bien (para avisos)
        self.cargar()

    # ─── Persistencia ─────────────────────────────────────────────────────────

    @staticmethod
    def ruta_estado() -> str:
        return os.path.join(carpeta_datos(), "descargas.json")

    def cargar(self) -> None:
        try:
            with open(self.ruta_estado(), encoding="utf-8") as f:
                datos = json.load(f)
        except (OSError, ValueError):
            return
        for d in datos.get("descargas", []):
            try:
                descarga = Descarga.de_dict(d)
            except TypeError:
                continue
            if descarga.estado in ACTIVOS:      # se cerró el programa mientras bajaba: sigue al abrir
                descarga.estado = COLA
            self.descargas.append(descarga)

    def guardar(self) -> None:
        with self._candado:
            datos = {"descargas": [d.a_dict() for d in self.descargas]}
        temporal = self.ruta_estado() + ".tmp"
        with open(temporal, "w", encoding="utf-8") as f:
            json.dump(datos, f, ensure_ascii=False)
        os.replace(temporal, self.ruta_estado())
        self._ultimo_guardado = time.monotonic()
        self._cambios = False

    def marcar_cambio(self) -> None:
        self._cambios = True

    # ─── Lo que pide la interfaz ──────────────────────────────────────────────

    def agregar(self, url: str, nombre: str = "", tipo: str = "http", paquete: str = "", carpeta: str = "",
                tamanio: int = 0, iniciar: bool = True, plugin: str = "", opciones: dict | None = None) -> Descarga:
        carpeta = carpeta or self.ajustes.carpeta_descargas
        if paquete:
            carpeta = os.path.join(carpeta, red.nombre_seguro(paquete))
        d = Descarga(url=url, carpeta=carpeta, nombre=red.nombre_seguro(nombre) if nombre else "", tipo=tipo,
                     paquete=paquete, tamanio=tamanio, estado=COLA if iniciar else PAUSADA, plugin=plugin,
                     opciones=dict(opciones or {}))
        with self._candado:
            if d.nombre and d.tipo == "http":
                d.nombre = red.nombre_libre(carpeta, d.nombre, self._nombres_ocupados(carpeta))
            self.descargas.append(d)
        self.marcar_cambio()
        return d

    def buscar(self, id_: str) -> Descarga | None:
        return next((d for d in self.descargas if d.id == id_), None)

    def iniciar(self, d: Descarga) -> None:
        if d.tipo == "torrent" and d.estado == LISTA:
            self._torrents().sembrar(d, True)
            self.marcar_cambio()
        elif d.estado in (PAUSADA, ERROR):
            d.estado, d.detalle = COLA, ""
            self.marcar_cambio()

    def pausar(self, d: Descarga) -> None:
        if d.estado == COLA:
            d.estado = PAUSADA
        elif d.estado == BAJANDO:
            self._detener(d)
        elif d.tipo == "torrent" and d.opciones.get("sembrar"):
            self._torrents().sembrar(d, False)
        self.marcar_cambio()

    def reintentar(self, d: Descarga) -> None:
        """Empieza de cero (borra lo bajado)."""
        self._detener(d, esperar=True)
        if d.tipo == "http":
            _borrar(d.ruta_parcial)
            d.segmentos, d.bajado = [], 0
        d.estado, d.detalle = COLA, ""
        self.marcar_cambio()

    def quitar(self, d: Descarga, borrar_archivos: bool = False) -> None:
        self._detener(d, esperar=True)
        with self._candado:
            if d in self.descargas:
                self.descargas.remove(d)
        if d.tipo == "torrent":
            self._torrents().quitar(d, self.ajustes, borrar_archivos)
            self.marcar_cambio()
            return
        if d.tipo == "http":
            _borrar(d.ruta_parcial)
        if borrar_archivos and d.nombre:
            _borrar(d.ruta)
        self.marcar_cambio()

    def quitar_terminadas(self) -> int:
        with self._candado:
            listas = [d for d in self.descargas if d.estado == LISTA and not d.opciones.get("sembrar")]
            for d in listas:
                self.descargas.remove(d)
        self.marcar_cambio()
        return len(listas)

    def iniciar_todo(self) -> None:
        for d in list(self.descargas):
            self.iniciar(d)

    def pausar_todo(self) -> None:
        for d in list(self.descargas):
            self.pausar(d)

    def aplicar_ajustes(self) -> None:
        self.limitador.kbs = self.ajustes.limite_kbs
        if self._hay_torrents():
            self._torrents().aplicar_ajustes(self.ajustes)

    def velocidad_total(self) -> float:
        return sum(d.velocidad for d in self.descargas if d.estado == BAJANDO)

    def cerrar(self) -> None:
        """Al salir: corta los hilos sin marcar las descargas como pausadas (siguen al volver a abrir)."""
        corriendo = [d for d in self.descargas if d.estado in ACTIVOS]
        for d in corriendo:
            evento = self._parar.get(d.id)
            if evento:
                evento.set()
        for d in corriendo:
            hilo = self._hilos.get(d.id)
            if hilo:
                hilo.join(8)
            d.estado = COLA
        if self._hay_torrents():
            self._torrents().cerrar()
        self.guardar()

    # ─── Torrents (libtorrent se carga solo si hace falta) ────────────────────

    def _hay_torrents(self) -> bool:
        return any(d.tipo == "torrent" for d in self.descargas)

    @staticmethod
    def _torrents():
        from tdl import torrents
        return torrents

    # ─── Reloj ────────────────────────────────────────────────────────────────

    def tick(self) -> None:
        ahora = time.monotonic()
        for d in self.descargas:
            antes = self._medicion.get(d.id)
            if d.estado == BAJANDO and antes:
                t0, b0 = antes
                instantanea = max(0, d.bajado - b0) / max(ahora - t0, 1e-3)
                d.velocidad = instantanea if d.velocidad == 0 else d.velocidad * 0.6 + instantanea * 0.4
            elif d.estado != BAJANDO:
                d.velocidad = 0.0
            self._medicion[d.id] = (ahora, d.bajado)
        self._repartir()
        if self._hay_torrents():
            self._torrents().cuidar([d for d in self.descargas if d.tipo == "torrent" and d.estado == LISTA],
                                    self.ajustes)
        if self._cambios or (any(d.estado == BAJANDO for d in self.descargas)
                             and ahora - self._ultimo_guardado > SEGUNDOS_ENTRE_GUARDADOS):
            try:
                self.guardar()
            except OSError:
                pass

    def _repartir(self) -> None:
        with self._candado:
            for id_, hilo in list(self._hilos.items()):
                if not hilo.is_alive():
                    del self._hilos[id_]
                    self._parar.pop(id_, None)
            # Los torrents tienen sus propios lugares: uno sin semillas no traba al resto de la cola
            libres = {False: self.ajustes.simultaneas, True: self.ajustes.torrents_simultaneos}
            for d in self.descargas:
                if d.id in self._hilos:
                    libres[d.tipo == "torrent"] -= 1
            for d in self.descargas:
                if d.estado == COLA and d.id not in self._hilos and libres[d.tipo == "torrent"] > 0:
                    self._arrancar(d)
                    libres[d.tipo == "torrent"] -= 1

    def _arrancar(self, d: Descarga) -> None:
        parar = threading.Event()
        d.estado, d.detalle = BAJANDO, "Conectando…"
        hilo = threading.Thread(target=self._correr, args=(d, parar), daemon=True, name=f"tdl-{d.id}")
        self._parar[d.id] = parar
        self._hilos[d.id] = hilo
        hilo.start()
        self.marcar_cambio()

    def _detener(self, d: Descarga, esperar: bool = False) -> None:
        evento = self._parar.get(d.id)
        if evento:
            evento.set()
            if esperar:
                hilo = self._hilos.get(d.id)
                if hilo:
                    hilo.join(15)

    def _nombres_ocupados(self, carpeta: str) -> set:
        return {d.nombre.lower() for d in self.descargas if d.nombre and os.path.normcase(d.carpeta)
                == os.path.normcase(carpeta) and d.estado != LISTA}

    # ─── Hilo de cada descarga ────────────────────────────────────────────────

    def _correr(self, d: Descarga, parar: threading.Event) -> None:
        try:
            os.makedirs(d.carpeta, exist_ok=True)
            if d.tipo == "video":
                from tdl import videos
                videos.bajar(d, self, parar)
            elif d.tipo == "torrent":
                self._torrents().bajar(d, self, parar)
            else:
                self._bajar_http(d, parar)
            if parar.is_set():
                raise Detenida()
            if d.tipo == "http" and self.ajustes.auto_extraer and extractor.es_comprimido(d.nombre):
                self._extraer(d, parar)
            d.estado, d.velocidad = LISTA, 0.0
            if not d.detalle.startswith("Extraída") and not d.detalle.startswith("No se pudo extraer"):
                d.detalle = ""
            if self.al_terminar:
                self.al_terminar(d)
        except Detenida:
            if d.estado in ACTIVOS:
                d.estado, d.detalle = PAUSADA, ""
        except Exception as e:   # cualquier falla queda en la fila, sin tumbar el programa
            d.estado, d.detalle = ERROR, _texto_error(e)
        finally:
            self.marcar_cambio()

    def _bajar_http(self, d: Descarga, parar: threading.Event) -> None:
        s = red.sesion()
        try:
            if not d.segmentos and d.bajado == 0:
                self._preparar(d, s)
            d.detalle = ""
            if d.acepta_rangos and d.segmentos:
                self._bajar_por_segmentos(d, s, parar)
            else:
                self._bajar_de_corrido(d, s, parar)
        finally:
            s.close()
        if parar.is_set():
            raise Detenida()
        if d.tamanio and os.path.getsize(d.ruta_parcial) != d.tamanio:
            raise RuntimeError("El archivo quedó de un tamaño distinto al esperado.")
        with self._candado:
            parcial, final = d.ruta_parcial, d.nombre
            if os.path.exists(d.ruta):   # apareció un archivo con ese nombre mientras bajaba
                base, ext = os.path.splitext(d.nombre)
                n = 1
                while os.path.exists(os.path.join(d.carpeta, final)):
                    final = f"{base} ({n}){ext}"
                    n += 1
            os.replace(parcial, os.path.join(d.carpeta, final))
            d.nombre = final
        d.bajado = d.tamanio = os.path.getsize(d.ruta)

    def _preparar(self, d: Descarga, s: requests.Session) -> None:
        """Primera vez: averigua nombre, tamaño y rangos, y arma los segmentos."""
        info = red.sondear(d.url, s)
        with self._candado:
            if not d.nombre:
                d.nombre = red.nombre_libre(d.carpeta, info.nombre, self._nombres_ocupados(d.carpeta))
        d.tamanio, d.acepta_rangos = info.tamanio, info.acepta_rangos
        if d.acepta_rangos:
            n = max(1, min(self.ajustes.segmentos, d.tamanio // MINIMO_POR_SEGMENTO))
            paso = d.tamanio // n
            d.segmentos = [[i * paso, (d.tamanio - 1) if i == n - 1 else (i + 1) * paso - 1, 0] for i in range(n)]
            with open(d.ruta_parcial, "wb") as f:
                f.truncate(d.tamanio)
        self.marcar_cambio()

    def _bajar_por_segmentos(self, d: Descarga, s: requests.Session, parar: threading.Event) -> None:
        if not os.path.isfile(d.ruta_parcial):      # el .tdpart desapareció: se empieza de nuevo
            for seg in d.segmentos:
                seg[2] = 0
            with open(d.ruta_parcial, "wb") as f:
                f.truncate(d.tamanio)
        errores: list[Exception] = []
        frenar = threading.Event()   # si un segmento falla del todo, frena a los demás

        def un_segmento(seg):
            try:
                self._bajar_segmento(d, seg, s, parar, frenar)
            except Exception as e:
                errores.append(e)
                frenar.set()

        hilos = [threading.Thread(target=un_segmento, args=(seg,), daemon=True)
                 for seg in d.segmentos if seg[0] + seg[2] <= seg[1]]
        for h in hilos:
            h.start()
        while any(h.is_alive() for h in hilos):
            d.bajado = sum(seg[2] for seg in d.segmentos)
            time.sleep(0.2)
        d.bajado = sum(seg[2] for seg in d.segmentos)
        if errores and not parar.is_set():
            raise errores[0]

    def _bajar_segmento(self, d, seg, s, parar, frenar) -> None:
        intento = 0
        with open(d.ruta_parcial, "r+b") as f:
            while seg[0] + seg[2] <= seg[1]:
                if parar.is_set() or frenar.is_set():
                    return
                desde = seg[0] + seg[2]
                try:
                    with s.get(d.url, headers={"Range": f"bytes={desde}-{seg[1]}"}, stream=True,
                               timeout=(red.TIEMPO_CONEXION, red.TIEMPO_LECTURA)) as r:
                        if r.status_code != 206:
                            raise RuntimeError(f"El servidor dejó de aceptar rangos (respondió {r.status_code}).")
                        f.seek(desde)
                        for bloque in r.iter_content(BLOQUE):
                            if parar.is_set() or frenar.is_set():
                                return
                            restante = seg[1] - (seg[0] + seg[2]) + 1
                            bloque = bloque[:restante]
                            f.write(bloque)
                            seg[2] += len(bloque)
                            intento = 0
                            self.limitador.consumir(len(bloque))
                            if seg[0] + seg[2] > seg[1]:
                                break
                except (requests.RequestException, OSError) as e:
                    intento += 1
                    if intento > REINTENTOS:
                        raise RuntimeError(f"Se cortó la conexión {REINTENTOS} veces: {e.__class__.__name__}") from e
                    d.detalle = f"Reintentando ({intento}/{REINTENTOS})…"
                    parar.wait(min(2 ** intento, 20))

    def _bajar_de_corrido(self, d: Descarga, s: requests.Session, parar: threading.Event) -> None:
        """Un solo flujo. Retoma con Range si el servidor lo acepta; si no, empieza de cero."""
        intento = 0
        while True:
            ya = os.path.getsize(d.ruta_parcial) if os.path.isfile(d.ruta_parcial) else 0
            cabeceras = {"Range": f"bytes={ya}-"} if ya and d.acepta_rangos else {}
            try:
                with s.get(d.url, headers=cabeceras, stream=True,
                           timeout=(red.TIEMPO_CONEXION, red.TIEMPO_LECTURA)) as r:
                    if r.status_code >= 400:
                        raise red.LinkCaido(f"El servidor respondió {r.status_code}")
                    modo = "ab" if r.status_code == 206 else "wb"
                    d.bajado = ya if modo == "ab" else 0
                    if modo == "wb" and r.headers.get("Content-Length", "").isdigit():
                        d.tamanio = int(r.headers["Content-Length"])
                    with open(d.ruta_parcial, modo) as f:
                        for bloque in r.iter_content(BLOQUE):
                            if parar.is_set():
                                return
                            f.write(bloque)
                            d.bajado += len(bloque)
                            intento = 0
                            self.limitador.consumir(len(bloque))
                return
            except (requests.RequestException, OSError) as e:
                intento += 1
                if intento > REINTENTOS:
                    raise RuntimeError(f"Se cortó la conexión {REINTENTOS} veces: {e.__class__.__name__}") from e
                d.detalle = f"Reintentando ({intento}/{REINTENTOS})…"
                if parar.wait(min(2 ** intento, 20)):
                    return

    def _extraer(self, d: Descarga, parar: threading.Event) -> None:
        d.estado, d.detalle, d.progreso_extraccion = EXTRAYENDO, "", 0.0
        self.marcar_cambio()

        def avisar(p):
            d.progreso_extraccion = p
        try:
            d.extraida_en = extractor.extraer(d.ruta, avisar, parar)
            d.detalle = f"Extraída en «{os.path.basename(d.extraida_en)}»"
            if self.ajustes.borrar_tras_extraer:
                _borrar(d.ruta)
        except extractor.ErrorExtraccion as e:
            if parar.is_set():
                raise Detenida() from e
            d.detalle = f"No se pudo extraer: {e}"


def _borrar(ruta: str) -> None:
    if ruta and os.path.isfile(ruta):
        try:
            os.remove(ruta)
        except OSError:
            pass
    elif ruta and os.path.isdir(ruta):
        shutil.rmtree(ruta, ignore_errors=True)


def _texto_error(e: Exception) -> str:
    if isinstance(e, requests.RequestException):
        return f"Error de red: {e.__class__.__name__}"
    return str(e) or e.__class__.__name__
