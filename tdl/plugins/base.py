"""
Tiniebla Downloader - Contrato de los plugins de servidores
===========================================================
Un plugin sabe hablar con un tipo de servidor (MediaFire, MEGA, FTP, un índice de Apache…). Hace dos cosas:

- `revisar(url, s)`: qué hay detrás del link. Devuelve uno o varios `Enlace` (una carpeta da muchos).
- `resolver(url, s)`: el `Directo` real para bajar. Se llama cada vez que arranca o se reanuda la descarga, y de
  nuevo si el link directo venció, así que nunca hay que guardar el link directo.

Un protocolo que no es HTTP pone `propio = True` y hace su propia descarga en `bajar(d, gestor, parar)`.
La guía para escribir uno está en docs/plugins.md.
"""
import re
import threading
from dataclasses import dataclass, field
from typing import Callable


class LinkCaido(Exception):
    """El archivo no está, el link es inválido o es privado. No sirve reintentar."""


class EsperarServidor(Exception):
    """El servidor pide esperar (límite de tráfico, demasiadas conexiones). Se reintenta en `segundos`."""

    def __init__(self, mensaje: str, segundos: float = 60):
        super().__init__(mensaje)
        self.segundos = segundos


@dataclass
class Enlace:
    url: str
    nombre: str = ""
    tamanio: int = 0
    tipo: str = "http"            # «http» o «video»
    estado: str = "revisando"     # «revisando», «ok», «caido»
    detalle: str = ""
    paquete: str = ""
    plugin: str = ""              # nombre del plugin que lo baja ("" = HTTP directo o yt-dlp)
    extra: dict = field(default_factory=dict)


# descifrar(desde) → función que descifra los bytes en orden, empezando en esa posición del archivo
Descifrar = Callable[[int], Callable[[bytes], bytes]]


@dataclass
class Directo:
    url: str
    nombre: str = ""
    tamanio: int = 0
    cabeceras: dict = field(default_factory=dict)   # Referer, Authorization, Cookie…
    max_conexiones: int = 0                         # 0 = las que diga el ajuste
    descifrar: Descifrar | None = None              # para servidores que guardan cifrado (MEGA)


class Plugin:
    nombre: str = ""                  # corto y único: se guarda en descargas.json
    titulo: str = ""                  # para mostrar: «Google Drive»
    patrones: tuple[str, ...] = ()    # expresiones regulares (sin distinguir mayúsculas) contra la url entera
    prioridad: int = 100              # más alto se prueba antes; los genéricos usan 10
    propio: bool = False              # True: baja con `bajar` y no con el motor HTTP

    def coincide(self, url: str) -> bool:
        return any(re.match(p, url, re.I) for p in self.patrones)

    def revisar(self, url: str, s) -> list[Enlace]:
        """Puede lanzar LinkCaido o EsperarServidor. `s` es una requests.Session de tdl.red.sesion()."""
        raise NotImplementedError

    def resolver(self, url: str, s) -> Directo:
        raise NotImplementedError

    def bajar(self, d, gestor, parar: threading.Event) -> None:
        """Solo si `propio`. Escribe en d.ruta_parcial, actualiza d.bajado y d.tamanio, respeta `parar` y
        gestor.frenar(d, bytes), y retoma si d.ruta_parcial ya existe. El motor renombra al terminar."""
        raise NotImplementedError
