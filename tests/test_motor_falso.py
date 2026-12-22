"""Servidor HTTP local «difícil» y utilidades que usan las pruebas test_motor_*.py (no tiene pruebas propias).

Cada prueba carga `srv.rutas["/x"] = Ruta(...)` con el comportamiento que quiere simular."""
import base64
import hashlib
import os
import re
import sys
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

DATOS = os.urandom(1024 * 1024 + 321)


@dataclass
class Ruta:
    cuerpo: bytes = DATOS
    rangos: bool = True
    anunciar_rangos: bool = True
    tipo: str = "application/octet-stream"
    cabeceras: dict = field(default_factory=dict)
    # (handler, n.º de pedido desde 1, (inicio, fin) o None) → (estado, cabeceras) para contestar otra cosa
    antes: object = None
    cortar: object = None         # (n.º de pedido, rango) → bytes a mandar antes de cortar, o None
    lento: float = 0.0            # pausa entre bloques
    maximo_a_la_vez: int = 0      # más conexiones que estas → 429 o 503
    estado_exceso: int = 429
    pedidos: list = field(default_factory=list)   # (rango, cabeceras) de cada pedido
    activos: int = 0
    pico: int = 0


class Manejador(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def responder(self, estado: int, cabeceras: dict | None = None, cuerpo: bytes = b""):
        self.send_response(estado)
        for k, v in {"Content-Length": str(len(cuerpo)), **(cabeceras or {})}.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(cuerpo)

    def do_GET(self):
        ruta = self.server.rutas.get(self.path)
        if ruta is None:
            return self.responder(404)
        m = re.match(r"bytes=(\d+)-(\d*)", self.headers.get("Range", ""))
        rango = (int(m.group(1)), int(m.group(2) or len(ruta.cuerpo) - 1)) if m else None
        with self.server.candado:
            ruta.pedidos.append((rango, dict(self.headers)))
            n = len(ruta.pedidos)
        if ruta.antes and (otra := ruta.antes(self, n, rango)):
            return self.responder(*otra)
        with self.server.candado:
            if ruta.maximo_a_la_vez and ruta.activos >= ruta.maximo_a_la_vez:
                lleno = True
            else:
                lleno = False
                ruta.activos += 1
                ruta.pico = max(ruta.pico, ruta.activos)
        if lleno:
            return self.responder(ruta.estado_exceso, {"Retry-After": "0"})
        try:
            self.mandar(ruta, n, rango)
        except (ConnectionError, OSError):
            pass
        finally:
            with self.server.candado:
                ruta.activos -= 1

    def mandar(self, ruta, n, rango):
        cuerpo = ruta.cuerpo
        if rango and ruta.rangos:
            ini, fin = rango[0], min(rango[1], len(cuerpo) - 1)
            parte = cuerpo[ini:fin + 1]
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {ini}-{fin}/{len(cuerpo)}")
        else:
            parte = cuerpo
            self.send_response(200)
        self.send_header("Content-Length", str(len(parte)))
        self.send_header("Content-Type", ruta.tipo)
        if ruta.anunciar_rangos:
            self.send_header("Accept-Ranges", "bytes")
        for k, v in ruta.cabeceras.items():
            self.send_header(k, v)
        self.end_headers()
        limite = ruta.cortar(n, rango) if ruta.cortar else None
        if limite is not None:
            parte = parte[:limite]
        for i in range(0, len(parte), 16 * 1024):
            self.wfile.write(parte[i:i + 16 * 1024])
            if ruta.lento:
                time.sleep(ruta.lento)
        if limite is not None:
            self.close_connection = True


@pytest.fixture()
def entorno(tmp_path, monkeypatch):
    monkeypatch.setenv("TDL_DATA_DIR", str(tmp_path / "datos"))
    from tdl import motor
    from tdl.config import Ajustes
    monkeypatch.setattr(motor, "PAUSA_BASE", 0.02)
    monkeypatch.setattr(motor, "MINIMO_POR_SEGMENTO", 64 * 1024)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Manejador)
    srv.rutas, srv.candado = {}, threading.Lock()
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    gestor = motor.Gestor(Ajustes(carpeta_descargas=str(tmp_path / "bajadas")))
    yield gestor, f"http://127.0.0.1:{srv.server_address[1]}", srv
    gestor.cerrar()
    srv.shutdown()
    srv.server_close()


def esperar(gestor, d, estados=("lista", "error"), segundos=20):
    limite = time.time() + segundos
    while time.time() < limite:
        gestor.tick()
        if d.estado in estados:
            return
        time.sleep(0.02)
    raise AssertionError(f"quedó en {d.estado}: {d.detalle}")


def hasta(gestor, condicion, segundos=20):
    limite = time.time() + segundos
    while not condicion():
        assert time.time() < limite, "no llegó la condición"
        gestor.tick()
        time.sleep(0.02)


def igual(ruta: str, datos: bytes = DATOS) -> bool:
    with open(ruta, "rb") as f:
        return hashlib.sha256(f.read()).digest() == hashlib.sha256(datos).digest()


def basica(usuario: str, clave: str) -> str:
    return "Basic " + base64.b64encode(f"{usuario}:{clave}".encode()).decode()
