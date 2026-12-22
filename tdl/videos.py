"""
Tiniebla Downloader - Videos (yt-dlp)
=====================================
Reconoce los links de sitios de video (YouTube y los ~1800 que soporta yt-dlp), lee título y listas de
reproducción, y los baja en la calidad elegida en los ajustes. Para unir video+audio o pasar a MP3 usa
ffmpeg si está instalado.
"""
import os
import shutil
import threading

from tdl.config import Ajustes

FORMATOS = {
    "mejor": "bv*+ba/b",
    "1080": "bv*[height<=1080]+ba/b[height<=1080]/b",
    "720": "bv*[height<=720]+ba/b[height<=720]/b",
    "audio": "ba/b",
}
_extractores = None
_candado = threading.Lock()


def _lista_extractores():
    global _extractores
    with _candado:
        if _extractores is None:
            from yt_dlp.extractor import gen_extractor_classes
            _extractores = [e for e in gen_extractor_classes() if e.IE_NAME != "generic" and e._ENABLED]
        return _extractores


def es_video(url: str) -> bool:
    """True si algún extractor de yt-dlp (que no sea el genérico) reconoce el link."""
    try:
        return any(e.suitable(url) for e in _lista_extractores())
    except Exception:
        return False


class _Silencio:
    def debug(self, _m): pass
    def info(self, _m): pass
    def warning(self, _m): pass
    def error(self, _m): pass


def opciones_base() -> dict:
    opciones = {"quiet": True, "no_warnings": True, "noprogress": True, "logger": _Silencio(),
                "socket_timeout": 20, "retries": 5}
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        opciones["ffmpeg_location"] = os.path.dirname(ffmpeg)
    return opciones


def leer(url: str) -> list[dict]:
    """Título (y entradas, si es una lista) sin bajar nada: [{url, titulo, duracion}, ...]."""
    import yt_dlp
    with yt_dlp.YoutubeDL({**opciones_base(), "extract_flat": "in_playlist", "skip_download": True}) as ydl:
        info = ydl.extract_info(url, download=False)
    if info.get("_type") == "playlist":
        lista = info.get("title") or "Lista"
        return [{"url": e.get("url") or e.get("webpage_url"), "titulo": e.get("title") or e.get("id") or "video",
                 "duracion": e.get("duration") or 0, "lista": lista}
                for e in (info.get("entries") or []) if e and (e.get("url") or e.get("webpage_url"))]
    return [{"url": info.get("webpage_url") or url, "titulo": info.get("title") or "video",
             "duracion": info.get("duration") or 0, "lista": ""}]


def bajar(d, gestor, parar: threading.Event) -> None:
    """Baja el video de la descarga `d` (lo llama el hilo de motor.Gestor)."""
    import yt_dlp
    from tdl.motor import Detenida
    ajustes: Ajustes = gestor.ajustes
    calidad = ajustes.calidad_video if ajustes.calidad_video in FORMATOS else "mejor"
    partes = {"n": 0, "ultimo": None}

    def gancho(p):
        if parar.is_set():
            raise yt_dlp.utils.DownloadCancelled("pausada")
        if p.get("filename") != partes["ultimo"]:
            partes["ultimo"] = p.get("filename")
            partes["n"] += 1
        if p.get("status") == "downloading":
            d.tamanio = int(p.get("total_bytes") or p.get("total_bytes_estimate") or 0)
            d.bajado = int(p.get("downloaded_bytes") or 0)
            fmt = (p.get("info_dict") or {}).get("format_note") or ""
            d.detalle = f"Parte {partes['n']}" + (f" · {fmt}" if fmt else "") if partes["n"] > 1 or fmt else ""
        elif p.get("status") == "finished":
            d.detalle = "Uniendo / convirtiendo…"

    opciones = {
        **opciones_base(),
        "format": FORMATOS[calidad],
        "outtmpl": os.path.join(d.carpeta, "%(title).150B [%(id)s].%(ext)s"),
        "windowsfilenames": True,
        "noplaylist": True,
        "continuedl": True,
        "progress_hooks": [gancho],
        "merge_output_format": "mp4",
    }
    if ajustes.limite_kbs > 0:
        opciones["ratelimit"] = ajustes.limite_kbs * 1024
    if calidad == "audio":
        opciones["postprocessors"] = [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "0"}]
        opciones.pop("merge_output_format")
    try:
        with yt_dlp.YoutubeDL(opciones) as ydl:
            info = ydl.extract_info(d.url, download=True)
    except yt_dlp.utils.DownloadCancelled as e:
        raise Detenida() from e
    except yt_dlp.utils.DownloadError as e:
        if parar.is_set():
            raise Detenida() from e
        texto = str(e).replace("ERROR: ", "")
        if "ffmpeg" in texto.lower():
            texto = "Hace falta ffmpeg para esta calidad. Instalalo (winget install ffmpeg) o elegí otra calidad."
        raise RuntimeError(texto[:300]) from e
    pedidos = (info or {}).get("requested_downloads") or []
    final = pedidos[0].get("filepath") if pedidos else ""
    if final and os.path.isfile(final):
        d.nombre = os.path.basename(final)
        d.carpeta = os.path.dirname(final)
        d.tamanio = d.bajado = os.path.getsize(final)
    d.detalle = ""
