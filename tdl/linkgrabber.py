"""
Tiniebla Downloader - LinkGrabber
=================================
Encuentra links en cualquier texto (pegado o copiado al portapapeles) y los revisa antes de bajar:
nombre, tamaño, si están vivos y si son de un sitio de video. Sin interfaz: la ventana usa `extraer_links`
y `revisar` (en un hilo aparte, porque tarda).
"""
import os
import re
from urllib.parse import urlparse

from tdl import plugins, red, torrents, videos
from tdl.plugins.base import EsperarServidor, Enlace, LinkCaido

GENERICO = 10     # prioridad de los plugins que se prueban al final (índices de carpetas)

_RE_URL = re.compile(r"""(?:(?:https?|ftps?)://|magnet:\?)[^\s<>"'`\]\)\}]+""", re.I)
# Si el link termina en una de estas, es un archivo directo: no hace falta preguntarle a yt-dlp
_EXT_DIRECTAS = {".zip", ".rar", ".7z", ".tar", ".gz", ".xz", ".bz2", ".exe", ".msi", ".iso", ".img", ".pdf",
                 ".apk", ".dmg", ".deb", ".rpm", ".bin", ".mp3", ".flac", ".wav", ".mkv", ".avi", ".jpg",
                 ".png", ".gif", ".webp", ".epub", ".docx", ".xlsx", ".pptx", ".torrent", ".001", ".002"}


def extraer_links(texto: str) -> list[str]:
    """Los links del texto, sin repetir y en orden. Saca la puntuación que suele quedar pegada al final."""
    vistos, salida = set(), []
    for m in _RE_URL.finditer(texto or ""):
        url = m.group(0).rstrip(".,;:!?»”’")
        if url.count("(") < url.count(")"):
            url = url.rstrip(")")
        if url not in vistos and (urlparse(url).netloc or url.lower().startswith("magnet:")):
            vistos.add(url)
            salida.append(url)
    return salida


def es_directo(url: str) -> bool:
    return os.path.splitext(urlparse(url).path.lower())[1] in _EXT_DIRECTAS


def revisar(url: str, ajustes=None) -> list[Enlace]:
    """Revisa un link. Puede devolver varios (una carpeta, una lista de reproducción). Nunca lanza."""
    s = red.sesion()
    try:
        return _revisar(url, s, ajustes)
    except LinkCaido as e:
        return [Enlace(url, nombre=red.nombre_desde_url(url) or url, estado="caido", detalle=str(e))]
    except EsperarServidor as e:
        return [Enlace(url, nombre=red.nombre_desde_url(url) or url, estado="caido", detalle=f"{e} Probá más tarde.")]
    except Exception as e:
        return [Enlace(url, nombre=url, estado="caido", detalle=f"No se pudo revisar: {e.__class__.__name__}")]
    finally:
        s.close()


def _revisar(url: str, s, ajustes) -> list[Enlace]:
    if torrents.es_torrent(url):
        return [torrents.revisar(url, s)]
    plugin = plugins.para(url)
    if plugin and plugin.prioridad > GENERICO:
        return plugin.revisar(url, s)
    if not es_directo(url) and videos.es_video(url):
        return _video(url, ajustes)
    if plugin:
        enlaces = plugin.revisar(url, s)
        if enlaces:
            return enlaces
    info = red.sondear(url, s)
    detalle = ""
    if info.tipo_contenido == "text/html":
        # Una página cualquiera: capaz tiene un video incrustado que yt-dlp encuentra
        encontrados = _video(url, ajustes)
        if encontrados[0].estado == "ok":
            return encontrados
        detalle = "Es una página web, no un archivo directo"
    elif not info.acepta_rangos:
        detalle = "Sin reanudación (una sola conexión)"
    return [Enlace(url, nombre=info.nombre, tamanio=info.tamanio, estado="ok", detalle=detalle)]


def _video(url: str, ajustes) -> list[Enlace]:
    try:
        entradas = videos.leer(url, ajustes)
    except Exception as e:
        return [Enlace(url, nombre=url, tipo="video", estado="caido", detalle=videos.explicar(e))]
    if not entradas:
        return [Enlace(url, nombre=url, tipo="video", estado="caido", detalle="La lista está vacía")]
    return [Enlace(e["url"], nombre=e["titulo"], tipo="video", estado="ok", paquete=e["lista"],
                   detalle=_duracion(e["duracion"]), extra={"formatos": e["formatos"]})
            for e in entradas]


def _duracion(segundos) -> str:
    try:
        s = int(segundos or 0)
    except (TypeError, ValueError):
        return ""
    if not s:
        return ""
    h, s = divmod(s, 3600)
    m, s = divmod(s, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"
