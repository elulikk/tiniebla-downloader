"""Plugins de servidores con respuestas simuladas: nada sale a internet."""
import base64
import json
import os
import random
import re

import pytest
from Cryptodome.Cipher import AES

from tdl import plugins
from tdl.plugins.archiveorg import ArchiveOrg
from tdl.plugins.base import EsperarServidor, LinkCaido
from tdl.plugins.dropbox import Dropbox
from tdl.plugins.github import GitHubReleases
from tdl.plugins.googledrive import GoogleDrive
from tdl.plugins.indice import Indice
from tdl.plugins.mediafire import MediaFire, boton_de_descarga, clave_de
from tdl.plugins.mega import Mega, analizar, clave_de_archivo, descifrador
from tdl.plugins.pixeldrain import Pixeldrain
from tdl.plugins.sourceforge import SourceForge, url_de_descarga


class Respuesta:
    def __init__(self, cuerpo=b"", estado=200, cabeceras=None, url="", json_=None, tipo=""):
        if json_ is not None:
            cuerpo, tipo = json.dumps(json_), tipo or "application/json"
        self.content = cuerpo.encode() if isinstance(cuerpo, str) else cuerpo
        self.status_code, self.url, self.encoding = estado, url, "utf-8"
        self.headers = {"Content-Type": tipo, **(cabeceras or {})} if tipo else dict(cabeceras or {})

    def json(self):
        return json.loads(self.content)

    def iter_content(self, n):
        for i in range(0, len(self.content), n):
            yield self.content[i:i + n]

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass


def pagina(cuerpo, **kw):
    return Respuesta(cuerpo, tipo="text/html; charset=utf-8", **kw)


def archivo(nombre, tamanio, **kw):
    return Respuesta(estado=206, tipo="application/octet-stream", cabeceras={
        "Content-Disposition": f'attachment; filename="{nombre}"', "Content-Range": f"bytes 0-0/{tamanio}"}, **kw)


class Sesion:
    """`responder(metodo, url, kwargs)` decide qué contesta el servidor; guarda lo pedido."""

    def __init__(self, responder):
        self.responder, self.pedidos = responder, []

    def _pedir(self, metodo, url, **kw):
        assert kw.get("timeout"), f"pedido sin timeout: {url}"
        self.pedidos.append((metodo, url, kw))
        r = self.responder(metodo, url, kw)
        r.url = r.url or url
        return r

    def get(self, url, **kw):
        return self._pedir("GET", url, **kw)

    def post(self, url, **kw):
        return self._pedir("POST", url, **kw)


def fija(respuesta):
    return Sesion(lambda *a: respuesta)


# ─── Registro ────────────────────────────────────────────────────────────────

def test_cargan_todos_y_cada_link_va_a_su_plugin(tmp_path, monkeypatch):
    monkeypatch.setenv("TDL_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(plugins, "_plugins", None)
    casos = {
        "https://drive.google.com/file/d/1l_5RK28JRL19wpT22B-DY9We3TVXnnQQ/view": "googledrive",
        "https://drive.google.com/open?id=1l_5RK28JRL19wpT22B": "googledrive",
        "https://drive.google.com/uc?export=download&id=1l_5RK28JRL19wpT22B": "googledrive",
        "https://www.dropbox.com/s/abc/x.mp4?dl=0": "dropbox",
        "https://www.dropbox.com/scl/fi/abc/x.mp4?rlkey=1": "dropbox",
        "https://www.dropbox.com/scl/fo/abc/h?rlkey=1": "dropbox",
        "https://www.mediafire.com/file/4vz70wcgike7w25/code.txt/file": "mediafire",
        "https://www.mediafire.com/folder/75321pgxo3gg7/x": "mediafire",
        "https://mega.nz/file/abcd1234#clave": "mega",
        "https://mega.nz/folder/abcd1234#clave": "mega",
        "https://mega.co.nz/#!abcd1234!clave": "mega",
        "https://pixeldrain.com/u/abc12345": "pixeldrain",
        "https://pixeldrain.com/l/abc12345": "pixeldrain",
        "https://github.com/a/b/releases": "github",
        "https://github.com/a/b/releases/latest": "github",
        "https://github.com/a/b/releases/tag/v1.0": "github",
        "https://archive.org/details/algo": "archiveorg",
        "https://sourceforge.net/projects/p/files/a/b.zip/download": "sourceforge",
        "ftp://usuario:clave@ejemplo.com/carpeta/": "ftp",
        "ftps://ejemplo.com/x.bin": "ftp",
        "https://ejemplo.com/archivos/": "indice",
        "https://ejemplo.com/": "indice",
    }
    assert {u: getattr(plugins.para(u), "nombre", None) for u in casos} == casos
    assert not plugins.errores
    for sin_plugin in ("https://github.com/a/b/releases/download/v1/x.zip", "https://ejemplo.com/x.zip",
                       "https://ejemplo.com/lista/?orden=1", "https://youtube.com/watch?v=x"):
        assert plugins.para(sin_plugin) is None, sin_plugin
    assert plugins.por_nombre("indice").prioridad == 10 and plugins.por_nombre("ftp").propio


# ─── Google Drive ────────────────────────────────────────────────────────────

FORMULARIO = """<form id="download-form" action="https://drive.usercontent.google.com/download" method="get">
<input type="submit" value="Download anyway"/><input type="hidden" name="id" value="IDIDIDIDIDID">
<input type="hidden" name="export" value="download"><input type="hidden" name="confirm" value="t">
<input type="hidden" name="uuid" value="u-123"></form>"""
DRIVE = "https://drive.google.com/file/d/IDIDIDIDIDID/view?resourcekey=rk"


def test_drive_arma_la_url_con_el_formulario():
    s = Sesion(lambda m, url, kw: archivo("grande.bin", 500) if "confirm=t" in url else pagina(FORMULARIO))
    d = GoogleDrive().resolver(DRIVE, s)
    assert (d.nombre, d.tamanio) == ("grande.bin", 500)
    assert "confirm=t" in d.url and "uuid=u-123" in d.url
    assert "resourcekey=rk" in s.pedidos[0][1]
    assert GoogleDrive().revisar(DRIVE, s)[0].url == DRIVE


def test_drive_privado_borrado_y_cuota():
    g = GoogleDrive()
    with pytest.raises(LinkCaido, match="privado"):
        g.revisar(DRIVE, fija(pagina("entrá", url="https://accounts.google.com/signin")))
    with pytest.raises(LinkCaido):
        g.revisar(DRIVE, fija(Respuesta(estado=404)))
    for respuesta in (pagina("<title>Google Drive - Quota exceeded</title>"),
                      pagina("Too many users have viewed or downloaded this file", estado=403)):
        with pytest.raises(EsperarServidor):
            g.revisar(DRIVE, fija(respuesta))


def test_drive_no_sigue_un_formulario_a_otro_servidor():
    with pytest.raises(LinkCaido):
        GoogleDrive().resolver(DRIVE, fija(pagina(FORMULARIO.replace("drive.usercontent.google.com",
                                                                    "ejemplo.com"))))


# ─── Dropbox ─────────────────────────────────────────────────────────────────

def test_dropbox_pone_dl_1_y_detecta_links_muertos():
    assert Dropbox.url_de_descarga("http://dropbox.com/scl/fi/a/b.mp4?rlkey=k&dl=0&raw=1") == \
        "https://www.dropbox.com/scl/fi/a/b.mp4?rlkey=k&dl=1"
    with pytest.raises(LinkCaido):
        Dropbox().revisar("https://www.dropbox.com/s/a/b", fija(pagina("<title>Dropbox - Error</title>")))


# ─── MediaFire ───────────────────────────────────────────────────────────────

def test_mediafire_claves_y_boton():
    assert clave_de("https://www.mediafire.com/file/abc123def456ghi/x.zip/file") == ("file", "abc123def456ghi")
    assert clave_de("https://www.mediafire.com/folder/75321pgxo3gg7/x") == ("folder", "75321pgxo3gg7")
    assert clave_de("https://www.mediafire.com/?abc123def456ghi") == ("file", "abc123def456ghi")
    directo = "https://download1.mediafire.com/t/abc/x.zip"
    assert boton_de_descarga(f'<a class="popsok" href="{directo}" id="downloadButton">') == directo
    cifrado = base64.b64encode(directo.encode()).decode()
    assert boton_de_descarga(f'<a id="downloadButton" href="#" data-scrambled-url="{cifrado}">') == directo
    assert boton_de_descarga("<a href='https://otro' id='x'>") == ""


def _mediafire(metodo, url, kw):
    p = kw.get("params") or {}
    ok = lambda **d: Respuesta(json_={"response": {"result": "Success", **d}})
    if url.endswith("file/get_info.php"):
        return ok(file_info={"quickkey": p["quick_key"], "filename": "a.zip", "size": "7"})
    if url.endswith("folder/get_info.php"):
        return ok(folder_info={"name": "Raíz"})
    if url.endswith("folder/get_content.php"):
        clave, que, parte = p["folder_key"], p["content_type"], p["chunk"]
        if que == "folders":
            hijas = [{"folderkey": "hija", "name": "Sub"}] if clave == "75321pgxo3gg7" else []
            return ok(folder_content={"folders": hijas, "more_chunks": "no"})
        nombres = [f"{clave}-{parte}"]
        return ok(folder_content={"files": [{"quickkey": n, "filename": n, "size": "1"} for n in nombres],
                                  "more_chunks": "yes" if clave == "75321pgxo3gg7" and parte == 1 else "no"})
    return pagina('<a id="downloadButton" href="https://download9.mediafire.com/x/a.zip">')


def test_mediafire_carpeta_con_partes_y_subcarpetas():
    enlaces = MediaFire().revisar("https://www.mediafire.com/folder/75321pgxo3gg7/x", Sesion(_mediafire))
    assert [(e.nombre, e.paquete) for e in enlaces] == [
        ("75321pgxo3gg7-1", "Raíz"), ("75321pgxo3gg7-2", "Raíz"), ("hija-1", "Raíz - Sub")]
    assert enlaces[0].url == "https://www.mediafire.com/file/75321pgxo3gg7-1/file"


def test_mediafire_resolver_captcha_y_borrado():
    url = "https://www.mediafire.com/file/abc123def456ghi/a.zip/file"
    d = MediaFire().resolver(url, Sesion(_mediafire))
    assert d.url == "https://download9.mediafire.com/x/a.zip" and d.tamanio == 7

    def con_captcha(m, u, kw):
        return _mediafire(m, u, kw) if "/api/" in u else pagina('<div class="g-recaptcha"></div>')
    with pytest.raises(EsperarServidor):
        MediaFire().resolver(url, Sesion(con_captcha))
    borrado = Respuesta(estado=404, json_={"response": {"result": "Error", "message": "Unknown quickkey"}})
    with pytest.raises(LinkCaido, match="Unknown"):
        MediaFire().revisar(url, fija(borrado))


# ─── MEGA ────────────────────────────────────────────────────────────────────

def b64(datos: bytes) -> str:
    return base64.urlsafe_b64encode(datos).decode().rstrip("=")


def atributos_cifrados(nombre: str, aes: bytes) -> str:
    claro = ("MEGA" + json.dumps({"n": nombre})).encode()
    claro += bytes(-len(claro) % 16)
    return b64(AES.new(aes, AES.MODE_CBC, iv=bytes(16)).encrypt(claro))


@pytest.mark.parametrize("desde", [0, 1, 15, 16, 17, 31, 4095, 65536, 100_003, 199_999])
def test_mega_descifra_desde_cualquier_posicion_y_en_pedazos_raros(desde):
    azar = random.Random(desde)
    claro = azar.randbytes(200_000)
    aes, nonce = azar.randbytes(16), azar.randbytes(8)
    cifrado = AES.new(aes, AES.MODE_CTR, nonce=nonce, initial_value=0).encrypt(claro)
    descifrar = descifrador(aes, nonce)(desde)
    salida, i = [], desde
    while i < len(cifrado):
        n = azar.choice([1, 3, 15, 16, 17, 1000, 65536])
        salida.append(descifrar(cifrado[i:i + n]))
        i += n
    assert b"".join(salida) == claro[desde:]


def test_mega_formatos_de_link():
    casos = {
        "https://mega.nz/file/AAAA#clave": (False, "AAAA", "clave", ""),
        "https://mega.nz/#!AAAA!clave": (False, "AAAA", "clave", ""),
        "https://mega.co.nz/#F!BBBB!clave": (True, "BBBB", "clave", ""),
        "https://mega.nz/folder/BBBB#clave/file/CCCC": (True, "BBBB", "clave", "CCCC"),
        "https://mega.nz/folder/BBBB#clave/folder/DDDD": (True, "BBBB", "clave", "DDDD"),
    }
    for url, esperado in casos.items():
        link = analizar(url)
        assert (link.carpeta, link.ident, link.clave, link.nodo) == esperado, url
    with pytest.raises(LinkCaido):
        analizar("https://mega.nz/file/AAAA")


CLAVE_ARCHIVO = bytes(range(32))
AES_ARCHIVO, NONCE = clave_de_archivo(CLAVE_ARCHIVO)


def test_mega_archivo():
    def mega(m, u, kw):
        pedido = kw["json"][0]
        r = {"s": 1234, "at": atributos_cifrados("foto.png", AES_ARCHIVO)}
        if pedido.get("g"):
            r["g"] = "http://gfs.userstorage.mega.co.nz/dl/x"
        return Respuesta(json_=[r])
    url = f"https://mega.nz/#!AAAA!{b64(CLAVE_ARCHIVO)}"
    assert Mega().revisar(url, Sesion(mega))[0].nombre == "foto.png"
    d = Mega().resolver(url, Sesion(mega))
    assert d.tamanio == 1234 and d.url.endswith("/x") and d.descifrar
    with pytest.raises(LinkCaido, match="clave"):
        Mega().revisar(f"https://mega.nz/#!AAAA!{b64(bytes(32)[:31] + b'x')}", Sesion(mega))


def test_mega_carpeta():
    maestra = bytes(range(100, 116))
    cifra = AES.new(maestra, AES.MODE_ECB)

    def nodo(h, p, t, nombre, clave):
        aes = clave_de_archivo(clave)[0] if t == 0 else clave
        return {"h": h, "p": p, "t": t, "a": atributos_cifrados(nombre, aes), "s": 10,
                "k": f"RAIZ:{b64(cifra.encrypt(clave))}"}
    nodos = [nodo("RAIZ", "AFUERA", 1, "Mi carpeta", bytes(16)), nodo("SUB1", "RAIZ", 1, "Sub", bytes(range(16))),
             nodo("ARC1", "RAIZ", 0, "uno.bin", CLAVE_ARCHIVO), nodo("ARC2", "SUB1", 0, "dos.bin", CLAVE_ARCHIVO)]

    def mega(m, u, kw):
        assert kw["params"]["n"] == "BBBB"
        if kw["json"][0]["a"] == "f":
            return Respuesta(json_=[{"f": nodos}])
        return Respuesta(json_=[{"s": 10, "g": "http://x/dl", "at": nodos[3]["a"]}])
    url = f"https://mega.nz/folder/BBBB#{b64(maestra)}"
    enlaces = Mega().revisar(url, Sesion(mega))
    assert [(e.nombre, e.paquete) for e in enlaces] == [("uno.bin", "Mi carpeta"), ("dos.bin", "Mi carpeta - Sub")]
    assert [e.nombre for e in Mega().revisar(url + "/folder/SUB1", Sesion(mega))] == ["dos.bin"]
    d = Mega().resolver(enlaces[1].url, Sesion(mega))
    assert (d.nombre, d.url) == ("dos.bin", "http://x/dl")


@pytest.mark.parametrize("respuesta, error", [
    (Respuesta(json_=-9), LinkCaido), (Respuesta(json_=[-16]), LinkCaido), (Respuesta(json_=-509), EsperarServidor),
    (Respuesta(json_=[-17]), EsperarServidor), (Respuesta(json_=-3), EsperarServidor),
    (Respuesta(estado=509), EsperarServidor), (Respuesta(estado=402), EsperarServidor),
    (Respuesta(json_=[{"tl": 600, "s": 1}]), EsperarServidor)])
def test_mega_errores_y_cuota(respuesta, error):
    with pytest.raises(error):
        Mega().resolver(f"https://mega.nz/#!AAAA!{b64(CLAVE_ARCHIVO)}", fija(respuesta))


# ─── pixeldrain, GitHub, archive.org, SourceForge ────────────────────────────

def test_pixeldrain():
    info = {"id": "abc", "name": "a.mp4", "size": 5, "availability": ""}
    d = Pixeldrain().resolver("https://pixeldrain.com/u/abc", fija(Respuesta(json_=info)))
    assert d.url == "https://pixeldrain.com/api/file/abc?download"
    lista = {"success": True, "title": "Cosas", "files": [info, {**info, "id": "def"}]}
    enlaces = Pixeldrain().revisar("https://pixeldrain.com/l/zzz", fija(Respuesta(json_=lista)))
    assert [e.url for e in enlaces] == ["https://pixeldrain.com/u/abc", "https://pixeldrain.com/u/def"]
    assert enlaces[0].paquete == "Cosas"
    limitado = {**info, "availability": "file_rate_limited_captcha_required"}
    with pytest.raises(EsperarServidor):
        Pixeldrain().resolver("https://pixeldrain.com/u/abc", fija(Respuesta(json_=limitado)))
    with pytest.raises(LinkCaido):
        Pixeldrain().revisar("https://pixeldrain.com/u/abc",
                             fija(Respuesta(estado=404, json_={"success": False})))
    with pytest.raises(EsperarServidor):
        Pixeldrain().revisar("https://pixeldrain.com/u/abc", fija(Respuesta(estado=429)))


def test_github_releases():
    release = {"tag_name": "v1", "assets": [{"name": "a.exe", "size": 3, "browser_download_url": "https://g/a.exe"}]}
    s = fija(Respuesta(json_=release))
    [e] = GitHubReleases().revisar("https://github.com/d/r/releases/tag/v1", s)
    assert (e.url, e.plugin, e.paquete) == ("https://g/a.exe", "", "r v1")
    assert s.pedidos[0][1] == "https://api.github.com/repos/d/r/releases/tags/v1"
    s = fija(Respuesta(json_=release))
    GitHubReleases().revisar("https://github.com/d/r/releases/latest", s)
    assert s.pedidos[0][1].endswith("/releases/latest")
    assert len(GitHubReleases().revisar("https://github.com/d/r/releases", fija(Respuesta(json_=[release] * 2)))) == 2
    with pytest.raises(EsperarServidor):
        GitHubReleases().revisar("https://github.com/d/r/releases",
                                 fija(Respuesta(estado=403, cabeceras={"X-RateLimit-Remaining": "0"})))
    with pytest.raises(LinkCaido):
        GitHubReleases().revisar("https://github.com/d/r/releases", fija(Respuesta(json_=[])))


def test_archiveorg_solo_originales():
    f = lambda nombre, **kw: {"name": nombre, "source": "original", "size": "4", **kw}
    meta = {"files": [f("libro uno.pdf"), f("cd/pista.flac"), f("item_meta.xml"), f("__ia_thumb.jpg"),
                      f("x_archive.torrent"), f("libro.epub", source="derivative"), f("oculto", private="true")]}
    s = fija(Respuesta(json_=meta))
    enlaces = ArchiveOrg().revisar("https://archive.org/details/item", s)
    assert [e.nombre for e in enlaces] == ["libro uno.pdf", "pista.flac"]
    assert enlaces[0].url == "https://archive.org/download/item/libro%20uno.pdf" and enlaces[0].plugin == ""
    [uno] = ArchiveOrg().revisar("https://archive.org/download/item/libro.epub", s)
    assert uno.nombre == "libro.epub"
    assert [e.nombre for e in ArchiveOrg().revisar("https://archive.org/download/item/cd/", s)] == ["pista.flac"]
    with pytest.raises(LinkCaido):
        ArchiveOrg().revisar("https://archive.org/details/nada", fija(Respuesta(json_={})))


def test_sourceforge():
    url = "https://sourceforge.net/projects/p/files/v%201/a.zip/download"
    assert url_de_descarga(url) == "https://downloads.sourceforge.net/project/p/v%201/a.zip"
    latest = "https://sourceforge.net/projects/p/files/latest/download"
    assert url_de_descarga(latest) == latest
    s = fija(archivo("a.zip", 9))
    d = SourceForge().resolver(url, s)
    assert d.tamanio == 9 and "Mozilla" not in d.cabeceras["User-Agent"]
    assert s.pedidos[0][2]["headers"]["User-Agent"] == d.cabeceras["User-Agent"]
    with pytest.raises(EsperarServidor):
        SourceForge().revisar(url, fija(pagina("desafío", estado=403)))
    with pytest.raises(LinkCaido):
        SourceForge().revisar(url, fija(Respuesta(estado=404)))


# ─── Índices ─────────────────────────────────────────────────────────────────

def _apache(ruta, filas):
    cuerpo = "".join(f'<tr><td><a href="{h}">{h}</a></td><td>2020-01-02 03:04  </td><td>{t}</td></tr>'
                     for h, t in filas)
    return pagina(f'<title>Index of {ruta}</title><h1>Index of {ruta}</h1><table>'
                  f'<a href="?C=N;O=D">Name</a><a href="/">Parent Directory</a>{cuerpo}</table>')


def test_indice_recorre_hasta_tres_niveles_sin_salir():
    arbol = {
        "/pub/": [("a%20b.zip", "1.5K"), ("n1/", "-"), ("../", "-"), ("/otra/x.zip", "1"),
                  ("https://afuera.com/pub/y.zip", "1")],
        "/pub/n1/": [("b.zip", "220038"), ("n2/", "-"), ("/pub/", "-")],
        "/pub/n1/n2/": [("n3/", "-")],
        "/pub/n1/n2/n3/": [("c.zip", "2M"), ("n4/", "-")],
    }
    s = Sesion(lambda m, u, kw: _apache(u, arbol[re.sub(r"^https://e\.com", "", u)]))
    enlaces = Indice().revisar("https://e.com/pub/", s)
    assert [(e.nombre, e.paquete, e.tamanio) for e in enlaces] == [
        ("a b.zip", "pub", 1536), ("b.zip", "pub - n1", 220038), ("c.zip", "pub - n1 - n2 - n3", 2 * 1024**2)]
    assert enlaces[0].url == "https://e.com/pub/a%20b.zip" and enlaces[0].plugin == ""
    assert len(s.pedidos) == 4          # no entra a n4 ni sale de /pub/


def test_indice_de_nginx_y_tope(monkeypatch):
    filas = "".join(f'<a href="f{i}.tar.gz">f{i}.tar.gz</a>   05-Oct-2004 15:39   {1000 + i}\n' for i in range(30))
    s = fija(pagina(f"<title>Index of /d/</title><pre><a href='../'>../</a>\n{filas}</pre>"))
    assert [e.tamanio for e in Indice().revisar("https://e.com/d/", s)][:2] == [1000, 1001]
    monkeypatch.setattr("tdl.plugins._comun.MAXIMO_ARCHIVOS", 7)
    assert len(Indice().revisar("https://e.com/d/", s)) == 7


@pytest.mark.parametrize("respuesta", [
    pagina("<title>Mi blog</title><a href='x.zip'>x</a>"), Respuesta(b"hola", tipo="text/plain"),
    Respuesta(estado=404, tipo="text/html")])
def test_indice_una_pagina_comun_no_da_nada(respuesta):
    assert Indice().revisar("https://e.com/", fija(respuesta)) == []


def test_ningun_plugin_guarda_datos_personales():
    carpeta = os.path.dirname(plugins.__file__)
    for nombre in os.listdir(carpeta):
        if nombre.endswith(".py"):
            with open(os.path.join(carpeta, nombre), encoding="utf-8") as f:
                assert not re.search(r"[\w.]+@(gmail|hotmail|outlook)|C:\\Users", f.read()), nombre
