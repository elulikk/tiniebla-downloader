"""
Tiniebla Downloader - Red
=========================
Lo común a todas las descargas HTTP: la sesión, los pedidos (con usuario y clave en el link y Referer si hace
falta), la lectura de las respuestas difíciles, el sondeo de un link (nombre, tamaño, si acepta rangos), los
errores dichos en castellano y el limitador de velocidad compartido.

La verificación de certificados nunca se desactiva.
"""
import errno
import os
import re
import threading
import time
from dataclasses import dataclass, field
from email.utils import parsedate_to_datetime
from urllib.parse import unquote, urlparse

import requests

from tdl.config import APP_NOMBRE, APP_VERSION
from tdl.plugins.base import EsperarServidor, LinkCaido  # noqa: F401

AGENTE = (f"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
          f"Chrome/131.0 Safari/537.36 {APP_NOMBRE.replace(' ', '')}/{APP_VERSION}")
TIEMPO_CONEXION = 15
TIEMPO_LECTURA = 30
_PROHIBIDOS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVADOS = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
_CLAVE_EN_URL = re.compile(r"(\b[a-z][a-z0-9+.-]*://[^/\s:@]*):[^/\s]*@", re.I)


class Transitorio(LinkCaido):
    """Falla que puede pasarse sola (corte, 5xx, demasiados pedidos). Sí sirve reintentar.

    `segundos` es lo que pidió el servidor en Retry-After (None si no dijo); `ocupado`, que está limitando."""

    def __init__(self, mensaje: str, segundos: float | None = None, ocupado: bool = False):
        super().__init__(mensaje)
        self.segundos = segundos
        self.ocupado = ocupado


class Rechazo(LinkCaido):
    """401, 403, 404, 410, o una página web en lugar del archivo: puede ser un link directo vencido."""

    def __init__(self, mensaje: str, codigo: int):
        super().__init__(mensaje)
        self.codigo = codigo


class SinRangos(Exception):
    """El servidor no entrega el pedazo que se le pidió."""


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


# ─── Errores ──────────────────────────────────────────────────────────────────

def ocultar_clave(texto: str) -> str:
    """Tapa la clave de cualquier «protocolo://usuario:clave@sitio» que haya quedado en un mensaje."""
    return _CLAVE_EN_URL.sub(r"\1:***@", texto)


def certificado_invalido(e: Exception) -> bool:
    return isinstance(e, requests.exceptions.SSLError) and "CERTIFICATE_VERIFY_FAILED" in str(e)


def se_puede_reintentar(e: Exception) -> bool:
    """Si el error de requests es de la red (y no del link o del certificado)."""
    cortes = (requests.ConnectionError, requests.Timeout, requests.exceptions.ChunkedEncodingError,
              requests.exceptions.ContentDecodingError)
    return isinstance(e, cortes) and not certificado_invalido(e)


def texto_error(e: Exception) -> str:
    """El error dicho para la persona. No incluye links, así no se escapa ninguna clave."""
    if isinstance(e, requests.RequestException):
        detalle = str(e)
        if certificado_invalido(e):
            return "El certificado del servidor no es válido: no se baja por seguridad."
        if isinstance(e, requests.exceptions.SSLError):
            return "Falló la conexión segura con el servidor."
        if isinstance(e, requests.Timeout) or "Read timed out" in detalle:
            return "El servidor tardó demasiado en responder."
        if any(t in detalle for t in ("NameResolution", "getaddrinfo", "Name or service not known")):
            return "No se encontró el servidor. ¿Hay internet?"
        if isinstance(e, requests.ConnectionError) and "NewConnectionError" in detalle:
            return "No se pudo conectar con el servidor. Revisá la conexión a internet."
        if isinstance(e, (requests.ConnectionError, requests.exceptions.ChunkedEncodingError)):
            return "Se cortó la conexión."
        if isinstance(e, requests.TooManyRedirects):
            return "El link da vueltas sin llegar a ningún archivo (demasiadas redirecciones)."
        if isinstance(e, ValueError):
            return "El link está mal escrito."
        return f"Error de red: {e.__class__.__name__}"
    if isinstance(e, OSError):
        if e.errno == errno.ENOSPC or getattr(e, "winerror", None) in (39, 112):
            return "No hay espacio en el disco."
        if isinstance(e, PermissionError):
            return "No se puede escribir en la carpeta de destino (sin permiso o archivo en uso)."
    return ocultar_clave(str(e)) or e.__class__.__name__


# ─── Pedidos y respuestas ─────────────────────────────────────────────────────

def sitio(url: str) -> str:
    """«https://servidor/» del link, sin usuario ni clave: sirve de Referer."""
    p = urlparse(url)
    return f"{p.scheme}://{p.netloc.rsplit('@', 1)[-1]}/"


def pedir(s: requests.Session, url: str, cabeceras: dict, rango: str = "") -> requests.Response:
    """GET sin leer el cuerpo. El usuario y la clave del link los manda requests.

    Si da 403 sin Referer, prueba una vez con el del propio sitio; si así anda, lo anota en `cabeceras`."""
    def get(extra: dict) -> requests.Response:
        h = {**cabeceras, **extra}
        if rango:
            h["Range"] = rango
        return s.get(url, headers=h, stream=True, allow_redirects=True, timeout=(TIEMPO_CONEXION, TIEMPO_LECTURA))

    r = get({})
    if r.status_code == 403 and not any(k.lower() == "referer" for k in [*cabeceras, *s.headers]):
        otra = {"Referer": sitio(url)}
        r2 = get(otra)
        if r2.status_code != 403:
            r.close()
            cabeceras.update(otra)
            return r2
        r2.close()
    return r


def segundos_de_espera(r: requests.Response) -> float | None:
    """Lo que pide Retry-After, que viene en segundos o como fecha."""
    valor = r.headers.get("Retry-After", "").strip()
    if not valor:
        return None
    if valor.isdigit():
        return float(valor)
    try:
        return max(0.0, parsedate_to_datetime(valor).timestamp() - time.time())
    except (TypeError, ValueError, OverflowError):
        return None


def revisar_estado(r: requests.Response) -> None:
    """Convierte un estado de error en la excepción que corresponde."""
    codigo = r.status_code
    if codigo < 400:
        return
    if codigo in (429, 503):
        motivo = "Demasiados pedidos al servidor" if codigo == 429 else "El servidor está ocupado"
        raise Transitorio(f"{motivo} ({codigo})", segundos_de_espera(r), ocupado=True)
    if codigo >= 500 or codigo == 408:
        raise Transitorio(f"El servidor respondió {codigo}", segundos_de_espera(r))
    if codigo == 401:
        raise Rechazo("El servidor pide usuario y clave, o no son correctos (401)", codigo)
    if codigo == 403:
        raise Rechazo("El servidor negó el acceso (403)", codigo)
    if codigo in (404, 410):
        raise Rechazo(f"El archivo no está en el servidor ({codigo})", codigo)
    raise LinkCaido(f"El servidor respondió {codigo}")


def comprimida(r: requests.Response) -> bool:
    """Vino con Content-Encoding (aunque se pidió sin): el Content-Length no es el tamaño del archivo."""
    return r.headers.get("Content-Encoding", "").strip().lower() not in ("", "identity")


def rango_recibido(r: requests.Response) -> tuple[int, int, int] | None:
    """(inicio, fin, total) del Content-Range; total = 0 si no lo dice."""
    m = re.match(r"\s*bytes\s+(\d+)-(\d+)/(\d+|\*)", r.headers.get("Content-Range", ""), re.I)
    if not m:
        return None
    return int(m.group(1)), int(m.group(2)), 0 if m.group(3) == "*" else int(m.group(3))


def firma(r: requests.Response) -> dict:
    """Lo que identifica la versión del archivo, para no reanudar sobre otro."""
    valores = {"etag": r.headers.get("ETag", ""), "modificado": r.headers.get("Last-Modified", "")}
    return {k: v for k, v in valores.items() if v}


def es_pagina(r: requests.Response) -> bool:
    """Una página web para mirar, no un archivo que se manda a descargar."""
    tipo = r.headers.get("Content-Type", "").split(";")[0].strip().lower()
    disposicion = r.headers.get("Content-Disposition", "")
    return (tipo in ("text/html", "application/xhtml+xml") and not disposicion.lower().startswith("attachment")
            and not nombre_desde_cabecera(disposicion))


@dataclass
class Sondeo:
    url_final: str
    nombre: str
    tamanio: int          # 0 = desconocido
    acepta_rangos: bool
    tipo_contenido: str
    firma: dict = field(default_factory=dict)
    pagina: bool = False


def sondear(url: str, s: requests.Session | None = None, cabeceras: dict | None = None) -> Sondeo:
    """Pide el archivo con «Range: bytes=0-» y mira solo las cabeceras. Lanza LinkCaido (o una subclase)."""
    propia = s is None
    s = s or sesion()
    cabeceras = {} if cabeceras is None else cabeceras
    try:
        r = pedir(s, url, cabeceras, "bytes=0-")
        sin_rango = r.status_code in (403, 416)      # hay servidores que rechazan el pedido por el rango
        if sin_rango:
            r.close()
            r = pedir(s, url, cabeceras)
    except requests.RequestException as e:
        if propia:
            s.close()
        raise (Transitorio if se_puede_reintentar(e) else LinkCaido)(texto_error(e)) from e
    try:
        revisar_estado(r)
        codificada = comprimida(r)
        rango = rango_recibido(r) if r.status_code == 206 else None
        tamanio = 0
        if rango and rango[2]:
            tamanio = rango[2]
        elif r.status_code == 200 and r.headers.get("Content-Length", "").isdigit():
            tamanio = int(r.headers["Content-Length"])
        if codificada:
            tamanio = 0
        acepta = bool(rango and rango[0] == 0) or (r.status_code == 200
                                                   and r.headers.get("Accept-Ranges", "").lower() == "bytes")
        nombre = nombre_desde_cabecera(r.headers.get("Content-Disposition", "")) or nombre_desde_url(r.url) \
            or nombre_desde_url(url)
        return Sondeo(r.url, nombre_seguro(nombre), tamanio, acepta and tamanio > 0 and not sin_rango,
                      r.headers.get("Content-Type", "").split(";")[0].strip().lower(), firma(r), es_pagina(r))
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
            time.sleep(min(espera, 10.0))
