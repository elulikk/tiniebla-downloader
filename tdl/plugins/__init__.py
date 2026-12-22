"""
Tiniebla Downloader - Registro de plugins
=========================================
Carga los módulos de esta carpeta y los .py que la persona ponga en «plugins», dentro de la carpeta de datos.
Un plugin roto se saltea y queda en `errores`; nunca impide que el programa abra.
"""
import importlib
import importlib.util
import os
import pkgutil
import threading

from tdl.config import carpeta_datos
from tdl.plugins.base import Plugin

errores: dict[str, str] = {}
_plugins: list[Plugin] | None = None
_candado = threading.Lock()


def carpeta_propios() -> str:
    return os.path.join(carpeta_datos(), "plugins")


def _de_modulo(modulo) -> list[Plugin]:
    return [c() for c in vars(modulo).values()
            if isinstance(c, type) and issubclass(c, Plugin) and c.nombre and c.__module__ == modulo.__name__]


def _cargar() -> list[Plugin]:
    encontrados: dict[str, Plugin] = {}
    for info in pkgutil.iter_modules(__path__):
        if info.name == "base":
            continue
        try:
            for p in _de_modulo(importlib.import_module(f"{__name__}.{info.name}")):
                encontrados[p.nombre] = p
        except Exception as e:
            errores[info.name] = f"{e.__class__.__name__}: {e}"
    propios = carpeta_propios()
    if os.path.isdir(propios):
        for archivo in sorted(os.listdir(propios)):
            if not archivo.endswith(".py") or archivo.startswith("_"):
                continue
            try:
                spec = importlib.util.spec_from_file_location(f"tdl_propio_{archivo[:-3]}",
                                                              os.path.join(propios, archivo))
                modulo = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(modulo)
                for p in _de_modulo(modulo):      # uno propio reemplaza al incluido con el mismo nombre
                    encontrados[p.nombre] = p
            except Exception as e:
                errores[archivo] = f"{e.__class__.__name__}: {e}"
    return sorted(encontrados.values(), key=lambda p: -p.prioridad)


def todos() -> list[Plugin]:
    global _plugins
    with _candado:
        if _plugins is None:
            _plugins = _cargar()
        return _plugins


def para(url: str) -> Plugin | None:
    """El plugin que reconoce el link, o None (HTTP directo o yt-dlp)."""
    return next((p for p in todos() if p.coincide(url)), None)


def por_nombre(nombre: str) -> Plugin | None:
    return next((p for p in todos() if p.nombre == nombre), None)
