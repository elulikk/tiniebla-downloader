"""
GitHub: una página de releases da un link por cada archivo adjunto (no los «Source code» automáticos).
Los links ya son directos, así que bajan con el motor HTTP (plugin = "").
La API sin cuenta permite 60 consultas por hora.
"""
import re
import time
from urllib.parse import quote, unquote

from tdl import red
from tdl.plugins import _comun
from tdl.plugins.base import Directo, Enlace, EsperarServidor, LinkCaido, Plugin

_PATRON = r"https?://(?:www\.)?github\.com/([\w.-]+)/([\w.-]+)/releases(?:/latest|/tag/([^?#]+?))?/?(?:[?#].*)?$"


class GitHubReleases(Plugin):
    nombre, titulo = "github", "GitHub Releases"
    patrones = (_PATRON,)

    def revisar(self, url, s):
        m = re.match(_PATRON, url, re.I)
        if not m:
            raise LinkCaido("No es una página de releases de GitHub")
        duenio, repo, etiqueta = m.groups()
        api = f"https://api.github.com/repos/{duenio}/{repo}/releases"
        if etiqueta:
            api += "/tags/" + quote(unquote(etiqueta), safe="/")
        elif re.search(r"/releases/latest/?(?:[?#]|$)", url, re.I):
            api += "/latest"
        else:
            api += "?per_page=10"       # las mismas que muestra la primera página
        r = s.get(api, headers={"Accept": "application/vnd.github+json"}, timeout=_comun.TIEMPO)
        if r.status_code in (403, 429) and (r.headers.get("X-RateLimit-Remaining") == "0"
                                            or r.headers.get("Retry-After")):
            reinicio = r.headers.get("X-RateLimit-Reset", "")
            espera = float(reinicio) - time.time() if reinicio.isdigit() else 3600
            raise EsperarServidor("GitHub: se llegó al límite de consultas por hora.",
                                  _comun.segundos_de(r.headers.get("Retry-After"), max(60.0, espera)))
        _comun.controlar(r, self.titulo)
        datos = r.json()
        enlaces = [Enlace(a["browser_download_url"], red.nombre_seguro(a["name"]), int(a.get("size") or 0),
                          estado="ok", paquete=f"{repo} {publicacion.get('tag_name', '')}".strip(), plugin="")
                   for publicacion in (datos if isinstance(datos, list) else [datos])
                   for a in publicacion.get("assets", [])]
        if not enlaces:
            raise LinkCaido("No hay archivos adjuntos en esa release")
        return enlaces[:_comun.MAXIMO_ARCHIVOS]

    def resolver(self, url, s):
        return Directo(url)
