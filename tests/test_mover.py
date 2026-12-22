"""Mover descargas a otra carpeta: cada tipo, cada estado y cada cosa que puede salir mal."""
import errno
import hashlib
import http.server
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from collections import namedtuple

import pytest

from tdl import mover
from tdl.config import Ajustes
from tdl.motor import BAJANDO, COLA, ERROR, ESPERA, EXTRAYENDO, LISTA, PAUSADA, Gestor
from test_plugins_ftp import GRANDE, ftp  # noqa: F401  (el servidor FTP de mentira)

DATOS = os.urandom(6_000_000)


@pytest.fixture()
def gestor(tmp_path, monkeypatch):
    monkeypatch.setenv("TDL_DATA_DIR", str(tmp_path / "datos"))
    g = Gestor(Ajustes(carpeta_descargas=str(tmp_path / "origen"), simultaneas=2, auto_extraer=False))
    yield g
    g.cerrar()


@pytest.fixture()
def web():
    class M(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *_):
            pass

        def do_GET(self):
            m = re.match(r"bytes=(\d+)-(\d*)", self.headers.get("Range", ""))
            a, b = (int(m[1]), int(m[2] or len(DATOS) - 1)) if m else (0, len(DATOS) - 1)
            self.send_response(206 if m else 200)
            self.send_header("Content-Type", "video/mp4" if self.path.endswith(".mp4") else "application/octet-stream")
            self.send_header("Content-Length", str(b - a + 1))
            self.send_header("Accept-Ranges", "bytes")
            if m:
                self.send_header("Content-Range", f"bytes {a}-{b}/{len(DATOS)}")
            self.end_headers()
            try:
                self.wfile.write(DATOS[a:b + 1])
            except OSError:
                pass
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), M)
    s.daemon_threads = True
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_port}/"
    s.shutdown()


def _hasta(g, cond, segundos=30):
    limite = time.time() + segundos
    while not cond():
        assert time.time() < limite, [(d.nombre, d.estado, d.detalle, d.bajado, d.moviendo) for d in g.descargas]
        g.tick()
        time.sleep(0.02)


def _mover(g, descargas, destino):
    m = g.mover(descargas, str(destino))
    assert m is not None
    _hasta(g, lambda: m.lista.is_set())
    return m


def _escribir(ruta, contenido=b"hola"):
    os.makedirs(os.path.dirname(str(ruta)), exist_ok=True)
    with open(ruta, "wb") as f:
        f.write(contenido)
    return str(ruta)


def _leer(ruta):
    with open(ruta, "rb") as f:
        return f.read()


def _terminada(g, nombre, contenido=b"hola", **campos):
    d = g.agregar("http://x/" + nombre, nombre=nombre, iniciar=False)
    _escribir(d.ruta, contenido)
    d.estado, d.bajado, d.tamanio = LISTA, len(contenido), len(contenido)
    for k, v in campos.items():
        setattr(d, k, v)
    return d


def _otro_disco(monkeypatch):
    """Como si el destino fuera otro disco: el cambio de nombre directo falla, el del temporal no."""
    real = mover._renombrar

    def falso(origen, destino):
        if not origen.endswith(mover.TEMPORAL):
            raise OSError(errno.EXDEV, "otro disco")
        real(origen, destino)
    monkeypatch.setattr(mover, "_renombrar", falso)


def _sin_restos(carpeta):
    return not [a for _b, _c, archivos in os.walk(carpeta) for a in archivos if a.endswith(mover.TEMPORAL)]


@pytest.fixture(params=["mismo disco", "otro disco"])
def disco(request, monkeypatch):
    if request.param == "otro disco":
        _otro_disco(monkeypatch)
    return request.param


# ─── Terminadas ───────────────────────────────────────────────────────────────

def test_terminada_y_el_ajuste_general_no_cambia(gestor, tmp_path, disco):
    d = _terminada(gestor, "a.bin", DATOS)
    vieja = d.ruta
    general = gestor.ajustes.carpeta_descargas
    m = _mover(gestor, [d], tmp_path / "nueva")
    assert m.movidas == ["a.bin"] and not m.fallas and not m.avisos
    assert d.ruta == str(tmp_path / "nueva" / "a.bin") and _leer(d.ruta) == DATOS and not os.path.exists(vieja)
    assert d.estado == LISTA and not d.mudanza and not d.moviendo and _sin_restos(tmp_path)
    assert gestor.ajustes.carpeta_descargas == general
    assert Gestor(gestor.ajustes).buscar(d.id).carpeta == str(tmp_path / "nueva")       # quedó guardado


def test_no_pisa_lo_que_ya_estaba(gestor, tmp_path, disco):
    d = _terminada(gestor, "a.bin", b"la mia")
    _escribir(tmp_path / "nueva" / "a.bin", b"de otro")
    _mover(gestor, [d], tmp_path / "nueva")
    assert d.nombre == "a (1).bin" and _leer(d.ruta) == b"la mia"
    assert _leer(tmp_path / "nueva" / "a.bin") == b"de otro"


def test_falta_el_archivo_y_las_demas_siguen(gestor, tmp_path):
    a, b, c = (_terminada(gestor, n) for n in ("a.bin", "b.bin", "c.bin"))
    os.remove(b.ruta)
    m = _mover(gestor, [a, b, c], tmp_path / "nueva")
    assert m.movidas == ["a.bin", "c.bin"] and [n for n, _ in m.fallas] == ["b.bin"]
    assert "no encontré" in m.fallas[0][1] and b.carpeta == str(tmp_path / "origen")


def test_destino_igual_al_origen(gestor, tmp_path):
    d = _terminada(gestor, "a.bin")
    m = _mover(gestor, [d], tmp_path / "origen")
    assert not m.fallas and "ya estaba" in m.avisos[0][1] and d.nombre == "a.bin" and os.path.isfile(d.ruta)


def test_no_hay_permiso(gestor, tmp_path, monkeypatch):
    d = _terminada(gestor, "a.bin")
    real = os.makedirs

    def negado(ruta, *a, **k):
        if ruta == str(tmp_path / "nueva"):
            raise PermissionError(errno.EACCES, "negado")
        real(ruta, *a, **k)
    monkeypatch.setattr(mover.os, "makedirs", negado)
    m = _mover(gestor, [d], tmp_path / "nueva")
    assert "permiso" in m.fallas[0][1] and os.path.isfile(d.ruta) and d.carpeta == str(tmp_path / "origen")


@pytest.mark.skipif(sys.platform != "win32", reason="Windows no deja mover un archivo abierto")
def test_archivo_en_uso(gestor, tmp_path):
    d, otra = _terminada(gestor, "a.bin"), _terminada(gestor, "b.bin")
    with open(d.ruta, "rb"):
        m = _mover(gestor, [d, otra], tmp_path / "nueva")
    assert [n for n, _ in m.fallas] == ["a.bin"] and "en uso" in m.fallas[0][1]
    assert os.path.isfile(tmp_path / "origen" / "a.bin") and m.movidas == ["b.bin"]
    assert not os.path.exists(tmp_path / "nueva" / "a.bin") and not d.mudanza


def test_disco_lleno_antes_de_copiar(gestor, tmp_path, monkeypatch):
    d = _terminada(gestor, "a.bin", DATOS)
    _otro_disco(monkeypatch)
    uso = namedtuple("uso", "total used free")
    monkeypatch.setattr(mover.shutil, "disk_usage", lambda _r: uso(10, 10, 0))
    m = _mover(gestor, [d], tmp_path / "nueva")
    assert "no hay espacio" in m.fallas[0][1] and _leer(d.ruta) == DATOS
    assert not os.path.exists(tmp_path / "nueva")


def test_disco_lleno_en_la_mitad_de_la_copia(gestor, tmp_path, monkeypatch):
    d = _terminada(gestor, "a.bin", DATOS)
    _otro_disco(monkeypatch)
    monkeypatch.setattr(mover, "BLOQUE", 1_000_000)

    def lleno(_f):
        raise OSError(errno.ENOSPC, "lleno")
    monkeypatch.setattr(mover.os, "fsync", lleno)
    m = _mover(gestor, [d], tmp_path / "nueva")
    assert "no hay espacio" in m.fallas[0][1] and _leer(d.ruta) == DATOS and d.carpeta == str(tmp_path / "origen")
    assert not os.path.exists(tmp_path / "nueva") and _sin_restos(tmp_path)


def test_copia_de_otro_tamanio_no_borra_el_original(gestor, tmp_path, monkeypatch):
    d = _terminada(gestor, "a.bin", DATOS)
    _otro_disco(monkeypatch)
    real = os.path.getsize
    monkeypatch.setattr(mover.os.path, "getsize", lambda r: real(r) - (1 if r.endswith(mover.TEMPORAL) else 0))
    m = _mover(gestor, [d], tmp_path / "nueva")
    assert "otro tamaño" in m.fallas[0][1] and os.path.isfile(d.ruta) and _sin_restos(tmp_path)


def test_cancelar_en_la_mitad(gestor, tmp_path, monkeypatch):
    d, otra = _terminada(gestor, "a.bin", DATOS), _terminada(gestor, "b.bin")
    _otro_disco(monkeypatch)
    monkeypatch.setattr(mover, "BLOQUE", 100_000)
    real = mover.Mudanza._copiar_archivo

    def lento(self, origen, destino, avanzar):
        def despacio(n):
            self.cancelar()
            avanzar(n)
        real(self, origen, destino, despacio)
    monkeypatch.setattr(mover.Mudanza, "_copiar_archivo", lento)
    m = _mover(gestor, [d, otra], tmp_path / "nueva")
    assert [n for n, _ in m.fallas] == ["a.bin", "b.bin"] and not m.movidas
    assert _leer(d.ruta) == DATOS and os.path.isfile(otra.ruta) and _sin_restos(tmp_path)


def test_cerrar_el_programa_en_la_mitad(gestor, tmp_path, monkeypatch):
    d = _terminada(gestor, "a.bin", DATOS)
    _otro_disco(monkeypatch)
    monkeypatch.setattr(mover, "BLOQUE", 100_000)
    empezo = threading.Event()
    real = mover.Mudanza._copiar_archivo

    def lento(self, origen, destino, avanzar):
        def despacio(n):
            empezo.set()
            time.sleep(0.05)
            avanzar(n)
        real(self, origen, destino, despacio)
    monkeypatch.setattr(mover.Mudanza, "_copiar_archivo", lento)
    gestor.mover([d], str(tmp_path / "nueva"))
    assert empezo.wait(10)
    gestor.cerrar()
    assert _leer(d.ruta) == DATOS and _sin_restos(tmp_path) and not os.path.exists(tmp_path / "nueva" / "a.bin")
    otro = Gestor(gestor.ajustes).buscar(d.id)
    assert otro.carpeta == str(tmp_path / "origen") and not otro.mudanza


@pytest.mark.parametrize("corte", ["renombrado", "temporal a medias", "copia entera"])
def test_se_apago_la_maquina_en_la_mitad(gestor, tmp_path, corte):
    """Queda anotado en descargas.json; al volver a abrir todo vuelve a donde dice la lista."""
    d = _terminada(gestor, "a.bin", DATOS)
    origen, final = d.ruta, str(tmp_path / "nueva" / "a.bin")
    temporal = f"{final}.{d.id}{mover.TEMPORAL}"
    os.makedirs(tmp_path / "nueva")
    d.mudanza = {"pares": [[origen, final, temporal]]}
    gestor.guardar()
    if corte == "renombrado":
        os.rename(origen, final)
    elif corte == "temporal a medias":
        _escribir(temporal, DATOS[:1000])
    else:
        shutil.copy2(origen, final)
    otro = Gestor(gestor.ajustes).buscar(d.id)
    assert not otro.mudanza and _leer(otro.ruta) == DATOS
    assert not os.path.exists(final) and not os.path.exists(temporal)


def test_al_recuperar_no_borra_un_archivo_ajeno(gestor, tmp_path):
    d = _terminada(gestor, "a.bin", b"mio")
    final = _escribir(tmp_path / "nueva" / "a.bin", b"ajeno, de otro tamanio")
    d.mudanza = {"pares": [[d.ruta, final, final + mover.TEMPORAL]]}
    gestor.guardar()
    Gestor(gestor.ajustes)
    assert _leer(final) == b"ajeno, de otro tamanio" and _leer(d.ruta) == b"mio"


@pytest.mark.skipif(sys.platform != "win32", reason="discos de Windows")
def test_entre_dos_discos_de_verdad(gestor, tmp_path):
    """Sin simular nada: del disco temporal al disco del proyecto."""
    aca = os.path.dirname(os.path.abspath(__file__))
    if os.path.splitdrive(aca)[0].lower() == os.path.splitdrive(str(tmp_path))[0].lower():
        pytest.skip("hay un solo disco")
    with tempfile.TemporaryDirectory(prefix="tdl-prueba-", dir=os.path.dirname(aca)) as destino:
        d = _terminada(gestor, "a.bin", DATOS)
        carpeta = _con_extraccion(gestor, "paq.zip")
        vieja, extraida = d.ruta, carpeta.extraida_en
        m = _mover(gestor, [d, carpeta], destino)
        assert not m.fallas and not m.avisos, (m.fallas, m.avisos)
        assert _leer(d.ruta) == DATOS and not os.path.exists(vieja) and not os.path.exists(extraida)
        assert _leer(os.path.join(carpeta.extraida_en, "sub", "b.txt")) == b"dos" and _sin_restos(destino)


# ─── Lo que se extrajo ────────────────────────────────────────────────────────

def _con_extraccion(g, nombre, borrado=False):
    from tdl import extractor
    d = g.agregar("http://x/" + nombre, nombre=nombre, iniciar=False)
    os.makedirs(d.carpeta, exist_ok=True)
    with zipfile.ZipFile(d.ruta, "w") as z:
        z.writestr("a.txt", "uno")
        z.writestr("sub/b.txt", "dos")
    d.estado, d.extraida_en = LISTA, extractor.extraer(d.ruta)
    if borrado:
        os.remove(d.ruta)
    return d


@pytest.mark.parametrize("borrado", [False, True])
def test_mueve_lo_extraido(gestor, tmp_path, disco, borrado):
    d = _con_extraccion(gestor, "paq.zip", borrado)
    vieja = d.extraida_en
    m = _mover(gestor, [d], tmp_path / "nueva")
    assert not m.fallas and not m.avisos, (m.fallas, m.avisos)
    assert d.extraida_en == str(tmp_path / "nueva" / "paq") and not os.path.exists(vieja)
    assert _leer(os.path.join(d.extraida_en, "sub", "b.txt")) == b"dos"
    assert os.path.isfile(d.ruta) is not borrado and _sin_restos(tmp_path)


def test_carpeta_extraida_con_nombre_ocupado(gestor, tmp_path):
    d = _con_extraccion(gestor, "paq.zip")
    _escribir(tmp_path / "nueva" / "paq" / "ajeno.txt")
    _mover(gestor, [d], tmp_path / "nueva")
    assert d.extraida_en == str(tmp_path / "nueva" / "paq (1)")
    assert os.listdir(tmp_path / "nueva" / "paq") == ["ajeno.txt"]
    m = _mover(gestor, [d], tmp_path / "tercera")       # con «(1)» sigue sabiendo que es suya
    assert not m.avisos and os.path.isfile(os.path.join(d.extraida_en, "a.txt"))


def test_no_mueve_una_extraccion_dudosa(gestor, tmp_path):
    """La anotada no está donde la crea el programa: se mueve el comprimido y se avisa."""
    d = _terminada(gestor, "paq.zip")
    ajena = os.path.dirname(_escribir(tmp_path / "fotos" / "mias.txt"))
    d.extraida_en = ajena
    m = _mover(gestor, [d], tmp_path / "nueva")
    assert os.path.isfile(os.path.join(ajena, "mias.txt")) and d.extraida_en == ajena
    assert "dejó donde estaba" in m.avisos[0][1] and d.carpeta == str(tmp_path / "nueva")


def test_no_mueve_una_extraccion_con_otra_descarga_adentro(gestor, tmp_path):
    d = _con_extraccion(gestor, "paq.zip")
    otra = gestor.agregar("http://x/y", nombre="y", carpeta=d.extraida_en, iniciar=False)
    m = _mover(gestor, [d], tmp_path / "nueva")
    assert os.path.isdir(otra.carpeta) and m.avisos


def test_destino_adentro_de_lo_que_se_mueve(gestor, tmp_path):
    d = _con_extraccion(gestor, "paq.zip")
    m = _mover(gestor, [d], os.path.join(d.extraida_en, "sub"))
    assert "adentro" in m.fallas[0][1] and os.path.isfile(d.ruta)
    assert os.path.isfile(os.path.join(d.extraida_en, "a.txt"))


@pytest.mark.skipif(sys.platform != "win32", reason="uniones de Windows")
def test_no_sigue_uniones(gestor, tmp_path, monkeypatch):
    d = _con_extraccion(gestor, "paq.zip")
    ajena = os.path.dirname(_escribir(tmp_path / "fotos" / "mias.txt"))
    subprocess.run(["cmd", "/c", "mklink", "/J", os.path.join(d.extraida_en, "atajo"), ajena], check=True,
                   capture_output=True)
    _otro_disco(monkeypatch)
    m = _mover(gestor, [d], tmp_path / "nueva")
    assert "enlazados" in m.fallas[0][1] and os.path.isfile(os.path.join(ajena, "mias.txt"))
    assert os.path.isfile(d.ruta) and os.path.isfile(os.path.join(d.extraida_en, "a.txt")) and _sin_restos(tmp_path)


def test_si_falla_la_segunda_parte_vuelve_la_primera(gestor, tmp_path, monkeypatch):
    d = _con_extraccion(gestor, "paq.zip")
    real = mover._renombrar

    def falla_la_carpeta(origen, destino):
        if os.path.isdir(origen):
            raise PermissionError(errno.EACCES, "en uso")
        real(origen, destino)
    monkeypatch.setattr(mover, "_renombrar", falla_la_carpeta)
    m = _mover(gestor, [d], tmp_path / "nueva")
    assert m.fallas and os.path.isfile(d.ruta) and os.path.isdir(d.extraida_en)
    assert not os.path.exists(tmp_path / "nueva") and not d.mudanza


def test_extrayendo_no_se_toca(gestor, tmp_path):
    d = _terminada(gestor, "a.zip", estado=EXTRAYENDO)
    m = _mover(gestor, [d], tmp_path / "nueva")
    assert "extrayendo" in m.fallas[0][1] and os.path.isfile(d.ruta)


# ─── A medias ─────────────────────────────────────────────────────────────────

def test_http_bajando_sigue_donde_estaba(gestor, web, tmp_path, disco):
    d = gestor.agregar(web + "a.bin")
    d.limite_kbs = 1500
    _hasta(gestor, lambda: d.bajado > 1_500_000)
    viejo, antes = d.ruta_parcial, d.bajado
    m = _mover(gestor, [d], tmp_path / "nueva")
    assert not m.fallas, m.fallas
    assert d.carpeta == str(tmp_path / "nueva") and not os.path.exists(viejo) and d.bajado >= antes
    assert d.estado in (COLA, BAJANDO)
    d.limite_kbs = 0
    _hasta(gestor, lambda: d.estado == LISTA)
    assert hashlib.sha256(_leer(d.ruta)).digest() == hashlib.sha256(DATOS).digest()


@pytest.mark.parametrize("estado", [PAUSADA, COLA, ERROR, ESPERA])
def test_a_medias_queda_en_el_estado_que_tenia(gestor, tmp_path, estado):
    d = gestor.agregar("http://127.0.0.1:1/a.bin", nombre="a.bin", iniciar=False)
    _escribir(d.ruta_parcial, b"medio")
    _escribir(d.ruta, b"ajeno: todavia no es de la descarga")
    d.bajado, d.estado, d.espera_hasta = 5, estado, time.time() + 999
    gestor.ajustes.simultaneas = 0
    m = _mover(gestor, [d], tmp_path / "nueva")
    assert not m.fallas and d.estado == estado and _leer(d.ruta_parcial) == b"medio"
    assert os.path.isfile(tmp_path / "origen" / "a.bin")      # lo terminado con ese nombre no era suyo


def test_a_medias_sin_su_parcial(gestor, tmp_path):
    d = gestor.agregar("http://x/a.bin", nombre="a.bin", iniciar=False)
    d.bajado = 100
    m = _mover(gestor, [d], tmp_path / "nueva")
    assert "falta" in m.fallas[0][1] and d.carpeta == str(tmp_path / "origen")


def test_en_cola_solo_cambia_el_destino_sin_tomar_nombres_ajenos(gestor, tmp_path):
    d = gestor.agregar("http://x/a.bin", nombre="a.bin", iniciar=False)
    _escribir(tmp_path / "nueva" / "a.bin.tdpart", b"de otro")
    m = _mover(gestor, [d], tmp_path / "nueva")
    assert not m.fallas and d.carpeta == str(tmp_path / "nueva") and d.nombre == "a (1).bin" and d.estado == PAUSADA


def test_ftp_a_medias_retoma(gestor, ftp, tmp_path):
    base, cfg = ftp
    d = gestor.agregar(base + "/pub/grande.bin", nombre="grande.bin", iniciar=False, plugin="ftp")
    _escribir(d.ruta_parcial, GRANDE[:200_000])
    d.bajado, d.tamanio = 200_000, len(GRANDE)
    _mover(gestor, [d], tmp_path / "nueva")
    gestor.iniciar(d)
    _hasta(gestor, lambda: d.estado in (LISTA, ERROR))
    assert d.estado == LISTA, d.detalle
    assert "REST 200000" in cfg.ordenes and _leer(tmp_path / "nueva" / "grande.bin") == GRANDE


def test_mientras_se_mueve_no_arranca_ni_se_quita(gestor, tmp_path, monkeypatch):
    d, cola = _terminada(gestor, "a.bin", DATOS), gestor.agregar("http://127.0.0.1:1/b", nombre="b", iniciar=False)
    _otro_disco(monkeypatch)
    suelta = threading.Event()
    real = mover.Mudanza._copiar_archivo

    def frenado(self, origen, destino, avanzar):
        suelta.wait(10)
        real(self, origen, destino, avanzar)
    monkeypatch.setattr(mover.Mudanza, "_copiar_archivo", frenado)
    m = gestor.mover([d, cola], str(tmp_path / "nueva"))
    _hasta(gestor, lambda: d.moviendo == "moviendo")
    assert gestor.quitar(d, True) is False and d in gestor.descargas and os.path.isfile(d.ruta)
    assert gestor.mover([cola], str(tmp_path)) is None and gestor.quitar_terminadas() == 0
    gestor.iniciar(cola)
    gestor.tick()
    assert cola.estado == COLA and not gestor.corriendo(cola)
    suelta.set()
    _hasta(gestor, lambda: m.lista.is_set())
    assert not m.fallas and cola.carpeta == str(tmp_path / "nueva") and not cola.moviendo


# ─── Video ────────────────────────────────────────────────────────────────────

def test_video_bajando_con_ytdlp_de_verdad(gestor, web, tmp_path, disco):
    d = gestor.agregar(web + "peli.mp4", tipo="video")
    d.limite_kbs = 1000
    _hasta(gestor, lambda: d.bajado > 1_500_000 and d.parciales, 60)
    antes = sorted(os.listdir(d.carpeta))
    assert any(n.endswith(".part") for n in antes), antes
    _escribir(os.path.join(d.carpeta, "peli ajena.mp4"))
    m = _mover(gestor, [d], tmp_path / "nueva")
    assert not m.fallas, m.fallas
    assert os.listdir(tmp_path / "origen") == ["peli ajena.mp4"]
    assert sorted(os.listdir(tmp_path / "nueva")) == antes
    d.limite_kbs = 0
    _hasta(gestor, lambda: d.estado in (LISTA, ERROR), 60)
    assert d.estado == LISTA, d.detalle
    assert d.carpeta == str(tmp_path / "nueva") and _leer(d.ruta) == DATOS


def _video_a_medias(g, *archivos):
    d = g.agregar("http://x/v", nombre="Mi video", tipo="video", iniciar=False)
    for a in archivos:
        _escribir(os.path.join(d.carpeta, a), a.encode())
    d.bajado = 10
    return d


def test_video_con_pistas_separadas(gestor, tmp_path):
    base = "Mi video. parte 2 [abc] 720p"
    suyos = [f"{base}.f137.mp4", f"{base}.f140.m4a.part", f"{base}.f140.m4a.ytdl", f"{base}.f140.m4a.part-Frag3.part"]
    d = _video_a_medias(gestor, *suyos, "Mi video. parte 2 [abc].mp4", f"{base} copia.mp4", "notas.txt")
    d.parcial = os.path.join(d.carpeta, f"{base}.f140.m4a.part")
    m = _mover(gestor, [d], tmp_path / "nueva")
    assert not m.fallas and sorted(os.listdir(tmp_path / "nueva")) == sorted(suyos)
    assert sorted(os.listdir(tmp_path / "origen")) == sorted(
        ["Mi video. parte 2 [abc].mp4", f"{base} copia.mp4", "notas.txt"])
    assert Gestor(gestor.ajustes).buscar(d.id).parciales == [f"{base}.f140.m4a.part"]


def test_video_con_nombres_ocupados_va_a_una_subcarpeta(gestor, tmp_path):
    d = _video_a_medias(gestor, "V [1].mp4.part")
    d.parcial = os.path.join(d.carpeta, "V [1].mp4.part")
    _escribir(tmp_path / "nueva" / "V [1].mp4", b"otra bajada")
    m = _mover(gestor, [d], tmp_path / "nueva")
    assert d.carpeta == str(tmp_path / "nueva" / "V [1]") and m.avisos
    assert _leer(tmp_path / "nueva" / "V [1].mp4") == b"otra bajada"
    assert os.listdir(d.carpeta) == ["V [1].mp4.part"]


def test_video_del_que_no_se_saben_los_parciales(gestor, tmp_path):
    d = _video_a_medias(gestor, "algo.mp4.part")
    m = _mover(gestor, [d], tmp_path / "nueva")
    assert "no sé cuáles" in m.fallas[0][1] and d.carpeta == str(tmp_path / "origen")
    assert os.listdir(d.carpeta) == ["algo.mp4.part"]


def test_video_terminado(gestor, tmp_path):
    d = _terminada(gestor, "V [1].mp4", tipo="video")
    _mover(gestor, [d], tmp_path / "nueva")
    assert d.ruta == str(tmp_path / "nueva" / "V [1].mp4") and os.path.isfile(d.ruta)
