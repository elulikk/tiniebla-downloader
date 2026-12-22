"""Mover torrents con libtorrent de verdad: bajando, sembrando, sin estar en la sesión y cuando falla."""
import os
import time

import pytest

lt = pytest.importorskip("libtorrent")
from tdl import linkgrabber, torrents  # noqa: E402
from tdl.config import Ajustes  # noqa: E402
from tdl.motor import LISTA, PAUSADA, Gestor  # noqa: E402
from test_torrents import _hasta, semilla  # noqa: E402,F401


def _agregar(tmp_path, archivo, iniciar=True, **ajustes):
    e = linkgrabber.revisar(archivo)[0]
    g = Gestor(Ajustes(carpeta_descargas=str(tmp_path / "origen2"), torrent_puerto=0, **ajustes))
    d = g.agregar(e.url, e.nombre, "torrent", iniciar=iniciar, opciones={"torrent": e.extra["torrent"]})
    return g, d


def _mover(g, d, destino, puerto=0):
    m = g.mover([d], str(destino))
    _hasta(g, lambda: m.lista.is_set(), puerto, d)
    return m


def _contenido_en(d, contenido):
    """libtorrent avisa que terminó un instante antes de volcar todo al disco (también sin mover): se espera."""
    def iguales():
        for n, b in contenido.items():
            with open(os.path.join(d.ruta, n), "rb") as f:
                if f.read() != b:
                    return False
        return True
    limite = time.time() + 15
    while not iguales():
        assert time.time() < limite, "el contenido no quedó igual"
        time.sleep(0.2)


def test_bajando_sigue_en_la_carpeta_nueva(semilla, tmp_path):
    archivo, contenido, ses, h = semilla
    h.set_upload_limit(1_000_000)
    g, d = _agregar(tmp_path, archivo, torrent_ratio=0)
    _hasta(g, lambda: d.bajado > 500_000, ses.listen_port(), d)
    vieja, antes = d.ruta, d.bajado
    m = _mover(g, d, tmp_path / "nueva", ses.listen_port())
    assert not m.fallas, m.fallas
    assert d.carpeta == str(tmp_path / "nueva") and os.path.isdir(d.ruta) and d.bajado >= antes
    assert not os.path.exists(vieja) and not d.mudanza and g.corriendo(d)
    h.set_upload_limit(0)
    _hasta(g, lambda: d.estado in ("lista", "error"), ses.listen_port(), d)
    assert d.estado == LISTA, d.detalle
    _contenido_en(d, contenido)
    assert not os.path.exists(vieja)        # no volvió a escribir en la vieja
    g.cerrar()


def test_sembrando_y_fuera_de_la_sesion(semilla, tmp_path):
    archivo, contenido, ses, _h = semilla
    g, d = _agregar(tmp_path, archivo)
    _hasta(g, lambda: d.estado in ("lista", "error"), ses.listen_port(), d)
    assert d.estado == LISTA and d.opciones["sembrar"], d.detalle
    ajeno = os.path.join(d.ruta, "mio.txt")
    with open(ajeno, "w") as f:
        f.write("mio")
    m = _mover(g, d, tmp_path / "nueva")
    assert not m.fallas, m.fallas
    _contenido_en(d, contenido)
    assert os.path.isfile(ajeno) and not os.path.exists(os.path.join(os.path.dirname(ajeno), "uno.bin"))
    assert d.opciones["sembrar"] and torrents._manejadores[d.id].status().save_path == d.carpeta
    g.cerrar()

    g2 = Gestor(g.ajustes)          # sin sesión todavía: se agrega pausado solo para moverlo
    d2 = g2.buscar(d.id)
    d2.opciones["sembrar"] = False
    assert d2.id not in torrents._manejadores
    m = _mover(g2, d2, tmp_path / "tercera")
    assert not m.fallas, m.fallas
    assert d2.carpeta == str(tmp_path / "tercera") and d2.estado == LISTA
    _contenido_en(d2, contenido)
    g2.cerrar()

    g3 = Gestor(g.ajustes)          # y al volver a abrir lo encuentra ahí
    d3 = g3.buscar(d.id)
    g3.iniciar(d3)
    _hasta(g3, lambda: d3.id in torrents._manejadores
           and torrents._manejadores[d3.id].status().is_seeding, 0, d3)
    g3.cerrar()


def test_no_pisa_va_a_una_subcarpeta(semilla, tmp_path):
    archivo, contenido, ses, _h = semilla
    g, d = _agregar(tmp_path, archivo, torrent_ratio=0)
    _hasta(g, lambda: d.estado in ("lista", "error"), ses.listen_port(), d)
    ocupado = tmp_path / "nueva" / "Carpeta" / "uno.bin"
    os.makedirs(ocupado.parent)
    ocupado.write_bytes(b"de otro")
    m = _mover(g, d, tmp_path / "nueva")
    assert not m.fallas and m.avisos, m.fallas
    assert d.carpeta == str(tmp_path / "nueva" / "Carpeta (1)") and ocupado.read_bytes() == b"de otro"
    _contenido_en(d, contenido)
    g.cerrar()


def test_el_error_de_libtorrent_deja_todo_como_estaba(semilla, tmp_path, monkeypatch):
    archivo, contenido, ses, _h = semilla
    g, d = _agregar(tmp_path, archivo, torrent_ratio=0)
    _hasta(g, lambda: d.estado in ("lista", "error"), ses.listen_port(), d)
    ocupado = tmp_path / "nueva" / "Carpeta" / "uno.bin"
    os.makedirs(ocupado.parent)
    ocupado.write_bytes(b"de otro")
    # Sin la subcarpeta alternativa libtorrent se topa con el archivo y avisa que falló
    monkeypatch.setattr("tdl.mover.carpeta_libre", lambda carpeta, _n: carpeta)
    m = _mover(g, d, tmp_path / "nueva")
    assert m.fallas and "libtorrent" in m.fallas[0][1], (m.fallas, m.avisos)
    assert d.carpeta == str(tmp_path / "origen2") and ocupado.read_bytes() == b"de otro" and not d.mudanza
    _contenido_en(d, contenido)
    g.cerrar()


def test_destino_adentro_y_archivos_que_faltan(semilla, tmp_path):
    archivo, _contenido, ses, _h = semilla
    g, d = _agregar(tmp_path, archivo, torrent_ratio=0)
    _hasta(g, lambda: d.estado in ("lista", "error"), ses.listen_port(), d)
    m = _mover(g, d, os.path.join(d.ruta, "sub"))
    assert "adentro" in m.fallas[0][1]
    d.nombre = "no-existe"
    m = _mover(g, d, tmp_path / "nueva")
    assert "no encontré" in m.fallas[0][1]
    g.cerrar()


def test_sin_empezar_no_se_lleva_lo_ajeno(semilla, tmp_path):
    archivo, _contenido, _ses, _h = semilla
    g, d = _agregar(tmp_path, archivo, iniciar=False)
    os.makedirs(d.ruta)
    with open(os.path.join(d.ruta, "uno.bin"), "wb") as f:
        f.write(b"una carpeta de la persona que se llama igual")
    vieja = d.ruta
    m = _mover(g, d, tmp_path / "nueva")
    assert not m.fallas and d.carpeta == str(tmp_path / "nueva") and d.estado == PAUSADA
    assert os.path.isfile(os.path.join(vieja, "uno.bin")) and not os.path.exists(d.ruta)
    g.cerrar()


@pytest.mark.parametrize("llego", [False, True])
def test_se_apago_moviendo_un_torrent(tmp_path, monkeypatch, llego):
    monkeypatch.setenv("TDL_DATA_DIR", str(tmp_path / "datos"))
    g = Gestor(Ajustes(carpeta_descargas=str(tmp_path / "a")))
    d = g.agregar("magnet:?xt=urn:btih:" + "a" * 40, nombre="T", tipo="torrent", iniciar=False)
    os.makedirs(tmp_path / ("b" if llego else "a") / "T")
    d.mudanza = {"torrent": True, "origen": str(tmp_path / "a"), "destino": str(tmp_path / "b")}
    g.guardar()
    otro = Gestor(g.ajustes).buscar(d.id)
    assert otro.carpeta == str(tmp_path / ("b" if llego else "a")) and not otro.mudanza
