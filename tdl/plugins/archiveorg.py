"""
Internet Archive: un ítem (/details/ID o /download/ID) da sus archivos originales, sin miniaturas, derivados ni
metadatos. Si el link señala un archivo o una carpeta del ítem, solo eso. Los links son directos (plugin = "").
"""
from urllib.parse import quote, unquote, urlsplit

from tdl import red
from tdl.plugins import _comun
from tdl.plugins.base import Directo, Enlace, LinkCaido, Plugin

_SOBRAN = ("_meta.xml", "_files.xml", "_reviews.xml", "_meta.sqlite", "_archive.torrent", "__ia_thumb.jpg")
_FORMATOS_SOBRAN = {"Metadata", "Item Tile", "Thumbnail", "Archive BitTorrent"}


def _es_original(f: dict) -> bool:
    return (f.get("source") == "original" and f.get("format") not in _FORMATOS_SOBRAN
            and not f.get("name", "").endswith(_SOBRAN))


class ArchiveOrg(Plugin):
    nombre, titulo = "archiveorg", "Internet Archive"
    patrones = (r"https?://(?:www\.)?archive\.org/(?:details|download)/[^/?#]+",)

    def revisar(self, url, s):
        trozos = [t for t in urlsplit(url).path.split("/") if t]
        seccion, ident = trozos[0].lower(), unquote(trozos[1])
        resto = unquote("/".join(trozos[2:])) if seccion == "download" else ""
        r = s.get(f"https://archive.org/metadata/{quote(ident)}", timeout=_comun.TIEMPO)
        _comun.controlar(r, self.titulo)
        datos = r.json()
        if datos.get("is_dark") or not datos.get("files"):
            raise LinkCaido("El ítem no existe o fue retirado de Internet Archive")
        archivos = datos["files"]
        if resto:       # un archivo puntual (sea o no original) o una carpeta de adentro
            elegidos = [f for f in archivos if f.get("name") == resto] or \
                [f for f in archivos if f.get("name", "").startswith(resto.rstrip("/") + "/") and _es_original(f)]
        else:
            elegidos = [f for f in archivos if _es_original(f)]
        publicos = [f for f in elegidos if str(f.get("private", "")).lower() != "true"]
        if not publicos:
            raise LinkCaido("Los archivos son de acceso restringido" if elegidos else "Ese archivo no está en el ítem")
        paquete = ident if len(publicos) > 1 else ""
        return [Enlace(f"https://archive.org/download/{quote(ident)}/{quote(f['name'])}",
                       red.nombre_seguro(f["name"].rsplit("/", 1)[-1]), int(f.get("size") or 0),
                       estado="ok", paquete=paquete, plugin="")
                for f in publicos[:_comun.MAXIMO_ARCHIVOS]]

    def resolver(self, url, s):
        return Directo(url)
