"""
Tiniebla Downloader - Ribbon al estilo de MAGNETO
=================================================
Pestañas arriba con el logo en la esquina, y en cada una los botones con ícono agrupados por función, con el
nombre del grupo abajo. Acá está solo la pieza; qué botones lleva lo arma ui/ventana.py.
"""
from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QSizePolicy, QTabWidget,
                               QToolButton, QVBoxLayout, QWidget)

from ui import iconos, tema

TAMANIO_ICONO = QSize(26, 26)
ANCHO_BOTON, ALTO_BOTON = 70, 54
ALTO_RIBBON = 106


class Grupo(QWidget):
    def __init__(self, titulo: str):
        super().__init__()
        self.setObjectName("grupoRibbon")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.fila = QHBoxLayout()
        self.fila.setSpacing(3)
        rotulo = QLabel(titulo.upper())
        rotulo.setObjectName("rotuloGrupo")
        rotulo.setAlignment(Qt.AlignCenter)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 0, 4, 0)
        lay.setSpacing(0)
        lay.addLayout(self.fila, 1)
        lay.addWidget(rotulo)

    def boton(self, texto: str, icono: str, accion=None, color: str = "", ayuda: str = "",
              marcable: bool = False) -> QToolButton:
        b = QToolButton()
        b.setText(texto)
        b.setIcon(iconos.icono(icono, color or tema.TEXTO2))
        b.setIconSize(TAMANIO_ICONO)
        b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
        b.setMinimumSize(ANCHO_BOTON, ALTO_BOTON)
        b.setToolTip(ayuda or texto)
        b.setCheckable(marcable)
        if accion:
            (b.toggled if marcable else b.clicked).connect(accion if marcable else lambda _=False: accion())
        self.fila.addWidget(b)
        return b

    def campos(self, *columnas: list[tuple[str, QWidget]]) -> None:
        """Columnas de campos con su rótulo a la izquierda (dos por columna entran en el alto)."""
        caja = QWidget()
        g = QGridLayout(caja)
        g.setContentsMargins(4, 0, 4, 0)
        g.setHorizontalSpacing(6)
        g.setVerticalSpacing(3)
        for c, columna in enumerate(columnas):
            for f, (texto, campo) in enumerate(columna):
                if texto:
                    rotulo = QLabel(texto)
                    rotulo.setObjectName("campoRibbon")
                    rotulo.setBuddy(campo)
                    g.addWidget(rotulo, f, c * 2, Qt.AlignRight | Qt.AlignVCenter)
                    g.addWidget(campo, f, c * 2 + 1)
                else:
                    g.addWidget(campo, f, c * 2, 1, 2)
        self.fila.addWidget(caja)


class Ribbon(QTabWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("ribbon")
        self.claves: list[str] = []
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self.setFixedHeight(ALTO_RIBBON)
        self.currentChanged.connect(self._pintar)

    def pestania(self, clave: str, titulo: str, *grupos: Grupo) -> None:
        w = QWidget()
        w.setObjectName("paginaRibbon")
        fila = QHBoxLayout(w)
        fila.setContentsMargins(2, 1, 2, 0)
        fila.setSpacing(0)
        for g in grupos:
            fila.addWidget(g)
        fila.addStretch()
        self.claves.append(clave)
        self.addTab(w, titulo)

    def clave(self) -> str:
        return self.claves[self.currentIndex()] if self.claves else ""

    def ir_a(self, clave: str) -> None:
        self.setCurrentIndex(self.claves.index(clave))

    def _pintar(self, _i: int) -> None:
        self.setProperty("tab_accent", self.clave() if self.currentIndex() < len(self.claves) else "descargas")
        for w in (self, self.tabBar()):
            w.style().unpolish(w)
            w.style().polish(w)


def combo(valores: dict, actual, al_cambiar, ancho: int = 108) -> QComboBox:
    """Un desplegable de {valor: texto} que avisa con el valor."""
    c = QComboBox()
    for valor, texto in valores.items():
        c.addItem(texto, valor)
    c.setCurrentIndex(max(0, c.findData(actual)))
    c.setMinimumWidth(ancho)
    c.currentIndexChanged.connect(lambda _i: al_cambiar(c.currentData()))
    return c


def linea() -> QFrame:
    f = QFrame()
    f.setObjectName("lineaCabecera")
    return f
