"""Un torrent local: una sesión de libtorrent aparte lo comparte y el gestor lo baja."""
import os
import time
from datetime import timedelta
from types import SimpleNamespace

import pytest

lt = pytest.importorskip("libtorrent")
from tdl import linkgrabber, torrents, vista_previa  # noqa: E402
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
            # Con un solo par, la espera normal de 60 s para reconectar frenaría la prueba
            torrents._sesion.apply_settings({"min_reconnect_time": 1})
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


def test_no_vuelve_a_bajar_lo_borrado(semilla, tmp_path):
    archivo, contenido, ses, h = semilla
    h.set_upload_limit(2_000_000)
    e = linkgrabber.revisar(archivo)[0]
    g = Gestor(Ajustes(carpeta_descargas=str(tmp_path / "b"), torrent_puerto=0))
    d = g.agregar(e.url, e.nombre, "torrent", opciones={"torrent": e.extra["torrent"]})
    vistos = []                 # al terminar, dos semillas se sueltan: se mira mientras baja
    _hasta(g, lambda: vistos.extend(torrents.pares(d)) or d.estado in ("lista", "error"), ses.listen_port(), d)
    assert d.estado == "lista", d.detalle
    assert vistos and vistos[0]["ip"] == "127.0.0.1" and isinstance(vistos[0]["cliente"], str)
    st = ses.get_torrents()[0].status()     # la semilla sí subió: que el cálculo ande con datos de verdad
    assert st.last_upload and torrents._cumplio(st, 0, Ajustes(torrent_inactivo_min=5)) is False
    g.cerrar()
    borrado = os.path.join(d.ruta, "uno.bin")
    os.remove(borrado)
    g = Gestor(g.ajustes)
    d = g.buscar(d.id)
    _hasta(g, lambda: not d.opciones["sembrar"], ses.listen_port(), d)
    assert "Faltan archivos" in d.detalle and d.estado == "lista"
    assert not os.path.exists(borrado)
    g.reintentar(d)             # a pedido sí, y solo lo que falta
    _hasta(g, lambda: d.estado in ("lista", "error"), ses.listen_port(), d)
    assert d.estado == "lista", d.detalle
    with open(borrado, "rb") as f:
        assert f.read() == contenido["uno.bin"]
    g.cerrar()


@pytest.mark.parametrize("ratio, minutos, quieto, sembrando, corta", [
    (1, 0, 0, 9999, False), (0.2, 0, 0, 10, True), (1, 5, 0, 301, True), (1, 5, 0, 200, False), (1, 0, 5, 301, True)])
def test_limites_de_siembra(ratio, minutos, quieto, sembrando, corta):
    st = SimpleNamespace(finished_duration=timedelta(seconds=sembrando), last_upload=None)
    a = Ajustes(torrent_ratio=ratio, torrent_siembra_min=minutos, torrent_inactivo_min=quieto)
    assert torrents._cumplio(st, 0.5, a) is corta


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


def test_en_orden_limite_y_vista_previa(semilla, tmp_path):
    archivo, _contenido, ses, h = semilla
    h.set_upload_limit(1_500_000)
    e = linkgrabber.revisar(archivo)[0]
    g = Gestor(Ajustes(carpeta_descargas=str(tmp_path / "b"), torrent_puerto=0, torrent_ratio=0))
    d = g.agregar(e.url, e.nombre, "torrent", opciones={"torrent": e.extra["torrent"]})
    d.secuencial = True
    _hasta(g, lambda: d.bajado > 0, ses.listen_port(), d)
    propio = torrents._manejadores[d.id]
    assert propio.flags() & lt.torrent_flags.sequential_download
    info = propio.torrent_file()
    assert propio.piece_priority(info.num_pieces() - 1) == 7
    g.cambiar(d, limite_kbs=700, secuencial=False)
    assert propio.download_limit() == 700 * 1024
    assert not propio.flags() & lt.torrent_flags.sequential_download
    g.cambiar(d, limite_kbs=0)
    _hasta(g, lambda: d.estado in ("lista", "error"), ses.listen_port(), d)
    assert [os.path.basename(r) for r, _t, _b in torrents.archivos(d)] == ["uno.bin", "dos.bin"]
    with pytest.raises(RuntimeError):       # no hay nada que se pueda mirar
        vista_previa.preparar(d)
    g.cerrar()
