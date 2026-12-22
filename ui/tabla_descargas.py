"""
Tiniebla Downloader - Tabla de descargas
========================================
Modelo sobre la lista de `Gestor` (se refresca entero cada medio segundo: es barato y evita desfasajes con los
hilos) y un delegado que dibuja la barra de progreso con los colores de la marca.
"""
from PySide6.QtCore import QAbstractTableModel, QModelIndex, QRect, Qt
from PySide6.QtGui import QBrush, QColor, QPainter, QPen
from PySide6.QtWidgets import QStyle, QStyledItemDelegate

from tdl import formato
from tdl.motor import BAJANDO, ERROR, EXTRAYENDO, LISTA, NOMBRES_ESTADO, Gestor
from ui import tema

COLUMNAS = ("Nombre", "Paquete", "Tamaño", "Progreso", "Velocidad", "Restante", "Estado")
COL_NOMBRE, COL_PAQUETE, COL_TAMANIO, COL_PROGRESO, COL_VELOCIDAD, COL_RESTANTE, COL_ESTADO = range(len(COLUMNAS))


class ModeloDescargas(QAbstractTableModel):
    def __init__(self, gestor: Gestor, parent=None):
        super().__init__(parent)
        self.gestor = gestor
        self._filas = list(gestor.descargas)

    def refrescar(self) -> None:
        actuales = list(self.gestor.descargas)
        if [d.id for d in actuales] != [d.id for d in self._filas]:
            self.beginResetModel()
            self._filas = actuales
            self.endResetModel()
        elif self._filas:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self._filas) - 1, len(COLUMNAS) - 1))

    def descarga(self, fila: int):
        return self._filas[fila] if 0 <= fila < len(self._filas) else None

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._filas)

    def columnCount(self, parent=QModelIndex()):
        return len(COLUMNAS)

    def headerData(self, seccion, orientacion, rol=Qt.DisplayRole):
        if orientacion == Qt.Horizontal and rol == Qt.DisplayRole:
            return COLUMNAS[seccion]
        return None

    def data(self, indice, rol=Qt.DisplayRole):
        d = self.descarga(indice.row())
        if d is None:
            return None
        col = indice.column()
        if rol == Qt.DisplayRole:
            if col == COL_NOMBRE:
                return d.nombre or d.url
            if col == COL_PAQUETE:
                return d.paquete
            if col == COL_TAMANIO:
                return formato.tamanio(d.tamanio)
            if col == COL_PROGRESO:
                return d.progreso_extraccion if d.estado == EXTRAYENDO else d.fraccion
            if col == COL_VELOCIDAD:
                return formato.velocidad(d.velocidad) if d.estado == BAJANDO else ""
            if col == COL_RESTANTE:
                if d.estado == BAJANDO and d.tamanio and d.velocidad > 1:
                    return formato.tiempo((d.tamanio - d.bajado) / d.velocidad)
                return ""
            if col == COL_ESTADO:
                texto = NOMBRES_ESTADO.get(d.estado, d.estado)
                return f"{texto} · {d.detalle}" if d.detalle else texto
        if rol == Qt.ForegroundRole and col == COL_ESTADO:
            return QBrush(QColor(tema.COLOR_ESTADO.get(d.estado, tema.TEXTO)))
        if rol == Qt.ForegroundRole and col in (COL_PAQUETE, COL_TAMANIO, COL_VELOCIDAD, COL_RESTANTE):
            return QBrush(QColor(tema.APAGADO))
        if rol == Qt.ToolTipRole:
            partes = [d.nombre or "", d.url, f"Carpeta: {d.carpeta}"]
            if d.detalle:
                partes.append(d.detalle)
            return "\n".join(p for p in partes if p)
        if rol == Qt.TextAlignmentRole and col in (COL_TAMANIO, COL_VELOCIDAD, COL_RESTANTE):
            return int(Qt.AlignRight | Qt.AlignVCenter)
        if rol == Qt.UserRole:
            return d.estado
        return None


class DelegadoProgreso(QStyledItemDelegate):
    def paint(self, painter: QPainter, opcion, indice):
        fraccion = float(indice.data(Qt.DisplayRole) or 0)
        estado = indice.data(Qt.UserRole)
        painter.save()
        if opcion.state & QStyle.State_Selected:
            painter.fillRect(opcion.rect, QColor(tema.SELECCION))
        caja = opcion.rect.adjusted(6, 7, -6, -7)
        painter.setPen(QPen(QColor(tema.BORDE)))
        painter.setBrush(QColor(tema.FONDO))
        painter.drawRect(caja)
        color = QColor(tema.COLOR_ESTADO.get(estado, tema.CIAN)).darker(115)
        if estado == "cola":
            color = QColor(tema.BORDE)
        lleno = QRect(caja.left() + 1, caja.top() + 1, int((caja.width() - 1) * max(0.0, min(1.0, fraccion))),
                      caja.height() - 1)
        painter.fillRect(lleno, color)
        painter.setPen(QColor("#ffffff"))
        f = painter.font()
        f.setFamily(tema.fuente_mono())
        f.setPointSizeF(8)
        painter.setFont(f)
        painter.drawText(caja, Qt.AlignCenter, f"{fraccion * 100:.1f}%")
        painter.restore()
