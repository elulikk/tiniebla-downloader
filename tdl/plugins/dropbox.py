"""
Dropbox: links compartidos de archivos (/s/, /scl/fi/) y de carpetas (/scl/fo/), con «dl=1».
Una carpeta entera baja como un solo .zip que arma Dropbox (sin reanudación).
Los links borrados, privados o con contraseña contestan una página en vez del archivo.
"""
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from tdl.plugins import _comun
from tdl.plugins.base import Directo, Enlace, LinkCaido, Plugin


class Dropbox(Plugin):
    nombre, titulo = "dropbox", "Dropbox"
    patrones = (r"https?://(?:www\.)?dropbox\.com/(?:s|sh|scl/fi|scl/fo)/[^/?#]+",)

    @staticmethod
    def url_de_descarga(url: str) -> str:
        partes = urlsplit(url)
        consulta = [(k, v) for k, v in parse_qsl(partes.query, keep_blank_values=True) if k not in ("dl", "raw")]
        return urlunsplit(("https", "www.dropbox.com", partes.path, urlencode(consulta + [("dl", "1")]), ""))

    def _mirar(self, url: str, s) -> _comun.Cabeza:
        cabeza = _comun.mirar(s, self.url_de_descarga(url), self.titulo)
        if not cabeza.es_archivo:
            raise LinkCaido("Dropbox no entrega el archivo (borrado, privado o con contraseña)")
        return cabeza

    def revisar(self, url, s):
        cabeza = self._mirar(url, s)
        detalle = "" if cabeza.acepta_rangos else "Sin reanudación (una sola conexión)"
        return [Enlace(url, cabeza.nombre, cabeza.tamanio, estado="ok", detalle=detalle, plugin=self.nombre)]

    def resolver(self, url, s):
        cabeza = self._mirar(url, s)
        return Directo(self.url_de_descarga(url), cabeza.nombre, cabeza.tamanio,
                       max_conexiones=0 if cabeza.acepta_rangos else 1)
