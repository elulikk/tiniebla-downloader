"""
Tiniebla Downloader - Panel lateral de filtros
==============================================
Estado, Tipo y Etiquetas, cada uno con su cantidad. Se elige uno de cada grupo y se combinan. Los números se
actualizan en el lugar, así el panel no salta mientras se baja.
"""
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QIcon
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QTreeWidget, QTreeWidgetItem

from tdl import filtros
from ui import iconos, tema
from ui.tabla_descargas import color_etiqueta

_CLAVE, _GRUPO = Qt.UserRole, Qt.UserRole + 1
_ICONOS_ESTADO = {"": "todo", "bajando": "actualizar", "cola": "secuencial", "pausada": "pausar", "espera": "limite",
                  "extrayendo": "carpeta", "lista": "marcar", "sembrando": "subir", "error": "vaciar"}
_ICONOS_TIPO = {"": "todo", "http": "archivo", "video": "video", "torrent": "torrent"}
# Los que casi nunca tienen algo se esconden mientras estén vacíos
_SOLO_SI_HAY = ("espera", "extrayendo")


class PanelFiltros(QTreeWidget):
    cambio = Signal(str, str, str)      # estado, tipo, etiqueta

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("panelFiltros")
        self.elegido = {"estado": "", "tipo": "", "etiqueta": ""}
        self.setColumnCount(2)
        self.setHeaderHidden(True)
        self.setRootIsDecorated(False)
        self.setIndentation(0)
        self.setSelectionMode(QAbstractItemView.NoSelection)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.header().setStretchLastSection(False)
        self.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.header().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.setMinimumWidth(130)
        self.itemClicked.connect(self._clic)
        self._armar()

    def _armar(self) -> None:
        self._items: dict[tuple[str, str], QTreeWidgetItem] = {}
        self._grupos = {}
        for grupo, titulo in (("estado", "ESTADO"), ("tipo", "TIPO"), ("etiqueta", "ETIQUETAS")):
            cabeza = QTreeWidgetItem([titulo, ""])
            cabeza.setFlags(Qt.ItemIsEnabled)
            f = QFont(self.font())
            f.setBold(True)
            f.setPointSizeF(8)
            cabeza.setFont(0, f)
            cabeza.setForeground(0, QBrush(QColor(tema.APAGADO)))
            self.addTopLevelItem(cabeza)
            cabeza.setExpanded(True)
            self._grupos[grupo] = cabeza
        for clave, texto in filtros.ESTADOS:
            color = tema.COLOR_ESTADO.get(clave, tema.TEXTO2)
            self._nuevo("estado", clave, texto, iconos.pixmap(_ICONOS_ESTADO[clave], color, 15))
        for clave, texto in filtros.TIPOS:
            color = tema.COLOR_TIPO.get(clave, tema.TEXTO2)
            self._nuevo("tipo", clave, texto, iconos.pixmap(_ICONOS_TIPO[clave], color, 15))
        self._nuevo("etiqueta", "", "Todas", iconos.pixmap("todo", tema.TEXTO2, 15))
        self._nuevo("etiqueta", filtros.SIN_ETIQUETA, "Sin etiqueta", iconos.pixmap("etiqueta", tema.APAGADO, 15))
        self._marcar()

    def retemar(self, descargas) -> None:
        """Vuelve a armar la lista con los colores del tema nuevo, sin perder lo elegido."""
        self.clear()
        self._armar()
        self.actualizar(descargas)

    def _nuevo(self, grupo: str, clave: str, texto: str, pixmap) -> None:
        item = QTreeWidgetItem([texto, "0"])
        item.setIcon(0, QIcon(pixmap))
        item.setData(0, _CLAVE, clave)
        item.setData(0, _GRUPO, grupo)
        item.setTextAlignment(1, Qt.AlignRight | Qt.AlignVCenter)
        item.setForeground(1, QBrush(QColor(tema.APAGADO)))
        item.setToolTip(0, texto)
        self._grupos[grupo].addChild(item)
        self._items[grupo, clave] = item

    def _clic(self, item, _columna=0):
        if item.data(0, _GRUPO):
            self.elegir(**{item.data(0, _GRUPO): item.data(0, _CLAVE)})

    def elegir(self, **que) -> None:
        self.elegido.update(que)
        self._marcar()
        self.cambio.emit(self.elegido["estado"], self.elegido["tipo"], self.elegido["etiqueta"])

    def limpiar(self) -> None:
        self.elegir(estado="", tipo="", etiqueta="")

    def _marcar(self) -> None:
        for (grupo, clave), item in self._items.items():
            elegido = self.elegido[grupo] == clave
            resalte = QColor(tema.CIAN)
            resalte.setAlpha(48)
            fondo = QBrush(resalte) if elegido else QBrush()
            f = QFont(self.font())
            f.setBold(elegido)
            for c in (0, 1):
                item.setBackground(c, fondo)
                item.setFont(c, f)

    def actualizar(self, descargas) -> None:
        cuentas = filtros.contar(descargas)
        usadas = set(cuentas["etiqueta"]) - {"", filtros.SIN_ETIQUETA}
        puestas = {c for g, c in self._items if g == "etiqueta" and c not in ("", filtros.SIN_ETIQUETA)}
        if usadas != puestas:
            for clave in puestas - usadas:
                item = self._items.pop(("etiqueta", clave))
                self._grupos["etiqueta"].removeChild(item)
            for posicion, clave in enumerate(sorted(usadas, key=str.lower), 2):
                if clave not in puestas:
                    self._nuevo("etiqueta", clave, clave, iconos.pixmap("etiqueta", color_etiqueta(clave).name(), 15))
                    item = self._grupos["etiqueta"].takeChild(self._grupos["etiqueta"].childCount() - 1)
                    self._grupos["etiqueta"].insertChild(posicion, item)
            if ("etiqueta", self.elegido["etiqueta"]) not in self._items:     # ya nadie la tiene
                self.elegir(etiqueta="")
            self._marcar()
        for (grupo, clave), item in self._items.items():
            n = cuentas[grupo].get(clave, 0)
            if item.text(1) != str(n):
                item.setText(1, str(n))
            if grupo == "estado" and clave in _SOLO_SI_HAY:
                item.setHidden(not n and self.elegido["estado"] != clave)
