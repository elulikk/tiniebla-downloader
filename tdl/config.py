"""
Tiniebla Downloader - Configuración
===================================
Versión, rutas y ajustes de la persona (se guardan en ajustes.json dentro de la carpeta de datos).
La carpeta de datos se puede cambiar con la variable TDL_DATA_DIR (la usan las pruebas).
"""
import json
import os
from dataclasses import asdict, dataclass, fields

APP_NOMBRE = "Tiniebla Downloader"
APP_VERSION = "0.1.0"
ESTUDIO = "Tiniebla Studio"
UBICACION = "San Martín de los Andes, Argentina"

RAIZ_PROYECTO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CARPETA_ASSETS = os.path.join(RAIZ_PROYECTO, "assets")
ICONO = os.path.join(CARPETA_ASSETS, "icono.ico")


def carpeta_datos() -> str:
    base = os.environ.get("TDL_DATA_DIR") or os.path.join(
        os.environ.get("APPDATA") or os.path.expanduser("~"), APP_NOMBRE)
    os.makedirs(base, exist_ok=True)
    return base


def carpeta_descargas_por_defecto() -> str:
    return os.path.join(os.path.expanduser("~"), "Downloads", "Tiniebla")


CALIDADES_VIDEO = {
    "mejor": "La mejor disponible",
    "1080": "Hasta 1080p",
    "720": "Hasta 720p",
    "audio": "Solo audio (MP3)",
}


@dataclass
class Ajustes:
    carpeta_descargas: str = ""
    simultaneas: int = 3              # descargas a la vez
    segmentos: int = 4                # conexiones por archivo (si el servidor lo permite)
    limite_kbs: int = 0               # 0 = sin límite (total, para todas las descargas)
    auto_extraer: bool = True
    borrar_tras_extraer: bool = False
    vigilar_portapapeles: bool = True
    calidad_video: str = "mejor"
    buscar_actualizaciones: bool = True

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
        validos = {c.name for c in fields(cls)}
        return cls(**{k: v for k, v in datos.items() if k in validos})

    def guardar(self) -> None:
        temporal = self.ruta() + ".tmp"
        with open(temporal, "w", encoding="utf-8") as f:
            json.dump(asdict(self), f, ensure_ascii=False, indent=2)
        os.replace(temporal, self.ruta())
