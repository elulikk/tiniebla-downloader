"""
Índices de carpetas («Index of /…» de Apache, nginx, lighttpd, IIS y el de Python): un link por archivo,
entrando en las subcarpetas sin salir nunca de la carpeta de origen. Los links son directos (plugin = "").
"""
import re
from html.parser import HTMLParser
from urllib.parse import unquote, urljoin, urlsplit

from tdl import red
from tdl.plugins import _comun
from tdl.plugins.base import Directo, Enlace, EsperarServidor, LinkCaido, Plugin

_PROFUNDIDAD = 3
_MAXIMO_CARPETAS = 200
_TITULOS = ("index of ", "directory listing for ")
_UNIDADES = {"": 1, "k": 1024, "m": 1024**2, "g": 1024**3, "t": 1024**4}
_FECHAS = re.compile(r"\d{4}-\d{2}-\d{2}|\d{2}-\w{3}-\d{4}|\d{1,2}/\d{1,2}/\d{4}|\d{1,2}:\d{2}(?::\d{2})?")


class _Pagina(HTMLParser):
    def __init__(self):
        super().__init__()
        self.titulos: list[str] = []
        self.links: list[list[str]] = []      # [href, texto que le sigue en la fila]
        self.al_padre = False                  # IIS no pone título: tiene «[To Parent Directory]»
        self._titulo = self._ancla = False

    def handle_starttag(self, etiqueta, atributos):
        if etiqueta in ("title", "h1", "h2"):
            self._titulo = True
            self.titulos.append("")
        elif etiqueta == "a":
            self._ancla = True
            href = dict(atributos).get("href")
            if href:
                self.links.append([href, ""])

    def handle_endtag(self, etiqueta):
        if etiqueta in ("title", "h1", "h2"):
            self._titulo = False
        elif etiqueta == "a":
            self._ancla = False

    def handle_data(self, datos):
        if self._titulo:
            self.titulos[-1] += datos
        if "[To Parent Directory]" in datos:
            self.al_padre = True
        if self.links and not self._ancla:
            self.links[-1][1] += datos + " "

    @property
    def es_indice(self) -> bool:
        return self.al_padre or any(t.strip().lower().startswith(_TITULOS) for t in self.titulos)


def _tamanio(cola: str) -> int:
    """El tamaño que figura al lado del nombre (exacto en nginx, redondeado en Apache), o 0."""
    limpio = _FECHAS.sub(" ", cola)
    m = re.search(r"(?<![\w.])(\d+(?:\.\d+)?)\s?([KMGT])?(?:i?B)?(?![\w.])", limpio, re.I)
    return int(float(m.group(1)) * _UNIDADES[(m.group(2) or "").lower()]) if m else 0


class Indice(Plugin):
    nombre, titulo = "indice", "Índice de carpetas"
    patrones = (r"https?://[^/?#]+(?:/[^?#]*)?/$",)
    prioridad = 10

    def _leer(self, url: str, s) -> tuple[str, _Pagina] | None:
        with s.get(url, stream=True, timeout=_comun.TIEMPO) as r:
            if r.status_code in (429, 503):
                _comun.controlar(r, urlsplit(url).netloc)
            if r.status_code != 200 or not r.headers.get("Content-Type", "").lower().startswith("text/html"):
                return None
            pagina = _Pagina()
            pagina.feed(_comun.texto(r))
            return (r.url, pagina) if pagina.es_indice and r.url.endswith("/") else None

    def revisar(self, url, s):
        primera = self._leer(url, s)
        if not primera:
            return []
        raiz = urlsplit(primera[0])
        nombre = unquote(raiz.path.rstrip("/").rsplit("/", 1)[-1]) or raiz.netloc
        enlaces: list[Enlace] = []
        pendientes = [(primera[0], primera[1], nombre, 0)]
        vistas, pedidas = {raiz.path}, 1
        while pendientes and len(enlaces) < _comun.MAXIMO_ARCHIVOS:
            base, pagina, paquete, nivel = pendientes.pop(0)
            carpeta = urlsplit(base).path
            for href, cola in pagina.links:
                destino = urljoin(base, href)
                partes = urlsplit(destino)
                if (partes.scheme, partes.netloc) != (raiz.scheme, raiz.netloc) or partes.query or partes.fragment:
                    continue
                # Solo lo que cuelga directamente de esta carpeta (ni el padre ni los links de otras partes)
                resto = partes.path[len(carpeta):] if partes.path.startswith(carpeta) else ""
                corto = unquote(resto.rstrip("/"))
                if not corto or "/" in resto.rstrip("/") or corto in (".", "..") or partes.path in vistas:
                    continue
                vistas.add(partes.path)
                if resto.endswith("/"):
                    if nivel >= _PROFUNDIDAD or pedidas >= _MAXIMO_CARPETAS:
                        continue
                    pedidas += 1
                    try:
                        hija = self._leer(destino, s)
                    except (LinkCaido, EsperarServidor, OSError):
                        continue
                    final = urlsplit(hija[0]) if hija else None
                    if hija and final.netloc == raiz.netloc and final.path.startswith(raiz.path):
                        pendientes.append((hija[0], hija[1], f"{paquete} - {corto}", nivel + 1))
                elif len(enlaces) < _comun.MAXIMO_ARCHIVOS:
                    enlaces.append(Enlace(destino, red.nombre_seguro(corto), _tamanio(cola), estado="ok",
                                          paquete=paquete, plugin=""))
        return enlaces

    def resolver(self, url, s):
        return Directo(url)
