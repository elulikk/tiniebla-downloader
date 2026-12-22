"""El reproductor integrado, con un video chico hecho por ffmpeg (Qt sin pantalla)."""
import os
import shutil
import subprocess
import sys
import tempfile
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tdl.config import Ajustes  # noqa: E402
from tdl.motor import LISTA, PAUSADA  # noqa: E402

app = QApplication.instance() or QApplication([])
FFMPEG = shutil.which("ffmpeg")
pytestmark = pytest.mark.skipif(not FFMPEG, reason="sin ffmpeg")


@pytest.fixture(scope="module")
def video(tmp_path_factory):
    ruta = tmp_path_factory.mktemp("medios") / "v.mp4"
    subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", "testsrc=size=640x360:rate=25:duration=30", "-f",
                    "lavfi", "-i", "sine=duration=30", "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-shortest",
                    str(ruta)], check=True)
    return ruta


@pytest.fixture()
def crear(tmp_path, monkeypatch):
    monkeypatch.setenv("TDL_DATA_DIR", str(tmp_path / "datos"))
    (tmp_path / "copias").mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "copias"))       # las copias temporales, a la vista
    monkeypatch.setattr("tdl.torrents.cuidar", lambda *_: None)
    ventanas = []

    def nueva(ajustes=None):
        from ui.ventana import Ventana
        v = Ventana(ajustes or Ajustes(carpeta_descargas=str(tmp_path / "b"), buscar_actualizaciones=False,
                                       vigilar_portapapeles=False, simultaneas=0))
        v.gestor._repartir = lambda: None
        v.resize(1280, 800)
        v.show()
        app.processEvents()
        ventanas.append(v)
        return v
    yield nueva
    for v in ventanas:
        v.cerrar_de_verdad()
        v.deleteLater()
    app.processEvents()           # que no queden ventanas con video para cuando Python se cierra


def copias(tmp_path):
    return os.listdir(tmp_path / "copias")


def esperar(cond, segundos=15):
    limite = time.time() + segundos
    while not cond():
        assert time.time() < limite, "no pasó"
        app.processEvents()
        time.sleep(0.01)


def terminada(v, video, nombre="v.mp4"):
    d = v.gestor.agregar("http://x/" + nombre, nombre=nombre, iniciar=False)
    os.makedirs(d.carpeta, exist_ok=True)
    shutil.copy(video, d.ruta)
    d.estado, d.bajado, d.tamanio = LISTA, os.path.getsize(d.ruta), os.path.getsize(d.ruta)
    v._tick()
    return d


def a_medias(v, video, nombre="m.mp4"):
    d = v.gestor.agregar("http://x/" + nombre, nombre=nombre, iniciar=False)
    os.makedirs(d.carpeta, exist_ok=True)
    shutil.copy(video, d.ruta_parcial)
    d.bajado = os.path.getsize(d.ruta_parcial)
    d.tamanio = d.bajado * 2
    v._tick()
    return d


def ver(v, d):
    fila = next(f for f in range(v.modelo.rowCount()) if v.modelo.descarga(f) is d)
    v.tabla.selectRow(fila)
    v._vista_previa()
    r = v.detalle.reproductor
    esperar(lambda: r.reproductor.position() > 100)
    return r


def test_no_carga_multimedia_hasta_usarla(tmp_path):
    codigo = ("import sys; sys.path.insert(0, '.'); from PySide6.QtWidgets import QApplication; a = QApplication([]);"
              "from tdl.config import Ajustes; from ui.ventana import Ventana; v = Ventana(Ajustes("
              "buscar_actualizaciones=False, vigilar_portapapeles=False)); v.show(); a.processEvents();"
              "print(any('QtMultimedia' in m for m in sys.modules)); v.cerrar_de_verdad()")
    entorno = {**os.environ, "TDL_DATA_DIR": str(tmp_path), "QT_QPA_PLATFORM": "offscreen"}
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    r = subprocess.run([sys.executable, "-c", codigo], cwd=raiz, env=entorno, capture_output=True, text=True,
                       timeout=60)
    assert r.stdout.strip().endswith("False"), r.stdout + r.stderr


def test_arranca_silenciado_y_recuerda_el_volumen(crear, video):
    v = crear()
    r = ver(v, terminada(v, video))
    assert r.sonido.isMuted() and r.boton_mudo.text() == "Silenciado" and r.reproductor.hasVideo()
    r.boton_mudo.click()
    assert not r.sonido.isMuted() and r.boton_mudo.text() == "Con sonido"
    r.boton_mudo.click()
    r.volumen.setValue(35)          # mover el volumen activa el sonido
    assert not r.sonido.isMuted() and r.sonido.volume() == pytest.approx(0.35, abs=0.01)
    v.cerrar_de_verdad()
    assert Ajustes.cargar().volumen_reproductor == 35

    otra = crear(Ajustes.cargar())
    r = ver(otra, otra.gestor.descargas[0])
    assert r.sonido.isMuted() and r.volumen.value() == 35


@pytest.mark.parametrize("maximizada", [True, False])
def test_pantalla_completa_ida_y_vuelta(crear, video, maximizada):
    v = crear()
    v.setWindowState(Qt.WindowMaximized if maximizada else Qt.WindowNoState)
    r = ver(v, terminada(v, video))
    hogar = r.parentWidget()
    r.boton_pantalla.click()
    app.processEvents()
    assert r.isWindow() and r.isFullScreen() and r.screen() is v.screen() and r.controles.isVisible()
    antes = r.reproductor.position()
    esperar(lambda: r.reproductor.position() > antes + 100)      # sigue andando
    r._esconder_controles()
    assert not r.controles.isVisible()
    r._mostrar_controles()
    assert r.controles.isVisible()
    QTest.keyClick(r, Qt.Key_Escape)
    app.processEvents()
    assert r.parentWidget() is hogar and not r.isFullScreen() and r.isVisible() and r.controles.isVisible()
    assert bool(v.windowState() & Qt.WindowMaximized) is maximizada and QApplication.overrideCursor() is None

    QTest.keyClick(r, Qt.Key_F)
    assert r.en_pantalla_completa
    QTest.keyClick(r, Qt.Key_F)
    assert not r.en_pantalla_completa
    ventana_del_video = next(w for w in app.allWindows() if w.metaObject().className() == "QVideoWindow")
    QTest.mouseDClick(ventana_del_video, Qt.LeftButton)         # doble clic sobre el video
    app.processEvents()
    assert r.en_pantalla_completa
    r.close()                                                   # Alt+F4 solo sale de la pantalla completa
    assert not r.en_pantalla_completa and r.isVisible()


def test_espacio_y_m_solo_con_el_foco(crear, video):
    v = crear()
    r = ver(v, terminada(v, video))
    v.tabla.setFocus()
    QTest.keyClick(v.tabla, Qt.Key_M)
    QTest.keyClick(v.tabla, Qt.Key_Space)
    assert r.sonido.isMuted()
    esperar(lambda: r.boton.text() == "Pausar")
    r.setFocus()
    QTest.keyClick(r, Qt.Key_M)
    assert not r.sonido.isMuted()
    QTest.keyClick(r, Qt.Key_Space)
    esperar(lambda: r.boton.text() == "Reproducir")


def test_mover_libera_el_archivo(crear, video, tmp_path):
    v = crear()
    d = terminada(v, video)
    r = ver(v, d)
    v.mover_a([d], str(tmp_path / "nueva"))
    assert r.d is None and r.reproductor.source().isEmpty()
    esperar(lambda: v._tick() or v._mudanza is None)
    assert d.carpeta == str(tmp_path / "nueva") and os.path.isfile(d.ruta)
    assert not os.path.exists(tmp_path / "b" / "v.mp4")


def test_a_medias_mira_una_copia_que_se_borra_al_mover(crear, video, tmp_path):
    v = crear()
    d = a_medias(v, video)
    r = ver(v, d)
    assert len(copias(tmp_path)) == 1 and r.recargar.isVisible()
    os.rename(d.ruta_parcial, d.ruta)       # con la copia abierta, la descarga puede terminar
    os.rename(d.ruta, d.ruta_parcial)
    v.mover_a([d], str(tmp_path / "nueva"))
    esperar(lambda: v._tick() or v._mudanza is None)
    assert os.path.isfile(d.ruta_parcial) and d.carpeta == str(tmp_path / "nueva")
    esperar(lambda: not copias(tmp_path), 5)


def test_cargar_lo_nuevo_sin_perder_el_lugar(crear, video, tmp_path):
    v = crear()
    d = a_medias(v, video)
    r = ver(v, d)
    r.reproductor.setPosition(9000)
    esperar(lambda: r.reproductor.position() >= 9000)
    r.alternar()
    vieja = copias(tmp_path)
    r.recargar.click()
    esperar(lambda: r.recargar.isEnabled() and copias(tmp_path) != vieja and len(copias(tmp_path)) == 1)
    esperar(lambda: r.reproductor.position() >= 9000)
    assert r.boton.text() == "Reproducir"       # estaba en pausa y sigue en pausa

    os.remove(d.ruta_parcial)                   # ya no hay de dónde: avisa sin tapar el video
    r.recargar.click()
    esperar(lambda: r.aviso.isVisible())
    assert r.pila.currentWidget() is r.video and r.reproductor.position() >= 9000


def test_cuando_todavia_no_alcanza(crear, video):
    v = crear()
    d = a_medias(v, video)
    with open(d.ruta_parcial, "wb") as f:
        f.write(os.urandom(20_000))
    v.tabla.selectRow(0)
    v._vista_previa()
    r = v.detalle.reproductor
    esperar(lambda: "no alcanza" in r.imagen.text())
    assert r.pila.currentWidget() is r.imagen


def test_audio_e_imagen(crear, tmp_path):
    v = crear()
    wav, png = tmp_path / "a.wav", tmp_path / "f.png"
    subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", "sine=duration=5", str(wav)], check=True)
    subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", "testsrc=size=2000x1500", "-frames:v", "1",
                    str(png)], check=True)
    audio, foto = terminada(v, wav, "a.wav"), terminada(v, png, "f.png")
    r = ver(v, audio)
    assert r.pila.currentWidget() is r.imagen and "a.wav" in r.imagen.text() and r.sonido.isMuted()
    v.tabla.selectRow(1)                        # cambiar de descarga suelta la anterior
    assert r.d is None
    v._vista_previa()
    esperar(lambda: not r.imagen.foto.isNull())
    assert r.d is foto and r.imagen.pixmap().height() <= r.imagen.height()
    os.remove(foto.ruta)


def test_al_cambiar_quitar_filtrar_y_esconder(crear, video, tmp_path, monkeypatch):
    from ui import ventana
    v = crear()
    d, otra = a_medias(v, video), terminada(v, video)
    chico = v.detalle.height()
    r = ver(v, d)
    assert v.detalle.height() > chico
    v.filtros.elegir(estado=PAUSADA)
    d.estado = LISTA                # termina y el filtro la saca: se sigue viendo
    v._tick()
    assert r.d is d
    d.estado = PAUSADA
    v.filtros.limpiar()
    v.tabla.selectRow(1)
    assert r.d is None and abs(v.detalle.height() - chico) <= 3
    esperar(lambda: not copias(tmp_path), 5)

    ver(v, otra)
    ruta = otra.ruta
    monkeypatch.setattr(ventana.QMessageBox, "question", lambda *a: ventana.QMessageBox.Yes)
    v._quitar(True)
    assert r.d is None and not os.path.exists(ruta)

    ver(v, d)
    monkeypatch.setattr(v.bandeja, "isVisible", lambda: True)
    r.entrar_pantalla()
    v.close()
    assert not r.en_pantalla_completa
    esperar(lambda: r.boton.text() == "Reproducir")
    assert copias(tmp_path)
    v.cerrar_de_verdad()
    assert not copias(tmp_path) and r.reproductor.source().isEmpty()


def test_esconder_el_panel_lo_suelta(crear, video):
    v = crear()
    r = ver(v, terminada(v, video))
    v._botones_panel["detalles"].click()
    assert r.d is None
    v.tabla.selectRow(0)
    v._vista_previa()               # «Vista previa» lo vuelve a mostrar
    assert v.detalle.isVisible() and r.d is not None
