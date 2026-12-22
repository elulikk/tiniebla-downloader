"""Plugin FTP contra un servidor local mínimo (solo biblioteca estándar)."""
import os
import posixpath
import socket
import socketserver
import threading
import types

import pytest

from tdl import red
from tdl.motor import Descarga
from tdl.plugins.base import LinkCaido
from tdl.plugins.ftp import Ftp, interpretar_listado

GRANDE = os.urandom(700_000)
ARCHIVOS = {"/pub/grande.bin": GRANDE, "/pub/con espacio.txt": b"hola", "/pub/sub/otro.txt": b"chau"}
CARPETAS = {"/", "/pub", "/pub/sub"}


class Manejador(socketserver.StreamRequestHandler):
    def decir(self, linea):
        self.wfile.write((linea + "\r\n").encode())

    def handle(self):
        cfg = self.server.cfg
        pasivo, resto, actual, usuario = None, 0, "/", ""
        self.decir("220 hola")
        while linea := self.rfile.readline().decode().strip():
            orden, _, arg = linea.partition(" ")
            cfg.ordenes.append(linea)
            ruta = posixpath.normpath(posixpath.join(actual, arg)) if arg else actual
            if orden == "USER":
                usuario = arg
                self.decir("331 clave")
            elif orden == "PASS":
                ok = usuario == "anonymous" or (usuario, arg) == ("ana", "se@cr:et")
                self.decir("230 adentro" if ok else "530 no")
            elif orden == "TYPE":
                self.decir("200 ok")
            elif orden == "PWD":
                self.decir(f'257 "{actual}"')
            elif orden == "CWD":
                if ruta in CARPETAS:
                    actual = ruta
                    self.decir("250 ok")
                else:
                    self.decir("550 no es carpeta")
            elif orden == "SIZE":
                self.decir(f"213 {len(ARCHIVOS[ruta])}" if ruta in ARCHIVOS else "550 no está")
            elif orden == "PASV":
                pasivo = socket.create_server(("127.0.0.1", 0))
                alto, bajo = divmod(pasivo.getsockname()[1], 256)
                self.decir(f"227 Entering Passive Mode (127,0,0,1,{alto},{bajo})")
            elif orden == "REST":
                if cfg.sin_rest:
                    self.decir("502 no")
                else:
                    resto = int(arg)
                    self.decir("350 ok")
            elif orden in ("MLSD", "LIST", "RETR"):
                if orden == "MLSD" and cfg.sin_mlsd:
                    pasivo.close()
                    self.decir("500 no existe")
                    continue
                if orden == "RETR" and ruta not in ARCHIVOS:
                    pasivo.close()
                    self.decir("550 no está")
                    continue
                self.decir("150 va")
                datos, _ = pasivo.accept()
                completo = True
                try:
                    if orden == "RETR":
                        cuerpo = ARCHIVOS[ruta][resto:]
                        if cfg.cortar:          # se corta a mitad de camino, una sola vez
                            cuerpo, cfg.cortar, completo = cuerpo[:cfg.cortar], 0, False
                        datos.sendall(cuerpo)
                        resto = 0
                    else:
                        datos.sendall(self.listado(ruta, orden))
                except OSError:
                    completo = False
                datos.close()
                pasivo.close()
                self.decir("226 listo" if completo else "426 cortado")
            elif orden == "QUIT":
                self.decir("221 chau")
                return
            else:
                self.decir("502 no")

    @staticmethod
    def listado(carpeta, formato):
        hijos = [(posixpath.basename(r), r in CARPETAS) for r in sorted(CARPETAS | set(ARCHIVOS))
                 if r != carpeta and posixpath.dirname(r) == carpeta]
        lineas = []
        for nombre, es_carpeta in hijos:
            tamanio = len(ARCHIVOS.get(posixpath.join(carpeta, nombre), b""))
            if formato == "MLSD":
                lineas.append(f"type={'dir' if es_carpeta else 'file'};size={tamanio}; {nombre}")
            else:
                tipo = "d" if es_carpeta else "-"
                lineas.append(f"{tipo}rw-r--r--   1 ftp  ftp  {tamanio:>8} Jan 01  2020 {nombre}")
        if formato == "MLSD":
            lineas.append("type=file;size=1; ../escapa")
        return "".join(x + "\r\n" for x in lineas).encode()


@pytest.fixture()
def ftp():
    socketserver.ThreadingTCPServer.daemon_threads = True
    srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Manejador)
    srv.cfg = types.SimpleNamespace(ordenes=[], sin_mlsd=False, sin_rest=False, cortar=0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"ftp://127.0.0.1:{srv.server_address[1]}", srv.cfg
    srv.shutdown()
    srv.server_close()


def gestor():
    return types.SimpleNamespace(limitador=red.Limitador(0))


@pytest.mark.parametrize("sin_mlsd", [False, True])
def test_carpeta_recursiva(ftp, sin_mlsd):
    base, cfg = ftp
    cfg.sin_mlsd = sin_mlsd
    enlaces = Ftp().revisar(base + "/pub/", None)
    assert [(e.nombre, e.tamanio, e.paquete) for e in enlaces] == [
        ("con espacio.txt", 4, "pub"), ("grande.bin", len(GRANDE), "pub"), ("otro.txt", 4, "pub - sub")]
    assert enlaces[0].url == base + "/pub/con%20espacio.txt" and enlaces[0].plugin == "ftp"


def test_archivo_usuario_y_errores(ftp):
    base, cfg = ftp
    con_clave = base.replace("//", "//ana:se%40cr%3Aet@")
    [e] = Ftp().revisar(con_clave + "/pub/con%20espacio.txt", None)
    assert (e.nombre, e.tamanio) == ("con espacio.txt", 4) and e.url.startswith("ftp://ana:")
    with pytest.raises(LinkCaido, match="usuario"):
        Ftp().revisar(base.replace("//", "//ana:mal@") + "/pub/", None)
    with pytest.raises(LinkCaido):
        Ftp().revisar(base + "/pub/no-esta.bin", None)
    with pytest.raises(LinkCaido):
        Ftp().revisar(base + "/pub/a%0D%0ADELE%20x", None)
    assert not [o for o in cfg.ordenes if o.startswith("DELE")]


def bajar(tmp_path, url, ya=0):
    d = Descarga(url=url, carpeta=str(tmp_path), nombre="salida.bin")
    if ya:
        with open(d.ruta_parcial, "wb") as f:
            f.write(GRANDE[:ya])
    Ftp().bajar(d, gestor(), threading.Event())
    with open(d.ruta_parcial, "rb") as f:
        assert f.read() == GRANDE
    assert d.bajado == d.tamanio == len(GRANDE)
    return d


def test_baja_y_retoma_con_rest(ftp, tmp_path):
    base, cfg = ftp
    bajar(tmp_path, base + "/pub/grande.bin", ya=123_457)
    assert "REST 123457" in cfg.ordenes


def test_sin_rest_empieza_de_nuevo(ftp, tmp_path):
    base, cfg = ftp
    cfg.sin_rest = True
    bajar(tmp_path, base + "/pub/grande.bin", ya=1000)


def test_se_corta_y_sigue_solo(ftp, tmp_path):
    base, cfg = ftp
    cfg.cortar = 200_000
    bajar(tmp_path, base + "/pub/grande.bin")
    assert "REST 200000" in cfg.ordenes


def test_parar_deja_el_parcial(ftp, tmp_path):
    base, _ = ftp
    parar = threading.Event()
    d = Descarga(url=base + "/pub/grande.bin", carpeta=str(tmp_path))
    limitador = types.SimpleNamespace(consumir=lambda n: parar.set())
    Ftp().bajar(d, types.SimpleNamespace(limitador=limitador), parar)
    assert d.nombre == "grande.bin" and 0 < os.path.getsize(d.ruta_parcial) < len(GRANDE)


def test_listado_estilo_dos_y_unix():
    assert interpretar_listado([
        "01-02-20  03:04PM       <DIR>          carpeta", "01-02-20  03:04PM                 1234 a b.txt",
        "lrwxrwxrwx 1 a b 3 Jan 01 2020 atajo -> x", "-rw-r--r-- 1 a b 7 Feb  3 12:30 con  dos.txt"]) == [
        ("carpeta", True, 0), ("a b.txt", False, 1234), ("con  dos.txt", False, 7)]
