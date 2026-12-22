"""Un torrent local: una sesión de libtorrent aparte lo comparte y el gestor lo baja."""
import os
import time

import pytest

lt = pytest.importorskip("libtorrent")
from tdl import linkgrabber, torrents  # noqa: E402
from tdl.config import Ajustes  # noqa: E402
from tdl.motor import Gestor  # noqa: E402


@pytest.fixture()
def semilla(tmp_path, monkeypatch):
    monkeypatch.setenv("TDL_DATA_DIR", str(tmp_path / "datos"))
    origen = tmp_path / "origen" / "Carpeta"
    origen.mkdir(parents=True)
    contenido = {"uno.bin": os.urandom(3_000_000), "dos.bin": os.urandom(1_000_000)}
    for n, b in contenido.items():
        (origen / n).write_bytes(b)
    fs = lt.file_storage()
    lt.add_files(fs, str(origen))
    ct = lt.create_torrent(fs)
    lt.set_piece_hashes(ct, str(origen.parent))
    archivo = tmp_path / "prueba.torrent"
    archivo.write_bytes(lt.bencode(ct.generate()))
    ses = lt.session({"listen_interfaces": "127.0.0.1:0", "enable_dht": False, "enable_lsd": False,
                      "enable_upnp": False, "enable_natpmp": False, "allow_multiple_connections_per_ip": True})
    h = ses.add_torrent({"ti": lt.torrent_info(str(archivo)), "save_path": str(origen.parent)})
    yield str(archivo), contenido, ses, h
    torrents.cerrar()


def _hasta(gestor, cond, puerto=0, d=None, segundos=30):
    limite = time.time() + segundos
    while time.time() < limite:
        gestor.tick()
        if puerto and d.id in torrents._manejadores:
            torrents._manejadores[d.id].connect_peer(("127.0.0.1", puerto))
        if cond():
            return
        time.sleep(0.1)
    raise AssertionError(f"{d.estado} {d.detalle} {d.bajado}/{d.tamanio}")


def test_baja_siembra_retoma_y_borra(semilla, tmp_path):
    archivo, contenido, ses, _h = semilla
    e = linkgrabber.revisar(archivo)[0]
    assert (e.tipo, e.estado, e.tamanio) == ("torrent", "ok", 4_000_000), e.detalle
    ajustes = Ajustes(carpeta_descargas=str(tmp_path / "bajadas"), torrent_puerto=0)
    g = Gestor(ajustes)
    d = g.agregar(e.url, e.nombre, "torrent", opciones={"torrent": e.extra["torrent"]})
    _hasta(g, lambda: d.estado in ("lista", "error"), ses.listen_port(), d)
    assert d.estado == "lista", d.detalle
    for n, b in contenido.items():
        with open(os.path.join(d.ruta, n), "rb") as f:
            assert f.read() == b
    assert d.opciones["sembrar"] and "ratio" in d.opciones["vivo"]
    g.cerrar()

    g2 = Gestor(ajustes)        # al volver a abrir sigue sembrando
    d2 = g2.buscar(d.id)
    g2.tick()
    assert d2.id in torrents._manejadores
    ajeno = os.path.join(d2.ruta, "mio.txt")
    with open(ajeno, "w") as f:
        f.write("no borrar")
    g2.quitar(d2, borrar_archivos=True)
    _hasta(g2, lambda: not os.path.exists(os.path.join(os.path.dirname(ajeno), "uno.bin")), 0, d2, 10)
    assert os.path.exists(ajeno)        # solo borra lo del torrent


def test_elegir_archivos(semilla, tmp_path):
    archivo, _contenido, ses, _h = semilla
    e = linkgrabber.revisar(archivo)[0]
    excluidos = [i for n, _t, i in e.extra["archivos"] if not n.endswith("dos.bin")]
    g = Gestor(Ajustes(carpeta_descargas=str(tmp_path / "b"), torrent_puerto=0, torrent_ratio=0))
    d = g.agregar(e.url, e.nombre, "torrent", opciones={"torrent": e.extra["torrent"], "excluidos": excluidos})
    _hasta(g, lambda: d.estado in ("lista", "error"), ses.listen_port(), d)
    assert d.tamanio == 1_000_000 and not os.path.exists(os.path.join(d.ruta, "uno.bin"))
    g.cerrar()


def test_magnet():
    h = "a" * 40
    texto = f"mirá magnet:?xt=urn:btih:{h}&dn=Un+Nombre&xl=123 y listo"
    links = linkgrabber.extraer_links(texto)
    assert links == [f"magnet:?xt=urn:btih:{h}&dn=Un+Nombre&xl=123"]
    e = linkgrabber.revisar(links[0])[0]
    assert (e.nombre, e.tamanio, e.tipo) == ("Un Nombre", 123, "torrent")
