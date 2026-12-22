"""Prioridad, límite propio, orden de bajada, etiquetas y vista previa."""
import hashlib
import os
import shutil
import subprocess
import time

import pytest

from tdl import vista_previa
from tdl.config import Ajustes
from tdl.motor import COLA, Descarga, Gestor


@pytest.fixture()
def gestor(tmp_path, monkeypatch):
    monkeypatch.setenv("TDL_DATA_DIR", str(tmp_path / "datos"))
    g = Gestor(Ajustes(carpeta_descargas=str(tmp_path / "b"), simultaneas=1, auto_extraer=False))
    yield g
    g.cerrar()


@pytest.fixture()
def web(tmp_path):
    """Un servidor con rangos y 6 MB de datos al azar."""
    import http.server
    import re
    import threading
    datos = os.urandom(6_000_000)

    class M(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *_):
            pass

        def do_GET(self):
            m = re.match(r"bytes=(\d+)-(\d*)", self.headers.get("Range", ""))
            a, b = (int(m[1]), int(m[2] or len(datos) - 1)) if m else (0, len(datos) - 1)
            self.send_response(206 if m else 200)
            self.send_header("Content-Length", str(b - a + 1))
            if m:
                self.send_header("Content-Range", f"bytes {a}-{b}/{len(datos)}")
            self.end_headers()
            try:
                self.wfile.write(datos[a:b + 1])
            except OSError:
                pass
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), M)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_port}/", datos
    s.shutdown()


def _hasta(g, cond, segundos=20):
    limite = time.time() + segundos
    while not cond():
        assert time.time() < limite, [(d.nombre, d.estado, d.detalle, d.bajado) for d in g.descargas]
        g.tick()
        time.sleep(0.02)


def test_la_prioridad_manda_en_la_cola(gestor, monkeypatch):
    orden = []
    monkeypatch.setattr(gestor, "_arrancar", lambda d: (orden.append(d.nombre), setattr(d, "estado", "lista")))
    for nombre, p in (("a", 1), ("b", 0), ("c", 2), ("d", 1)):
        gestor.agregar("http://x/" + nombre, nombre=nombre).prioridad = p
    for _ in range(4):
        gestor._repartir()
    assert orden == ["c", "a", "d", "b"]


def test_limite_propio_en_marcha(gestor, web):
    url, datos = web
    d = gestor.agregar(url + "a.bin")
    d.limite_kbs = 1000
    inicio = time.time()
    _hasta(gestor, lambda: d.bajado > 1_000_000)
    assert time.time() - inicio > 0.7 and d.estado == "bajando"
    gestor.cambiar(d, limite_kbs=0)         # se saca sin cortar la descarga
    _hasta(gestor, lambda: d.estado == "lista", 5)
    with open(d.ruta, "rb") as f:
        assert hashlib.sha256(f.read()).digest() == hashlib.sha256(datos).digest()


def test_en_orden_a_mitad_y_copia_del_principio(gestor, web):
    url, datos = web
    d = gestor.agregar(url + "peli.mp4")
    d.limite_kbs = 1500
    _hasta(gestor, lambda: d.bajado > 500_000)
    gestor.cambiar(d, secuencial=True)
    assert d.estado in (COLA, "bajando") and d.bajado > 500_000      # retoma, no empieza de nuevo
    _hasta(gestor, lambda: d.segmentos and d.segmentos[0][2] > 1_000_000)
    assert vista_previa.se_puede(d)
    copia, temporal = vista_previa.preparar(d)
    try:
        with open(copia, "rb") as f:
            visto = f.read()
        assert temporal and len(visto) >= 1_000_000 and datos.startswith(visto)
    finally:
        os.remove(copia)
    gestor.cambiar(d, limite_kbs=0)
    _hasta(gestor, lambda: d.estado == "lista", 8)
    with open(d.ruta, "rb") as f:
        assert f.read() == datos


def test_lo_seguido_no_salta_agujeros():
    d = Descarga("http://x", "c", segmentos=[[0, 99, 100], [100, 199, 30], [200, 299, 100]])
    assert vista_previa._seguido(d) == 130


def test_se_guarda(gestor, tmp_path):
    d = gestor.agregar("http://x/a", nombre="a", iniciar=False)
    gestor.cambiar(d, prioridad=2, limite_kbs=300, secuencial=True, etiquetas=["Cine"])
    gestor.guardar()
    otro = Gestor(gestor.ajustes).buscar(d.id)
    assert (otro.prioridad, otro.limite_kbs, otro.secuencial, otro.etiquetas) == (2, 300, True, ["Cine"])


def test_ventana_bandeja_y_reproductor(tmp_path, monkeypatch):
    """Cerrar con la X esconde y no corta nada; Salir sí. Y el reproductor abre un video de verdad."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("sin ffmpeg")
    monkeypatch.setenv("TDL_DATA_DIR", str(tmp_path / "datos"))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from ui.ventana import Ventana
    from ui.vista_previa import DialogoVistaPrevia
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    v = Ventana(Ajustes(carpeta_descargas=str(tmp_path), buscar_actualizaciones=False, vigilar_portapapeles=False))
    monkeypatch.setattr(v.bandeja, "isVisible", lambda: True)
    v.show()
    v.close()
    assert not v.isVisible() and not v._cerrada and v.reloj.isActive()
    v.mostrar()
    assert v.isVisible()

    subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=25:duration=2",
                    "-pix_fmt", "yuv420p", str(tmp_path / "v.mp4")], check=True)
    d = v.gestor.agregar("http://x/v.mp4", iniciar=False)
    d.nombre, d.estado, d.bajado = "v.mp4", "lista", 1
    dialogo = DialogoVistaPrevia(d, v)
    dialogo.show()
    limite = time.time() + 15
    while dialogo.reproductor.position() < 300 and time.time() < limite:
        app.processEvents()
        time.sleep(0.01)
    assert dialogo.reproductor.hasVideo() and dialogo.reproductor.position() >= 300, dialogo.imagen.text()
    dialogo.reject()
    v.cerrar_de_verdad()
    assert v._cerrada
