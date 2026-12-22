"""Pruebas del motor contra un servidor HTTP local (con y sin rangos). Correr: python -m pytest tests"""
import hashlib
import io
import os
import re
import sys
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

DATOS = os.urandom(9 * 1024 * 1024 + 123)
_zip = io.BytesIO()
with zipfile.ZipFile(_zip, "w") as zf:
    zf.writestr("adentro/hola.txt", "hola tiniebla")
ZIP = _zip.getvalue()


class Servidor(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path.startswith("/caido"):
            self.send_error(404)
            return
        cuerpo = ZIP if self.path.endswith(".zip") else DATOS
        rangos = not self.path.startswith("/sinrangos")
        m = re.match(r"bytes=(\d+)-(\d*)", self.headers.get("Range", ""))
        if m and rangos:
            ini = int(m.group(1))
            fin = int(m.group(2)) if m.group(2) else len(cuerpo) - 1
            parte = cuerpo[ini:fin + 1]
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {ini}-{fin}/{len(cuerpo)}")
        else:
            parte = cuerpo
            self.send_response(200)
        self.send_header("Content-Length", str(len(parte)))
        if rangos:
            self.send_header("Accept-Ranges", "bytes")
        if self.path.startswith("/nombre"):
            self.send_header("Content-Disposition", "attachment; filename*=UTF-8''canci%C3%B3n%20oscura.bin")
        self.end_headers()
        try:
            for i in range(0, len(parte), 64 * 1024):
                self.wfile.write(parte[i:i + 64 * 1024])
                if self.server.lento:
                    time.sleep(0.05)
        except (ConnectionError, OSError):
            pass


@pytest.fixture()
def entorno(tmp_path, monkeypatch):
    monkeypatch.setenv("TDL_DATA_DIR", str(tmp_path / "datos"))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Servidor)
    srv.lento = False
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    from tdl.config import Ajustes
    from tdl.motor import Gestor
    ajustes = Ajustes(carpeta_descargas=str(tmp_path / "bajadas"))
    gestor = Gestor(ajustes)
    yield gestor, f"http://127.0.0.1:{srv.server_address[1]}", srv
    srv.shutdown()


def esperar(gestor, d, estados, segundos=30):
    limite = time.time() + segundos
    while time.time() < limite:
        gestor.tick()
        if d.estado in estados:
            return
        time.sleep(0.05)
    raise AssertionError(f"quedó en {d.estado}: {d.detalle}")


def md5(ruta):
    with open(ruta, "rb") as f:
        return hashlib.md5(f.read()).hexdigest()


def test_segmentada(entorno):
    gestor, base, _ = entorno
    d = gestor.agregar(f"{base}/archivo.bin")
    esperar(gestor, d, ("lista", "error"))
    assert d.estado == "lista", d.detalle
    assert len(d.segmentos) == 4
    assert md5(d.ruta) == hashlib.md5(DATOS).hexdigest()
    assert not os.path.exists(d.ruta_parcial)


def test_sin_rangos_y_nombre_de_cabecera(entorno):
    gestor, base, _ = entorno
    a = gestor.agregar(f"{base}/sinrangos/x.bin")
    b = gestor.agregar(f"{base}/nombre/descargar")
    esperar(gestor, a, ("lista", "error"))
    esperar(gestor, b, ("lista", "error"))
    assert a.estado == "lista" and md5(a.ruta) == hashlib.md5(DATOS).hexdigest()
    assert b.nombre == "canción oscura.bin"


def test_pausa_y_reanuda_despues_de_cerrar(entorno):
    gestor, base, srv = entorno
    srv.lento = True
    d = gestor.agregar(f"{base}/grande.bin")
    limite = time.time() + 20
    while d.bajado < 1024 * 1024 and time.time() < limite:
        gestor.tick()
        time.sleep(0.05)
    gestor.cerrar()                      # como cerrar el programa
    assert 0 < d.bajado < len(DATOS)
    srv.lento = False
    from tdl.motor import Gestor
    nuevo = Gestor(gestor.ajustes)      # vuelve a abrir: sigue sola
    d2 = nuevo.buscar(d.id)
    assert d2.estado == "cola" and d2.bajado > 0
    esperar(nuevo, d2, ("lista", "error"))
    assert d2.estado == "lista", d2.detalle
    assert md5(d2.ruta) == hashlib.md5(DATOS).hexdigest()


def test_link_caido(entorno):
    gestor, base, _ = entorno
    d = gestor.agregar(f"{base}/caido/nada.bin")
    esperar(gestor, d, ("lista", "error"))
    assert d.estado == "error" and "404" in d.detalle


def test_auto_extraer(entorno):
    gestor, base, _ = entorno
    d = gestor.agregar(f"{base}/paquete.zip")
    esperar(gestor, d, ("lista", "error"))
    assert d.estado == "lista"
    with open(os.path.join(d.extraida_en, "adentro", "hola.txt"), encoding="utf-8") as f:
        assert f.read() == "hola tiniebla"


def test_limitador(entorno):
    gestor, base, _ = entorno
    gestor.ajustes.limite_kbs = 2048
    gestor.aplicar_ajustes()
    d = gestor.agregar(f"{base}/lento.bin")
    inicio = time.time()
    esperar(gestor, d, ("lista", "error"), 60)
    assert time.time() - inicio > 3.0      # 9 MB a 2 MB/s


def test_extraer_links():
    from tdl.linkgrabber import extraer_links
    texto = "mirá https://a.com/x.zip, y (https://b.com/y?z=1). también https://a.com/x.zip"
    assert extraer_links(texto) == ["https://a.com/x.zip", "https://b.com/y?z=1"]


def test_partes_de_archivos():
    from tdl.extractor import tipo_de
    assert tipo_de("a.part1.rar") == "rar"
    assert tipo_de("a.part2.rar") == ""
    assert tipo_de("a.7z.001") == "7z"
    assert tipo_de("a.7z.002") == ""
    assert tipo_de("a.tar.gz") == "tar"
    assert tipo_de("a.txt") == ""
