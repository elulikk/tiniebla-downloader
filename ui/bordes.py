"""
Tiniebla Downloader - Líneas laterales con resplandor (efecto de MAGNETO)
=========================================================================
Dos líneas en los costados con un degradé que se desvanece arriba y abajo. Van en la ventana principal
(toman el color de la pestaña activa, con transición suave), en los diálogos y en los menús.
Los cuadros de mensaje usan colores semánticos: verde (información), amarillo (pregunta o advertencia),
rojo (error). Basado en magneto_core/efecto_bordes_laterales.py.
"""
from PySide6.QtCore import QEvent, QObject, Qt, QVariantAnimation
from PySide6.QtGui import QBrush, QColor, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import QApplication, QDialog, QMenu, QMessageBox, QWidget

from ui import tema

GROSOR_PX = 2
CAPAS_RESPLANDOR = ((10, 14), (8, 20), (6, 28), (4, 40))
MS_TRANSICION = 300
_YA = "_bordesTdl"

_color_activo = QColor(tema.CIAN)


def _degradado(alto: int, opacidad: int, centro: QColor) -> QLinearGradient:
    g = QLinearGradient(0, 0, 0, max(alto, 1))
    extremo = centro.darker(135)

    def con(c: QColor, f: float) -> QColor:
        c = QColor(c)
        c.setAlpha(int(opacidad * f))
        return c
    g.setColorAt(0.0, con(extremo, 0.0))
    g.setColorAt(0.22, con(extremo, 0.75))
    g.setColorAt(0.5, con(centro, 1.0))
    g.setColorAt(0.78, con(extremo, 0.75))
    g.setColorAt(1.0, con(extremo, 0.0))
    return g


class Bordes(QWidget):
    """Capa transparente encima del objetivo que solo dibuja las dos líneas."""

    def __init__(self, objetivo: QWidget, color: QColor | None = None):
        self._objetivo = objetivo
        self._color = QColor(color or _color_activo)
        self._animacion = None
        super().__init__(objetivo)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setFocusPolicy(Qt.NoFocus)
        objetivo.installEventFilter(self)
        self.setGeometry(objetivo.rect())
        self.show()
        self.raise_()

    def a_color(self, destino: str | QColor):
        global _color_activo
        destino = QColor(destino)
        _color_activo = QColor(destino)
        if self._animacion is not None:
            self._animacion.stop()
        a = QVariantAnimation(self)
        a.setDuration(MS_TRANSICION)
        a.setStartValue(QColor(self._color))
        a.setEndValue(destino)
        a.valueChanged.connect(self._intermedio)
        a.start()
        self._animacion = a

    def _intermedio(self, c):
        self._color = QColor(c)
        self.update()

    def eventFilter(self, origen, evento):
        try:
            if origen is self._objetivo:
                if evento.type() == QEvent.Resize:
                    self.setGeometry(self._objetivo.rect())
                elif evento.type() in (QEvent.Show, QEvent.ChildAdded, QEvent.LayoutRequest):
                    self.raise_()
        except Exception:
            pass
        return False

    def paintEvent(self, _e):
        try:
            ancho, alto = self.width(), self.height()
            if ancho < 12 or alto < 24:
                return
            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing, True)
            for x in (0, ancho):
                for grosor, opacidad in (*CAPAS_RESPLANDOR, (GROSOR_PX * 2, 255)):
                    lapiz = QPen(QBrush(_degradado(alto, opacidad, self._color)), grosor)
                    lapiz.setCapStyle(Qt.FlatCap)
                    p.setPen(lapiz)
                    p.drawLine(x, 0, x, alto)
            p.end()
        except Exception:
            pass   # nunca dejar escapar una excepción de un paintEvent


def _color_semantico(w: QWidget) -> QColor | None:
    if isinstance(w, QMessageBox):
        if any(w.buttonRole(b) == QMessageBox.DestructiveRole for b in w.buttons()):
            return QColor(tema.ROJO)
        icono = w.icon()
        if icono == QMessageBox.Critical:
            return QColor(tema.ROJO)
        if icono in (QMessageBox.Warning, QMessageBox.Question):
            return QColor("#facc15")
        if icono == QMessageBox.Information:
            return QColor(tema.VERDE)
    tipo = w.property("tipoDialogo")
    return {"exito": QColor(tema.VERDE), "advertencia": QColor("#facc15"),
            "peligro": QColor(tema.ROJO)}.get(tipo)


class _Filtro(QObject):
    """Decora los diálogos y menús al mostrarse."""

    def eventFilter(self, objeto, evento):
        if evento.type() == QEvent.Show and isinstance(objeto, (QDialog, QMenu)):
            try:
                if not objeto.property(_YA) and not objeto.property("sinBordesLaterales"):
                    objeto.setProperty(_YA, True)
                    Bordes(objeto, _color_semantico(objeto))
            except Exception:
                pass
        return False


_filtro = None


def instalar(app: QApplication) -> None:
    global _filtro
    if _filtro is None:
        _filtro = _Filtro(app)
        app.installEventFilter(_filtro)
