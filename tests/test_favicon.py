"""Favicons contra un servidor local; la marcada «red» va a sitios de verdad."""
import http.server
import threading

import pytest

from tdl import favicon

PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 40


@pytest.fixture()
def web(tmp_path, monkeypatch):
    monkeypatch.setenv("TDL_DATA_DIR", str(tmp_path))
    rutas, pedidos = {}, []

    class M(http.server.BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            pedidos.append(self.path)
            cuerpo = rutas.get(self.path)
            self.send_response(200 if cuerpo is not None else 404)
            self.end_headers()
            self.wfile.write(cuerpo or b"")
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), M)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    monkeypatch.setattr(favicon, "_candidatos", lambda _s: [f"127.0.0.1:{s.server_port}"])
    monkeypatch.setattr(favicon, "TIEMPO", (2, 2))
    yield rutas, pedidos
    s.shutdown()


def test_elige_el_de_la_pagina_y_lo_guarda(web):
    rutas, pedidos = web
    rutas["/"] = (b'<link rel="icon" sizes="512x512" href="/g.png"><link rel="shortcut icon" sizes="32x32" href="i/c.png">')
    rutas["/i/c.png"], rutas["/g.png"] = PNG, PNG + b"grande"
    assert favicon.obtener("a.com") == PNG
    antes = len(pedidos)
    assert favicon.obtener("a.com") == PNG and len(pedidos) == antes


def test_favicon_ico_por_defecto_y_sin_icono(web):
    rutas, pedidos = web
    rutas["/"] = b"<title>hola</title>"
    rutas["/favicon.ico"] = b"<html>no es una imagen</html>"
    assert favicon.obtener("b.com") == b""
    antes = len(pedidos)
    assert favicon.obtener("b.com") == b"" and len(pedidos) == antes      # no insiste
    rutas["/favicon.ico"] = b"\x00\x00\x01\x00ico"
    assert favicon.obtener("c.com") == b"\x00\x00\x01\x00ico"


def test_sitios():
    assert favicon.sitio("https://u:clave@www.YouTube.com/watch?v=x") == "youtube.com"
    assert favicon.sitio("magnet:?xt=urn:btih:aa") == favicon.sitio(r"C:\x\a.torrent") == favicon.sitio("http://[x") == ""
    assert favicon._candidatos("downloads.sourceforge.net") == ["downloads.sourceforge.net", "sourceforge.net"]
    assert favicon._candidatos("cdn.sitio.com.ar") == ["cdn.sitio.com.ar", "sitio.com.ar"]
    assert favicon._candidatos("192.168.0.1") == ["192.168.0.1"]


@pytest.mark.red
@pytest.mark.parametrize("sitio", ["youtube.com", "github.com", "mega.nz", "mediafire.com", "archive.org"])
def test_de_verdad(tmp_path, monkeypatch, sitio):
    monkeypatch.setenv("TDL_DATA_DIR", str(tmp_path))
    assert favicon.es_imagen(favicon.obtener(sitio))
