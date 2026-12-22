"""Tiniebla Downloader - Los favicons para las listas: los busca en segundo plano y avisa cuando llega uno."""
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QObject, QRect, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPixmap

from tdl import favicon
from ui import tema

LADO = 16


def _con_fondo(p: QPixmap) -> QPixmap:
    """A un ícono que no se vería contra el fondo (GitHub, casi negro, en el tema oscuro) le pone una placa."""
    imagen = p.toImage()
    luz = peso = 0
    for y in range(imagen.height()):
        for x in range(imagen.width()):
            c = imagen.pixelColor(x, y)
            luz += c.lightness() * c.alpha()
            peso += c.alpha()
    if not peso or (luz / peso > 60 if tema.OSCURO else luz / peso < 225):
        return p
    placa = QPixmap(LADO * 2, LADO * 2)
    placa.fill(Qt.transparent)
    placa.setDevicePixelRatio(2)
    pintor = QPainter(placa)
    pintor.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
    pintor.setPen(Qt.NoPen)
    pintor.setBrush(QColor("#e6edf3" if tema.OSCURO else "#3a4452"))
    pintor.drawRoundedRect(0, 0, LADO, LADO, 3, 3)
    pintor.drawPixmap(QRect(1, 1, LADO - 2, LADO - 2), p)
    pintor.end()
    return placa


class Favicones(QObject):
    llego = Signal(str)
    _bytes = Signal(str, bytes)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._listos: dict[str, QPixmap | None] = {}      # None: pedido, o el sitio no tiene
        self._pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="tdl-favicon")
        self._bytes.connect(self._recibir)

    def de(self, url: str) -> QPixmap | None:
        """El ícono si ya está; si no, lo pide y devuelve None."""
        servidor = favicon.sitio(url)
        if servidor and servidor not in self._listos:
            self._listos[servidor] = None
            try:
                self._pool.submit(self._pedir, servidor)
            except RuntimeError:        # se está cerrando el programa
                pass
        return self._listos.get(servidor)

    def _pedir(self, servidor: str):
        datos = favicon.obtener(servidor)
        try:
            self._bytes.emit(servidor, datos)
        except RuntimeError:
            pass

    def _recibir(self, servidor: str, datos: bytes):
        p = QPixmap()
        if datos and p.loadFromData(datos):
            p = p.scaled(LADO * 2, LADO * 2, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            p.setDevicePixelRatio(2)
            self._listos[servidor] = _con_fondo(p)
            self.llego.emit(servidor)

    def olvidar(self):
        """Cambió el tema: se arman de nuevo, desde las copias guardadas."""
        self._listos.clear()

    def cerrar(self):
        self._pool.shutdown(wait=False, cancel_futures=True)
