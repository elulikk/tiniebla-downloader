"""
Tiniebla Downloader - Configuración
===================================
Versión, rutas y ajustes de la persona (se guardan en ajustes.json dentro de la carpeta de datos).
La carpeta de datos se puede cambiar con la variable TDL_DATA_DIR (la usan las pruebas).
"""
import json
import os
from dataclasses import asdict, dataclass, field, fields

APP_NOMBRE = "Tiniebla Downloader"
APP_VERSION = "0.4.1"
ESTUDIO = "Tiniebla Studio"
UBICACION = "San Martín de los Andes, Argentina"

RAIZ_PROYECTO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CARPETA_ASSETS = os.path.join(RAIZ_PROYECTO, "assets")
ICONO = os.path.join(CARPETA_ASSETS, "icono.ico")


def sumar_herramientas(raiz: str = RAIZ_PROYECTO) -> None:
    """La copia instalada trae ffmpeg, ffprobe y qjs en `herramientas`, al lado del código: van primeros en el PATH."""
    carpeta = os.path.join(os.path.dirname(os.path.abspath(raiz)), "herramientas")
    if os.path.isdir(carpeta):
        os.environ["PATH"] = carpeta + os.pathsep + os.environ.get("PATH", "")


def carpeta_datos() -> str:
    base = os.environ.get("TDL_DATA_DIR") or os.path.join(
        os.environ.get("APPDATA") or os.path.expanduser("~"), APP_NOMBRE)
    os.makedirs(base, exist_ok=True)
    return base


def carpeta_descargas_por_defecto() -> str:
    return os.path.join(os.path.expanduser("~"), "Downloads", "Tiniebla")


@dataclass
class Ajustes:
    carpeta_descargas: str = ""
    simultaneas: int = 3              # descargas a la vez
    segmentos: int = 4                # conexiones por archivo (si el servidor lo permite)
    limite_kbs: int = 0               # 0 = sin límite (total, para todas las descargas)
    auto_extraer: bool = True
    borrar_tras_extraer: bool = False
    vigilar_portapapeles: bool = True
    # Videos (valores en tdl/videos.py)
    video_modo: str = "video"         # «video» o «audio»
    video_altura: int = 0             # 0 = la mejor
    video_codec: str = "auto"
    audio_codec: str = "auto"
    video_contenedor: str = "auto"
    video_convertir: bool = False     # si el sitio no tiene ese códec, convertir con ffmpeg
    cookies_navegador: str = ""
    cookies_archivo: str = ""
    # Torrents
    torrents_simultaneos: int = 3
    torrent_subida_kbs: int = 0       # 0 = sin límite
    torrent_ratio: float = 1.0        # hasta cuánto compartir al terminar; 0 = no sembrar
    torrent_siembra_min: int = 0      # cortar después de tantos minutos; 0 = sin límite
    torrent_inactivo_min: int = 0     # cortar si nadie pide nada por tantos minutos; 0 = sin límite
    torrent_puerto: int = 6881
    cerrar_a_bandeja: bool = True     # la X esconde la ventana y las descargas siguen
    abrir_en_bandeja: bool = False
    aviso_bandeja: bool = False       # ya se explicó que sigue en la bandeja
    buscar_actualizaciones: bool = True
    tema: str = "sistema"             # sistema, oscuro o claro
    # Cómo quedó la ventana (lo escribe la interfaz)
    ventana_maximizada: bool = True
    columnas: dict = field(default_factory=dict)      # por lista: anchos, ocultas y si llenaban todo el ancho
    paneles: dict = field(default_factory=dict)       # tamaño y visibilidad de filtros y detalles
    volumen_reproductor: int = 70                     # de 0 a 100; arranca siempre silenciado

    def __post_init__(self):
        if not self.carpeta_descargas:
            self.carpeta_descargas = carpeta_descargas_por_defecto()

    @staticmethod
    def ruta() -> str:
        return os.path.join(carpeta_datos(), "ajustes.json")

    @classmethod
    def cargar(cls) -> "Ajustes":
        try:
            with open(cls.ruta(), encoding="utf-8") as f:
                datos = json.load(f)
        except (OSError, ValueError):
            return cls()
        viejo = datos.pop("calidad_video", None)       # v0.1.0
        if viejo == "audio":
            datos.update(video_modo="audio", audio_codec="mp3")
        elif viejo in ("1080", "720"):
            datos["video_altura"] = int(viejo)
        validos = {c.name for c in fields(cls)}
        return cls(**{k: v for k, v in datos.items() if k in validos})

    def guardar(self) -> None:
        temporal = self.ruta() + ".tmp"
        with open(temporal, "w", encoding="utf-8") as f:
            json.dump(asdict(self), f, ensure_ascii=False, indent=2)
        os.replace(temporal, self.ruta())
