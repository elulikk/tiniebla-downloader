"""
Tiniebla Downloader - Videos (yt-dlp y ffmpeg)
==============================================
Reconoce links de sitios de video, lee título y formatos, y baja en la resolución y los códecs elegidos.

El formato se guarda por descarga en `Descarga.opciones` (ver OPCIONES). Hay dos maneras de elegir:
- Por preferencia: resolución y códecs. Si el sitio no los tiene, baja lo más parecido, o convierte con ffmpeg
  si `convertir` está prendido.
- Exacta: `id_video` e `id_audio`, elegidos de la lista real del video (`formatos`).
"""
import os
import re
import shutil
import subprocess
import threading

from tdl.config import Ajustes

ALTURAS = {0: "La mejor", 4320: "8K (4320p)", 2160: "4K (2160p)", 1440: "1440p", 1080: "1080p", 720: "720p",
           480: "480p", 360: "360p", 240: "240p"}
CODECS_VIDEO = {"auto": "Automático", "av1": "AV1", "vp9": "VP9", "h265": "H.265 (HEVC)", "h264": "H.264 (AVC)"}
CODECS_AUDIO = {"auto": "Automático", "opus": "Opus", "aac": "AAC", "mp3": "MP3"}
CONTENEDORES = {"auto": "Automático", "mp4": "MP4", "mkv": "MKV", "webm": "WebM"}
NAVEGADORES = {"": "No usar", "firefox": "Firefox", "chrome": "Chrome", "edge": "Edge", "brave": "Brave",
               "opera": "Opera", "archivo": "Archivo cookies.txt"}

OPCIONES = {"modo": "video", "altura": 0, "vcodec": "auto", "acodec": "auto", "contenedor": "auto",
            "convertir": False, "id_video": "", "id_audio": ""}

_ORDEN_VIDEO = {"av1": "av01", "vp9": "vp9", "h265": "h265", "h264": "h264"}
_ORDEN_AUDIO = {"opus": "opus", "aac": "aac", "mp3": "mp3"}
_FFMPEG_VIDEO = {
    "av1": ["-c:v", "libsvtav1", "-crf", "30", "-preset", "8"],
    "vp9": ["-c:v", "libvpx-vp9", "-crf", "31", "-b:v", "0", "-row-mt", "1", "-cpu-used", "4"],
    "h265": ["-c:v", "libx265", "-crf", "23", "-preset", "fast", "-tag:v", "hvc1"],
    "h264": ["-c:v", "libx264", "-crf", "20", "-preset", "veryfast", "-pix_fmt", "yuv420p"],
}
_FFMPEG_AUDIO = {"opus": ["-c:a", "libopus", "-b:a", "160k"], "aac": ["-c:a", "aac", "-b:a", "192k"],
                 "mp3": ["-c:a", "libmp3lame", "-q:a", "0"]}

_extractores = None
_candado = threading.Lock()


def _lista_extractores():
    global _extractores
    with _candado:
        if _extractores is None:
            from yt_dlp.extractor import gen_extractor_classes
            # «Piracy» no baja nada: solo reconoce sitios (GoFile, por ejemplo) para rechazarlos
            _extractores = [e for e in gen_extractor_classes()
                            if e.IE_NAME not in ("generic", "Piracy", "DRM") and e._ENABLED]
        return _extractores


def es_video(url: str) -> bool:
    """True si algún extractor de yt-dlp (que no sea el genérico) reconoce el link, o es un HLS/DASH suelto."""
    if re.search(r"\.(m3u8|mpd)(\?|$)", url, re.I):
        return True
    try:
        return any(e.suitable(url) for e in _lista_extractores())
    except Exception:
        return False


class _Silencio:
    def debug(self, _m): pass
    info = warning = error = debug


def opciones_base(ajustes: Ajustes | None = None) -> dict:
    opciones = {"quiet": True, "no_warnings": True, "noprogress": True, "logger": _Silencio(),
                "socket_timeout": 20, "retries": 10, "fragment_retries": 10, "concurrent_fragment_downloads": 4}
    # YouTube necesita un motor de JavaScript para mostrar todos los formatos
    # yt-dlp usa el mejor de los que haya (deno, después node); qjs es el que trae la copia instalada
    motores = {m: {} for m, exe in (("deno", "deno"), ("node", "node"), ("quickjs", "qjs"), ("bun", "bun"))
               if shutil.which(exe)}
    if motores:
        opciones["js_runtimes"] = motores
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        opciones["ffmpeg_location"] = os.path.dirname(ffmpeg)
    if ajustes and ajustes.cookies_navegador == "archivo":
        if os.path.isfile(ajustes.cookies_archivo):
            opciones["cookiefile"] = ajustes.cookies_archivo
    elif ajustes and ajustes.cookies_navegador:
        opciones["cookiesfrombrowser"] = (ajustes.cookies_navegador,)
    return opciones


def explicar(error: Exception) -> str:
    """El error de yt-dlp en palabras que sirvan."""
    texto = re.sub(r"\x1b\[[0-9;]*m", "", str(error)).replace("ERROR: ", "")
    bajo = texto.lower()
    if "cookie" in bajo and ("decrypt" in bajo or "could not" in bajo or "permission" in bajo):
        return ("No se pudieron leer las cookies de ese navegador (Chrome y Edge las protegen). Usá Firefox o un "
                "archivo cookies.txt, en Ajustes.")
    if any(p in bajo for p in ("drm", "widevine")):
        return "El video está protegido con DRM: no se puede bajar."
    if any(p in bajo for p in ("sign in", "log in", "login", "age-restricted", "age verification", "confirm your age",
                               "registered users", "private video")):
        return "El sitio pide iniciar sesión o verificar la edad. Elegí de dónde sacar las cookies en Ajustes."
    if "ffmpeg" in bajo and ("not installed" in bajo or "not found" in bajo):
        return "Hace falta ffmpeg (winget install ffmpeg) para este formato."
    return texto.split("; please report")[0][:300]


# ─── Formatos ─────────────────────────────────────────────────────────────────

def familia(codec: str | None) -> str:
    """«avc1.64002A» → «h264». "" si no hay o no se sabe."""
    c = (codec or "").lower()
    for patron, nombre in ((r"av0?1", "av1"), (r"vp0?9", "vp9"), (r"hev|hvc|h\.?265|x265", "h265"),
                           (r"avc|h\.?264|x264", "h264"), (r"vp0?8", "vp8"), (r"opus", "opus"),
                           (r"mp4a|aac", "aac"), (r"mp3|mp4a\.6[9b]", "mp3"), (r"vorbis", "vorbis"),
                           (r"e?-?a?c-?3", "ac3")):
        if re.match(patron, c):
            return nombre
    return "" if c in ("", "none") else c.split(".")[0]


def nombre_codec(f: str) -> str:
    return {"av1": "AV1", "vp9": "VP9", "vp8": "VP8", "h265": "H.265", "h264": "H.264", "opus": "Opus",
            "aac": "AAC", "mp3": "MP3", "vorbis": "Vorbis", "ac3": "AC-3"}.get(f, f)


def formatos(info: dict) -> dict:
    """Lo que ofrece el sitio, resumido para elegir: {"video": [...], "audio": [...]}, de mejor a peor."""
    duracion = info.get("duration") or 0
    videos, audios = {}, {}
    for f in info.get("formats") or []:
        if f.get("ext") == "mhtml" or f.get("has_drm"):
            continue
        sin_video, sin_audio = f.get("vcodec") == "none", f.get("acodec") == "none"
        kbps = f.get("tbr") or f.get("vbr") or f.get("abr") or 0
        tamanio = f.get("filesize") or f.get("filesize_approx") or int(kbps * 125 * duracion)
        directo = not str(f.get("protocol") or "").startswith("m3u8")
        dato = {"id": str(f["format_id"]), "ext": f.get("ext") or "", "kbps": round(kbps), "tamanio": tamanio or 0}
        if not sin_video:
            dato.update(altura=f.get("height") or 0, fps=round(f.get("fps") or 0), codec=familia(f.get("vcodec")),
                        hdr=(f.get("dynamic_range") or "SDR") != "SDR", con_audio=not sin_audio,
                        audio=familia(f.get("acodec")))
            clave, destino = (dato["altura"], dato["fps"], dato["codec"], dato["hdr"], dato["con_audio"]), videos
        elif not sin_audio:
            dato.update(codec=familia(f.get("acodec")), idioma=f.get("language") or "")
            if "drc" in dato["id"]:
                continue
            clave, destino = (dato["codec"], dato["idioma"], dato["kbps"] // 24), audios
        else:
            continue
        previo = destino.get(clave)
        # Del mismo formato por dos vías, queda la descarga directa antes que la fragmentada
        if previo is None or (directo, dato["kbps"]) > previo[0]:
            destino[clave] = ((directo, dato["kbps"]), dato)
    return {"video": sorted((d for _, d in videos.values()), key=lambda d: (-d["altura"], -d["fps"], -d["kbps"])),
            "audio": sorted((d for _, d in audios.values()), key=lambda d: -d["kbps"])}


def opciones_de(ajustes: Ajustes) -> dict:
    """Las preferencias guardadas, listas para una descarga."""
    return {**OPCIONES, "modo": ajustes.video_modo, "altura": ajustes.video_altura, "vcodec": ajustes.video_codec,
            "acodec": ajustes.audio_codec, "contenedor": ajustes.video_contenedor,
            "convertir": ajustes.video_convertir}


def describir(o: dict) -> str:
    """«1080p · H.264 · AAC · MP4» para mostrar en las listas."""
    o = {**OPCIONES, **(o or {})}
    if o.get("resultado"):
        return o["resultado"]
    if o.get("texto_exacto"):
        return o["texto_exacto"]
    partes = ["Solo audio"] if o["modo"] == "audio" else [f"{o['altura']}p" if o["altura"] else "La mejor"]
    if o["modo"] == "video" and o["vcodec"] != "auto":
        partes.append(nombre_codec(o["vcodec"]))
    if o["acodec"] != "auto":
        partes.append(nombre_codec(o["acodec"]))
    if o["modo"] == "video" and o["contenedor"] != "auto":
        partes.append(o["contenedor"].upper())
    return " · ".join(partes)


def seleccion(o: dict) -> tuple[str, list[str]]:
    """El `format` y el `format_sort` de yt-dlp para las opciones."""
    o = {**OPCIONES, **(o or {})}
    altura, vcodec, acodec = o["altura"], o["vcodec"], o["acodec"]
    res = f"res:{altura}" if altura else "res"
    # Un códec pedido manda sobre la resolución (H.264 en YouTube llega a 1080p), salvo que después se convierta
    por_video = [res]
    if vcodec in _ORDEN_VIDEO:
        orden = f"vcodec:{_ORDEN_VIDEO[vcodec]}"
        por_video = [res, orden] if o["convertir"] else [orden, res]
    orden_total = ["lang", *por_video]
    if acodec in _ORDEN_AUDIO:
        orden_total.append(f"acodec:{_ORDEN_AUDIO[acodec]}")
    if o["modo"] == "audio":
        return (f"{o['id_audio']}/" if o["id_audio"] else "") + "ba/b", \
            ["lang", *([f"acodec:{_ORDEN_AUDIO[acodec]}"] if acodec in _ORDEN_AUDIO else [])]
    general = "bv*+ba/b"
    if o["id_video"]:
        exacto = o["id_video"] if o.get("video_con_audio") and not o["id_audio"] \
            else f"{o['id_video']}+{o['id_audio'] or 'ba'}/{o['id_video']}"
        general = f"{exacto}/{general}"
    elif o["id_audio"]:
        general = f"bv*+{o['id_audio']}/{general}"
    return general, orden_total


def _sufijo(o: dict) -> str:
    """Para que dos formatos del mismo video no se pisen."""
    if o["id_video"] or o["id_audio"]:
        return " " + re.sub(r"[^\w+-]", "", "+".join(x for x in (o["id_video"], o["id_audio"]) if x))
    partes = ["audio"] if o["modo"] == "audio" else ([f"{o['altura']}p"] if o["altura"] else [])
    partes += [c for c in ((o["vcodec"] if o["modo"] == "video" else "auto"), o["acodec"]) if c != "auto"]
    return " " + " ".join(partes) if partes else ""


# ─── Leer ─────────────────────────────────────────────────────────────────────

def leer(url: str, ajustes: Ajustes | None = None) -> list[dict]:
    """Título y formatos (o las entradas, si es una lista) sin bajar nada."""
    import yt_dlp
    with yt_dlp.YoutubeDL({**opciones_base(ajustes), "extract_flat": "in_playlist", "skip_download": True}) as ydl:
        info = ydl.extract_info(url, download=False)
    if info.get("_type") == "playlist":
        lista = info.get("title") or "Lista"
        return [{"url": e.get("url") or e.get("webpage_url"), "titulo": e.get("title") or e.get("id") or "video",
                 "duracion": e.get("duration") or 0, "lista": lista,
                 "formatos": formatos(e) if e.get("formats") else None}
                for e in (info.get("entries") or []) if e and (e.get("url") or e.get("webpage_url"))]
    return [{"url": info.get("webpage_url") or url, "titulo": info.get("title") or "video",
             "duracion": info.get("duration") or 0, "lista": "", "formatos": formatos(info)}]


# ─── Bajar ────────────────────────────────────────────────────────────────────

def bajar(d, gestor, parar: threading.Event) -> None:
    """Baja el video de la descarga `d` (lo llama el hilo de motor.Gestor)."""
    import yt_dlp
    from tdl.motor import Detenida
    ajustes: Ajustes = gestor.ajustes
    o = {**OPCIONES, **(d.opciones or opciones_de(ajustes))}
    formato, orden = seleccion(o)
    previo = {"archivo": None, "bajado": 0, "sumado": 0}

    def gancho(p):
        if parar.is_set():
            raise yt_dlp.utils.DownloadCancelled("pausada")
        if p.get("filename") != previo["archivo"]:      # empieza el audio después del video
            previo["sumado"] += previo["bajado"]
            previo.update(archivo=p.get("filename"), bajado=0)
        total = int(p.get("total_bytes") or p.get("total_bytes_estimate") or 0)
        previo["bajado"] = int(p.get("downloaded_bytes") or 0)
        d.bajado = previo["sumado"] + previo["bajado"]
        pedidos = (p.get("info_dict") or {}).get("requested_formats") or []
        estimado = sum(int(f.get("filesize") or f.get("filesize_approx") or 0) for f in pedidos)
        d.tamanio = max(previo["sumado"] + total, estimado)
        d.parcial = p.get("tmpfilename") or ""
        d.detalle = "Uniendo…" if p.get("status") == "finished" else ""

    opciones = {
        **opciones_base(ajustes), "format": formato, "format_sort": orden, "noplaylist": True, "continuedl": True,
        # La carpeta va aparte: en `outtmpl`, una llamada «%(id)s» se tomaría por plantilla
        "paths": {"home": d.carpeta},
        "outtmpl": f"%(title).150B [%(id)s]{_sufijo(o)}.%(ext)s",
        "windowsfilenames": True, "progress_hooks": [gancho],
    }
    if o["modo"] == "video" and o["contenedor"] != "auto":
        cont = o["contenedor"]
        opciones["merge_output_format"] = cont if cont == "mkv" else f"{cont}/mkv"
        if cont != "webm":
            opciones["postprocessors"] = [{"key": "FFmpegVideoRemuxer", "preferedformat": cont}]
    limites = [k for k in (ajustes.limite_kbs, d.limite_kbs) if k > 0]
    if limites:
        opciones["ratelimit"] = min(limites) * 1024
    try:
        with yt_dlp.YoutubeDL(opciones) as ydl:
            exigir_ffmpeg(ydl)
            info = ydl.extract_info(d.url, download=True)
    except yt_dlp.utils.DownloadCancelled as e:
        raise Detenida() from e
    except Exception as e:
        if parar.is_set():
            raise Detenida() from e
        raise RuntimeError(explicar(e)) from e
    pedidos = (info or {}).get("requested_downloads") or []
    final = pedidos[0].get("filepath") if pedidos else ""
    if not final or not os.path.isfile(final):
        raise RuntimeError("yt-dlp terminó pero no dejó el archivo.")
    final = convertir(final, o, d, parar)
    d.nombre, d.carpeta = os.path.basename(final), os.path.dirname(final)
    d.tamanio = d.bajado = os.path.getsize(final)
    d.opciones = {**o, "resultado": _resultado(final)}
    d.detalle = ""


# ─── ffmpeg ───────────────────────────────────────────────────────────────────

SIN_FFMPEG = ("Para este video hace falta ffmpeg (el video y el audio vienen por separado) y no está en esta PC. "
              "Volvé a instalar Tiniebla Downloader o instalalo con: winget install ffmpeg")


def exigir_ffmpeg(ydl) -> None:
    """Sin ffmpeg, yt-dlp bajaría video y audio sueltos con solo un aviso: que falle antes y diciendo por qué."""
    if shutil.which("ffmpeg"):
        return
    procesar = ydl.process_info

    def revisar(info):
        if len(info.get("requested_formats") or []) > 1:
            raise RuntimeError(SIN_FFMPEG)
        return procesar(info)
    ydl.process_info = revisar

def _sin_ventana() -> dict:
    return {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}


def medir(ruta: str) -> dict:
    """Qué tiene de verdad el archivo: {altura, fps, vcodec, acodec, duracion}. {} si no hay ffprobe."""
    import json
    exe = shutil.which("ffprobe")
    if not exe:
        return {}
    r = subprocess.run([exe, "-v", "error", "-show_streams", "-show_format", "-of", "json", ruta],
                       capture_output=True, timeout=60, stdin=subprocess.DEVNULL, **_sin_ventana())
    try:
        datos = json.loads(r.stdout or b"{}")
    except ValueError:
        return {}
    pistas = datos.get("streams", [])
    v = next((p for p in pistas if p.get("codec_type") == "video"
              and not p.get("disposition", {}).get("attached_pic")), {})
    a = next((p for p in pistas if p.get("codec_type") == "audio"), {})
    num, _, den = (v.get("avg_frame_rate") or "0/1").partition("/")
    return {"altura": v.get("height") or 0, "fps": round(float(num) / (float(den or 1) or 1)),
            "vcodec": familia(v.get("codec_name")), "acodec": familia(a.get("codec_name")),
            "duracion": float(datos.get("format", {}).get("duration") or 0)}


def _resultado(ruta: str) -> str:
    try:
        m = medir(ruta)
    except (OSError, subprocess.SubprocessError, ValueError):
        m = {}
    partes = [f"{m['altura']}p" + (str(m["fps"]) if m["fps"] > 30 else "")] if m.get("altura") else []
    partes += [nombre_codec(m[c]) for c in ("vcodec", "acodec") if m.get(c)]
    return " · ".join([*partes, os.path.splitext(ruta)[1].lstrip(".").upper()])


def convertir(ruta: str, o: dict, d, parar: threading.Event) -> str:
    """Pasa a los códecs pedidos lo que no los tenga. Devuelve la ruta final (la misma si no hizo falta)."""
    from tdl.motor import Detenida
    solo_audio = o["modo"] == "audio"
    if not (o["convertir"] or (solo_audio and o["acodec"] != "auto")):
        return ruta
    actual = medir(ruta)
    ffmpeg = shutil.which("ffmpeg")
    if not actual or not ffmpeg:
        raise RuntimeError("Para convertir hace falta ffmpeg (winget install ffmpeg).")
    cambia_v = not solo_audio and o["vcodec"] != "auto" and actual["vcodec"] != o["vcodec"]
    cambia_a = o["acodec"] != "auto" and actual["acodec"] and actual["acodec"] != o["acodec"]
    if not (cambia_v or cambia_a):
        return ruta
    base, ext = os.path.splitext(ruta)
    vcodec = o["vcodec"] if cambia_v else actual["vcodec"]
    acodec = o["acodec"] if cambia_a else actual["acodec"]
    if solo_audio:
        ext = {"mp3": ".mp3", "aac": ".m4a", "opus": ".opus"}[acodec]
    elif ext == ".webm" and not (vcodec in ("av1", "vp9", "vp8") and acodec in ("opus", "vorbis", "")):
        ext = ".mkv" if acodec == "opus" else ".mp4"
    destino, temporal = base + ext, f"{base}.convirtiendo{ext}"
    comando = [ffmpeg, "-y", "-v", "error", "-nostdin", "-progress", "pipe:1", "-i", ruta]
    comando += ["-vn"] if solo_audio else ["-map", "0:v:0", "-map", "0:a:0?",
                                           *(_FFMPEG_VIDEO[vcodec] if cambia_v else ["-c:v", "copy"])]
    comando += _FFMPEG_AUDIO[acodec] if cambia_a else ["-c:a", "copy"]
    if ext in (".mp4", ".m4a"):
        comando += ["-movflags", "+faststart"]
    que = " y ".join(nombre_codec(c) for c, si in ((vcodec, cambia_v), (acodec, cambia_a)) if si)
    d.detalle = f"Convirtiendo a {que}…"
    with open(temporal + ".log", "wb") as registro:
        proceso = subprocess.Popen([*comando, temporal], stdout=subprocess.PIPE, stderr=registro,
                                   stdin=subprocess.DEVNULL, **_sin_ventana())
        for linea in proceso.stdout:
            if parar.is_set():
                proceso.kill()
                break
            m = re.match(rb"out_time_us=(\d+)", linea)
            if m and actual["duracion"]:
                d.detalle = f"Convirtiendo a {que}… {min(99, int(m.group(1)) / 1e4 / actual['duracion']):.0f}%"
        codigo = proceso.wait()
    with open(temporal + ".log", encoding="utf-8", errors="replace") as f:
        error = f.read().strip()[-200:]
    os.remove(temporal + ".log")
    if parar.is_set() or codigo != 0:
        if os.path.isfile(temporal):
            os.remove(temporal)
        if parar.is_set():
            raise Detenida()
        raise RuntimeError(f"ffmpeg no pudo convertir: {error}")
    os.replace(temporal, destino)
    if os.path.normcase(destino) != os.path.normcase(ruta):
        os.remove(ruta)
    return destino
