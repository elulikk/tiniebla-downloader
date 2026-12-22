"""
pixeldrain: archivos (/u/ID) y listas (/l/ID) por su API. Cuando un archivo pasa su límite, pixeldrain pide
CAPTCHA: no se resuelve, se avisa para esperar.
"""
import re

from tdl import red
from tdl.plugins import _comun
from tdl.plugins.base import Directo, Enlace, EsperarServidor, LinkCaido, Plugin

_BASE = "https://pixeldrain.com"


class Pixeldrain(Plugin):
    nombre, titulo = "pixeldrain", "pixeldrain"
    patrones = (r"https?://(?:www\.)?(?:pixeldrain\.(?:com|net)|pixeldra\.in)/(?:u|l|api/file|api/list)/[\w-]+",)

    def _api(self, s, ruta: str) -> dict:
        r = s.get(_BASE + ruta, timeout=_comun.TIEMPO)
        _comun.controlar(r, self.titulo)
        try:
            datos = r.json()
        except ValueError:
            raise LinkCaido("pixeldrain contestó algo que no se entiende") from None
        if datos.get("success") is False:
            raise LinkCaido(f"pixeldrain: {datos.get('message') or datos.get('value')}")
        return datos

    @staticmethod
    def _identificador(url: str) -> tuple[bool, str]:
        m = re.search(r"/(u|l|api/file|api/list)/([\w-]+)", url)
        if not m:
            raise LinkCaido("No se reconoce el link de pixeldrain")
        return m.group(1) in ("l", "api/list"), m.group(2)

    def _enlace(self, info: dict, paquete: str = "") -> Enlace:
        enlace = Enlace(f"{_BASE}/u/{info['id']}", red.nombre_seguro(info.get("name", ""), info["id"]),
                        int(info.get("size") or 0), estado="ok", paquete=paquete, plugin=self.nombre)
        if info.get("availability"):
            enlace.detalle = "pixeldrain lo limitó (pide CAPTCHA): probá más tarde"
        return enlace

    def revisar(self, url, s):
        es_lista, ident = self._identificador(url)
        if not es_lista:
            return [self._enlace(self._api(s, f"/api/file/{ident}/info"))]
        datos = self._api(s, f"/api/list/{ident}")
        paquete = datos.get("title") or ident
        enlaces = [self._enlace(f, paquete) for f in datos.get("files", [])[:_comun.MAXIMO_ARCHIVOS]]
        if not enlaces:
            raise LinkCaido("La lista está vacía")
        return enlaces

    def resolver(self, url, s):
        es_lista, ident = self._identificador(url)
        if es_lista:
            raise LinkCaido("Las listas se agregan desde el LinkGrabber, archivo por archivo")
        info = self._api(s, f"/api/file/{ident}/info")
        if info.get("availability"):
            raise EsperarServidor("pixeldrain limitó este archivo y pide CAPTCHA.", 3600)
        return Directo(f"{_BASE}/api/file/{ident}?download", red.nombre_seguro(info.get("name", ""), ident),
                       int(info.get("size") or 0))
