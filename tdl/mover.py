"""
Tiniebla Downloader - Mover descargas a otra carpeta
====================================================
`Mudanza` corre en su propio hilo y mueve de a una; la ventana lee su avance desde el reloj. Tres reglas:

- Nunca se pisa nada: si en el destino ya hay algo con ese nombre, se usa otro.
- Nunca se borra un original hasta que la copia está completa, verificada y anotada en descargas.json.
- Solo se toca lo que se sabe que es de la descarga; lo dudoso se deja donde está y se avisa.

Mientras se mueve una descarga queda anotado en `Descarga.mudanza` qué se estaba haciendo: si el programa se
cierra de golpe en la mitad, `recuperar` la deja como estaba al volver a abrir.

En el mismo disco es un cambio de nombre. Entre discos se copia a un nombre temporal, se compara el tamaño,
se le pone el nombre final y recién al final se borra el original. Los torrents los mueve libtorrent.
"""
import errno
import os
import re
import shutil
import stat
import threading
import time

from tdl import formato, red

BLOQUE = 4 * 1024 * 1024
TEMPORAL = ".tdmover"
_PARCIAL_YTDLP = re.compile(r"\.part(-Frag\d+(\.part)?)?$")


class NoSePudo(Exception):
    """Esta descarga no se mueve; el mensaje explica por qué. Las demás siguen."""


class Cancelada(Exception):
    pass


def base_de_parcial(nombre: str) -> str:
    """De «Título [id] 720p.f137.mp4.part» a «Título [id] 720p», lo que comparten todos los pedazos de un video."""
    sin_parte = _PARCIAL_YTDLP.sub("", os.path.basename(nombre))
    return re.sub(r"\.(f[^.]+|temp|convirtiendo)$", "", os.path.splitext(sin_parte)[0])


def _patron(base: str) -> re.Pattern:
    return re.compile(re.escape(base) + r"(\.(f[^.]+|temp|convirtiendo))?\.[A-Za-z0-9]{1,5}"
                                        r"(\.part(-Frag\d+(\.part)?)?|\.ytdl|\.log)?", re.I)


def pedazos_de_video(d) -> list[str]:
    """Los archivos que de verdad están en la carpeta y son de este video a medio bajar."""
    bases = {base_de_parcial(n) for n in d.parciales}
    if not bases or not os.path.isdir(d.carpeta):
        return []
    patrones = [_patron(b) for b in bases]
    return sorted(n for n in os.listdir(d.carpeta) if any(p.fullmatch(n) for p in patrones)
                  and os.path.isfile(os.path.join(d.carpeta, n)))


def misma(a: str, b: str) -> bool:
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def adentro(ruta: str, carpeta: str) -> bool:
    """Si `ruta` es `carpeta` o está en algún lugar adentro."""
    a, b = (os.path.normcase(os.path.realpath(x)) for x in (ruta, carpeta))
    return a == b or a.startswith(b.rstrip(os.sep) + os.sep)


def carpeta_libre(carpeta: str, nombre: str) -> str:
    """`carpeta/nombre`, o «nombre (1)», … la primera que no exista."""
    candidata, n = os.path.join(carpeta, nombre), 1
    while os.path.exists(candidata):
        candidata, n = os.path.join(carpeta, f"{nombre} ({n})"), n + 1
    return candidata


def tamanio_de(ruta: str) -> int:
    if os.path.isfile(ruta):
        return os.path.getsize(ruta)
    total = 0
    for base, _carpetas, archivos in os.walk(ruta):
        total += sum(os.path.getsize(os.path.join(base, a)) for a in archivos)
    return total


def otro_disco(error: OSError) -> bool:
    return error.errno == errno.EXDEV or getattr(error, "winerror", None) == 17


def explicar(e: BaseException) -> str:
    codigo, win = getattr(e, "errno", None), getattr(e, "winerror", None)
    if codigo == errno.ENOSPC or win in (39, 112):
        return "no hay espacio en el disco de destino"
    if win in (32, 33):
        return "hay un archivo en uso por otro programa"
    if isinstance(e, PermissionError):
        return "no hay permiso, o hay un archivo en uso por otro programa"
    if isinstance(e, FileExistsError):
        return "apareció un archivo con el mismo nombre en el destino"
    if isinstance(e, FileNotFoundError):
        return "falta un archivo"
    return str(e) or e.__class__.__name__


def _renombrar(origen: str, destino: str) -> None:
    """`os.rename` (en Windows no pisa), con paciencia por si el antivirus lo tiene abierto un momento."""
    for intento in range(6):
        if os.path.exists(destino):
            raise FileExistsError(errno.EEXIST, "ya existe", destino)
        try:
            os.rename(origen, destino)
            return
        except PermissionError:
            if intento == 5:
                raise
            time.sleep(0.25)


def _borrar_copia(ruta: str) -> None:
    """Para lo que creó la mudanza (temporales, copias a medias, originales ya copiados)."""
    def destrabar(funcion, camino, _error):
        os.chmod(camino, stat.S_IWRITE)         # los de solo lectura no se dejan borrar en Windows
        funcion(camino)

    if os.path.isdir(ruta) and not os.path.islink(ruta):
        shutil.rmtree(ruta, onexc=destrabar)
    elif os.path.lexists(ruta):
        try:
            os.remove(ruta)
        except PermissionError:
            destrabar(os.remove, ruta, None)


def _es_copia(original: str, copia: str) -> bool:
    """Si `copia` tiene los mismos archivos, con el mismo tamaño y fecha."""
    def foto(raiz):
        if os.path.isfile(raiz):
            s = os.stat(raiz)
            return [("", s.st_size, int(s.st_mtime) // 2)]
        lista = []
        for base, _carpetas, archivos in os.walk(raiz):
            for a in archivos:
                s = os.stat(os.path.join(base, a))
                lista.append((os.path.relpath(os.path.join(base, a), raiz), s.st_size, int(s.st_mtime) // 2))
        return sorted(lista)
    try:
        return foto(original) == foto(copia)
    except OSError:
        return False


def recuperar(d) -> None:
    """El programa se cerró de golpe moviendo `d`: deja los archivos donde dice descargas.json."""
    diario = d.mudanza
    try:
        if diario.get("torrent"):
            # libtorrent borra los originales recién cuando terminó de copiar: manda lo que hay en disco
            viejo, nuevo = os.path.join(diario["origen"], d.nombre), os.path.join(diario["destino"], d.nombre)
            if d.nombre and not os.path.exists(viejo) and os.path.exists(nuevo):
                d.carpeta = diario["destino"]
            d.mudanza = {}
            return
        for origen, destino, temporal in diario.get("pares", []):
            _borrar_copia(temporal)
            if not os.path.exists(destino):
                continue
            if not os.path.exists(origen):
                os.rename(destino, origen)
            elif _es_copia(origen, destino):
                _borrar_copia(destino)
        d.mudanza = {}
    except OSError:
        pass        # el disco no está: queda anotado y se prueba la próxima vez


class Mudanza:
    def __init__(self, gestor, descargas: list, destino: str):
        self.gestor = gestor
        self.descargas = list(descargas)
        self.destino = os.path.abspath(destino)
        self.cantidad = len(self.descargas)
        self.indice = 0                 # cuál se está moviendo, desde 1
        self.actual = ""
        self.fraccion_actual = 0.0      # -1: no se puede saber (torrents)
        self.movidas: list[str] = []
        self.fallas: list[tuple[str, str]] = []
        self.avisos: list[tuple[str, str]] = []
        self.cancelar_pedido = threading.Event()
        self.lista = threading.Event()
        self._hilo = threading.Thread(target=self._correr, daemon=True, name="tdl-mover")

    def empezar(self) -> None:
        for d in self.descargas:
            d.moviendo = "pendiente"            # que no arranquen mientras esperan su turno
        self._hilo.start()

    def cancelar(self) -> None:
        self.cancelar_pedido.set()

    def esperar(self, segundos: float | None = None) -> bool:
        return self.lista.wait(segundos)

    @property
    def fraccion(self) -> float:
        if not self.cantidad:
            return 1.0
        return min(1.0, (max(0, self.indice - 1) + max(0.0, self.fraccion_actual)) / self.cantidad)

    def _correr(self) -> None:
        try:
            for n, d in enumerate(self.descargas, 1):
                nombre = d.nombre or red.ocultar_clave(d.url)
                if self.cancelar_pedido.is_set():
                    self.fallas.append((nombre, "se canceló antes de moverla"))
                    d.moviendo = ""
                    continue
                if d not in self.gestor.descargas:      # la quitaron mientras esperaba
                    continue
                self.indice, self.actual, self.fraccion_actual = n, nombre, 0.0
                try:
                    self._una(d, nombre)
                except NoSePudo as e:
                    self.fallas.append((nombre, str(e)))
                except Cancelada:
                    self.fallas.append((nombre, "se canceló; quedó donde estaba"))
                except Exception as e:      # una falla no frena a las demás
                    self.fallas.append((nombre, explicar(e)))
                finally:
                    d.moviendo, d.avance_mover = "", 0.0
                    self.gestor.marcar_cambio()
        finally:
            for d in self.descargas:
                d.moviendo = ""
            self.lista.set()

    def _una(self, d, nombre: str) -> None:
        from tdl.motor import BAJANDO, COLA, EXTRAYENDO, PAUSADA
        if d.estado == EXTRAYENDO:
            raise NoSePudo("se está extrayendo; probá cuando termine")
        if misma(d.carpeta, self.destino):
            self.avisos.append((nombre, "ya estaba en esa carpeta"))
            return
        d.moviendo = "moviendo"
        if d.tipo == "torrent":
            self._torrent(d, nombre)
            return
        seguia = d.estado == BAJANDO
        if seguia:
            self.gestor._detener(d, esperar=True)
            if self.gestor.corriendo(d):
                raise NoSePudo("no se pudo detener a tiempo (¿está uniendo o convirtiendo?); quedó en pausa")
            if d.estado == PAUSADA:
                d.estado = COLA                 # no arranca hasta que termine: está marcada como «moviendo»
        self._archivos(d, nombre)

    # ─── Archivos, videos y FTP ───────────────────────────────────────────────

    def _archivos(self, d, nombre: str) -> None:
        pares, nuevos = self._plan(d, nombre)
        if not pares:
            self._preparar_destino(nuevos["carpeta"])
            self._anotar(d, nuevos)
            self.movidas.append(nombre)
            return
        carpeta_nueva = nuevos["carpeta"]
        se_creo = not os.path.isdir(carpeta_nueva)
        self._preparar_destino(carpeta_nueva)
        total = sum(tamanio_de(o) for o, _d in pares) or 1
        hecho = [0]

        def avanzar(n):
            hecho[0] += n
            self.fraccion_actual = d.avance_mover = min(1.0, hecho[0] / total)
            if self.cancelar_pedido.is_set():
                raise Cancelada()

        ternas = [(o, n, f"{n}.{d.id}{TEMPORAL}") for o, n in pares]
        d.mudanza = {"pares": [list(t) for t in ternas]}
        self.gestor.guardar()
        hechos = []                 # (origen, destino, copiado)
        try:
            for origen, final, temporal in ternas:
                if self.cancelar_pedido.is_set():
                    raise Cancelada()
                hechos.append((origen, final, self._traer(origen, final, temporal, avanzar)))
            viejo = {k: getattr(d, k) for k in nuevos}
            self._anotar(d, nuevos)
            d.mudanza = {}
            try:
                self.gestor.guardar()       # recién ahora la descarga «vive» en la carpeta nueva
            except OSError:
                self._anotar(d, viejo)
                raise
        except BaseException:
            self._deshacer(hechos, nombre)
            d.mudanza = {}
            if se_creo:
                try:
                    os.rmdir(carpeta_nueva)
                except OSError:
                    pass
            raise
        for origen, final, copiado in hechos:
            self._compartida(d, origen, final)
            if copiado:
                try:
                    _borrar_copia(origen)
                except OSError as e:
                    self.avisos.append((nombre, f"se copió, pero no pude borrar el original en {origen}: "
                                                f"{explicar(e)}"))
        self.movidas.append(nombre)

    def _plan(self, d, nombre: str) -> tuple[list[tuple[str, str]], dict]:
        """Qué hay que mover (origen, destino) y cómo queda la descarga después. No toca nada."""
        from tdl.motor import LISTA
        destino = self.destino
        ocupados = self.gestor._nombres_ocupados(destino, salvo=d)
        nuevos, pares = {"carpeta": destino}, []
        if d.estado == LISTA:
            archivo = d.ruta if d.nombre and os.path.isfile(d.ruta) else ""
            extraida = d.extraida_en if d.extraida_en and os.path.isdir(d.extraida_en) else ""
            if extraida and not self._es_suya(d, extraida):
                self.avisos.append((nombre, f"no pude confirmar que «{extraida}» sea solo de esta descarga: "
                                            "se dejó donde estaba"))
                extraida = ""
            if not archivo and not extraida:
                raise NoSePudo(f"no encontré el archivo en {d.carpeta}")
            if archivo:
                libre = red.nombre_libre(destino, d.nombre, ocupados)
                pares.append((archivo, os.path.join(destino, libre)))
                nuevos["nombre"] = libre
            if extraida:
                nueva = carpeta_libre(destino, os.path.basename(extraida))
                pares.append((extraida, nueva))
                nuevos["extraida_en"] = nueva
        elif d.tipo == "video":
            pedazos = pedazos_de_video(d)
            if pedazos:
                self._no_compartidos(d, pedazos)
                base = destino
                patrones = [_patron(base_de_parcial(n)) for n in d.parciales]
                if os.path.isdir(destino) and any(p.fullmatch(n) for p in patrones for n in os.listdir(destino)):
                    base = carpeta_libre(destino, base_de_parcial(d.parciales[-1]))
                    self.avisos.append((nombre, f"ya había archivos con ese nombre: quedó en «{base}»"))
                nuevos["carpeta"] = base
                pares = [(os.path.join(d.carpeta, n), os.path.join(base, n)) for n in pedazos]
            elif d.bajado:
                raise NoSePudo("no sé cuáles son los archivos a medio bajar; reanudala un momento y volvé a moverla")
        else:
            parcial = d.ruta_parcial
            libre = red.nombre_libre(destino, d.nombre, ocupados) if d.nombre else ""
            if parcial and os.path.isfile(parcial):
                pares.append((parcial, os.path.join(destino, libre + ".tdpart")))
            elif d.bajado:
                raise NoSePudo(f"falta el archivo a medio bajar en {d.carpeta}")
            if libre:
                nuevos["nombre"] = libre
        for origen, _final in pares:
            if os.path.isdir(origen) and adentro(destino, origen):
                raise NoSePudo("la carpeta elegida está adentro de la carpeta que hay que mover")
        return pares, nuevos

    def _es_suya(self, d, carpeta: str) -> bool:
        """La carpeta de una extracción siempre la crea el programa, nueva y al lado del archivo. Si no está
        así, o si hay otras descargas adentro, no hay cómo asegurar que sea de esta."""
        from tdl import extractor
        if not d.nombre or not misma(os.path.dirname(carpeta), d.carpeta):
            return False
        # Se le pregunta al extractor cómo la llama, parado en una carpeta que no existe
        esperada = os.path.basename(extractor.carpeta_destino(os.path.join(d.carpeta, f"sin-{d.id}", d.nombre)))
        nombre = os.path.basename(carpeta)
        # «(n)» de más: la extracción o una mudanza anterior encontraron el nombre ocupado
        base = re.sub(r"( \(\d+\))+$", "", esperada)
        if not re.fullmatch(re.escape(base) + r"( \(\d+\))*", nombre, re.I):
            return False
        if adentro(self.gestor.ajustes.carpeta_descargas, carpeta):
            return False
        return not any(o is not d and (adentro(o.carpeta, carpeta) or o.extraida_en and misma(o.extraida_en, carpeta))
                       for o in self.gestor.descargas)

    def _no_compartidos(self, d, pedazos: list[str]) -> None:
        for otra in self.gestor.descargas:
            if otra is d or not misma(otra.carpeta, d.carpeta):
                continue
            suyos = set(pedazos_de_video(otra)) | {otra.nombre}
            if suyos & set(pedazos):
                raise NoSePudo("comparte archivos a medio bajar con otra descarga de la lista")

    def _compartida(self, d, origen: str, final: str) -> None:
        """Otra fila de la lista que apuntaba a lo mismo (ya terminada) sigue al archivo."""
        from tdl.motor import LISTA
        for o in self.gestor.descargas:
            if o is d or o.estado != LISTA:
                continue
            if o.nombre and os.path.normcase(o.ruta) == os.path.normcase(origen):
                o.carpeta, o.nombre = os.path.split(final)

    @staticmethod
    def _anotar(d, nuevos: dict) -> None:
        for campo, valor in nuevos.items():
            setattr(d, campo, valor)

    @staticmethod
    def _preparar_destino(carpeta: str) -> None:
        try:
            os.makedirs(carpeta, exist_ok=True)
            prueba = os.path.join(carpeta, f".{os.getpid()}-{threading.get_ident()}{TEMPORAL}")
            with open(prueba, "xb"):
                pass
            os.remove(prueba)
        except PermissionError as e:
            raise NoSePudo("no hay permiso para escribir en la carpeta elegida") from e
        except OSError as e:
            raise NoSePudo(f"no se puede usar la carpeta elegida: {explicar(e)}") from e

    def _traer(self, origen: str, final: str, temporal: str, avanzar) -> bool:
        """Deja `origen` en `final`. Devuelve True si hubo que copiar (el original sigue estando)."""
        tamanio = tamanio_de(origen)
        try:
            _renombrar(origen, final)
            avanzar(tamanio)
            return False
        except OSError as e:
            if not otro_disco(e):
                raise
        libre = shutil.disk_usage(os.path.dirname(final)).free
        if tamanio > libre:
            raise NoSePudo(f"no hay espacio en el disco de destino: faltan {formato.tamanio(tamanio - libre)}")
        try:
            if os.path.isdir(origen):
                self._copiar_carpeta(origen, temporal, avanzar)
            else:
                self._copiar_archivo(origen, temporal, avanzar)
            _renombrar(temporal, final)
        except BaseException:
            _borrar_copia(temporal)
            raise
        return True

    def _copiar_carpeta(self, origen: str, destino: str, avanzar) -> None:
        os.mkdir(destino)

        def fallar(error):
            raise error
        for base, carpetas, archivos in os.walk(origen, onerror=fallar):
            aca = os.path.normpath(os.path.join(destino, os.path.relpath(base, origen)))
            for c in carpetas:
                ruta = os.path.join(base, c)
                if os.path.islink(ruta) or os.path.isjunction(ruta):
                    raise NoSePudo(f"tiene accesos enlazados («{c}») y no se pueden mover con seguridad")
                os.mkdir(os.path.join(aca, c))
            for a in archivos:
                if os.path.islink(os.path.join(base, a)):
                    raise NoSePudo(f"tiene accesos enlazados («{a}») y no se pueden mover con seguridad")
                self._copiar_archivo(os.path.join(base, a), os.path.join(aca, a), avanzar)

    def _copiar_archivo(self, origen: str, destino: str, avanzar) -> None:
        with open(origen, "rb") as f, open(destino, "xb") as g:
            while bloque := f.read(BLOQUE):
                g.write(bloque)
                avanzar(len(bloque))
            g.flush()
            os.fsync(g.fileno())
        if os.path.getsize(destino) != os.path.getsize(origen):
            raise NoSePudo("la copia quedó de otro tamaño; el original no se tocó")
        shutil.copystat(origen, destino)

    def _deshacer(self, hechos: list, nombre: str) -> None:
        for origen, final, copiado in reversed(hechos):
            try:
                if not copiado:
                    os.rename(final, origen)
                elif os.path.exists(origen):
                    _borrar_copia(final)
            except OSError as e:
                self.avisos.append((nombre, f"«{final}» quedó en el destino: {explicar(e)}"))

    # ─── Torrents ─────────────────────────────────────────────────────────────

    def _torrent(self, d, nombre: str) -> None:
        from tdl.motor import LISTA
        torrents = self.gestor._torrents()
        con_datos = bool(d.bajado) or d.estado == LISTA
        hay = con_datos and bool(d.nombre) and os.path.exists(d.ruta)
        if con_datos and not hay:
            raise NoSePudo(f"no encontré sus archivos en {d.carpeta}")
        if not con_datos and not torrents.cargado(d):
            # Todavía no bajó nada: lo que haya en la carpeta con ese nombre no es suyo y no se toca
            self._preparar_destino(self.destino)
            d.carpeta = self.destino
            self.movidas.append(nombre)
            return
        if hay and os.path.isdir(d.ruta) and adentro(self.destino, d.ruta):
            raise NoSePudo("la carpeta elegida está adentro de la carpeta que hay que mover")
        carpeta = self.destino
        se_creo = not os.path.isdir(carpeta)
        self._preparar_destino(carpeta)
        if d.nombre and os.path.exists(os.path.join(carpeta, d.nombre)):
            carpeta = carpeta_libre(self.destino, d.nombre)     # libtorrent no renombra: va a una subcarpeta
            se_creo = True
            self._preparar_destino(carpeta)
            self.avisos.append((nombre, f"ya había algo llamado «{d.nombre}»: quedó en «{carpeta}»"))
        self.fraccion_actual = d.avance_mover = -1.0
        d.mudanza = {"torrent": True, "origen": d.carpeta, "destino": carpeta}
        self.gestor.guardar()
        try:
            torrents.mover(d, carpeta, self.gestor.ajustes)
        except BaseException:
            d.mudanza = {}
            if se_creo:
                try:
                    os.rmdir(carpeta)
                except OSError:
                    pass
            raise
        d.carpeta, d.mudanza = carpeta, {}
        self.gestor.guardar()
        torrents.guardar_retomar(d)
        self.movidas.append(nombre)
