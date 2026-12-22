"""
Tiniebla Downloader - Vista previa
==================================
De dónde sale lo que se puede ver de una descarga, terminada o a medias.

Un archivo HTTP o un video a medio bajar se renombra al terminar, y Windows no deja si alguien lo tiene abierto:
por eso se mira una copia del principio. Los torrents escriben en el archivo final, así que se abren directo.
"""
import os
import tempfile

from tdl import torrents

MEDIOS = {".mp4", ".mkv", ".webm", ".avi", ".mov", ".m4v", ".ts", ".flv", ".wmv", ".mpg", ".mpeg", ".mp3", ".m4a",
          ".opus", ".ogg", ".flac", ".wav", ".aac"}
IMAGENES = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp"}
MAXIMO_COPIA = 300 * 1024 * 1024


def extension(nombre: str) -> str:
    return os.path.splitext(nombre)[1].lower()


def se_puede(d) -> bool:
    if d.tipo == "http":
        return extension(d.nombre) in MEDIOS | IMAGENES and (d.bajado > 0 or os.path.isfile(d.ruta))
    if d.tipo == "video":
        return os.path.isfile(d.ruta) or os.path.isfile(d.parcial)
    return d.bajado > 0


def _seguido(d) -> int:
    """Cuántos bytes hay desde el principio sin agujeros."""
    fin = 0
    for inicio, _hasta, hecho in sorted(d.segmentos):
        if inicio > fin:
            break
        fin = inicio + hecho
    return fin if d.segmentos else d.bajado


def preparar(d) -> tuple[str, bool]:
    """(ruta para abrir, si es una copia temporal que hay que borrar). Lanza RuntimeError si no hay qué mostrar."""
    if d.tipo == "torrent":
        elegidos = [(r, hecho) for r, _t, hecho in torrents.archivos(d) if extension(r) in MEDIOS | IMAGENES]
        if not elegidos and os.path.isdir(d.ruta):       # terminado y fuera de la sesión
            elegidos = sorted(((os.path.join(c, a), os.path.getsize(os.path.join(c, a)))
                               for c, _s, fs in os.walk(d.ruta) for a in fs if extension(a) in MEDIOS | IMAGENES),
                              key=lambda x: -x[1])
        elif not elegidos and os.path.isfile(d.ruta) and extension(d.ruta) in MEDIOS | IMAGENES:
            elegidos = [(d.ruta, 1)]
        ruta = next((r for r, hecho in elegidos if hecho and os.path.isfile(r)), "")
        if not ruta:
            raise RuntimeError("Este torrent no tiene videos, audios ni imágenes, o todavía no bajó nada de ellos.")
        return ruta, False
    if d.nombre and os.path.isfile(d.ruta):
        return d.ruta, False
    origen = d.ruta_parcial if d.tipo == "http" else d.parcial
    if not origen or not os.path.isfile(origen):
        raise RuntimeError("Todavía no hay nada para mostrar.")
    cuanto = min(_seguido(d) if d.tipo == "http" else os.path.getsize(origen), MAXIMO_COPIA)
    if cuanto <= 0:
        raise RuntimeError("Todavía no bajó el principio del archivo.")
    ext = extension(d.nombre) if d.tipo == "http" else extension(origen.removesuffix(".part"))
    manejador, copia = tempfile.mkstemp(prefix="tdl_vista_", suffix=ext)
    with os.fdopen(manejador, "wb") as salida, open(origen, "rb") as entrada:
        while cuanto > 0 and (bloque := entrada.read(min(cuanto, 1024 * 1024))):
            salida.write(bloque)
            cuanto -= len(bloque)
    return copia, True
