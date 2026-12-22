"""Columnas que se recuerdan, ventana maximizada, paneles, filtros y los menús de mover (Qt sin pantalla)."""
import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QItemSelectionModel, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tdl import filtros  # noqa: E402
from tdl.config import Ajustes  # noqa: E402
from tdl.motor import BAJANDO, COLA, ERROR, LISTA, PAUSADA, Descarga  # noqa: E402

app = QApplication.instance() or QApplication([])


def _descargas():
    def d(nombre, tipo, estado, etiquetas=(), **opciones):
        return Descarga("http://x/" + nombre, "c", nombre=nombre, tipo=tipo, estado=estado,
                        etiquetas=list(etiquetas), opciones=opciones)
    return [d("a", "http", BAJANDO, ["Cine"]), d("b", "video", COLA), d("c", "torrent", LISTA, ["Linux"], sembrar=True),
            d("e", "torrent", LISTA), d("f", "http", ERROR, ["Cine", "Linux"])]


# ─── Filtros ──────────────────────────────────────────────────────────────────

def test_filtros_y_cuentas():
    ds = _descargas()

    def nombres(**f):
        return [d.nombre for d in ds if filtros.cumple(d, **f)]
    assert nombres() == ["a", "b", "c", "e", "f"]
    assert nombres(estado=LISTA) == ["c", "e"] and nombres(estado=filtros.SEMBRANDO) == ["c"]
    assert nombres(tipo="torrent") == ["c", "e"] and nombres(etiqueta="Cine") == ["a", "f"]
    assert nombres(etiqueta=filtros.SIN_ETIQUETA) == ["b", "e"]
    assert nombres(estado=ERROR, tipo="http", etiqueta="Linux") == ["f"] and nombres(estado=PAUSADA) == []
    c = filtros.contar(ds)
    assert c["estado"][""] == 5 and c["estado"][LISTA] == 2 and c["estado"][PAUSADA] == 0
    assert c["tipo"] == {"": 5, "http": 2, "video": 1, "torrent": 2}
    assert c["etiqueta"] == {"": 5, filtros.SIN_ETIQUETA: 2, "Cine": 2, "Linux": 2}


# ─── Ventana ──────────────────────────────────────────────────────────────────

def _procesar():
    from PySide6.QtWidgets import QApplication
    for _ in range(30):
        QApplication.processEvents()
        time.sleep(0.005)


@pytest.fixture()
def crear(tmp_path, monkeypatch):
    monkeypatch.setenv("TDL_DATA_DIR", str(tmp_path / "datos"))
    ventanas = []
    # Los torrents de mentira no tienen que abrir una sesión de libtorrent
    monkeypatch.setattr("tdl.torrents.cuidar", lambda *_: None)

    def nueva(ajustes=None, filas=True):
        from ui.ventana import Ventana
        a = ajustes or Ajustes(carpeta_descargas=str(tmp_path / "b"), buscar_actualizaciones=False,
                               vigilar_portapapeles=False, simultaneas=0, torrents_simultaneos=0)
        v = Ventana(a)
        v.gestor._repartir = lambda: None
        if filas and not v.gestor.descargas:
            for d in _descargas():
                d.carpeta = a.carpeta_descargas
                v.gestor.descargas.append(d)
            v._tick()
        ventanas.append(v)
        return v
    yield nueva
    for v in ventanas:
        v.cerrar_de_verdad()


def _ajustes_guardados():
    return Ajustes.cargar()


def test_abre_maximizada_y_recuerda(crear):
    v = crear()
    v.show()
    assert v.windowState() & Qt.WindowMaximized
    v.setWindowState(Qt.WindowNoState)
    v.cerrar_de_verdad()
    assert _ajustes_guardados().ventana_maximizada is False
    w = crear(_ajustes_guardados())
    w.show()
    assert not w.windowState() & Qt.WindowMaximized


@pytest.mark.parametrize("maximizada", [True, False])
def test_volver_de_la_bandeja_respeta_como_estaba(crear, monkeypatch, maximizada):
    v = crear()
    monkeypatch.setattr(v.bandeja, "isVisible", lambda: True)
    v.show()
    if not maximizada:
        v.setWindowState(Qt.WindowNoState)
    v.close()
    assert not v.isVisible() and not v._cerrada
    assert _ajustes_guardados().ventana_maximizada is maximizada
    v.mostrar()
    assert v.isVisible() and bool(v.windowState() & Qt.WindowMaximized) is maximizada


def test_abrir_directo_en_la_bandeja_y_despues_maximizada(crear):
    v = crear()         # main.py no llama a show() en este caso
    assert not v.isVisible()
    v.cerrar_de_verdad()
    assert _ajustes_guardados().ventana_maximizada is True


def _abrir(v, ancho=1600):
    v.setWindowState(Qt.WindowNoState)
    v.resize(ancho, 800)
    v.show()
    app.processEvents()
    return v.columnas, v.tabla.horizontalHeader()


def test_todas_las_columnas_se_agrandan_y_llenan_el_ancho(crear):
    from PySide6.QtWidgets import QHeaderView
    v = crear()
    columnas, cab = _abrir(v)
    assert all(cab.sectionResizeMode(c) == QHeaderView.Interactive for c in range(cab.count()))
    assert not cab.stretchLastSection()
    assert abs(columnas._total() - v.tabla.viewport().width()) <= 2
    v.resize(1900, 800)
    app.processEvents()
    assert abs(columnas._total() - v.tabla.viewport().width()) <= 2
    g = v.grabber.arbol.header()
    assert all(g.sectionResizeMode(c) == QHeaderView.Interactive for c in range(g.count()))


def test_columnas_se_guardan_y_vuelven(crear, monkeypatch):
    v = crear()
    monkeypatch.setattr(v.bandeja, "isVisible", lambda: True)
    columnas, cab = _abrir(v)
    cab.resizeSection(1, 420)
    cab.resizeSection(2, 333)
    columnas.mostrar_columna(9, False)
    v.ribbon.ir_a("grabber")
    app.processEvents()
    v.grabber.arbol.header().resizeSection(0, 500)
    v.close()                                   # a la bandeja: ya tiene que quedar guardado
    guardado = _ajustes_guardados().columnas
    assert guardado["descargas"]["anchos"][1:3] == [420, 333] and guardado["descargas"]["ocultas"] == [9]
    assert guardado["grabber"]["anchos"][0] == 500
    v.cerrar_de_verdad()

    w = crear(_ajustes_guardados())
    _c, cab2 = _abrir(w)
    assert cab2.sectionSize(2) == 333 and cab2.isSectionHidden(9)
    assert w.grabber.arbol.header().sectionSize(0) >= 120
    w.columnas.restaurar()
    assert not cab2.isSectionHidden(9) and cab2.sectionSize(2) != 333
    assert abs(w.columnas._total() - w.tabla.viewport().width()) <= 2


@pytest.mark.parametrize("roto", [
    {"anchos": [100, 200], "ocultas": [1]}, {"anchos": "x", "ocultas": []}, {}, [1, 2], None,
    {"anchos": [100] * 30, "ocultas": [99], "de_fabrica": False}])
def test_un_estado_viejo_o_roto_no_rompe(crear, tmp_path, roto):
    a = Ajustes(carpeta_descargas=str(tmp_path), buscar_actualizaciones=False, vigilar_portapapeles=False,
                columnas={"descargas": roto, "grabber": roto})
    v = crear(a)
    columnas, cab = _abrir(v)
    assert columnas.de_fabrica and not any(cab.isSectionHidden(c) for c in range(cab.count()))


def test_el_panel_filtra_la_lista(crear):
    v = crear()
    v.show()
    assert v.modelo.rowCount() == 5
    v.filtros.elegir(tipo="torrent")
    assert v.modelo.rowCount() == 2
    v.filtros.elegir(estado=filtros.SEMBRANDO)
    assert [v.modelo.descarga(0).nombre, v.modelo.rowCount()] == ["c", 1]
    v.filtros.limpiar()
    v.filtros.elegir(etiqueta="Cine")
    assert v.modelo.rowCount() == 2
    for d in v.gestor.descargas:        # desaparece la etiqueta filtrada: vuelve a mostrar todas
        d.etiquetas = []
    v._tick()
    assert v.modelo.rowCount() == 5 and v.filtros.elegido["etiqueta"] == ""
    v.filtros.elegir(tipo="video")
    v._botones_panel["filtros"].click()     # escondido el panel no queda un filtro puesto
    assert not v.filtros.isVisible() and v.modelo.rowCount() == 5
    assert _ajustes_guardados().paneles["filtros"] is False


def test_no_se_pierde_la_seleccion_ni_el_desplazamiento(crear):
    v = crear()
    for i in range(80):
        v.gestor.descargas.append(Descarga(f"http://x/{i}", "c", nombre=f"n{i}", estado=BAJANDO if i % 2 else COLA))
    _abrir(v)
    v._tick()
    v.filtros.elegir(estado=COLA)
    app.processEvents()
    v.tabla.selectRow(20)
    elegida = v._seleccionadas()[0]
    v.tabla.verticalScrollBar().setValue(10)
    cambia = v.modelo.descarga(30)
    cambia.estado = BAJANDO             # sale del filtro
    v.gestor.descargas[0].estado = COLA
    v._tick()
    app.processEvents()
    assert v._seleccionadas() == [elegida] and v.detalle.descarga is elegida
    assert v.tabla.verticalScrollBar().value() == 10


def test_panel_de_detalles(crear, tmp_path):
    v = crear()
    _abrir(v)
    assert v.detalle.currentIndex() == 0        # nada elegido
    v.tabla.selectRow(0)
    assert v.detalle.descarga.nombre == "a" and v.detalle.valores["Estado"].text().startswith("Bajando")
    assert not v.detalle.solapas.isTabVisible(2)
    v.tabla.selectRow(2)
    assert v.detalle.solapas.isTabVisible(2)
    v.detalle.solapas.setCurrentIndex(2)        # sin sesión de libtorrent: vacío, sin fallar
    v._tick()
    assert v.detalle.pares.topLevelItemCount() == 0
    v._botones_panel["detalles"].click()
    assert not v.detalle.isVisible()
    v._botones_panel["detalles"].click()
    assert v.detalle.isVisible()


def _textos(menu):
    return [a.text() for a in menu.actions()]


def test_menus_de_mover(crear, monkeypatch, tmp_path):
    from ui import ventana
    v = crear()
    _abrir(v)
    assert "Mover todas a la carpeta… (5)" in _textos(v._armar_menu([]))
    v.tabla.selectRow(0)
    assert "Mover a la carpeta…" in _textos(v._armar_menu(v._seleccionadas()))
    v.tabla.selectAll()
    assert "Mover a la carpeta… (5)" in _textos(v._armar_menu(v._seleccionadas()))
    v.tabla.selectionModel().select(v.modelo.index(0, 0), QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows)

    pedidas = []
    monkeypatch.setattr(ventana.QFileDialog, "getExistingDirectory", lambda *a: str(tmp_path / "otra"))
    monkeypatch.setattr(v, "mover_a", lambda ds, destino: pedidas.append(([d.nombre for d in ds], destino)))
    v._mover_elegidas()
    v.filtros.elegir(tipo="video")
    v._mover_todas()                # «todas» son todas, no solo las que deja ver el filtro
    assert pedidas == [(["a"], str(tmp_path / "otra")), (["a", "b", "c", "e", "f"], str(tmp_path / "otra"))]


def test_mover_desde_la_ventana_muestra_avance_y_fallas(crear, tmp_path):
    import time
    v = crear(filas=False)
    _abrir(v)
    bien = v.gestor.agregar("http://x/a.bin", nombre="a.bin", iniciar=False)
    mal = v.gestor.agregar("http://x/b.bin", nombre="b.bin", iniciar=False)
    os.makedirs(bien.carpeta)
    open(bien.ruta, "wb").close()
    bien.estado = mal.estado = LISTA
    v.mover_a([bien, mal], str(tmp_path / "nueva"))
    assert v.barra_mudanza.isVisible()
    limite = time.time() + 10
    while v._mudanza is not None and time.time() < limite:
        v._tick()
        app.processEvents()
    assert bien.carpeta == str(tmp_path / "nueva") and not v.barra_mudanza.isVisible()
    assert "b.bin" in v.aviso_mudanza.informativeText() and "no encontré" in v.aviso_mudanza.informativeText()
    v.aviso_mudanza.close()
    assert v.ajustes.carpeta_descargas == str(tmp_path / "b")


def test_los_paneles_recuerdan_su_tamanio(crear):
    v = crear()
    _abrir(v)
    v.divisor.setSizes([260, 1340])
    v.divisor_vertical.setSizes([300, 320])
    app.processEvents()
    ancho, alto = v.filtros.width(), v.detalle.height()
    v.cerrar_de_verdad()
    w = crear(_ajustes_guardados())
    _abrir(w)
    assert abs(w.filtros.width() - ancho) <= 3 and abs(w.detalle.height() - alto) <= 6


# ─── Columnas de todas las tablas ─────────────────────────────────────────────

def _tablas(v):
    """Cada tabla con encabezado de la app, con la ventana o el diálogo que la muestra."""
    from ui.elegir import DialogoArchivos, DialogoEtiquetas, DialogoFormato, DialogoPares
    formatos = {"video": [], "audio": []}
    d = v.gestor.descargas[2]
    dialogos = [DialogoFormato("http://x", "t", {}, formatos, v.ajustes, v),
                DialogoArchivos("t", [("a.bin", 10, 0)], [], v), DialogoPares(d, v), DialogoEtiquetas([d], ["a"], v)]
    return [v, *dialogos]


def test_todas_las_tablas_se_ajustan_y_recuerdan(crear):
    from PySide6.QtWidgets import QHeaderView, QTreeView, QTableView, QWidget

    def visibles(raiz: QWidget):
        # Las de un solo dato sin encabezado (etiquetas, filtros del costado) no son tablas de columnas
        return [t for t in (*raiz.findChildren(QTreeView), *raiz.findChildren(QTableView))
                if not (isinstance(t, QTreeView) and t.isHeaderHidden())]

    def cabecera(t):
        return t.horizontalHeader() if isinstance(t, QTableView) else t.header()

    def recorrer(v):
        encontradas = {}
        for raiz in _tablas(v):
            raiz.show()
            for t in visibles(raiz):
                if raiz is not v or t.window() is v:       # los diálogos cuelgan de la ventana
                    clave = t.property("claveColumnas")
                    assert clave, f"sin columnas ajustables: {type(t).__name__} en {type(raiz).__name__}"
                    encontradas[clave] = (t, raiz)
        return encontradas

    v = crear()
    _abrir(v)
    tablas = recorrer(v)
    assert set(tablas) == {"descargas", "grabber", "detalle_archivos", "detalle_pares", "formatos_video",
                           "formatos_audio", "torrent_archivos", "torrent_pares"}
    from ui.columnas import Columnas
    anchos = {}
    for n, (clave, (t, raiz)) in enumerate(sorted(tablas.items())):
        cab = cabecera(t)
        assert not cab.stretchLastSection()
        assert all(cab.sectionResizeMode(c) == QHeaderView.Interactive for c in range(cab.count())), clave
        columnas = t.findChild(Columnas)
        # en una solapa o página tapada no hay ancho real: se la trae al frente
        if clave.startswith("detalle_"):
            v.tabla.selectRow(2)
            v.detalle.solapas.setCurrentIndex(1 if clave == "detalle_archivos" else 2)
        v.contenido.setCurrentIndex(1 if clave == "grabber" else 0)
        app.processEvents()
        assert t.isVisible(), clave
        ancho = 130 + n * 7
        cab.resizeSection(1, ancho)
        assert cab.sectionSize(1) == ancho and columnas._sin_guardar, clave
        anchos[clave] = ancho
        t.hide()                # como al cerrar el diálogo, sin esperar el reloj
        t.show()
    assert {k: _ajustes_guardados().columnas[k]["anchos"][1] for k in anchos} == anchos
    v.cerrar_de_verdad()

    w = crear(_ajustes_guardados())
    _abrir(w)
    for clave, (t, _raiz) in recorrer(w).items():
        assert cabecera(t).sectionSize(1) == anchos[clave], clave
        t.findChild(Columnas).restaurar()
        assert cabecera(t).sectionSize(1) != anchos[clave], clave


def test_cambiar_de_tema_con_la_ventana_abierta(crear):
    from ui import tema
    v = crear()
    try:
        v._elegir_tema("claro")
        _procesar()
        assert not tema.OSCURO and v.ajustes.tema == "claro"
        assert v.palette().window().color().lightness() > 200
        assert v.ribbon.count() == 7 and v.filtros.elegido["estado"] == ""
        filtro = v.filtros._items["estado", ""]
        assert filtro.text(1) == str(len(v.gestor.descargas))
        v._elegir_tema("oscuro")
        _procesar()
        assert tema.OSCURO and v.palette().window().color().lightness() < 60
    finally:
        tema.poner(True)


def test_los_dos_temas_tienen_los_mismos_colores_y_se_leen():
    from PySide6.QtGui import QColor

    from ui import tema

    def luz(c):
        c = QColor(c)
        return sum(p * (x / 12.92 if x <= .04045 else ((x + .055) / 1.055) ** 2.4)
                   for p, x in ((.2126, c.redF()), (.7152, c.greenF()), (.0722, c.blueF())))
    assert set(tema._OSCURO) == set(tema._CLARO)
    for t in (tema._OSCURO, tema._CLARO):
        for texto in ("TEXTO", "TEXTO2", "APAGADO", "CIAN", "VERDE", "AMBAR", "ROJO2", "ARCHIVO", "VIDEO", "TORRENT"):
            a, b = sorted((luz(t[texto]), luz(t["TARJETA"])))
            assert (b + .05) / (a + .05) >= 4, (texto, t[texto])
