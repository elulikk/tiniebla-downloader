"""
Tiniebla Downloader - Torrents (libtorrent, el motor de qBittorrent)
====================================================================
Links magnet y archivos .torrent, en la misma lista que el resto. Hay una sola sesión de libtorrent por programa,
que se crea recién con el primer torrent.

`bajar` corre en el hilo de la descarga hasta completarla. Después el torrent queda sembrando en la sesión (la
descarga ya figura terminada) hasta llegar al ratio de los ajustes; de eso se ocupa `cuidar`, desde Gestor.tick.
Lo que se muestra (semillas, pares, subida, ratio) va en `Descarga.opciones["vivo"]`.
"""
import os
import re
import threading
import time
from urllib.parse import parse_qs, urlparse

from tdl.config import APP_VERSION, Ajustes, carpeta_datos
from tdl.plugins.base import Enlace, LinkCaido

SEGUNDOS_ENTRE_GUARDADOS = 60
MAX_TORRENT = 20 * 1024 * 1024
_sesion = None
_candado = threading.RLock()
_manejadores: dict = {}      # id de la descarga → torrent_handle
_retomar: list = []          # avisos de «guardá por dónde iba» todavía sin atender
_movidos: dict = {}          # id de la descarga → "" si ya se movió, o el error


def disponible() -> str:
    """"" si se puede usar; si no, por qué."""
    try:
        import libtorrent  # noqa: F401
        return ""
    except ImportError:
        return "Falta libtorrent: corré INSTALAR_DEPENDENCIAS.bat."


def es_torrent(url: str) -> bool:
    return url.lower().startswith("magnet:?") or urlparse(url).path.lower().endswith(".torrent")


def _carpeta() -> str:
    ruta = os.path.join(carpeta_datos(), "torrents")
    os.makedirs(ruta, exist_ok=True)
    return ruta


def _ruta_retomar(d) -> str:
    return os.path.join(_carpeta(), f"{d.id}.resume")


def revisar(url: str, s=None) -> Enlace:
    """Datos de un magnet, de un .torrent en la web o de un .torrent del disco. Lanza LinkCaido."""
    if disponible():
        raise LinkCaido(disponible())
    import libtorrent as lt
    if url.lower().startswith("magnet:?"):
        try:
            p = lt.parse_magnet_uri(url)
        except RuntimeError as e:
            raise LinkCaido(f"El magnet está mal escrito: {e}") from e
        tamanio = (parse_qs(url[8:]).get("xl") or ["0"])[0]
        return Enlace(url, p.name or "Magnet sin nombre", int(tamanio) if tamanio.isdigit() else 0, "torrent", "ok",
                      "Magnet: los archivos se ven al empezar")
    if os.path.isfile(url):
        with open(url, "rb") as f:
            datos = f.read(MAX_TORRENT + 1)
    else:
        with s.get(url, timeout=(15, 30), stream=True) as r:
            if r.status_code >= 400:
                raise LinkCaido(f"El servidor respondió {r.status_code}")
            datos = b"".join(iter(lambda: r.raw.read(65536, decode_content=True), b"")) \
                if int(r.headers.get("Content-Length") or 0) <= MAX_TORRENT else b""
    try:
        if len(datos) > MAX_TORRENT:
            raise RuntimeError("demasiado grande")
        info = lt.torrent_info(lt.bdecode(datos))
    except (RuntimeError, TypeError) as e:
        raise LinkCaido(f"No es un .torrent válido: {e}") from e
    copia = os.path.join(_carpeta(), f"{info.info_hash()}.torrent")
    with open(copia, "wb") as f:
        f.write(datos)
    fs = info.files()
    # Los archivos de relleno alinean las piezas: no se bajan ni se muestran
    archivos = [(fs.file_path(i).replace("\\", "/"), fs.file_size(i), i) for i in range(fs.num_files())
                if not fs.file_flags(i) & lt.file_storage.flag_pad_file]
    return Enlace(url, info.name(), sum(a[1] for a in archivos), "torrent", "ok",
                  f"{len(archivos)} archivo{'s' if len(archivos) != 1 else ''}",
                  extra={"torrent": copia, "archivos": archivos})


# ─── Sesión ───────────────────────────────────────────────────────────────────

def _abrir(ajustes: Ajustes):
    global _sesion
    import libtorrent as lt
    with _candado:
        if _sesion is None:
            _sesion = lt.session({
                "user_agent": f"TinieblaDownloader/{APP_VERSION}",
                "listen_interfaces": f"0.0.0.0:{ajustes.torrent_puerto},[::]:{ajustes.torrent_puerto}",
                "enable_dht": True, "enable_lsd": True, "enable_upnp": True, "enable_natpmp": True,
                "alert_mask": lt.alert.category_t.storage_notification | lt.alert.category_t.error_notification})
            for host in ("router.bittorrent.com", "dht.transmissionbt.com", "dht.libtorrent.org"):
                _sesion.add_dht_router(host, 25401 if "libtorrent" in host else 6881)
        _limites(ajustes)
        return _sesion


def _limites(ajustes: Ajustes) -> None:
    _sesion.apply_settings({"download_rate_limit": ajustes.limite_kbs * 1024,
                            "upload_rate_limit": ajustes.torrent_subida_kbs * 1024})


def _poner(d, ajustes: Ajustes, arrancar: bool = True, solo_subir: bool = False):
    """El torrent de `d` dentro de la sesión; lo agrega si no estaba."""
    import libtorrent as lt
    with _candado:
        ses = _abrir(ajustes)
        h = _manejadores.get(d.id)
        if h is None or not h.is_valid():
            p = None
            if os.path.isfile(_ruta_retomar(d)):
                with open(_ruta_retomar(d), "rb") as f:
                    try:
                        p = lt.read_resume_data(f.read())
                    except RuntimeError:
                        p = None
            if p is None:
                archivo = d.opciones.get("torrent") or ""
                if d.url.lower().startswith("magnet:?"):
                    p = lt.parse_magnet_uri(d.url)
                elif os.path.isfile(archivo):
                    p = lt.add_torrent_params()
                    p.ti = lt.torrent_info(archivo)
                else:
                    raise RuntimeError("Falta el archivo .torrent: volvé a agregar el link.")
                if d.opciones.get("excluidos") and p.ti:
                    p.file_priorities = [0 if i in d.opciones["excluidos"] else 4
                                         for i in range(p.ti.num_files())]
            p.save_path = d.carpeta
            p.flags &= ~(lt.torrent_flags.auto_managed | lt.torrent_flags.duplicate_is_error)
            p.flags |= lt.torrent_flags.paused
            os.makedirs(d.carpeta, exist_ok=True)
            h = ses.add_torrent(p)
            if any(otro == h for i, otro in _manejadores.items() if i != d.id):
                raise RuntimeError("Ese torrent ya está en la lista.")
            _manejadores[d.id] = h
        aplicar(d)
        if arrancar:
            h.clear_error()
            modo = lt.torrent_flags.upload_mode
            (h.set_flags if solo_subir else h.unset_flags)(modo)
            h.resume()
        return h


def aplicar(d) -> None:
    """El límite propio y el orden de bajada, en un torrent que ya está en la sesión."""
    import libtorrent as lt
    h = _manejadores.get(d.id)
    if h is None or not h.is_valid():
        return
    h.set_download_limit(d.limite_kbs * 1024)
    modo = lt.torrent_flags.sequential_download
    (h.set_flags if d.secuencial else h.unset_flags)(modo)
    if d.secuencial and h.status().has_metadata:
        # Muchos videos guardan el índice al final: se adelanta ese tramo (1 %, entre 2 y 16 MB)
        info = h.torrent_file()
        fs = info.files()
        for i, prioridad in enumerate(h.get_file_priorities()):
            if prioridad and fs.file_size(i):
                fin = fs.file_offset(i) + fs.file_size(i) - 1
                tramo = min(max(fs.file_size(i) // 100, 2 * 1024 * 1024), 16 * 1024 * 1024, fs.file_size(i))
                for pieza in range((fin - tramo + 1) // info.piece_length(), fin // info.piece_length() + 1):
                    h.piece_priority(pieza, 7)


def archivos(d) -> list[tuple[str, int, int]]:
    """(ruta en disco, tamaño, bajado) de lo elegido, del más grande al más chico."""
    import libtorrent as lt
    h = _manejadores.get(d.id)
    if h is None or not h.is_valid() or not h.status().has_metadata:
        return []
    fs = h.torrent_file().files()
    hechos, prioridades = h.file_progress(), h.get_file_priorities()
    return sorted(((os.path.join(d.carpeta, fs.file_path(i)), fs.file_size(i), hechos[i])
                   for i in range(fs.num_files())
                   if prioridades[i] and not fs.file_flags(i) & lt.file_storage.flag_pad_file), key=lambda a: -a[1])


def _anotar(d, st) -> None:
    subido = st.all_time_upload
    d.opciones["vivo"] = {"semillas": st.num_seeds, "pares": max(0, st.num_peers - st.num_seeds),
                          "subida": st.upload_payload_rate, "subido": subido,
                          "ratio": subido / st.total_wanted if st.total_wanted else 0.0}


def _atender(milisegundos: int) -> None:
    """El único que lee los avisos de libtorrent: se leen una sola vez y hay varios esperándolos."""
    import libtorrent as lt
    _sesion.wait_for_alert(milisegundos)
    for a in _sesion.pop_alerts():
        if isinstance(a, (lt.save_resume_data_alert, lt.save_resume_data_failed_alert)):
            i = next((i for i, h in _manejadores.items() if h == a.handle), None)
            if isinstance(a, lt.save_resume_data_alert):
                _retomar.append((i, lt.write_resume_data_buf(a.params)))
            else:
                _retomar.append((i, None))
        elif isinstance(a, (lt.storage_moved_alert, lt.storage_moved_failed_alert)):
            i = next((i for i, h in _manejadores.items() if h == a.handle), None)
            _movidos[i] = a.message() if isinstance(a, lt.storage_moved_failed_alert) else ""


def _guardar(ids: list[str], segundos: float = 4) -> None:
    """Guarda por dónde iba cada uno, para no verificar todo al volver a abrir."""
    import libtorrent as lt
    with _candado:
        faltan = set()
        for i in ids:
            h = _manejadores.get(i)
            if h is not None and h.is_valid() and h.status().has_metadata:
                h.save_resume_data(lt.torrent_handle.save_info_dict)
                faltan.add(i)
        limite = time.monotonic() + segundos
        while faltan and time.monotonic() < limite:
            _atender(200)
            while _retomar:
                i, datos = _retomar.pop(0)
                if i is None:
                    continue
                faltan.discard(i)
                if datos is not None:
                    ruta = os.path.join(_carpeta(), f"{i}.resume")
                    with open(ruta + ".tmp", "wb") as f:
                        f.write(datos)
                    os.replace(ruta + ".tmp", ruta)


def cargado(d) -> bool:
    h = _manejadores.get(d.id)
    return h is not None and h.is_valid()


def mover(d, destino: str, ajustes: Ajustes) -> None:
    """`move_storage` de libtorrent, esperando a que termine. El torrent sigue bajando o sembrando."""
    import libtorrent as lt
    if disponible():
        raise RuntimeError(disponible())
    with _candado:
        h = _manejadores[d.id] if cargado(d) else _poner(d, ajustes, arrancar=False)
        _movidos.pop(d.id, None)
        h.move_storage(destino, lt.move_flags_t.fail_if_exist)
    while True:
        with _candado:
            if _sesion is None or not h.is_valid():
                raise RuntimeError("se cerró el torrent mientras se movía")
            _atender(100)
            resultado = _movidos.pop(d.id, None)
        if resultado is not None:
            break
        time.sleep(0.05)
    if resultado:
        raise RuntimeError(f"libtorrent no pudo moverlo: {resultado}")


def guardar_retomar(d) -> None:
    """Para que al volver a abrir lo busque en la carpeta nueva."""
    _guardar([d.id])


# ─── Lo que usa el motor ──────────────────────────────────────────────────────

def bajar(d, gestor, parar: threading.Event) -> None:
    import libtorrent as lt
    if disponible():
        raise RuntimeError(disponible())
    completo = 0 < d.tamanio <= d.bajado
    h = _poner(d, gestor.ajustes)
    if completo:        # «De cero» sobre uno terminado: se revisa el disco y se baja solo lo que falte
        h.force_recheck()
    guardado, ordenado = time.monotonic(), False
    verificando = (lt.torrent_status.checking_files, lt.torrent_status.checking_resume_data)
    while not parar.is_set():
        st = h.status()
        if st.errc.value():
            raise RuntimeError(f"Error del torrent: {st.errc.message()}")
        if h.flags() & lt.torrent_flags.upload_mode:
            # libtorrent deja de escribir sin dar error (disco lleno, sin permiso): si no se mira, queda colgado
            raise RuntimeError("No se pudo escribir en el disco: fijate si está lleno o si falta permiso.")
        if st.has_metadata:
            if not ordenado:        # un magnet recién ahora sabe qué archivos tiene
                aplicar(d)
                ordenado = True
            d.nombre = re.split(r"[\\/]", h.torrent_file().files().file_path(0))[0] or st.name
            d.tamanio, d.bajado = st.total_wanted, st.total_wanted_done
        _anotar(d, st)
        if not st.has_metadata:
            d.detalle = "Buscando los datos del magnet…"
        elif st.state in verificando:
            d.detalle = f"Verificando {st.progress * 100:.0f}%"
        elif st.is_finished:
            break
        else:
            d.detalle = "Buscando pares…" if not st.num_peers else \
                "" if st.download_payload_rate else "Esperando a los pares…"
        if st.has_metadata and time.monotonic() - guardado > SEGUNDOS_ENTRE_GUARDADOS:
            _guardar([d.id])        # por si se corta la luz
            guardado = time.monotonic()
        parar.wait(0.5)
    if parar.is_set():
        h.pause()
        _guardar([d.id])
        return
    # «auto» corta solo al llegar al ratio; si la prende el usuario (True), sigue hasta que la corte
    d.opciones["sembrar"] = "auto" if gestor.ajustes.torrent_ratio > 0 else False
    if not d.opciones["sembrar"]:
        h.pause()
    _guardar([d.id])


def sembrar(d, prender: bool) -> None:
    """Prende o corta la siembra de un torrent terminado."""
    d.opciones["sembrar"] = prender
    h = _manejadores.get(d.id)
    if h is not None and h.is_valid() and not prender:
        h.pause()
        d.opciones["vivo"] = {**d.opciones.get("vivo", {}), "subida": 0}


def cuidar(descargas, ajustes: Ajustes) -> None:
    """Desde el reloj: retoma las siembras al abrir, actualiza números y corta al llegar al ratio."""
    for d in descargas:
        if not d.opciones.get("sembrar"):
            continue
        try:
            h = _manejadores.get(d.id) or _poner(d, ajustes, solo_subir=True)
            if h.flags() & 16:       # torrent_flags.paused
                h.resume()
            st = h.status()
            _anotar(d, st)
        except RuntimeError:
            d.opciones["sembrar"] = False
            continue
        if st.errc.value() or st.state in (st.downloading, st.downloading_metadata):
            # Faltan archivos o no se pueden leer: no se vuelven a bajar solos
            sembrar(d, False)
            d.detalle = "Faltan archivos: «De cero» los vuelve a bajar"
        elif d.opciones["sembrar"] == "auto" and _cumplio(st, d.opciones["vivo"]["ratio"], ajustes):
            sembrar(d, False)


def _cumplio(st, ratio: float, ajustes: Ajustes) -> bool:
    """Si ya compartió lo que piden los ajustes. Alcanza con cualquiera de los tres límites."""
    sembrando = st.finished_duration.total_seconds()
    quieto = min(sembrando, time.time() - st.last_upload.timestamp()) if st.last_upload else sembrando
    return ratio >= ajustes.torrent_ratio \
        or 0 < ajustes.torrent_siembra_min * 60 <= sembrando \
        or 0 < ajustes.torrent_inactivo_min * 60 <= quieto


def pares(d) -> list[dict]:
    """Con quién está conectado ahora, de más rápido a más lento."""
    h = _manejadores.get(d.id)
    if h is None or not h.is_valid():
        return []
    lista = [{"ip": p.ip[0], "cliente": p.client.decode("utf-8", "replace") if isinstance(p.client, bytes) else p.client,
              "progreso": p.progress, "bajada": p.payload_down_speed, "subida": p.payload_up_speed}
             for p in h.get_peer_info()]
    return sorted(lista, key=lambda p: -(p["bajada"] + p["subida"]))


def aplicar_ajustes(ajustes: Ajustes) -> None:
    if _sesion is not None:
        _limites(ajustes)


def quitar(d, ajustes: Ajustes, borrar_archivos: bool) -> None:
    """Saca el torrent. Si se pide, borra solo sus archivos, no la carpeta entera."""
    if disponible():
        return
    with _candado:
        try:
            if borrar_archivos and d.id not in _manejadores:
                _poner(d, ajustes, arrancar=False)
        except RuntimeError:
            pass
        h = _manejadores.pop(d.id, None)
        if h is not None and h.is_valid():
            _sesion.remove_torrent(h, 1 if borrar_archivos else 0)
        if os.path.isfile(_ruta_retomar(d)):
            os.remove(_ruta_retomar(d))


def cerrar() -> None:
    global _sesion
    with _candado:
        if _sesion is None:
            return
        _sesion.pause()
        _guardar(list(_manejadores))
        _manejadores.clear()
        _sesion = None
