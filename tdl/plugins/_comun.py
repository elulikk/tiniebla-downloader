"""
Lo que comparten los plugins incluidos (no define ningún plugin).
"""
import re
from dataclasses import dataclass

from tdl import red
from tdl.plugins.base import EsperarServidor, LinkCaido

TIEMPO = (red.TIEMPO_CONEXION, red.TIEMPO_LECTURA)
MAXIMO_ARCHIVOS = 2000      # tope de una carpeta, para que un link no llene la cola sin fin
MAXIMO_PAGINA = 5 * 1024 * 1024


def segundos_de(valor, por_defecto: float = 60) -> float:
    """Los segundos de un «Retry-After» (si viene como fecha u otra cosa, el valor por defecto)."""
    try:
        return max(1.0, float(valor))
    except (TypeError, ValueError):
        return por_defecto


def controlar(r, servidor: str) -> None:
    """Traduce el código HTTP a las excepciones del contrato."""
    if r.status_code < 400:
        return
    if r.status_code in (404, 410, 451):
        raise LinkCaido(f"El archivo no está en {servidor}")
    if r.status_code in (429, 509) or r.status_code >= 500:
        raise EsperarServidor(f"{servidor} pide esperar (respondió {r.status_code}).",
                              segundos_de(r.headers.get("Retry-After"), 120))
    raise LinkCaido(f"{servidor} respondió {r.status_code}")


def texto(r, maximo: int = MAXIMO_PAGINA) -> str:
    """El cuerpo de una respuesta pedida con stream=True, con tope de tamaño."""
    partes, leido = [], 0
    for bloque in r.iter_content(64 * 1024):
        partes.append(bloque)
        leido += len(bloque)
        if leido >= maximo:
            break
    return b"".join(partes).decode(r.encoding or "utf-8", "replace")


@dataclass
class Cabeza:
    nombre: str
    tamanio: int
    acepta_rangos: bool
    es_archivo: bool        # False: el servidor contestó una página
    cuerpo: str = ""        # la página, si no es un archivo


def mirar(s, url: str, servidor: str, cabeceras: dict | None = None, antes=None) -> Cabeza:
    """Pide el archivo desde el byte 0 y se queda con las cabeceras; si es una página, devuelve el texto.
    `antes(r)` revisa la respuesta antes de traducir el código HTTP."""
    with s.get(url, headers={**(cabeceras or {}), "Range": "bytes=0-"}, stream=True, timeout=TIEMPO) as r:
        if antes:
            antes(r)
        controlar(r, servidor)
        disposicion = r.headers.get("Content-Disposition", "")
        tipo = r.headers.get("Content-Type", "").lower()
        if "attachment" not in disposicion.lower() and tipo.startswith("text/html"):
            return Cabeza("", 0, False, False, texto(r))
        m = re.search(r"/(\d+)\s*$", r.headers.get("Content-Range", ""))
        if r.status_code == 206 and m:
            tamanio = int(m.group(1))
        else:
            largo = r.headers.get("Content-Length", "")
            tamanio = int(largo) if largo.isdigit() else 0
        nombre = red.nombre_desde_cabecera(disposicion) or red.nombre_desde_url(r.url)
        rangos = r.status_code == 206 or r.headers.get("Accept-Ranges", "").lower() == "bytes"
        return Cabeza(red.nombre_seguro(nombre), tamanio, rangos and tamanio > 0, True)
