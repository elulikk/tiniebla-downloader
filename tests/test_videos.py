"""Elección de formatos y conversión. Las marcadas «red» bajan un video corto de verdad."""
import os
import subprocess
import threading
from types import SimpleNamespace

import pytest

from tdl import videos
from tdl.config import Ajustes
from tdl.motor import Descarga


def _elegir(o, formatos):
    """Lo que elegiría yt-dlp de verdad con nuestras opciones, sin salir a la red."""
    import yt_dlp
    formato, orden = videos.seleccion(o)
    with yt_dlp.YoutubeDL({"quiet": True, "simulate": True, "format": formato, "format_sort": orden}) as y:
        info = y.process_ie_result({"id": "x", "title": "x", "extractor": "p", "extractor_key": "P",
                                    "webpage_url": "http://x", "formats": [dict(f) for f in formatos]}, download=False)
    return info["format_id"]


def _v(id_, alto, codec):
    return {"format_id": id_, "height": alto, "vcodec": codec, "acodec": "none", "url": "http://x/" + id_, "ext": "mp4"}


def _a(id_, codec, abr):
    return {"format_id": id_, "vcodec": "none", "acodec": codec, "abr": abr, "url": "http://x/" + id_, "ext": "m4a"}


YT = [_a("aud1", "mp4a.40.2", 129), _a("aud2", "opus", 128),
      _v("h720", 720, "avc1.4D4020"), _v("h1080", 1080, "avc1.64002A"), _v("v1080", 1080, "vp9"),
      _v("a1080", 1080, "av01.0.09M.08"), _v("v2160", 2160, "vp9"), _v("a2160", 2160, "av01.0.13M.08")]


@pytest.mark.parametrize("o, esperado", [
    ({}, "a2160+aud2"),
    ({"altura": 1080}, "a1080+aud2"),
    ({"altura": 1080, "vcodec": "h264", "acodec": "aac"}, "h1080+aud1"),
    ({"vcodec": "h264"}, "h1080+aud2"),                       # el códec manda sobre la resolución
    ({"vcodec": "vp9", "altura": 2160}, "v2160+aud2"),
    ({"altura": 1440}, "a1080+aud2"),                         # no hay 1440: el más cercano por debajo
    ({"vcodec": "h264", "convertir": True}, "v2160+aud2"),    # manda la resolución: se convierte después
    ({"modo": "audio", "acodec": "aac"}, "aud1"),
    ({"id_video": "v1080", "id_audio": "aud1"}, "v1080+aud1"),
    ({"altura": 1080, "vcodec": "h264", "id_audio": "aud1"}, "h1080+aud1"),
    ({"id_video": "ya-no-existe"}, "a2160+aud2"),
])
def test_seleccion(o, esperado):
    assert _elegir(o, YT) == esperado


def test_familias():
    for codec, f in (("avc1.64002A", "h264"), ("hev1.1.6", "h265"), ("vp09.00.51.08", "vp9"), ("av01.0.13M", "av1"),
                     ("mp4a.40.2", "aac"), ("opus", "opus"), ("none", ""), (None, "")):
        assert videos.familia(codec) == f


def test_formatos_resumidos():
    r = videos.formatos({"duration": 10, "formats": YT + [{"format_id": "sb", "ext": "mhtml"}]})
    assert r["video"][0]["altura"] == 2160 and len(r["video"]) == 6
    assert {a["codec"] for a in r["audio"]} == {"aac", "opus"}


def test_migra_ajustes_viejos(tmp_path, monkeypatch):
    monkeypatch.setenv("TDL_DATA_DIR", str(tmp_path))
    (tmp_path / "ajustes.json").write_text('{"calidad_video": "720", "segmentos": 6}', encoding="utf-8")
    a = Ajustes.cargar()
    assert (a.video_altura, a.segmentos) == (720, 6)


def test_convertir(tmp_path):
    ffmpeg = videos.shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("sin ffmpeg")
    ruta = str(tmp_path / "v.webm")
    subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=25:duration=1", "-f",
                    "lavfi", "-i", "sine=duration=1", "-c:v", "libvpx", "-c:a", "libopus", ruta], check=True)
    d = Descarga("x", str(tmp_path))
    final = videos.convertir(ruta, {**videos.OPCIONES, "vcodec": "h264", "acodec": "aac", "convertir": True}, d,
                             threading.Event())
    m = videos.medir(final)
    assert (final[-4:], m["vcodec"], m["acodec"]) == (".mp4", "h264", "aac") and os.listdir(tmp_path) == ["v.mp4"]


@pytest.mark.red
@pytest.mark.parametrize("o, vcodec, acodec", [
    ({"altura": 240, "vcodec": "h264", "acodec": "aac", "contenedor": "mp4"}, "h264", "aac"),
    ({"altura": 144, "vcodec": "vp9", "acodec": "opus", "contenedor": "webm"}, "vp9", "opus"),
    ({"modo": "audio", "acodec": "mp3"}, "", "mp3"),
])
def test_youtube_de_verdad(tmp_path, o, vcodec, acodec):
    d = Descarga("https://www.youtube.com/watch?v=jNQXAC9IVRw", str(tmp_path), opciones={**videos.OPCIONES, **o})
    videos.bajar(d, SimpleNamespace(ajustes=Ajustes()), threading.Event())
    m = videos.medir(d.ruta)
    assert (m["acodec"], m["vcodec"] if vcodec else "") == (acodec, vcodec), d.opciones


def test_la_carpeta_no_es_plantilla(tmp_path):
    """Una carpeta con % en el nombre se usa tal cual."""
    import yt_dlp
    carpeta = tmp_path / "raro %(id)s 100%"
    carpeta.mkdir()
    with yt_dlp.YoutubeDL({"paths": {"home": str(carpeta)}, "outtmpl": "%(title)s.%(ext)s", "quiet": True}) as y:
        assert y.prepare_filename({"id": "x", "title": "hola", "ext": "mp4"}) == str(carpeta / "hola.mp4")
