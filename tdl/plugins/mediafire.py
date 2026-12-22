"""
MediaFire: archivos y carpetas. Los datos salen de la API pública (sin cuenta) y el link directo, del botón
de descarga de la página del archivo.
"""
import base64
import binascii
import re
from html import unescape
from urllib.parse import urlsplit

from tdl import red
from tdl.plugins import _comun
from tdl.plugins.base import Directo, Enlace, EsperarServidor, LinkCaido, Plugin

_API = "https://www.mediafire.com/api/1.5/"
_PROFUNDIDAD = 5


def clave_de(url: str) -> tuple[str, str]:
    """(«file» o «folder», clave) del link."""
    partes = urlsplit(url)
    trozos = [t for t in partes.path.split("/") if t]
    if len(trozos) >= 2 and trozos[0] in ("file", "file_premium", "download", "view", "listen", "watch"):
        return "file", trozos[1]
    if len(trozos) >= 2 and trozos[0] == "folder":
        return "folder", trozos[1]
    m = re.match(r"^([a-z0-9]{11,})$", partes.query) or re.match(r"^([a-z0-9]{11,})$", partes.fragment)
    if m:
        return ("folder" if len(m.group(1)) == 13 else "file"), m.group(1)
    raise LinkCaido("No se reconoce el link de MediaFire")


def boton_de_descarga(pagina: str) -> str:
    """El link directo que tiene el botón «Download» de la página, o ""."""
    for etiqueta in re.findall(r"<a\b[^>]*>", pagina, re.I):
        if not re.search(r"""\bid=["']downloadButton["']""", etiqueta):
            continue
        cifrado = re.search(r"""\bdata-scrambled-url=["']([^"']+)["']""", etiqueta)
        if cifrado:
            try:
                return base64.b64decode(cifrado.group(1)).decode("utf-8")
            except (binascii.Error, UnicodeDecodeError):
                return ""
        directo = re.search(r"""\bhref=["'](https?://[^"']+)["']""", etiqueta)
        return unescape(directo.group(1)) if directo else ""
    return ""


class MediaFire(Plugin):
    nombre, titulo = "mediafire", "MediaFire"
    patrones = (
        r"https?://(?:www\.)?mediafire\.com/(?:file|file_premium|folder|download|view|listen|watch)/[a-z0-9]+",
        r"https?://(?:www\.)?mediafire\.com/(?:download\.php)?[?#][a-z0-9]{11,}$",
    )

    def _api(self, s, metodo: str, **parametros) -> dict:
        r = s.get(_API + metodo + ".php", params={**parametros, "response_format": "json"}, timeout=_comun.TIEMPO)
        try:
            respuesta = r.json()["response"]
        except (ValueError, KeyError):
            _comun.controlar(r, self.titulo)
            raise LinkCaido("MediaFire contestó algo que no se entiende") from None
        if respuesta.get("result") != "Success":
            if r.status_code == 429 or r.status_code >= 500:
                _comun.controlar(r, self.titulo)
            raise LinkCaido(f"MediaFire: {respuesta.get('message') or 'el link no está disponible'}")
        return respuesta

    def _enlace(self, info: dict, paquete: str = "") -> Enlace:
        url = (info.get("links") or {}).get("normal_download") or \
            f"https://www.mediafire.com/file/{info['quickkey']}/file"
        enlace = Enlace(url, red.nombre_seguro(info.get("filename", ""), info["quickkey"]),
                        int(info.get("size") or 0), estado="ok", paquete=paquete, plugin=self.nombre)
        if info.get("password_protected") == "yes":
            enlace.estado, enlace.detalle = "caido", "Tiene contraseña"
        return enlace

    def revisar(self, url, s):
        tipo, clave = clave_de(url)
        if tipo == "file":
            return [self._enlace(self._api(s, "file/get_info", quick_key=clave)["file_info"])]
        nombre = self._api(s, "folder/get_info", folder_key=clave)["folder_info"].get("name") or clave
        enlaces: list[Enlace] = []
        self._carpeta(s, clave, nombre, 0, enlaces, set())
        if not enlaces:
            raise LinkCaido("La carpeta está vacía")
        return enlaces

    def _carpeta(self, s, clave: str, paquete: str, nivel: int, enlaces: list, vistas: set) -> None:
        vistas.add(clave)
        for contenido in ("files", "folders"):
            parte = 1
            while len(enlaces) < _comun.MAXIMO_ARCHIVOS:
                datos = self._api(s, "folder/get_content", folder_key=clave, content_type=contenido,
                                  chunk=parte)["folder_content"]
                for elemento in datos.get(contenido, []):
                    if len(enlaces) >= _comun.MAXIMO_ARCHIVOS:
                        return
                    if contenido == "files":
                        enlaces.append(self._enlace(elemento, paquete))
                    elif nivel < _PROFUNDIDAD and elemento["folderkey"] not in vistas:
                        self._carpeta(s, elemento["folderkey"], f"{paquete} - {elemento.get('name', '')}",
                                      nivel + 1, enlaces, vistas)
                if datos.get("more_chunks") != "yes":
                    break
                parte += 1

    def resolver(self, url, s):
        tipo, clave = clave_de(url)
        if tipo != "file":
            raise LinkCaido("Las carpetas se agregan desde el LinkGrabber, archivo por archivo")
        info = self._api(s, "file/get_info", quick_key=clave)["file_info"]
        if info.get("password_protected") == "yes":
            raise LinkCaido("El archivo tiene contraseña")
        nombre = red.nombre_seguro(info.get("filename", ""), clave)
        tamanio = int(info.get("size") or 0)
        pagina_url = f"https://www.mediafire.com/file/{clave}/file"
        with s.get(pagina_url, stream=True, timeout=_comun.TIEMPO) as r:
            _comun.controlar(r, self.titulo)
            if "attachment" in r.headers.get("Content-Disposition", "").lower():   # redirige directo al archivo
                return Directo(r.url, nombre, tamanio)
            pagina = _comun.texto(r)
        directo = boton_de_descarga(pagina)
        if not directo:
            if "captcha" in pagina.lower():
                raise EsperarServidor("MediaFire pide un CAPTCHA. Abrilo en el navegador o probá más tarde.", 900)
            raise LinkCaido("MediaFire no muestra el botón de descarga")
        return Directo(directo, nombre, tamanio, cabeceras={"Referer": pagina_url})
