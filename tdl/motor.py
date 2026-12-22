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
  Si el servidor rechaza conexiones paralelas se sigue con menos, y si pide esperar la descarga queda en
  «Esperando» sin ocupar lugar y vuelve sola a la cola.
- Con plugin (tdl/plugins): el link directo se le pide en cada arranque y cuando vence; nunca se guarda.
- Video: yt-dlp, que también retoma sus propios .part.
"""
import json
import os
import shutil
import threading
import time
import uuid
from collections import deque
from dataclasses import asdict, dataclass, field, fields

import requests

from tdl import extractor, formato, mover, plugins, red
from tdl.config import Ajustes, carpeta_datos
from tdl.plugins.base import EsperarServidor

COLA, BAJANDO, PAUSADA, LISTA, ERROR, EXTRAYENDO = "cola", "bajando", "pausada", "lista", "error", "extrayendo"
ESPERA = "espera"
PRIORIDADES = {2: "Alta", 1: "Normal", 0: "Baja"}
NOMBRES_ESTADO = {COLA: "En cola", BAJANDO: "Bajando", PAUSADA: "Pausada", LISTA: "Terminada",
                  ERROR: "Error", EXTRAYENDO: "Extrayendo", ESPERA: "Esperando"}
ACTIVOS = (BAJANDO, EXTRAYENDO)

BLOQUE = 64 * 1024
MINIMO_POR_SEGMENTO = 2 * 1024 * 1024
REINTENTOS = 5
SEGUNDOS_ENTRE_GUARDADOS = 5
PAUSA_BASE = 1.0               # reintentos: PAUSA_BASE * 2, 4, 8… segundos
PAUSA_MAXIMA = 20
ESPERA_EN_LINEA = 10           # si el servidor pide más que esto, la descarga libera su lugar
ESPERA_SIN_DATO = 60
ESPERA_MAXIMA = 24 * 3600
AVISO_CAMBIO = "El archivo cambió en el servidor: se empezó de cero"
PAGINA = "El servidor mandó una página web en lugar del archivo (¿pide iniciar sesión o el link venció?)"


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
    firma: dict = field(default_factory=dict)       # ETag / Last-Modified, para no reanudar sobre otro archivo
    espera_hasta: float = 0.0          # en «espera»: cuándo vuelve a la cola
    motivo_espera: str = ""
    prioridad: int = 1                 # ver PRIORIDADES: las altas salen primero de la cola
    limite_kbs: int = 0                # límite propio, además del general; 0 = sin límite
    secuencial: bool = False           # de principio a fin, para ir viendo lo que baja
    etiquetas: list = field(default_factory=list)
    parciales: list = field(default_factory=list)   # nombres de lo que va escribiendo yt-dlp (para poder moverlo)
    mudanza: dict = field(default_factory=dict)     # lo que se estaba moviendo, por si se corta (tdl/mover.py)
    agregada: float = field(default_factory=time.time)
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    # Solo en memoria
    velocidad: float = field(default=0.0, compare=False)
    progreso_extraccion: float = field(default=0.0, compare=False)
    parcial: str = field(default="", compare=False)     # el archivo a medio bajar de un video
    moviendo: str = field(default="", compare=False)    # «», «pendiente» o «moviendo»
    avance_mover: float = field(default=0.0, compare=False)     # de 0 a 1; -1 si no se sabe

    PERSISTENTES = ("url", "carpeta", "nombre", "tipo", "paquete", "estado", "detalle", "tamanio", "bajado",
                    "segmentos", "acepta_rangos", "extraida_en", "plugin", "opciones", "agregada", "id",
                    "firma", "espera_hasta", "motivo_espera", "prioridad", "limite_kbs", "secuencial", "etiquetas",
                    "parciales", "mudanza")

    def __setattr__(self, campo, valor):
        super().__setattr__(campo, valor)
        if campo == "parcial" and valor:        # yt-dlp lo va cambiando: se recuerdan todos
            nombre = os.path.basename(valor)
            if nombre not in self.parciales:
                self.parciales = [*self.parciales, nombre]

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


class ArchivoCambiado(Exception):
    """A mitad de la descarga, el servidor pasó a entregar otro archivo."""


class _Origen:
    """De dónde se baja: el propio link, o el directo que da el plugin (y que se vuelve a pedir si vence)."""

    def __init__(self, url: str, s: requests.Session, plugin=None):
        self._publica, self._s, self.plugin = url, s, plugin
        self._candado = threading.Lock()
        self.generacion = 0           # sube cada vez que se vuelve a resolver
        self.resuelto = plugin is None
        self.url, self.cabeceras = url, {}
        self.nombre, self.tamanio, self.max_conexiones, self.descifrar = "", 0, 0, None

    def resolver(self, generacion: int | None = None) -> None:
        """Pide el directo. Con `generacion`, solo si nadie lo renovó desde entonces."""
        if not self.plugin:
            return
        with self._candado:
            if generacion is not None and generacion != self.generacion:
                return
            directo = self.plugin.resolver(self._publica, self._s)
            self.url, self.cabeceras = directo.url, dict(directo.cabeceras)
            self.nombre, self.tamanio = directo.nombre, directo.tamanio
            self.max_conexiones, self.descifrar = directo.max_conexiones, directo.descifrar
            if self.resuelto:
                self.generacion += 1
            self.resuelto = True


class Gestor:
    def __init__(self, ajustes: Ajustes):
        self.ajustes = ajustes
        self.descargas: list[Descarga] = []
        self.limitador = red.Limitador(ajustes.limite_kbs)
        self._limites: dict[str, red.Limitador] = {}     # los límites propios de cada descarga
        self._hilos: dict[str, threading.Thread] = {}
        self._parar: dict[str, threading.Event] = {}
        self._candado = threading.RLock()
        self._medicion: dict[str, tuple[float, int]] = {}
        self._ultimo_guardado = 0.0
        self._cambios = True
        self._candado_disco = threading.Lock()
        self.mudanza: mover.Mudanza | None = None    # la última que se pidió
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
            if descarga.mudanza:                # se cortó en la mitad de una mudanza
                mover.recuperar(descarga)
            self.descargas.append(descarga)

    def guardar(self) -> None:
        with self._candado_disco:           # guardan el reloj y el hilo que mueve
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
        elif d.estado in (PAUSADA, ERROR, ESPERA):
            d.estado, d.detalle = COLA, ""
            self.marcar_cambio()

    def pausar(self, d: Descarga) -> None:
        if d.estado == ESPERA:
            d.estado, d.detalle = PAUSADA, ""
        elif d.estado == COLA:
            d.estado = PAUSADA
        elif d.estado == BAJANDO:
            self._detener(d)
        elif d.tipo == "torrent" and d.opciones.get("sembrar"):
            self._torrents().sembrar(d, False)
        self.marcar_cambio()

    def reintentar(self, d: Descarga) -> None:
        """Empieza de cero (borra lo bajado)."""
        if d.moviendo == "moviendo":
            return
        self._detener(d, esperar=True)
        d.parciales = []
        if d.tipo == "http":
            _borrar(d.ruta_parcial)
            d.segmentos, d.bajado, d.firma = [], 0, {}
        d.estado, d.detalle = COLA, ""
        self.marcar_cambio()

    def cambiar(self, d: Descarga, **campos) -> None:
        """Cambia prioridad, limite_kbs, secuencial o etiquetas, también con la descarga en marcha."""
        antes = (d.limite_kbs, d.secuencial)
        for campo, valor in campos.items():
            setattr(d, campo, valor)
        cambio = (d.limite_kbs, d.secuencial) != antes
        if d.tipo == "torrent" and cambio:
            self._torrents().aplicar(d)
        elif d.estado == BAJANDO and (d.secuencial != antes[1] or d.tipo == "video" and cambio):
            self._detener(d, esperar=True)      # esto se decide al arrancar: retoma donde estaba
            if d.estado == PAUSADA:
                d.estado = COLA
        self.marcar_cambio()

    def frenar(self, d: Descarga, cantidad: int) -> None:
        """Lo llama quien baja, por cada bloque: aplica el límite general y el propio."""
        self.limitador.consumir(cantidad)
        if d.limite_kbs:
            propio = self._limites.setdefault(d.id, red.Limitador())
            propio.kbs = d.limite_kbs
            propio.consumir(cantidad)

    def quitar(self, d: Descarga, borrar_archivos: bool = False) -> bool:
        """False si no se puede ahora porque se está moviendo."""
        if d.moviendo == "moviendo":
            return False
        self._detener(d, esperar=True)
        with self._candado:
            if d in self.descargas:
                self.descargas.remove(d)
        if d.tipo == "torrent":
            self._torrents().quitar(d, self.ajustes, borrar_archivos)
            self.marcar_cambio()
            return True
        if d.tipo == "http":
            _borrar(d.ruta_parcial)
        if borrar_archivos and d.nombre:
            _borrar(d.ruta)
        self.marcar_cambio()
        return True

    def mover(self, descargas: list, destino: str) -> "mover.Mudanza | None":
        """Empieza a mover en otro hilo. None si ya hay una mudanza en curso."""
        if self.mudanza and not self.mudanza.lista.is_set():
            return None
        self.mudanza = mover.Mudanza(self, descargas, destino)
        self.mudanza.empezar()
        return self.mudanza

    def corriendo(self, d: Descarga) -> bool:
        hilo = self._hilos.get(d.id)
        return bool(hilo and hilo.is_alive())

    def quitar_terminadas(self) -> int:
        with self._candado:
            listas = [d for d in self.descargas if d.estado == LISTA and not d.opciones.get("sembrar")
                      and not d.moviendo]
            for d in listas:
                self.descargas.remove(d)
        self.marcar_cambio()
        return len(listas)

    def iniciar_todo(self) -> None:
        for d in list(self.descargas):
            if d.estado != LISTA:       # no pone a sembrar los torrents terminados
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
        if self.mudanza:            # la que se está copiando vuelve atrás; un torrent se espera
            self.mudanza.cancelar()
            self.mudanza.esperar()
        corriendo = [d for d in self.descargas if d.estado in ACTIVOS]
        for d in corriendo:
            evento = self._parar.get(d.id)
            if evento:
                evento.set()
        for d in corriendo:
            hilo = self._hilos.get(d.id)
            if hilo:
                hilo.join(8)
            if d.estado in (*ACTIVOS, PAUSADA):     # lo que terminó, falló o quedó esperando no se toca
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
        self._cuidar_esperas()
        self._repartir()
        if self._hay_torrents():
            self._torrents().cuidar([d for d in self.descargas if d.tipo == "torrent" and d.estado == LISTA
                                     and d.moviendo != "moviendo"], self.ajustes)
        if self._cambios or (any(d.estado == BAJANDO for d in self.descargas)
                             and ahora - self._ultimo_guardado > SEGUNDOS_ENTRE_GUARDADOS):
            try:
                self.guardar()
            except OSError:
                pass

    def _cuidar_esperas(self) -> None:
        for d in self.descargas:
            if d.estado != ESPERA:
                continue
            faltan = d.espera_hasta - time.time()
            if faltan <= 0:
                d.estado, d.detalle = COLA, ""
                self.marcar_cambio()
            else:
                d.detalle = f"{d.motivo_espera} · sigue en {formato.tiempo(faltan + 0.999)}"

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
            for d in sorted(self.descargas, key=lambda d: -d.prioridad):     # a igual prioridad, el orden de la lista
                if d.estado == COLA and d.id not in self._hilos and not d.moviendo and libres[d.tipo == "torrent"] > 0:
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

    def _nombres_ocupados(self, carpeta: str, salvo: Descarga | None = None) -> set:
        return {d.nombre.lower() for d in self.descargas if d is not salvo and d.nombre and os.path.normcase(d.carpeta)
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
            if not d.detalle.startswith(("Extraída", "No se pudo extraer", AVISO_CAMBIO)):
                d.detalle = ""
            if self.al_terminar:
                self.al_terminar(d)
        except Detenida:
            if d.estado in ACTIVOS:
                d.estado, d.detalle = PAUSADA, ""
        except Exception as e:   # cualquier falla queda en la fila, sin tumbar el programa
            if parar.is_set():   # se pausó justo cuando fallaba
                d.estado, d.detalle = PAUSADA, ""
            elif isinstance(e, EsperarServidor):
                d.motivo_espera = red.ocultar_clave(str(e))
                d.espera_hasta = time.time() + min(max(e.segundos, 1), ESPERA_MAXIMA)
                d.estado, d.velocidad = ESPERA, 0.0
                d.detalle = f"{d.motivo_espera} · sigue en {formato.tiempo(d.espera_hasta - time.time())}"
            else:
                d.estado, d.detalle = ERROR, red.texto_error(e)
        finally:
            self.marcar_cambio()

    # ─── HTTP ─────────────────────────────────────────────────────────────────

    def _bajar_http(self, d: Descarga, parar: threading.Event) -> None:
        plugin = plugins.por_nombre(d.plugin) if d.plugin else None
        if d.plugin and plugin is None:
            raise RuntimeError(f"Falta el plugin «{d.plugin}».")
        if plugin and plugin.propio:
            with self._candado:
                if not d.nombre:       # el plugin escribe en ruta_parcial: necesita un nombre
                    d.nombre = red.nombre_libre(d.carpeta, red.nombre_seguro(red.nombre_desde_url(d.url)),
                                                self._nombres_ocupados(d.carpeta))
            d.detalle = ""
            plugin.bajar(d, self, parar)
        else:
            s = red.sesion()
            try:
                self._descargar(d, s, _Origen(d.url, s, plugin), parar)
            finally:
                s.close()
        if parar.is_set():
            raise Detenida()
        self._cerrar_archivo(d)

    def _cerrar_archivo(self, d: Descarga) -> None:
        """Verifica el tamaño y le saca el «.tdpart» sin pisar nada."""
        if not os.path.isfile(d.ruta_parcial):
            raise RuntimeError("La descarga terminó pero no dejó el archivo.")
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
            _renombrar(parcial, os.path.join(d.carpeta, final))
            d.nombre = final
        d.bajado = d.tamanio = os.path.getsize(d.ruta)

    def _descargar(self, d: Descarga, s: requests.Session, origen: _Origen, parar: threading.Event) -> None:
        aviso, sin_rangos, cambios = "", False, 0
        while True:
            info = self._con_reintentos(d, parar, lambda: self._sondear(d, s, origen))
            aviso = self._preparar(d, origen, info, sin_rangos) or aviso
            d.detalle = aviso
            try:
                if d.acepta_rangos and d.segmentos:
                    self._bajar_por_segmentos(d, s, origen, parar, aviso)
                else:
                    self._bajar_de_corrido(d, s, origen, parar, aviso)
                return
            except red.SinRangos:
                if sin_rangos:
                    raise RuntimeError("El servidor no respeta los pedidos por partes.")
                sin_rangos = True
                self._descartar(d)
            except ArchivoCambiado:
                cambios += 1
                if cambios > 1:
                    raise RuntimeError("El archivo sigue cambiando en el servidor: probá más tarde.")
                aviso = AVISO_CAMBIO
                self._descartar(d)

    def _descartar(self, d: Descarga) -> None:
        """Tira lo bajado para empezar de cero."""
        _borrar(d.ruta_parcial)
        d.segmentos, d.bajado, d.firma = [], 0, {}
        self.marcar_cambio()

    def _sondear(self, d: Descarga, s: requests.Session, origen: _Origen) -> red.Sondeo:
        """Resuelve (si hay plugin) y mira qué hay. Un directo vencido se vuelve a pedir una vez."""
        if not origen.resuelto:
            origen.resolver()
        renovado = False
        while True:
            try:
                info = red.sondear(origen.url, s, origen.cabeceras)
                if info.pagina and not self._espera_pagina(d, origen):
                    raise red.Rechazo(PAGINA, 200)
                return info
            except red.Rechazo:
                if not origen.plugin or renovado:
                    raise
                renovado = True
                origen.resolver(origen.generacion)

    @staticmethod
    def _espera_pagina(d: Descarga, origen: _Origen) -> bool:
        """Si lo que se quiere bajar es una página web."""
        nombres = (d.nombre, origen.nombre, red.nombre_desde_url(origen.url), red.nombre_desde_url(d.url))
        return any(n.lower().endswith((".htm", ".html", ".xhtml")) for n in nombres)

    def _preparar(self, d: Descarga, origen: _Origen, info: red.Sondeo, sin_rangos: bool) -> str:
        """En cada arranque: nombre, tamaño, si lo bajado sigue sirviendo y segmentos. Devuelve el aviso."""
        with self._candado:
            if not d.nombre:
                nombre = red.nombre_seguro(origen.nombre) if origen.nombre else info.nombre
                d.nombre = red.nombre_libre(d.carpeta, nombre, self._nombres_ocupados(d.carpeta))
        tamanio = info.tamanio or origen.tamanio
        en_disco = os.path.getsize(d.ruta_parcial) if os.path.isfile(d.ruta_parcial) else 0
        hecho = sum(seg[2] for seg in d.segmentos) if d.segmentos else en_disco
        aviso = ""
        if hecho and en_disco and _es_otro(d, info.firma, tamanio):
            self._descartar(d)
            en_disco, aviso = 0, AVISO_CAMBIO
        d.tamanio, d.firma = tamanio, info.firma
        d.acepta_rangos = info.acepta_rangos and not sin_rangos
        if d.segmentos and (not d.acepta_rangos or en_disco != tamanio):   # no sirven, o falta el .tdpart
            self._descartar(d)
            d.firma, en_disco = info.firma, 0
        if not d.segmentos and tamanio and en_disco >= tamanio:   # .tdpart reservado sin avance anotado
            _borrar(d.ruta_parcial)
            en_disco = 0
        if not d.segmentos:
            d.bajado = en_disco if d.acepta_rangos else 0
        _comprobar_espacio(d.carpeta, tamanio - en_disco)
        if d.acepta_rangos and not d.segmentos and not en_disco:
            n = max(1, min(self._conexiones(d, origen), tamanio // MINIMO_POR_SEGMENTO))
            paso = tamanio // n
            segmentos = [[i * paso, (tamanio - 1) if i == n - 1 else (i + 1) * paso - 1, 0] for i in range(n)]
            with open(d.ruta_parcial, "wb") as f:
                f.truncate(tamanio)
            d.segmentos = segmentos
            self.marcar_cambio()
        if d.segmentos:
            d.bajado = sum(seg[2] for seg in d.segmentos)
        self.marcar_cambio()
        return aviso

    def _conexiones(self, d: Descarga, origen: _Origen) -> int:
        n = max(1, self.ajustes.segmentos)
        if d.secuencial:
            return 1
        return min(n, origen.max_conexiones) if origen.max_conexiones > 0 else n

    # ─── Reintentos ───────────────────────────────────────────────────────────

    def _demora(self, e: Exception, intento: int) -> float:
        """Cuánto esperar antes del intento que sigue. Lanza si no vale la pena seguir probando acá."""
        pedido = getattr(e, "segundos", None)
        if pedido is not None and pedido > ESPERA_EN_LINEA:
            raise EsperarServidor(str(e), pedido)
        if intento > REINTENTOS:
            if getattr(e, "ocupado", False):
                raise EsperarServidor(str(e), ESPERA_SIN_DATO)
            raise RuntimeError(f"{red.texto_error(e)} (después de {REINTENTOS} reintentos)") from e
        return pedido if pedido is not None else min(PAUSA_BASE * 2 ** intento, PAUSA_MAXIMA)

    def _con_reintentos(self, d: Descarga, parar: threading.Event, hacer):
        intento = 0
        while True:
            if parar.is_set():
                raise Detenida()
            try:
                return hacer()
            except (red.Transitorio, requests.RequestException) as e:
                if isinstance(e, requests.RequestException) and not red.se_puede_reintentar(e):
                    raise
                intento += 1
                espera = self._demora(e, intento)
                d.detalle = f"Reintentando ({intento}/{REINTENTOS})…"
                parar.wait(espera)

    # ─── Por segmentos ────────────────────────────────────────────────────────

    def _bajar_por_segmentos(self, d: Descarga, s: requests.Session, origen: _Origen, parar: threading.Event,
                             aviso: str) -> None:
        """Varias conexiones que se reparten los segmentos. Si el servidor rechaza alguna, esa se retira y
        las que quedan hacen su parte: se puede terminar con una sola."""
        pendientes = deque(seg for seg in d.segmentos if seg[0] + seg[2] <= seg[1])
        vivos = [min(self._conexiones(d, origen), len(pendientes))]
        candado = threading.Lock()
        errores: list[Exception] = []
        frenar = threading.Event()   # si un segmento falla del todo, frena a los demás

        def conexion():
            while True:
                with candado:
                    if not pendientes or parar.is_set() or frenar.is_set():
                        vivos[0] -= 1
                        return
                    seg = pendientes.popleft()

                def retirarse(seg=seg) -> bool:
                    with candado:
                        if vivos[0] <= 1:
                            return False
                        vivos[0] -= 1
                        pendientes.appendleft(seg)
                        return True

                try:
                    if self._bajar_segmento(d, seg, s, origen, parar, frenar, retirarse, aviso):
                        return
                except Exception as e:
                    errores.append(e)
                    frenar.set()

        hilos = [threading.Thread(target=conexion, daemon=True) for _ in range(vivos[0])]
        for h in hilos:
            h.start()
        while any(h.is_alive() for h in hilos):
            d.bajado = sum(seg[2] for seg in d.segmentos)
            time.sleep(0.1)
        d.bajado = sum(seg[2] for seg in d.segmentos)
        if errores and not parar.is_set():
            raise errores[0]

    def _bajar_segmento(self, d, seg, s, origen, parar, frenar, retirarse, aviso) -> bool:
        """Baja lo que le falta a un segmento. True si la conexión se retiró y se lo dejó a otra."""
        intento, renovar, renovado = 0, None, False
        with open(d.ruta_parcial, "r+b") as f:
            while seg[0] + seg[2] <= seg[1]:
                if parar.is_set() or frenar.is_set():
                    return False
                desde = seg[0] + seg[2]
                recibido, generacion = False, origen.generacion
                try:
                    if renovar is not None:
                        origen.resolver(renovar)
                        renovar = None
                    generacion = origen.generacion
                    r, hasta = self._abrir_tramo(d, s, origen, desde, seg[1])
                    with r:
                        descifrar = origen.descifrar(desde) if origen.descifrar else None
                        f.seek(desde)
                        for bloque in r.iter_content(BLOQUE):
                            if parar.is_set() or frenar.is_set():
                                return False
                            bloque = bloque[:hasta - (seg[0] + seg[2]) + 1]
                            f.write(descifrar(bloque) if descifrar else bloque)
                            f.flush()          # lo que se anota como hecho ya está en el archivo
                            seg[2] += len(bloque)
                            if not recibido:
                                recibido, d.detalle = True, aviso
                            self.frenar(d, len(bloque))
                            if seg[0] + seg[2] > hasta:
                                break
                    if seg[0] + seg[2] <= hasta:
                        raise requests.exceptions.ChunkedEncodingError("la respuesta llegó incompleta")
                    intento, renovado = 0, False
                except red.Rechazo as e:
                    if origen.plugin and generacion != origen.generacion:
                        continue                              # otra conexión ya renovó el link
                    if origen.plugin and not renovado:
                        renovar, renovado = generacion, True  # venció: se pide otro y se sigue
                        continue
                    if retirarse():
                        return True
                    if e.codigo != 403:
                        raise
                    intento += 1                              # capaz todavía cuenta una conexión recién cerrada
                    if intento <= 2:
                        _dormir(min(PAUSA_BASE * 2 ** intento, PAUSA_MAXIMA), parar, frenar)
                        continue
                    if self._baja_sin_rango(s, origen):
                        raise red.SinRangos() from e
                    raise
                except (red.Transitorio, requests.RequestException) as e:
                    if isinstance(e, requests.RequestException) and not red.se_puede_reintentar(e):
                        raise
                    if recibido:
                        intento, renovado = 0, False
                    intento += 1
                    # Pide menos conexiones, no dio ni un byte o se corta seguido: que sigan las demás
                    if (getattr(e, "ocupado", False) or not recibido or intento > 1) and retirarse():
                        return True
                    espera = self._demora(e, intento)
                    d.detalle = f"Reintentando ({intento}/{REINTENTOS})…"
                    _dormir(espera, parar, frenar)
        return False

    def _abrir_tramo(self, d, s, origen, desde: int, hasta: int) -> tuple[requests.Response, int]:
        """Pide `desde`-`hasta` y comprueba que venga eso. Devuelve la respuesta y hasta dónde llega."""
        r = red.pedir(s, origen.url, origen.cabeceras, f"bytes={desde}-{hasta}")
        try:
            if r.status_code == 416:
                raise red.SinRangos()
            red.revisar_estado(r)
            if red.es_pagina(r) and not self._espera_pagina(d, origen):
                raise red.Rechazo(PAGINA, 200)
            rango = red.rango_recibido(r)
            if r.status_code != 206 or red.comprimida(r) or not rango or rango[0] != desde:
                raise red.SinRangos()
            if rango[2] and rango[2] != d.tamanio or origen.generacion and _es_otro(d, red.firma(r), 0):
                raise ArchivoCambiado()
            return r, min(rango[1], hasta)
        except BaseException:
            r.close()
            raise

    @staticmethod
    def _baja_sin_rango(s, origen) -> bool:
        with red.pedir(s, origen.url, origen.cabeceras) as r:
            return r.status_code == 200

    # ─── De corrido ───────────────────────────────────────────────────────────

    def _bajar_de_corrido(self, d: Descarga, s: requests.Session, origen: _Origen, parar: threading.Event,
                          aviso: str) -> None:
        """Un solo flujo. Retoma con Range si el servidor lo acepta; si no, empieza de cero."""
        intento, renovar, renovado, maximo = 0, None, False, d.bajado
        while not parar.is_set():
            ya = os.path.getsize(d.ruta_parcial) if os.path.isfile(d.ruta_parcial) else 0
            pedir_desde = ya if d.acepta_rangos else 0
            generacion = origen.generacion
            try:
                if renovar is not None:
                    origen.resolver(renovar)
                    renovar = None
                generacion = origen.generacion
                with red.pedir(s, origen.url, origen.cabeceras,
                               f"bytes={pedir_desde}-" if pedir_desde else "") as r:
                    if pedir_desde and r.status_code == 416:
                        d.acepta_rangos = False
                        continue
                    red.revisar_estado(r)
                    if red.es_pagina(r) and not self._espera_pagina(d, origen):
                        raise red.Rechazo(PAGINA, 200)
                    if origen.generacion and _es_otro(d, red.firma(r), 0):
                        raise ArchivoCambiado()
                    if r.status_code == 206:
                        rango = red.rango_recibido(r)
                        if not rango or rango[0] != pedir_desde or red.comprimida(r):
                            if not pedir_desde:
                                raise RuntimeError("El servidor mandó un pedazo que no se le pidió.")
                            d.acepta_rangos = False
                            continue
                        if rango[2] and d.tamanio and rango[2] != d.tamanio:
                            raise ArchivoCambiado()
                        desde = pedir_desde
                    else:
                        desde = 0
                        if red.comprimida(r):
                            d.tamanio, d.acepta_rangos = 0, False
                        elif r.headers.get("Content-Length", "").isdigit():
                            d.tamanio = int(r.headers["Content-Length"])
                    descifrar = origen.descifrar(desde) if origen.descifrar else None
                    d.bajado = desde
                    with open(d.ruta_parcial, "ab" if desde else "wb") as f:
                        for bloque in r.iter_content(BLOQUE):
                            if parar.is_set():
                                return
                            f.write(descifrar(bloque) if descifrar else bloque)
                            d.bajado += len(bloque)
                            if d.bajado > maximo:       # solo cuenta como avance pasar lo ya alcanzado
                                maximo, intento, renovado, d.detalle = d.bajado, 0, False, aviso
                            self.frenar(d, len(bloque))
                if d.tamanio and d.bajado < d.tamanio:
                    raise requests.exceptions.ChunkedEncodingError("la respuesta llegó incompleta")
                return
            except red.Rechazo as e:
                if origen.plugin and not renovado:
                    renovar, renovado = generacion, True
                    continue
                if e.codigo == 403 and pedir_desde:
                    d.acepta_rangos = False       # capaz lo que rechaza es el rango
                    continue
                raise
            except (red.Transitorio, requests.RequestException) as e:
                if isinstance(e, requests.RequestException) and not red.se_puede_reintentar(e):
                    raise
                intento += 1
                espera = self._demora(e, intento)
                d.detalle = f"Reintentando ({intento}/{REINTENTOS})…"
                parar.wait(espera)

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


def _renombrar(origen: str, destino: str) -> None:
    """Con paciencia: el antivirus o la vista previa pueden tener el archivo abierto un momento."""
    for intento in range(20):
        try:
            os.replace(origen, destino)
            return
        except PermissionError:
            if intento == 19:
                raise
            time.sleep(0.25)


def _dormir(segundos: float, parar: threading.Event, frenar: threading.Event) -> None:
    """Espera que se corta si la descarga se pausa o si otra conexión ya falló."""
    hasta = time.monotonic() + segundos
    while not frenar.is_set() and (falta := hasta - time.monotonic()) > 0:
        if parar.wait(min(falta, 0.2)):
            return


def _es_otro(d: Descarga, firma: dict, tamanio: int) -> bool:
    """Si lo que ofrece el servidor no es el archivo que se venía bajando."""
    if d.tamanio and tamanio and d.tamanio != tamanio:
        return True
    for clave in ("etag", "modificado"):
        if d.firma.get(clave) and firma.get(clave):
            return d.firma[clave] != firma[clave]
    return False


def _comprobar_espacio(carpeta: str, hace_falta: int) -> None:
    libre = shutil.disk_usage(carpeta).free
    if hace_falta > libre:
        raise RuntimeError(f"No hay espacio en el disco: faltan {formato.tamanio(hace_falta - libre)}.")
