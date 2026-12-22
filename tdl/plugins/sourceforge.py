"""
SourceForge: «/projects/P/files/…/download» se baja de downloads.sourceforge.net, que entrega el archivo directo
a los programas de descarga (con un User-Agent de navegador muestra la página de espera).
"""
import re
from urllib.parse import urlsplit

from tdl.config import APP_NOMBRE, APP_VERSION
from tdl.plugins import _comun
from tdl.plugins.base import Directo, Enlace, EsperarServidor, LinkCaido, Plugin

_AGENTE = f"{APP_NOMBRE.replace(' ', '')}/{APP_VERSION}"


def url_de_descarga(url: str) -> str:
    partes = urlsplit(url)
    m = re.match(r"^/projects?/([^/]+)/files/(.+?)/download/?$", partes.path)
    if m and m.group(2) != "latest":
        return f"https://downloads.sourceforge.net/project/{m.group(1)}/{m.group(2)}"
    return url


class SourceForge(Plugin):
    nombre, titulo = "sourceforge", "SourceForge"
    patrones = (
        r"https?://(?:www\.)?sourceforge\.net/projects?/[^/]+/files/.+/download/?(?:[?#].*)?$",
        r"https?://downloads\.sourceforge\.net/(?:project/)?[^?#]+",
    )

    def _mirar(self, url: str, s) -> _comun.Cabeza:
        directo = url_de_descarga(url)
        try:
            cabeza = _comun.mirar(s, directo, self.titulo, {"User-Agent": _AGENTE})
        except LinkCaido as e:
            if "403" in str(e):     # verificación antibots de por medio: no se saltea
                raise EsperarServidor("SourceForge pide una verificación en el navegador.", 900) from e
            raise
        if not cabeza.es_archivo:
            raise LinkCaido("SourceForge no entrega el archivo (no existe o cambió de lugar)")
        return cabeza

    def revisar(self, url, s):
        cabeza = self._mirar(url, s)
        return [Enlace(url, cabeza.nombre, cabeza.tamanio, estado="ok", plugin=self.nombre)]

    def resolver(self, url, s):
        cabeza = self._mirar(url, s)
        return Directo(url_de_descarga(url), cabeza.nombre, cabeza.tamanio, cabeceras={"User-Agent": _AGENTE})
