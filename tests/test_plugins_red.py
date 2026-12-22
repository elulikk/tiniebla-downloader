"""
Plugins contra los servidores de verdad, con links públicos (python -m pytest -m red).
Cada prueba baja a lo sumo 2 MB. Un link ajeno puede desaparecer: ahí hay que buscar otro.
"""
import threading
import time
import types

import pytest

from tdl import red
from tdl.motor import Descarga
from tdl.plugins.archiveorg import ArchiveOrg
from tdl.plugins.base import EsperarServidor, LinkCaido
from tdl.plugins.dropbox import Dropbox
from tdl.plugins.ftp import Ftp
from tdl.plugins.github import GitHubReleases
from tdl.plugins.googledrive import GoogleDrive
from tdl.plugins.indice import Indice
from tdl.plugins.mediafire import MediaFire
from tdl.plugins.mega import Mega
from tdl.plugins.pixeldrain import Pixeldrain
from tdl.plugins.sourceforge import SourceForge

pytestmark = pytest.mark.red
TROZO = 100_000


@pytest.fixture()
def s():
    sesion = red.sesion()
    yield sesion
    sesion.close()


def trozo(url, desde=0, cuantos=TROZO, cabeceras=None) -> bytes:
    """Unos bytes del archivo, con una sesión nueva (como el motor)."""
    for intento in range(3):
        with red.sesion() as s, s.get(url, headers={**(cabeceras or {}), "Range": f"bytes={desde}-{desde + cuantos - 1}"},
                                      stream=True, timeout=60) as r:
            if r.status_code >= 500 and intento < 2:     # algunos espejos fallan de a ratos
                time.sleep(3)
                continue
            assert r.status_code in (200, 206), r.status_code
            return r.raw.read(cuantos)


def test_google_drive(s):
    url = "https://drive.google.com/file/d/1l_5RK28JRL19wpT22B-DY9We3TVXnnQQ/view"
    [e] = GoogleDrive().revisar(url, s)
    assert e.nombre == "fcn8s_from_caffe.npz" and e.tamanio > 400_000_000
    assert trozo(GoogleDrive().resolver(url, s).url).startswith(b"PK")


def test_dropbox_archivo(s):
    url = ("https://www.dropbox.com/s/nelirfsxnmcfbfh/youtube-dl%20test%20video%20%27%C3%A4%22BaW_jenozKc.mp4?dl=0")
    [e] = Dropbox().revisar(url, s)
    assert e.tamanio == 1601434 and e.nombre.endswith(".mp4")
    assert b"ftyp" in trozo(Dropbox().resolver(url, s).url)


def test_dropbox_carpeta(s):
    url = "https://www.dropbox.com/scl/fo/xp6xnn0o3lgun150jreyb/h?rlkey=1zqvzbyfv8um4ky32h1ws0vkf"
    [e] = Dropbox().revisar(url, s)
    assert e.nombre.endswith(".zip")
    assert trozo(Dropbox().resolver(url, s).url).startswith(b"PK")


def test_mediafire_archivo(s):
    url = "https://www.mediafire.com/file/4vz70wcgike7w25/code.txt/file"
    [e] = MediaFire().revisar(url, s)
    assert (e.nombre, e.tamanio) == ("code.txt", 2342)
    d = MediaFire().resolver(url, s)
    assert len(trozo(d.url, cabeceras=d.cabeceras)) == 2342


def test_mediafire_carpeta(s):
    enlaces = MediaFire().revisar("https://www.mediafire.com/folder/iwy4fpf2i9jjs/social_user_account_profile", s)
    assert len(enlaces) == 2 and all(e.tamanio for e in enlaces)
    d = MediaFire().resolver(enlaces[0].url, s)
    assert len(trozo(d.url, cabeceras=d.cabeceras)) == TROZO


def test_mega_archivo_descifrado_por_partes(s):
    url = "https://mega.nz/#!hYVmXKqL!r0d0-WRnFwulR_shhuEDwrY1Vo103-am1MyUy8oV6Ps"
    [e] = Mega().revisar(url, s)
    assert e.tamanio == 16097
    d = Mega().resolver(url, s)
    entero = d.descifrar(0)(trozo(d.url, 0, 16097))
    assert entero.startswith(b"\x89PNG") and entero.endswith(b"IEND\xaeB`\x82")
    assert d.descifrar(1001)(trozo(d.url, 1001, 5000)) == entero[1001:6001]


def test_mega_carpeta(s):
    enlaces = Mega().revisar("https://mega.nz/folder/iAslBZqI#gaLmRxpNGiy2v7Op89txcA", s)
    torrent = next(e for e in enlaces if e.nombre.endswith(".torrent") and e.tamanio < TROZO * 3)
    d = Mega().resolver(torrent.url, s)
    assert d.descifrar(0)(trozo(d.url, 0, 100)).startswith(b"d8:announce")


def test_pixeldrain_archivo(s):
    [e] = Pixeldrain().revisar("https://pixeldrain.com/u/1uvMbUoG", s)
    assert e.nombre == "seekbar.mp4"
    try:
        d = Pixeldrain().resolver(e.url, s)
    except EsperarServidor as limite:
        pytest.skip(str(limite))
    assert b"ftyp" in trozo(d.url)


def test_pixeldrain_lista(s):
    assert len(Pixeldrain().revisar("https://pixeldrain.com/l/A4WriEkv", s)) == 2


def test_github(s):
    try:
        enlaces = GitHubReleases().revisar("https://github.com/yt-dlp/yt-dlp/releases/latest", s)
    except EsperarServidor as limite:
        pytest.skip(str(limite))
    sumas = next(e for e in enlaces if e.nombre == "SHA2-256SUMS")
    assert b"yt-dlp" in trozo(sumas.url)


def test_archiveorg(s):
    [e] = ArchiveOrg().revisar("https://archive.org/details/BigBuckBunny_124", s)
    assert e.nombre.endswith(".torrent")
    assert trozo(e.url).startswith(b"d8:announce")


def test_sourceforge(s):
    url = "https://sourceforge.net/projects/sevenzip/files/7-Zip/23.01/7z2301-src.tar.xz/download"
    [e] = SourceForge().revisar(url, s)
    assert e.tamanio == 1378588
    d = SourceForge().resolver(url, s)
    assert trozo(d.url, cabeceras=d.cabeceras).startswith(b"\xfd7zXZ")


def test_indice_apache_y_nginx(s):
    apache = Indice().revisar("https://ftp.gnu.org/gnu/hello/", s)
    assert any(e.nombre == "hello-1.3.tar.gz" for e in apache)
    assert trozo(apache[0].url, cuantos=2) == b"\x1f\x8b"
    assert len(Indice().revisar("https://nginx.org/download/", s)) > 500
    assert Indice().revisar("https://www.python.org/", s) == []


@pytest.mark.parametrize("url", ["ftp://demo:password@test.rebex.net/pub/example/",
                                 "ftps://demo:password@test.rebex.net/pub/example/",
                                 "ftp://ftp.gnu.org/gnu/hello/"])
def test_ftp(url, tmp_path):
    enlaces = Ftp().revisar(url, None)
    elegido = next(e for e in enlaces if 1000 < e.tamanio < 100_000)
    d = Descarga(url=elegido.url, carpeta=str(tmp_path))
    gestor = types.SimpleNamespace(limitador=red.Limitador(0))
    Ftp().bajar(d, gestor, threading.Event())
    with open(d.ruta_parcial, "rb") as f:
        entero = f.read()
    assert len(entero) == elegido.tamanio
    with open(d.ruta_parcial, "r+b") as f:      # retoma desde el medio
        f.truncate(len(entero) // 2)
    Ftp().bajar(d, gestor, threading.Event())
    with open(d.ruta_parcial, "rb") as f:
        assert f.read() == entero


@pytest.mark.parametrize("plugin, url", [
    (GoogleDrive(), "https://drive.google.com/file/d/1aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/view"),
    (Dropbox(), "https://www.dropbox.com/s/zzzzzzzzzzzzzzz/x.bin?dl=0"),
    (MediaFire(), "https://www.mediafire.com/file/zzzzzzzzzzzzzzz/x/file"),
    (Pixeldrain(), "https://pixeldrain.com/u/zzzzzzzz"),
    (ArchiveOrg(), "https://archive.org/details/tdl-item-que-no-existe-000"),
])
def test_links_que_no_existen(plugin, url, s):
    with pytest.raises(LinkCaido):
        plugin.revisar(url, s)
