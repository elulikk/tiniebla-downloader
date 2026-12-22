"""
Google Drive: archivos sueltos. Los grandes pasan por una página de «no se pudo analizar en busca de virus»
con un formulario; la url real se arma con sus campos ocultos, que cambian en cada visita.
Las carpetas y los documentos de Google (Docs, Sheets…) no se manejan.
"""
import re
from html.parser import HTMLParser
from urllib.parse import parse_qs, urlencode, urljoin, urlparse

from tdl.plugins import _comun
from tdl.plugins.base import Directo, Enlace, EsperarServidor, LinkCaido, Plugin

_DESCARGA = "https://drive.usercontent.google.com/download"
_CUOTA = ("quota exceeded", "too many users have viewed or downloaded", "download quota",
          "demasiados usuarios han visto o descargado", "superado la cuota")


class _Formulario(HTMLParser):
    def __init__(self):
        super().__init__()
        self.accion, self.campos, self._adentro = "", {}, False

    def handle_starttag(self, etiqueta, atributos):
        a = dict(atributos)
        if etiqueta == "form" and a.get("id") in ("download-form", "downloadForm"):
            self.accion, self._adentro = a.get("action") or "", True
        elif etiqueta == "input" and self._adentro and a.get("type") == "hidden" and a.get("name"):
            self.campos[a["name"]] = a.get("value") or ""

    def handle_endtag(self, etiqueta):
        if etiqueta == "form":
            self._adentro = False


class GoogleDrive(Plugin):
    nombre, titulo = "googledrive", "Google Drive"
    patrones = (
        r"https?://drive\.google\.com/(?:u/\d+/)?(?:a/[^/]+/)?file/(?:u/\d+/)?d/[\w-]{10,}",
        r"https?://(?:drive|docs)\.google\.com/(?:u/\d+/)?(?:open|uc)\?(?:[^#]*&)?id=[\w-]{10,}",
        r"https?://drive\.usercontent\.google\.com/(?:u/\d+/)?(?:download|uc)\?(?:[^#]*&)?id=[\w-]{10,}",
    )

    @staticmethod
    def _primera_url(url: str) -> str:
        partes = urlparse(url)
        consulta = parse_qs(partes.query)
        m = re.search(r"/d/([\w-]{10,})", partes.path)
        ident = m.group(1) if m else (consulta.get("id") or [""])[0]
        if not ident:
            raise LinkCaido("El link de Google Drive no tiene identificador")
        campos = {"id": ident, "export": "download"}
        if consulta.get("resourcekey"):
            campos["resourcekey"] = consulta["resourcekey"][0]
        return f"{_DESCARGA}?{urlencode(campos)}"

    def _mirar(self, url: str, s) -> _comun.Cabeza:
        def antes(r):
            if urlparse(r.url).hostname == "accounts.google.com":
                raise LinkCaido("El archivo de Google Drive es privado")
            if r.status_code in (403, 429) and r.headers.get("Content-Type", "").lower().startswith("text/html"):
                self._controlar_cuota(_comun.texto(r))
        return _comun.mirar(s, url, self.titulo, antes=antes)

    @staticmethod
    def _controlar_cuota(pagina: str) -> None:
        if any(frase in pagina.lower() for frase in _CUOTA):
            raise EsperarServidor("Google Drive: se superó la cuota de descargas de este archivo.", 3600)

    def _directo(self, url: str, s) -> tuple[str, _comun.Cabeza]:
        actual = self._primera_url(url)
        cabeza = self._mirar(actual, s)
        if cabeza.es_archivo:
            return actual, cabeza
        self._controlar_cuota(cabeza.cuerpo)
        formulario = _Formulario()
        formulario.feed(cabeza.cuerpo)
        if not formulario.accion or not formulario.campos:
            raise LinkCaido("Google Drive no ofrece la descarga (privado, borrado o bloqueado)")
        destino = urljoin(_DESCARGA, formulario.accion)
        host = urlparse(destino).hostname or ""
        if not (host == "google.com" or host.endswith(".google.com")):
            raise LinkCaido("Google Drive devolvió un formulario inesperado")
        actual = f"{destino}?{urlencode(formulario.campos)}"
        cabeza = self._mirar(actual, s)
        if not cabeza.es_archivo:
            self._controlar_cuota(cabeza.cuerpo)
            raise LinkCaido("Google Drive no entregó el archivo")
        return actual, cabeza

    def revisar(self, url, s):
        _, cabeza = self._directo(url, s)
        return [Enlace(url, cabeza.nombre, cabeza.tamanio, estado="ok", plugin=self.nombre)]

    def resolver(self, url, s):
        directo, cabeza = self._directo(url, s)
        return Directo(directo, cabeza.nombre, cabeza.tamanio)
