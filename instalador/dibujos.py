"""
Imágenes del instalador (NSIS pide BMP): el panel del costado y la cabecera. Las pide armar.py, que lo corre
con el Python recién armado. Salen una por cada escala de Windows (100, 125, 150 y 200 %), así no se estiran.

    python dibujos.py <carpeta de salida> <carpeta assets> <versión>
"""
import sys
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QGuiApplication, QImage, QLinearGradient, QPainter
from PySide6.QtSvg import QSvgRenderer

salida, assets, version = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
app = QGuiApplication(sys.argv[:1])

# Los colores de ui/tema.py
FONDO, TARJETA, BORDE = "#14161a", "#1e222b", "#2e3442"
TEXTO, APAGADO, CIAN = "#eeeeee", "#8892a0", "#00d2ff"

icono = QImage(str(assets / "icono.png"))
logo = QSvgRenderer(str(assets / "marca-logo.svg"))
assert not icono.isNull() and logo.isValid()

# Lo que miden, en píxeles, los huecos de MUI con Segoe UI 9 en cada escala
ESCALAS = {100: ((191, 362), (150, 57)), 125: ((246, 459), (188, 71)),
           150: ((273, 556), (225, 86)), 200: ((383, 724), (300, 114))}


def lienzo(medida, base, pinta, nombre: str) -> None:
    img = QImage(*medida, QImage.Format.Format_RGB888)
    p = QPainter(img)
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing
                     | QPainter.RenderHint.SmoothPixmapTransform)
    # El dibujo se piensa en una medida base y se ajusta al hueco sin deformar el logo
    k = min(medida[0] / base[0], medida[1] / base[1])
    ancho, alto = medida[0] / k, medida[1] / k
    p.scale(k, k)
    pinta(p, ancho, alto, k)
    p.end()
    img.save(str(salida / nombre), "BMP")


def letra(px: int, peso=QFont.Weight.Normal, espaciado: float = 0) -> QFont:
    f = QFont("Segoe UI")
    f.setPixelSize(px)
    f.setWeight(peso)
    f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, espaciado)
    return f


def texto(p, y, alto, ancho, que, color, fuente) -> None:
    p.setPen(QColor(color))
    p.setFont(fuente)
    p.drawText(QRectF(0, y, ancho, alto), Qt.AlignmentFlag.AlignCenter, que)


def marca(p, x, y, ancho) -> None:
    """El logo de Tiniebla Studio (pensado para fondo oscuro)."""
    medida = logo.viewBoxF()
    alto = ancho * medida.height() / medida.width()
    logo.render(p, QRectF(x, y, ancho, alto))


def panel(p, w, h, k):
    fondo = QLinearGradient(0, 0, 0, h)
    fondo.setColorAt(0, QColor(TARJETA))
    fondo.setColorAt(0.65, QColor(FONDO))
    p.fillRect(QRectF(0, 0, w, h), fondo)
    p.fillRect(QRectF(w - 2, 0, 2, h), QColor(CIAN))
    centro = w - 2
    reducido = icono.scaledToWidth(round(96 * k), Qt.TransformationMode.SmoothTransformation)
    p.drawImage(QRectF((centro - 96) / 2, 24, 96, 96), reducido)
    texto(p, 132, 24, centro, "TINIEBLA", TEXTO, letra(20, QFont.Weight.ExtraBold, 2))
    texto(p, 156, 22, centro, "DOWNLOADER", CIAN, letra(15, QFont.Weight.ExtraBold, 2.5))
    texto(p, 182, 16, centro, f"versión {version}", APAGADO, letra(11))
    p.fillRect(QRectF(24, h - 100, centro - 48, 1), QColor(BORDE))
    marca(p, 11, h - 86, centro - 22)
    texto(p, h - 34, 13, centro, "San Martín de los Andes,", APAGADO, letra(10))
    texto(p, h - 21, 13, centro, "Argentina", APAGADO, letra(10))


def cabeza(p, w, h, k):
    p.fillRect(QRectF(0, 0, w, h), QColor(FONDO))
    medida = logo.viewBoxF()
    ancho = min(128, (h - 16) * medida.width() / medida.height())
    marca(p, w - 76 - ancho / 2, (h - ancho * medida.height() / medida.width()) / 2, ancho)


for escala, (del_panel, de_la_cabeza) in ESCALAS.items():
    lienzo(del_panel, (164, 314), panel, f"panel-{escala}.bmp")
    lienzo(de_la_cabeza, (150, 57), cabeza, f"cabeza-{escala}.bmp")
