"""
Tiniebla Downloader - Red
=========================
Lo común a todas las descargas HTTP: la sesión, el sondeo de un link (nombre, tamaño, si acepta rangos)
y el limitador de velocidad compartido.
"""
import os
import re
import threading
import time
from dataclasses import dataclass
from urllib.parse import unquote, urlparse

import requests

from tdl.config import APP_NOMBRE, APP_VERSION

AGENTE = (f"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
          f"Chrome/131.0 Safari/537.36 {APP_NOMBRE.replace(' ', '')}/{APP_VERSION}")
TIEMPO_CONEXION = 15
TIEMPO_LECTURA = 30
_PROHIBIDOS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVADOS = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


def sesion() -> requests.Session:
    s = requests.Session()
    s.headers.update({"User-Agent": AGENTE, "Accept": "*/*", "Accept-Encoding": "identity"})
    return s


def nombre_seguro(nombre: str, respaldo: str = "descarga") -> str:
    """Un nombre de archivo que Windows acepte."""
    nombre = _PROHIBIDOS.sub("_", (nombre or "").strip()).strip(" .")
    if not nombre:
        nombre = respaldo
    base, ext = os.path.splitext(nombre)
    if base.upper() in _RESERVADOS:
        nombre = f"_{nombre}"
    if len(nombre) > 180:
        nombre = base[: 180 - len(ext)] + ext
    return nombre


def nombre_libre(carpeta: str, nombre: str, ocupados: set | None = None) -> str:
    """`nombre`, o «nombre (1).ext», … si ya hay un archivo así en la carpeta (u ocupado por otra descarga)."""
    ocupados = ocupados or set()
    base, ext = os.path.splitext(nombre)
    candidato, n = nombre, 1
    while (os.path.exists(os.path.join(carpeta, candidato)) or candidato.lower() in ocupados
           or os.path.exists(os.path.join(carpeta, candidato + ".tdpart"))):
        candidato = f"{base} ({n}){ext}"
        n += 1
    return candidato


def nombre_desde_url(url: str) -> str:
    ruta = unquote(urlparse(url).path or "")
    return os.path.basename(ruta.rstrip("/"))


def nombre_desde_cabecera(valor: str) -> str:
    """El nombre de archivo de un Content-Disposition (filename* tiene prioridad)."""
    if not valor:
        return ""
    m = re.search(r"filename\*\s*=\s*([^']*)'[^']*'([^;]+)", valor, re.I)
    if m:
        try:
            return unquote(m.group(2).strip().strip('"'), encoding=m.group(1) or "utf-8")
        except LookupError:
            return unquote(m.group(2).strip().strip('"'))
    m = re.search(r'filename\s*=\s*"([^"]+)"', valor, re.I) or re.search(r"filename\s*=\s*([^;]+)", valor, re.I)
    if not m:
        return ""
    texto = m.group(1).strip()
    try:   # muchos servidores mandan UTF-8 crudo que requests lee como latin-1
        texto = texto.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        pass
    return texto


@dataclass
class Sondeo:
    url_final: str
    nombre: str
    tamanio: int          # 0 = desconocido
    acepta_rangos: bool
    tipo_contenido: str


class LinkCaido(Exception):
    """El servidor respondió que el archivo no está (404, 410, …) o no se pudo conectar."""


def sondear(url: str, s: requests.Session | None = None) -> Sondeo:
    """Pide el archivo con «Range: bytes=0-» y mira solo las cabeceras."""
    propia = s is None
    s = s or sesion()
    try:
        r = s.get(url, headers={"Range": "bytes=0-"}, stream=True, allow_redirects=True,
                  timeout=(TIEMPO_CONEXION, TIEMPO_LECTURA))
    except requests.RequestException as e:
        raise LinkCaido(f"No se pudo conectar: {e.__class__.__name__}") from e
    try:
        if r.status_code >= 400:
            raise LinkCaido(f"El servidor respondió {r.status_code}")
        tamanio = 0
        rango = r.headers.get("Content-Range", "")
        m = re.search(r"/(\d+)\s*$", rango)
        if r.status_code == 206 and m:
            tamanio = int(m.group(1))
        elif r.headers.get("Content-Length", "").isdigit():
            tamanio = int(r.headers["Content-Length"])
        acepta = r.status_code == 206 or r.headers.get("Accept-Ranges", "").lower() == "bytes"
        nombre = nombre_desde_cabecera(r.headers.get("Content-Disposition", "")) or nombre_desde_url(r.url) \
            or nombre_desde_url(url)
        return Sondeo(r.url, nombre_seguro(nombre), tamanio, acepta and tamanio > 0,
                      r.headers.get("Content-Type", "").split(";")[0].strip().lower())
    finally:
        r.close()
        if propia:
            s.close()


class Limitador:
    """Balde de fichas compartido por todas las descargas. `kbs` = 0 → sin límite."""

    def __init__(self, kbs: int = 0):
        self.kbs = kbs
        self._candado = threading.Lock()
        self._disponible = 0.0
        self._ultimo = time.monotonic()

    def consumir(self, cantidad: int) -> None:
        if self.kbs <= 0:
            return
        ritmo = self.kbs * 1024.0
        with self._candado:
            ahora = time.monotonic()
            self._disponible = min(ritmo, self._disponible + (ahora - self._ultimo) * ritmo)
            self._ultimo = ahora
            self._disponible -= cantidad
            espera = -self._disponible / ritmo if self._disponible < 0 else 0.0
        if espera > 0:
            time.sleep(min(espera, 2.0))
