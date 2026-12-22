"""
Tiniebla Downloader - Tema «ulik interface» (el de MAGNETO)
===========================================================
Copiado del estilo de MAGNETO (magneto_core/theme_manager.py): fondo pizarra oscuro, tarjetas #1e222b,
acento cian, pestañas con la franja de color arriba, botones por variante (success / primary / danger /
purple) y las líneas laterales con resplandor de ui/bordes.py, que toman el color de la pestaña activa.
"""
from PySide6.QtGui import QColor, QFont, QFontDatabase, QPalette

from tdl.config import CARPETA_ASSETS

FONDO = "#14161a"        # canvas_bg
TARJETA = "#1e222b"      # card_bg
TARJETA2 = "#161b22"
BORDE = "#2e3442"
TEXTO = "#eeeeee"
TEXTO2 = "#e6edf3"
APAGADO = "#8892a0"
APAGADO2 = "#5c6370"
SELECCION = "#152636"

CIAN = "#00d2ff"
CIAN_LOGO = "#00bcd4"
CIAN_BORDE = "#00e5ff"
AZUL = "#3498db"
VERDE = "#22c55e"
AMBAR = "#f59e0b"
ROJO = "#ef4444"
ROJO2 = "#ff5555"
VIOLETA = "#a855f7"

# Color de cada pestaña (franja de arriba y líneas laterales), como los módulos de MAGNETO
COLOR_TIPO = {"http": "#3b82f6", "video": "#ec4899", "torrent": "#84cc16"}
COLOR_PESTANIA = {"descargas": CIAN, "grabber": VIOLETA, "organizar": "#14b8a6", "video": COLOR_TIPO["video"],
                  "torrents": COLOR_TIPO["torrent"], "conexion": AZUL, "programa": VERDE}

COLOR_ESTADO = {"cola": APAGADO, "bajando": CIAN, "pausada": AMBAR, "lista": VERDE, "error": ROJO2,
                "extrayendo": VIOLETA, "espera": AMBAR, "sembrando": COLOR_TIPO["torrent"]}


def _primera(familias: list[str], respaldo: str) -> str:
    instaladas = set(QFontDatabase.families())
    return next((f for f in familias if f in instaladas), respaldo)


def fuente_mono() -> str:
    return _primera(["JetBrains Mono", "Cascadia Mono", "Consolas"], "Courier New")


def fuente_titulo(tamanio: int = 14) -> QFont:
    f = QFont("Segoe UI", tamanio)
    f.setWeight(QFont.ExtraBold)
    f.setLetterSpacing(QFont.AbsoluteSpacing, 1.5)
    return f


def qcolor(hex_: str) -> QColor:
    return QColor(hex_)


def paleta() -> QPalette:
    p = QPalette()
    for rol, color in ((QPalette.Window, FONDO), (QPalette.WindowText, TEXTO), (QPalette.Base, TARJETA),
                       (QPalette.AlternateBase, "#1a1e26"), (QPalette.Text, TEXTO), (QPalette.Button, TARJETA),
                       (QPalette.ButtonText, TEXTO), (QPalette.Highlight, SELECCION),
                       (QPalette.HighlightedText, "#ffffff"), (QPalette.ToolTipBase, TARJETA2),
                       (QPalette.ToolTipText, TEXTO2), (QPalette.PlaceholderText, APAGADO2),
                       (QPalette.Link, CIAN), (QPalette.BrightText, ROJO2)):
        p.setColor(rol, QColor(color))
    for rol in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        p.setColor(QPalette.Disabled, rol, QColor("#666666"))
    return p


def _acentos_pestanias() -> str:
    """La pestaña activa toma el color de su sección (franja de 3 px arriba y fondo teñido)."""
    reglas = []
    for nombre, color in COLOR_PESTANIA.items():
        c = QColor(color)
        tinte = QColor(FONDO)
        tinte = QColor((tinte.red() * 4 + c.red()) // 5, (tinte.green() * 4 + c.green()) // 5,
                       (tinte.blue() * 4 + c.blue()) // 5).darker(140)
        reglas.append(
            f'QTabWidget#ribbon[tab_accent="{nombre}"] > QTabBar::tab:selected {{'
            f" background-color: {tinte.name()}; border: 1px solid rgba({c.red()},{c.green()},{c.blue()},0.45);"
            f" border-top: 3px solid {color}; border-bottom: none; }}")
    return "\n".join(reglas)


def hoja_de_estilos() -> str:
    assets = CARPETA_ASSETS.replace("\\", "/")
    mono = fuente_mono()
    return f"""
* {{ outline: none; }}
QWidget {{ font-family: 'Segoe UI'; font-size: 10pt; color: {TEXTO}; }}
QMainWindow, QDialog {{ background: {FONDO}; }}
QToolTip {{ background: {TARJETA2}; color: {TEXTO2}; border: 1px solid rgba(0, 229, 255, 0.45); padding: 4px 6px; }}

/* --- Cabecera con el logo --- */
QFrame#lineaCabecera {{ background-color: rgba(0, 0, 0, 0.45); border-top: 1px solid rgba(255, 255, 255, 0.08);
                        max-height: 2px; min-height: 2px; }}
QLabel#logoTexto {{ color: {CIAN_LOGO}; background: transparent; }}
QTabWidget#ribbon QToolButton {{ border: 1px solid transparent; border-radius: 4px; padding: 0px 2px;
    font-size: 8pt; color: {TEXTO2}; background: transparent; }}
QTabWidget#ribbon QToolButton:hover {{ background-color: rgba(255, 255, 255, 0.08);
    border: 1px solid rgba(255, 255, 255, 0.18); }}
QTabWidget#ribbon QToolButton:pressed {{ background-color: rgba(255, 255, 255, 0.15); }}
QTabWidget#ribbon QToolButton:checked {{ background-color: rgba(0, 229, 255, 0.14);
    border: 1px solid rgba(0, 229, 255, 0.45); color: #ffffff; }}
QTabWidget#ribbon QToolButton:disabled {{ color: #5c6370; }}
QWidget#grupoRibbon {{ border: none; border-right: 1px solid rgba(128, 128, 128, 0.28); background: transparent; }}
QLabel#rotuloGrupo {{ font-size: 6.5pt; font-weight: bold; color: #888888; background: transparent; }}
QLabel#campoRibbon {{ font-size: 8.5pt; color: {APAGADO}; background: transparent; }}
QTabWidget#ribbon QComboBox, QTabWidget#ribbon QSpinBox, QTabWidget#ribbon QDoubleSpinBox {{ padding: 0px 6px;
    font-size: 8.5pt; min-height: 19px; max-height: 19px; }}
QTabWidget#ribbon QCheckBox {{ font-size: 8.5pt; }}
QLabel#rotulo {{ color: #888888; font-size: 8.5pt; background: transparent; }}

/* --- Barra de estado --- */
QWidget#barraEstado {{ background: rgba(0, 0, 0, 0.2); border-top: 2px solid #222; }}
QWidget#barraEstado QLabel {{ background: transparent; border: none; color: {APAGADO}; font-size: 9pt; }}

/* --- Botones (variantes de MAGNETO) --- */
QPushButton {{ background-color: rgba(255, 255, 255, 0.06); border: 1px solid rgba(255, 255, 255, 0.14);
              border-radius: 4px; padding: 6px 14px; color: #e0e0e0; }}
QPushButton:hover {{ background-color: rgba(52, 152, 219, 0.25); border-color: {AZUL}; color: #ffffff; }}
QPushButton:pressed {{ background-color: rgba(255, 255, 255, 0.15); border-color: rgba(255, 255, 255, 0.28); }}
QPushButton[variant="success"] {{ background-color: #2ebd59; color: white; border: 1px solid #239b45; font-weight: bold; }}
QPushButton[variant="success"]:hover {{ background-color: #27ae60; }}
QPushButton[variant="danger"] {{ background-color: #e74c3c; color: white; border: 1px solid #c0392b; font-weight: bold; }}
QPushButton[variant="danger"]:hover {{ background-color: #c0392b; }}
QPushButton[variant="primary"] {{ background-color: {AZUL}; color: white; border: 1px solid #2980b9; font-weight: bold; }}
QPushButton[variant="primary"]:hover {{ background-color: #2980b9; }}
QPushButton[variant="purple"] {{ background-color: #8e44ad; color: white; border: 1px solid #7d3c98; font-weight: bold; }}
QPushButton[variant="purple"]:hover {{ background-color: #7d3c98; }}
QPushButton:disabled {{ background-color: rgba(255, 255, 255, 0.03); color: #666666; border: 1px solid #3a3a3a; }}

/* --- Pestañas estilo ribbon --- */
QTabWidget#ribbon::pane {{ border: none; border-top: 1px solid {BORDE}; background: {TARJETA2}; top: -1px; }}
QTabWidget#ribbon > QTabBar::tab {{ height: 24px; padding: 0px 16px; font-size: 9pt; font-weight: bold;
    color: {APAGADO}; background-color: transparent; border: 1px solid transparent;
    border-top: 3px solid transparent; margin-right: 3px; border-top-left-radius: 4px; border-top-right-radius: 4px; }}
QTabWidget#ribbon > QTabBar::tab:hover:!selected {{ color: #ffffff; background-color: rgba(255, 255, 255, 0.08); }}
{_acentos_pestanias()}

/* --- Tablas y listados --- */
QTableView, QTreeView, QListView {{ background: {TARJETA}; alternate-background-color: #1a1e26; border: 1px solid {BORDE};
    border-radius: 4px; gridline-color: #333; selection-background-color: {SELECCION}; selection-color: #ffffff; }}
QTableView::item:selected, QTreeView::item:selected {{ background: {SELECCION}; color: #ffffff; }}
QTableView::item, QTreeView::item {{ padding: 1px 3px; }}
QHeaderView::section {{ background: {TARJETA2}; color: {APAGADO}; border: none; border-bottom: 1px solid {BORDE};
    border-right: 1px solid {BORDE}; padding: 4px 6px; font-weight: bold; font-size: 8.5pt; }}
QTableCornerButton::section {{ background: {TARJETA2}; border: none; }}
QTextBrowser, QPlainTextEdit, QTextEdit {{ background: {TARJETA}; border: 1px solid {BORDE}; border-radius: 4px; }}

/* --- Campos --- */
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {{ background-color: rgba(255, 255, 255, 0.06); border: 1px solid rgba(255, 255, 255, 0.14);
    border-radius: 4px; padding: 5px 8px; color: {TEXTO2}; }}
QLineEdit:hover, QSpinBox:hover, QComboBox:hover {{ border: 1px solid rgba(0, 229, 255, 0.35); }}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus, QPlainTextEdit:focus {{ background-color: rgba(0, 0, 0, 0.35);
    border: 1px solid {CIAN_BORDE}; }}
QComboBox QAbstractItemView {{ background-color: {TARJETA2}; color: {TEXTO2}; border: 1px solid rgba(0, 229, 255, 0.45);
    selection-background-color: rgba(0, 229, 255, 0.18); }}
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {{ width: 16px; border: none; background: transparent; }}
QAbstractSpinBox::up-button:hover, QAbstractSpinBox::down-button:hover {{ background: rgba(0, 229, 255, 0.18); }}
QAbstractSpinBox::up-arrow {{ image: url("{assets}/flecha_arriba.svg"); width: 8px; height: 8px; }}
QAbstractSpinBox::down-arrow {{ image: url("{assets}/flecha_abajo.svg"); width: 8px; height: 8px; }}
QCheckBox {{ spacing: 8px; background: transparent; }}
QCheckBox::indicator {{ width: 15px; height: 15px; border: 1px solid rgba(255, 255, 255, 0.25); border-radius: 3px;
    background: rgba(255, 255, 255, 0.06); }}
QCheckBox::indicator:checked {{ background: {CIAN_LOGO}; border-color: {CIAN_BORDE}; }}
QGroupBox {{ background-color: rgba(255, 255, 255, 0.05); border: 1px solid rgba(255, 255, 255, 0.1);
    border-radius: 10px; margin-top: 16px; padding: 12px 10px 8px 10px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 12px; padding: 0 6px; color: {AZUL}; font-weight: bold; }}

QProgressBar {{ background: rgba(0, 0, 0, 0.3); border: 1px solid {BORDE}; border-radius: 4px; height: 14px;
    text-align: center; color: #ffffff; font-size: 8pt; }}
QProgressBar::chunk {{ background: {CIAN_LOGO}; border-radius: 3px; }}

QMenu {{ background: {TARJETA2}; border: 1px solid rgba(0, 229, 255, 0.45); padding: 4px; }}
QMenu::item {{ padding: 6px 22px; border-radius: 3px; }}
QMenu::item:selected {{ background-color: rgba(0, 229, 255, 0.18); color: #ffffff; }}
QMenu::separator {{ height: 1px; background: {BORDE}; margin: 4px 8px; }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
QScrollBar::handle:vertical {{ background: rgba(255, 255, 255, 0.14); min-height: 30px; border-radius: 4px; }}
QScrollBar::handle:vertical:hover {{ background: rgba(0, 229, 255, 0.45); }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 0; }}
QScrollBar::handle:horizontal {{ background: rgba(255, 255, 255, 0.14); min-width: 30px; border-radius: 4px; }}
QScrollBar::handle:horizontal:hover {{ background: rgba(0, 229, 255, 0.45); }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
QSplitter::handle {{ background: transparent; }}
QSplitter::handle:hover {{ background: rgba(0, 229, 255, 0.35); }}
QTreeWidget#panelFiltros {{ font-size: 9pt; }}
QTreeWidget#panelFiltros::item {{ padding: 0px 4px; border: none; }}
QTreeWidget#panelFiltros::item:hover {{ background: rgba(255, 255, 255, 0.07); }}
QStackedWidget#panelDetalles {{ background: {TARJETA}; border: 1px solid {BORDE}; border-radius: 4px; }}
QStackedWidget#panelDetalles QScrollArea, QStackedWidget#panelDetalles QScrollArea > QWidget > QWidget {{
    background: transparent; }}
QStackedWidget#panelDetalles QLabel {{ background: transparent; font-size: 9pt; }}
QTabWidget#solapasDetalle::pane {{ border: none; border-top: 1px solid {BORDE}; }}
QTabWidget#solapasDetalle QTabBar::tab {{ background: transparent; color: {APAGADO}; border: none; padding: 4px 16px;
    font-size: 9pt; font-weight: bold; border-bottom: 2px solid transparent; }}
QTabWidget#solapasDetalle QTabBar::tab:selected {{ color: #ffffff; border-bottom: 2px solid {CIAN}; }}
QTabWidget#solapasDetalle QTreeView {{ border: none; }}
QLabel#mono {{ font-family: '{mono}'; }}
"""
