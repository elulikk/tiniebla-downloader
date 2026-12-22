"""
Tiniebla Downloader - Favicons
==============================
El ícono de la web de cada descarga. Se le pide solo al propio sitio (nunca a un servicio de terceros, que se
enteraría de lo que se baja), una vez, y queda en <datos>/iconos. Un archivo vacío recuerda que el sitio no tiene.
"""
import os
import re
import time
from html.parser import HTMLParser
from ipaddress import ip_address
from urllib.parse import urljoin, urlsplit

import requests

from tdl import red
from tdl.config import carpeta_datos

MAXIMO_ICONO = 512 * 1024
MAXIMO_PAGINA = 512 * 1024
TIEMPO = (6, 8)
DIAS_SIN_ICONO = 7
_SEGUNDO_NIVEL = {"com", "co", "net", "org", "gob", "gov", "edu", "ac"}


def sitio(url: str) -> str:
    """«www.youtube.com/…» → «youtube.com». "" si no es una web (magnet, archivo del disco)."""
    try:
        partes = urlsplit(url)
        servidor = (partes.hostname or "").lower()
    except ValueError:
        return ""
    if partes.scheme.lower() not in ("http", "https", "ftp", "ftps") or not re.fullmatch(r"[\w.:-]+", servidor):
        return ""
    return servidor.removeprefix("www.")


def _candidatos(servidor: str) -> list[str]:
    """El servidor y, si es un subdominio (de descargas, por ejemplo), también el sitio principal."""
    try:
        ip_address(servidor)
        return [servidor]
    except ValueError:
        pass
    trozos = servidor.split(".")
    largo = 3 if len(trozos) > 2 and len(trozos[-1]) == 2 and trozos[-2] in _SEGUNDO_NIVEL else 2
    principal = ".".join(trozos[-largo:])
    return [servidor] if principal == servidor else [servidor, principal]


class _Pagina(HTMLParser):
    def __init__(self):
        super().__init__()
        self.iconos: list[tuple[int, str]] = []      # (qué tan lejos está de lo ideal, href)

    def handle_starttag(self, etiqueta, atributos):
        a = {k: v or "" for k, v in atributos}
        rel = a.get("rel", "").lower().split()
        if etiqueta != "link" or not a.get("href") or not ({"icon", "apple-touch-icon"} & set(rel)):
            return
        m = re.match(r"(\d+)x\d+", a.get("sizes", ""))
        lado = int(m.group(1)) if m else 180 if "apple-touch-icon" in rel else 24
        self.iconos.append((lado - 32 if lado >= 32 else 200 + 32 - lado, a["href"]))


def es_imagen(datos: bytes) -> bool:
    return datos.startswith((b"\x89PNG", b"\x00\x00\x01\x00", b"GIF8", b"\xff\xd8\xff")) \
        or datos[:4] == b"RIFF" and datos[8:12] == b"WEBP" or b"<svg" in datos[:1000].lower()


def _leer(s, url: str, maximo: int) -> tuple[str, bytes]:
    """(url final, contenido) o contenido vacío si no sirve."""
    with s.get(url, stream=True, timeout=TIEMPO) as r:
        if r.status_code != 200:
            return r.url, b""
        datos = b""
        for bloque in r.iter_content(32 * 1024):
            datos += bloque
            if len(datos) >= maximo:
                break
        return r.url, datos


def _buscar(servidor: str, s) -> bytes:
    for candidato in _candidatos(servidor):
        for protocolo in ("https", "http"):
            raiz = f"{protocolo}://{candidato}/"
            try:
                final, html = _leer(s, raiz, MAXIMO_PAGINA)
            except requests.RequestException:
                continue
            pagina = _Pagina()
            pagina.feed(html.decode("utf-8", "replace"))
            hrefs = [h for _, h in sorted(pagina.iconos, key=lambda i: i[0])][:3]
            for href in [*hrefs, "/favicon.ico"]:
                url = urljoin(final, href)
                if urlsplit(url).scheme not in ("http", "https"):
                    continue
                try:
                    _, datos = _leer(s, url, MAXIMO_ICONO)
                except requests.RequestException:
                    continue
                if es_imagen(datos) and len(datos) < MAXIMO_ICONO:
                    return datos
            break       # el sitio contestó: por http va a decir lo mismo
    return b""


def obtener(servidor: str) -> bytes:
    """Los bytes de la imagen, de la copia guardada o del sitio. Vacío si no tiene. Nunca lanza."""
    if not servidor:
        return b""
    carpeta = os.path.join(carpeta_datos(), "iconos")
    ruta = os.path.join(carpeta, red.nombre_seguro(servidor) + ".ico")
    try:
        with open(ruta, "rb") as f:
            datos = f.read()
        if datos or time.time() - os.path.getmtime(ruta) < DIAS_SIN_ICONO * 86400:
            return datos
    except OSError:
        pass
    s = red.sesion()
    try:
        datos = _buscar(servidor, s)
    except Exception:       # un ícono nunca puede molestar a una descarga
        datos = b""
    finally:
        s.close()
    try:
        os.makedirs(carpeta, exist_ok=True)
        with open(ruta, "wb") as f:
            f.write(datos)
    except OSError:
        pass
    return datos
