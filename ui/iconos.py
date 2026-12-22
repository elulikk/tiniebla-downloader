"""Tiniebla Downloader - Íconos de línea, dibujados acá (SVG de 24×24) y teñidos con el color que se pida."""
from functools import lru_cache

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from ui import tema

_TRAZOS = {
    "agregar": '<path d="M12 5v14M5 12h14"/>',
    "pegar": '<rect x="5" y="4" width="14" height="17" rx="2"/><path d="M9 4V2.8h6V4M9 10h6M9 14h6"/>',
    "iniciar": '<path d="M7 4.5v15l12-7.5z"/>',
    "iniciar_todo": '<path d="M4 5v14l8-7zM12 5v14l8-7z"/>',
    "pausar": '<path d="M8 5v14M16 5v14"/>',
    "pausar_todo": '<circle cx="12" cy="12" r="9"/><path d="M10 9v6M14 9v6"/>',
    "reintentar": '<path d="M19.5 12a7.5 7.5 0 1 1-2.2-5.3M19.5 3.5v4h-4"/>',
    "quitar": '<path d="M5 7h14M10 7V4h4v3M7 7l1 13h8l1-13M10.5 11v5M13.5 11v5"/>',
    "limpiar": '<path d="M4 6h10M4 12h7M4 18h6M14 16l2.5 2.5L21 14"/>',
    "carpeta": '<path d="M3 6h6l2 2.5h10V19H3z"/>',
    "todo": '<path d="M4 6h16M4 12h16M4 18h16"/>',
    "archivo": '<path d="M6 3h8l4 4v14H6zM14 3v4h4"/>',
    "video": '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M10 9v6l5-3z"/>',
    "torrent": '<circle cx="12" cy="5" r="2.2"/><circle cx="5" cy="18" r="2.2"/><circle cx="19" cy="18" r="2.2"/>'
               '<path d="M11 7l-5 9M13 7l5 9M7.2 18h9.6"/>',
    "audio": '<path d="M9 18V5l11-2v13"/><circle cx="6.5" cy="18" r="2.5"/><circle cx="17.5" cy="16" r="2.5"/>',
    "formato": '<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>',
    "buscar": '<circle cx="10.5" cy="10.5" r="6.5"/><path d="M15.5 15.5L21 21"/>',
    "marcar": '<path d="M4 12l5 5L20 6"/>',
    "caidos": '<path d="M9 15l6-6M8 11l-2.5 2.5a3.5 3.5 0 0 0 5 5L13 16M16 13l2.500-2.500a3.500 3.500 0 0 0-5-5L11 8"/>'
              '<path d="M3 3l18 18"/>',
    "vaciar": '<path d="M6 6l12 12M18 6L6 18"/>',
    "portapapeles": '<path d="M2.500 12s3.500-6 9.500-6 9.500 6 9.500 6-3.500 6-9.500 6-9.500-6-9.500-6z"/><circle cx="12" cy="12" r="2.5"/>',
    "subir": '<path d="M12 20V6M6 11l6-6 6 6"/>',
    "frenar": '<rect x="6" y="6" width="12" height="12"/>',
    "ajustes": '<circle cx="12" cy="12" r="3"/><path d="M12 3v3M12 18v3M3 12h3M18 12h3M5.600 5.600l2.100 2.100M16.300 '
               '16.300l2.100 2.100M5.600 18.400l2.100-2.100M16.300 7.700l2.100-2.100"/>',
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.500v.5"/>',
    "actualizar": '<path d="M12 3v11M7 10l5 5 5-5M4 20h16"/>',
    "alta": '<path d="M6 13l6-6 6 6M6 19l6-6 6 6"/>',
    "normal": '<path d="M5 9h14M5 15h14"/>',
    "baja": '<path d="M6 5l6 6 6-6M6 11l6 6 6-6"/>',
    "limite": '<path d="M4 17a8.5 8.5 0 1 1 16 0M12 15l4-6"/><circle cx="12" cy="15.500" r="1.500"/>',
    "secuencial": '<path d="M4 7h4v4H4zM10 7h4v4h-4zM16 7h4v4h-4zM4 17h15M16 14l3 3-3 3"/>',
    "etiqueta": '<path d="M3 11V4h7l10.500 10.500-7 7z"/><circle cx="7.500" cy="8" r="1"/>',
    "ver": '<rect x="3" y="4" width="18" height="13" rx="2"/><path d="M10 8v5l4-2.500zM8 21h8"/>',
    "sonido": '<path d="M4 9v6h4l5 4V5L8 9zM16.500 9a4 4 0 0 1 0 6M19 6.500a8 8 0 0 1 0 11"/>',
    "mudo": '<path d="M4 9v6h4l5 4V5L8 9zM16.500 9.500l5 5M21.500 9.500l-5 5"/>',
    "completa": '<path d="M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5"/>',
    "ventana": '<path d="M9 4v5H4M20 9h-5V4M15 20v-5h5M4 15h5v5"/>',
    "plugin": '<path d="M9 3v5M15 3v5M6 8h12v4a6 6 0 0 1-12 0zM12 18v3"/>',
}


@lru_cache(maxsize=256)
def pixmap(nombre: str, color: str, lado: int = 28) -> QPixmap:
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" '
           f'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">{_TRAZOS[nombre]}</svg>')
    p = QPixmap(lado * 2, lado * 2)
    p.fill(Qt.transparent)
    pintor = QPainter(p)
    QSvgRenderer(QByteArray(svg.encode())).render(pintor)
    pintor.end()
    p.setDevicePixelRatio(2)
    return p


def icono(nombre: str, color: str) -> QIcon:
    i = QIcon(pixmap(nombre, color))
    i.addPixmap(pixmap(nombre, tema.DESHABILITADO), QIcon.Disabled)
    return i
