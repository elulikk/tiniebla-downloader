"""
Tiniebla Downloader - Tabla de descargas
========================================
Archivos, videos y torrents en la misma lista. Cada tipo tiene su color: la franja de la izquierda y la etiqueta.
El modelo se refresca entero cada medio segundo: es barato y evita desfasajes con los hilos.
"""
import zlib
from urllib.parse import urlparse

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QRect, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QPainter, QPen
from PySide6.QtWidgets import QStyle, QStyledItemDelegate

from tdl import filtros, formato, plugins, red, videos
from tdl.motor import BAJANDO, EXTRAYENDO, LISTA, NOMBRES_ESTADO, Gestor
from ui import iconos, tema

COLUMNAS = ("Tipo", "Nombre", "Detalles", "Tamaño", "Progreso", "Velocidad", "Restante", "Estado", "Etiquetas", "Paquete")
(COL_TIPO, COL_NOMBRE, COL_DETALLES, COL_TAMANIO, COL_PROGRESO, COL_VELOCIDAD, COL_RESTANTE, COL_ESTADO,
 COL_ETIQUETAS, COL_PAQUETE) = range(len(COLUMNAS))
NOMBRES_TIPO = {"http": "Archivo", "video": "Video", "torrent": "Torrent"}


def tipo_visible(d) -> str:
    """Un video de solo audio se muestra como audio, pero se filtra junto con los videos."""
    return "Audio" if d.tipo == "video" and d.opciones.get("modo") == "audio" else NOMBRES_TIPO.get(d.tipo, d.tipo)


def detalles(d) -> str:
    if d.tipo == "video":
        return videos.describir(d.opciones)
    if d.tipo == "torrent":
        v = d.opciones.get("vivo")
        if not v:
            return ""
        subida = f" · ↑ {formato.velocidad(v['subida'])}" if v["subida"] > 1 else ""
        return f"{v['semillas']} semillas · {v['pares']} pares{subida} · ratio {v['ratio']:.2f}"
    p = plugins.por_nombre(d.plugin) if d.plugin else None
    return p.titulo if p else (urlparse(d.url).hostname or "")


def estado_visible(d) -> str:
    return "sembrando" if d.estado == LISTA and d.opciones.get("sembrar") else d.estado


class ModeloDescargas(QAbstractTableModel):
    def __init__(self, gestor: Gestor, favicones, parent=None):
        super().__init__(parent)
        self.favicones = favicones
        self.gestor = gestor
        self.filtro = ""            # "" = todo, o un tipo
        self.etiqueta = ""          # "" = todas
        self.estado = ""            # "" = todos (ver tdl/filtros.py)
        self._filas = list(gestor.descargas)

    def refrescar(self) -> None:
        actuales = [d for d in self.gestor.descargas if filtros.cumple(d, self.estado, self.filtro, self.etiqueta)]
        quedan = {d.id for d in actuales}
        # Se sacan y se ponen filas de a una: así no se pierden la selección ni el desplazamiento
        for fila in range(len(self._filas) - 1, -1, -1):
            if self._filas[fila].id not in quedan:
                self.beginRemoveRows(QModelIndex(), fila, fila)
                del self._filas[fila]
                self.endRemoveRows()
        for fila, d in enumerate(actuales):
            if fila >= len(self._filas) or self._filas[fila].id != d.id:
                self.beginInsertRows(QModelIndex(), fila, fila)
                self._filas.insert(fila, d)
                self.endInsertRows()
        if self._filas != actuales:         # cambió el orden: no hay atajo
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
        if orientacion == Qt.Horizontal:
            if rol == Qt.DisplayRole:
                return COLUMNAS[seccion]
            if rol == Qt.TextAlignmentRole:
                return int(Qt.AlignLeft | Qt.AlignVCenter)
        return None

    def data(self, indice, rol=Qt.DisplayRole):
        d = self.descarga(indice.row())
        if d is None:
            return None
        col = indice.column()
        if rol == Qt.DisplayRole:
            return self._texto(d, col)
        if rol == Qt.DecorationRole:
            if col != COL_NOMBRE:
                return None
            # Sin favicon (o hasta que llegue) va el ícono del tipo, así los nombres quedan alineados
            return self.favicones.de(d.url) or iconos.pixmap({"http": "archivo"}.get(d.tipo, d.tipo), tema.APAGADO, 16)
        if rol == Qt.ForegroundRole:
            if col == COL_ESTADO:
                return QBrush(QColor(tema.COLOR_ESTADO.get(estado_visible(d), tema.TEXTO)))
            return None if col == COL_NOMBRE else QBrush(QColor(tema.APAGADO))
        if rol == Qt.ToolTipRole:
            return "\n".join(p for p in (d.nombre, red.ocultar_clave(d.url)[:300], f"Carpeta: {d.carpeta}", detalles(d), d.detalle,
                                         f"Límite propio: {d.limite_kbs} KB/s" if d.limite_kbs else "",
                                         "En orden, de principio a fin" if d.secuencial else "",
                                         "Etiquetas: " + ", ".join(d.etiquetas) if d.etiquetas else "") if p)
        if rol == Qt.TextAlignmentRole and col in (COL_TAMANIO, COL_VELOCIDAD, COL_RESTANTE):
            return int(Qt.AlignRight | Qt.AlignVCenter)
        if rol == Qt.UserRole:
            return d
        return None

    @staticmethod
    def _texto(d, col):
        if col == COL_TIPO:
            return tipo_visible(d)
        if col == COL_NOMBRE:
            marca = {2: "▲ ", 0: "▼ "}.get(d.prioridad, "")
            return marca + (d.nombre or red.ocultar_clave(d.url))
        if col == COL_DETALLES:
            return detalles(d)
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
            if d.moviendo == "moviendo":
                avance = f" {d.avance_mover * 100:.0f}%" if d.avance_mover >= 0 else ""
                return f"Moviendo…{avance}"
            estado = estado_visible(d)
            texto = "Sembrando" if estado == "sembrando" else NOMBRES_ESTADO.get(estado, estado)
            if d.moviendo:
                texto += " (espera para moverse)"
            return f"{texto} · {d.detalle}" if d.detalle else texto
        if col == COL_ETIQUETAS:
            return ", ".join(d.etiquetas)
        return d.paquete


class DelegadoTipo(QStyledItemDelegate):
    """Franja de color, ícono y nombre del tipo."""

    def paint(self, painter: QPainter, opcion, indice):
        d = indice.data(Qt.UserRole)
        color = QColor(tema.COLOR_TIPO.get(d.tipo, tema.APAGADO))
        texto = indice.data(Qt.DisplayRole)
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        if opcion.state & QStyle.State_Selected:
            painter.fillRect(opcion.rect, QColor(tema.SELECCION))
        r = opcion.rect
        painter.fillRect(QRect(r.left(), r.top(), 4, r.height()), color)
        placa = QRectF(r.left() + 10, r.top() + 2, r.width() - 16, r.height() - 4)
        fondo = QColor(color)
        fondo.setAlpha(38)
        painter.setPen(Qt.NoPen)
        painter.setBrush(fondo)
        painter.drawRoundedRect(placa, 4, 4)
        icono = "audio" if texto == "Audio" else {"http": "archivo"}.get(d.tipo, d.tipo)
        painter.drawPixmap(int(placa.left()) + 6, int(placa.center().y()) - 7, iconos.pixmap(icono, color.name(), 15))
        painter.setPen(color)
        f = painter.font()
        f.setBold(True)
        f.setPointSizeF(8.5)
        painter.setFont(f)
        painter.drawText(placa.adjusted(27, 0, 0, 0), Qt.AlignVCenter | Qt.AlignLeft, texto)
        painter.restore()


def color_etiqueta(texto: str) -> QColor:
    """Siempre el mismo para la misma etiqueta."""
    return QColor.fromHsv(zlib.crc32(texto.lower().encode()) % 360, *((150, 215) if tema.OSCURO else (215, 135)))


class DelegadoEtiquetas(QStyledItemDelegate):
    def paint(self, painter: QPainter, opcion, indice):
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        if opcion.state & QStyle.State_Selected:
            painter.fillRect(opcion.rect, QColor(tema.SELECCION))
        painter.setClipRect(opcion.rect)
        f = painter.font()
        f.setPointSizeF(8)
        painter.setFont(f)
        x = opcion.rect.left() + 5
        for texto in indice.data(Qt.UserRole).etiquetas:
            ancho = painter.fontMetrics().horizontalAdvance(texto) + 14
            placa = QRectF(x, opcion.rect.top() + 3, ancho, opcion.rect.height() - 6)
            color = color_etiqueta(texto)
            fondo = QColor(color)
            fondo.setAlpha(45)
            painter.setPen(Qt.NoPen)
            painter.setBrush(fondo)
            painter.drawRoundedRect(placa, 8, 8)
            painter.setPen(color)
            painter.drawText(placa, Qt.AlignCenter, texto)
            x += ancho + 4
        painter.restore()


class DelegadoProgreso(QStyledItemDelegate):
    def paint(self, painter: QPainter, opcion, indice):
        fraccion = max(0.0, min(1.0, float(indice.data(Qt.DisplayRole) or 0)))
        estado = estado_visible(indice.data(Qt.UserRole))
        painter.save()
        if opcion.state & QStyle.State_Selected:
            painter.fillRect(opcion.rect, QColor(tema.SELECCION))
        caja = opcion.rect.adjusted(6, 4, -6, -4)
        painter.setPen(QPen(QColor(tema.BORDE)))
        painter.setBrush(QColor(tema.FONDO))
        painter.drawRect(caja)
        color = QColor(tema.BORDE if estado == "cola" else tema.COLOR_ESTADO.get(estado, tema.CIAN))
        if tema.OSCURO:
            color = color.darker(150)
        else:
            color.setAlpha(95)          # el porcentaje va en oscuro encima
        painter.fillRect(QRect(caja.left() + 1, caja.top() + 1, int((caja.width() - 1) * fraccion),
                               caja.height() - 1), color)
        painter.setPen(QColor(tema.FUERTE))
        f = painter.font()
        f.setFamily(tema.fuente_mono())
        f.setPointSizeF(8)
        painter.setFont(f)
        painter.drawText(caja, Qt.AlignCenter, f"{fraccion * 100:.1f}%")
        painter.restore()
