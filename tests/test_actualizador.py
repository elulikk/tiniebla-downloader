"""
El actualizador de la copia sin Git, contra un servidor local que hace de GitHub.
Nada toca el registro real, los datos reales ni la carpeta del proyecto: todo va a tmp_path.
"""
import io
import json
import os
import subprocess
import sys
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from tdl import actualizador, config, reemplazo, videos
from tdl.actualizador import Actualizador, Cancelada, ErrorActualizacion, Servidor

RAIZ_REAL = config.RAIZ_PROYECTO
COMMIT = "a" * 40


def programa(version: str, extra: dict | None = None) -> dict:
    """Un programa de mentira, con los módulos que revisa el actualizador."""
    archivos = {
        "main.py": f"print('{version}')\n",
        "requirements.txt": "# nada\n",
        "tdl/__init__.py": "",
        "tdl/config.py": f'APP_VERSION = "{version}"\n',
        "tdl/changelog.py": "class Version:\n    def __init__(self, **k): pass\n\n\nTODAS = [\n"
                            f"    Version(numero='{version}', titulo='Nueva', resumen='r', cambios=[('nuevo', 'x')]),\n]\n",
        "tdl/motor.py": "",
        "tdl/actualizador.py": "",
        "ui/__init__.py": "",
        "ui/ventana.py": "",
    }
    archivos.update(extra or {})
    return {k: v for k, v in archivos.items() if v is not None}


def escribir(carpeta, archivos: dict) -> None:
    for ruta, contenido in archivos.items():
        destino = os.path.join(carpeta, ruta)
        os.makedirs(os.path.dirname(destino), exist_ok=True)
        with open(destino, "w", encoding="utf-8", newline="") as f:
            f.write(contenido)


def leer_arbol(carpeta) -> dict:
    salida = {}
    for relativo in reemplazo.archivos_de(str(carpeta)):
        with open(os.path.join(carpeta, relativo), encoding="utf-8", newline="") as f:
            salida[relativo.replace(os.sep, "/")] = f.read()
    return salida


def armar_zip(archivos: dict, raiz: str | None = "tiniebla-downloader-" + COMMIT) -> bytes:
    memoria = io.BytesIO()
    with zipfile.ZipFile(memoria, "w") as zf:
        for ruta, contenido in archivos.items():
            zf.writestr(f"{raiz}/{ruta}" if raiz else ruta, contenido)
    return memoria.getvalue()


class GitHubFalso:
    def __init__(self):
        self.archivos: dict = {}
        self.zip: bytes | None = None
        self.cortar = False
        self.lento = threading.Event()         # si está puesto, el zip llega de a poco y no termina
        self.lento_activo = False
        self.estado = 200
        self.pedidos: list[str] = []
        self.fin = threading.Event()
        falso = self

        class Pedido(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                falso.atender(self)

        self.servidor = ThreadingHTTPServer(("127.0.0.1", 0), Pedido)
        self.servidor.daemon_threads = True
        threading.Thread(target=self.servidor.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{self.servidor.server_address[1]}"
        self.direcciones = Servidor(api=base + "/api", crudo=base + "/crudo", zips=base + "/zips", repo="yo/app")

    def publicar(self, archivos: dict) -> None:
        self.archivos, self.zip = archivos, armar_zip(archivos)

    def atender(self, p):
        self.pedidos.append(p.path)
        cuerpo = None
        if p.path == "/api/repos/yo/app/commits/main":
            cuerpo = COMMIT.encode()
        elif p.path.startswith(f"/crudo/yo/app/{COMMIT}/"):
            texto = self.archivos.get(p.path.split(f"{COMMIT}/", 1)[1])
            cuerpo = None if texto is None else texto.encode()
        elif p.path == f"/zips/yo/app/zip/{COMMIT}":
            cuerpo = self.zip
        if cuerpo is None or self.estado != 200:
            p.send_response(self.estado if self.estado != 200 else 404)
            if self.estado == 403:
                p.send_header("x-ratelimit-remaining", "0")
            p.end_headers()
            return
        es_zip = p.path.startswith("/zips/")
        p.send_response(200)
        p.send_header("Content-Length", str(len(cuerpo)))
        p.end_headers()
        if es_zip and self.cortar:
            p.wfile.write(cuerpo[:len(cuerpo) // 2])
            p.close_connection = True
        elif es_zip and self.lento_activo:
            try:
                for i in range(0, len(cuerpo), 1024):
                    p.wfile.write(cuerpo[i:i + 1024])
                    p.wfile.flush()
                    if self.fin.wait(0.05):
                        return
            except OSError:
                pass
        else:
            p.wfile.write(cuerpo)

    def cerrar(self):
        self.fin.set()
        self.servidor.shutdown()
        self.servidor.server_close()


@pytest.fixture
def github(monkeypatch):
    for variable in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
        monkeypatch.delenv(variable, raising=False)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    falso = GitHubFalso()
    yield falso
    falso.cerrar()


@pytest.fixture
def instalada(tmp_path):
    """INSTDIR con la versión 1.0.0 en app\\, como la deja el Setup."""
    inst = tmp_path / "INSTDIR"
    app = inst / "app"
    escribir(app, programa("1.0.0", {"tdl/viejo.py": "X = 1\n", "tdl/paquete_viejo/__init__.py": "",
                                     "SOBRA.bat": "rem\n"}))
    escribir(inst, {"Desinstalar.exe": "x"})
    return app


def nuevo(app, github, **kwargs) -> Actualizador:
    anotadas = []
    act = Actualizador(str(app), "1.0.0", servidor=github.direcciones, anotar_version=anotadas.append, **kwargs)
    act.anotadas = anotadas
    return act


def correr(act) -> tuple[str, list]:
    pasos = []
    version = act.actualizar(lambda p, f, t: pasos.append((p, f, t)))
    return version, pasos


def sin_restos(app) -> bool:
    return not os.path.exists(reemplazo.carpeta_trabajo(str(app)))


# ─── Buscar ───────────────────────────────────────────────────────────────────

def test_hay_version_nueva(github, instalada):
    github.publicar(programa("1.1.0"))
    estado = nuevo(instalada, github).buscar()
    assert (estado.hay_nueva, estado.nueva, estado.commit, estado.error) == (True, "1.1.0", COMMIT, "")
    assert estado.novedades[0][:2] == ("1.1.0", "Nueva")
    assert sum(1 for p in github.pedidos if p.startswith("/api/")) == 1


@pytest.mark.parametrize("remota", ["1.0.0", "0.9.0"])
def test_igual_o_mas_vieja_no_es_nueva(github, instalada, remota):
    github.publicar(programa(remota))
    estado = nuevo(instalada, github).buscar()
    assert (estado.hay_nueva, estado.falta_reiniciar, estado.error) == (False, False, "")
    antes = leer_arbol(instalada)
    with pytest.raises(ErrorActualizacion, match="no es más nuevo"):
        correr(nuevo(instalada, github))
    assert leer_arbol(instalada) == antes and sin_restos(instalada)


def test_limite_de_consultas(github, instalada):
    github.estado = 403
    estado = nuevo(instalada, github).buscar()
    assert not estado.hay_nueva and "demasiadas consultas" in estado.error


def test_sin_conexion(instalada):
    cerrado = Servidor(api="http://127.0.0.1:9", crudo="http://127.0.0.1:9", zips="http://127.0.0.1:9")
    estado = Actualizador(str(instalada), "1.0.0", servidor=cerrado).buscar()
    assert "No se pudo conectar" in estado.error


# ─── Instalar ─────────────────────────────────────────────────────────────────

def test_instala_y_no_deja_archivos_viejos(github, instalada):
    nueva = programa("1.1.0", {"tdl/agregado.py": "Y = 2\n"})
    github.publicar(nueva)
    (instalada / "tdl" / "__pycache__").mkdir()
    (instalada / "tdl" / "paquete_viejo" / "__pycache__").mkdir()
    act = nuevo(instalada, github)
    version, pasos = correr(act)
    assert version == "1.1.0" and act.anotadas == ["1.1.0"]
    assert leer_arbol(instalada) == {k: v for k, v in nueva.items()}
    assert not (instalada / "tdl" / "paquete_viejo").exists()
    assert sorted({p for p, _, _ in pasos}) == [0, 1, 2, 3]
    assert sin_restos(instalada)
    assert not nuevo(instalada, github).buscar().hay_nueva


def test_copia_sin_instalador_no_borra_lo_ajeno(github, tmp_path):
    app = tmp_path / "descargado"
    escribir(app, programa("1.0.0", {"tdl/viejo.py": "", "mis notas.txt": "no tocar", "fotos/a.txt": "no tocar",
                                     ".venv/Lib/x.py": "no tocar"}))
    github.publicar(programa("1.1.0"))
    act = nuevo(app, github)
    correr(act)
    assert not (app / "tdl" / "viejo.py").exists()
    for ruta in ("mis notas.txt", "fotos/a.txt", ".venv/Lib/x.py"):
        assert (app / ruta).read_text() == "no tocar"
    assert act.anotadas == []


@pytest.mark.parametrize("falla, mensaje", [
    ("cortar", "cortó|conectar"),
    ("roto", "dañado"),
    ("copia_rota", "no arranca"),
    ("incompleta", "incompleta"),
])
def test_si_falla_queda_como_estaba(github, instalada, falla, mensaje):
    github.publicar(programa("1.1.0", {"tdl/relleno.py": "#" + "x" * 200_000 + "\n"}))
    if falla == "cortar":
        github.cortar = True
    elif falla == "roto":
        github.zip = b"PK\x03\x04 esto no es un zip" * 100
    elif falla == "copia_rota":
        github.publicar(programa("1.1.0", {"ui/ventana.py": "import un_modulo_que_no_existe\n"}))
    else:
        github.publicar(programa("1.1.0", {"main.py": None}))
    antes = leer_arbol(instalada)
    act = nuevo(instalada, github)
    with pytest.raises(ErrorActualizacion, match=mensaje):
        correr(act)
    assert leer_arbol(instalada) == antes and sin_restos(instalada) and act.anotadas == []


@pytest.mark.parametrize("ruta", [
    "raiz/../../afuera.txt", "raiz/tdl/../../../afuera.txt", "../afuera.txt", "/absoluto.txt", "raiz//doble.txt",
    "C:/afuera.txt", "raiz\\..\\..\\afuera.txt", "raiz/a.txt:flujo", "raiz/CON", "raiz/termina./x.py",
])
def test_zip_con_rutas_maliciosas(github, instalada, tmp_path, ruta):
    github.publicar(programa("1.1.0"))
    memoria = io.BytesIO(github.zip)
    with zipfile.ZipFile(memoria, "a") as zf:
        info = zipfile.ZipInfo("x")
        info.filename = ruta.replace("raiz", "tiniebla-downloader-" + COMMIT)
        zf.writestr(info, "malo")
    github.zip = memoria.getvalue()
    antes = leer_arbol(instalada)
    with pytest.raises(ErrorActualizacion, match="peligrosa|forma esperada"):
        correr(nuevo(instalada, github))
    assert leer_arbol(instalada) == antes and sin_restos(instalada)
    assert not list(tmp_path.rglob("afuera.txt")) and not list(tmp_path.parent.glob("afuera.txt"))


def test_cancelar_a_mitad_de_la_descarga(github, instalada):
    github.publicar(programa("1.1.0", {"tdl/relleno.py": "#" + "x" * 2_000_000 + "\n"}))
    github.lento_activo = True
    act = nuevo(instalada, github)
    antes = leer_arbol(instalada)

    def avisar(paso, fraccion, texto):
        if "Bajando" in texto:
            act.cancelar.set()
    with pytest.raises(Cancelada):
        act.actualizar(avisar)
    assert leer_arbol(instalada) == antes and sin_restos(instalada)


@pytest.mark.skipif(os.name != "nt", reason="el bloqueo de archivos en uso es de Windows")
def test_archivo_en_uso_vuelve_atras(github, instalada, monkeypatch):
    monkeypatch.setattr(reemplazo, "INTENTOS", 2)
    github.publicar(programa("1.1.0", {"tdl/motor.py": "Z = 1\n", "tdl/agregado.py": ""}))
    antes = leer_arbol(instalada)
    act = nuevo(instalada, github)
    with open(instalada / "tdl" / "motor.py", "rb"):        # Windows no deja reemplazarlo
        with pytest.raises(ErrorActualizacion, match="No se pudo escribir"):
            correr(act)
    assert leer_arbol(instalada) == antes and act.anotadas == []
    assert nuevo(instalada, github).actualizar(lambda *a: None) == "1.1.0"


def test_dos_a_la_vez(github, instalada):
    github.publicar(programa("1.1.0"))
    with reemplazo.Candado(str(instalada)) as libre:
        assert libre
        with pytest.raises(ErrorActualizacion, match="otra actualización"):
            correr(nuevo(instalada, github))


# ─── Reemplazo interrumpido ───────────────────────────────────────────────────

MAIN_REAL = os.path.join(RAIZ_REAL, "main.py")
REEMPLAZO_REAL = os.path.join(RAIZ_REAL, "tdl", "reemplazo.py")


def _con_arranque_real(version: str) -> dict:
    with open(MAIN_REAL, encoding="utf-8") as m, open(REEMPLAZO_REAL, encoding="utf-8") as r:
        arranque = m.read().replace("    from tdl import actualizador\n",
                                    "    import tdl.config\n    print(tdl.config.APP_VERSION)\n    return 0\n"
                                    "    from tdl import actualizador\n")
        return programa(version, {"main.py": arranque, "tdl/reemplazo.py": r.read(),
                                  "tdl/motor.py": f"V = '{version}'\n"})


@pytest.mark.parametrize("cortar_en", [0, 1, 3, "antes_de_confirmar"])
def test_se_recupera_al_abrir(github, tmp_path, cortar_en):
    """Corta el proceso de golpe (os._exit) en medio del reemplazo y abre main.py: tiene que volver la anterior."""
    app = tmp_path / "INSTDIR" / "app"
    vieja = _con_arranque_real("1.0.0")
    vieja["tdl/viejo.py"] = "X = 1\n"
    escribir(app, vieja)
    escribir(app.parent, {"Desinstalar.exe": "x"})
    nueva = _con_arranque_real("1.1.0")
    nueva["main.py"] += "# cambiado\n"
    nueva["tdl/agregado.py"] = "Y = 2\n"
    escribir(os.path.join(reemplazo.carpeta_trabajo(str(app)), "nuevo"), nueva)
    corte = f"""
import os, sys
sys.path.insert(0, {RAIZ_REAL!r})
from tdl import reemplazo
real, hechos = os.replace, [0]
def replace(a, b):
    if os.sep + "nuevo" + os.sep in a:
        if hechos[0] == {cortar_en!r}:
            os._exit(9)
        hechos[0] += 1
    real(a, b)
os.replace = replace
reemplazo.aplicar({str(app)!r}, True)
os._exit(9)
"""
    assert subprocess.run([sys.executable, "-c", corte]).returncode == 9
    assert os.path.exists(reemplazo.ruta_diario(str(app)))
    r = subprocess.run([sys.executable, str(app / "main.py")], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    # El primer proceso deshace y vuelve a lanzar main.py; el segundo (misma salida) dice la versión
    assert r.stdout.split() == ["1.0.0"], (r.stdout, r.stderr)
    assert leer_arbol(app) == vieja
    assert not os.path.exists(reemplazo.carpeta_trabajo(str(app)))


def test_recuperar_sin_nada_pendiente(instalada):
    antes = leer_arbol(instalada)
    assert reemplazo.recuperar(str(instalada)) == reemplazo.NADA
    assert leer_arbol(instalada) == antes


# ─── Dependencias ─────────────────────────────────────────────────────────────

def _rueda(carpeta, nombre: str, version: str) -> None:
    info = f"{nombre}-{version}.dist-info"
    archivos = {f"{nombre}/__init__.py": f"VERSION = '{version}'\n",
                f"{info}/METADATA": f"Metadata-Version: 2.1\nName: {nombre}\nVersion: {version}\n",
                f"{info}/WHEEL": "Wheel-Version: 1.0\nGenerator: prueba\nRoot-Is-Purelib: true\nTag: py3-none-any\n"}
    registro = "".join(f"{r},,\n" for r in archivos) + f"{info}/RECORD,,\n"
    with zipfile.ZipFile(carpeta / f"{nombre}-{version}-py3-none-any.whl", "w") as zf:
        for ruta, texto in {**archivos, f"{info}/RECORD": registro}.items():
            zf.writestr(ruta, texto)


@pytest.fixture(scope="module")
def python_de_prueba(tmp_path_factory):
    """Un entorno aparte en INSTDIR\\python, con un paquete local «dep» 1.0 (sin internet)."""
    inst = tmp_path_factory.mktemp("dependencias") / "INSTDIR"
    ruedas = inst.parent / "ruedas"
    ruedas.mkdir(parents=True)
    _rueda(ruedas, "dep", "1.0")
    _rueda(ruedas, "dep", "2.0")
    carpeta = inst / "python"
    subprocess.run([sys.executable, "-m", "venv", str(carpeta)], check=True, timeout=300)
    exe = carpeta / "Scripts" / "python.exe" if os.name == "nt" else carpeta / "bin" / "python"
    subprocess.run([str(exe), "-m", "pip", "install", "--no-index", "--find-links", str(ruedas), "dep==1.0"],
                   check=True, timeout=300, capture_output=True)
    return inst, carpeta, exe, ruedas


def _requisitos(ruedas, *paquetes) -> str:
    return "\n".join(["--no-index", f'--find-links "{ruedas.as_posix()}"', *paquetes]) + "\n"


def _version_de_dep(exe) -> str:
    return subprocess.run([str(exe), "-c", "import dep; print(dep.VERSION)"], capture_output=True, text=True,
                          timeout=60).stdout.strip()


@pytest.mark.parametrize("caso", ["pip_falla", "cancelar_con_pip_hecho", "no_arranca", "bien"])
def test_dependencias(github, python_de_prueba, monkeypatch, caso):
    inst, carpeta, exe, ruedas = python_de_prueba
    app = inst / f"app_{caso}"
    escribir(app, programa("1.0.0", {"requirements.txt": _requisitos(ruedas, "dep==1.0")}))
    monkeypatch.setattr(actualizador, "python_de_consola", lambda: str(exe))
    paquetes = ["dep==2.0"] + (["no-existe==1"] if caso == "pip_falla" else [])
    extra = {"requirements.txt": _requisitos(ruedas, *paquetes), "tdl/motor.py": "import dep\n"}
    if caso == "no_arranca":
        extra["ui/ventana.py"] = "raise SystemExit('no')\n"
    github.publicar(programa("1.1.0", extra))
    act = nuevo(app, github, carpeta_python=str(carpeta))
    antes = leer_arbol(app)

    def avisar(paso, fraccion, texto):
        # cuando pip ya cambió la versión y empieza la revisión
        if caso == "cancelar_con_pip_hecho" and paso == actualizador.PASO_REVISAR:
            assert _version_de_dep(exe) == "2.0"
            act.cancelar.set()
    try:
        if caso == "bien":
            assert act.actualizar(avisar) == "1.1.0"
            assert _version_de_dep(exe) == "2.0" and leer_arbol(app)["tdl/motor.py"] == "import dep\n"
        else:
            with pytest.raises(Cancelada if caso == "cancelar_con_pip_hecho" else ErrorActualizacion):
                act.actualizar(avisar)
            assert _version_de_dep(exe) == "1.0" and leer_arbol(app) == antes
        assert sin_restos(app)
    finally:
        subprocess.run([str(exe), "-m", "pip", "install", "--no-index", "--find-links", str(ruedas), "dep==1.0"],
                       check=True, timeout=300, capture_output=True)


def test_python_se_restaura_al_abrir(tmp_path):
    """Corte con pip a medias (archivos cambiados, borrados y agregados en Python)."""
    app, py = tmp_path / "INSTDIR" / "app", tmp_path / "INSTDIR" / "python"
    escribir(app, programa("1.0.0"))
    viejo = {"Lib/site-packages/a/__init__.py": "1", "Lib/site-packages/a/b.py": "2"}
    escribir(py, viejo)
    reemplazo.fotografiar_python(str(app), str(py))
    os.remove(py / "Lib" / "site-packages" / "a" / "b.py")
    os.remove(py / "Lib" / "site-packages" / "a" / "__init__.py")        # como pip: borra y crea de nuevo
    escribir(py, {"Lib/site-packages/a/__init__.py": "nuevo", "Lib/site-packages/c/__init__.py": "3"})
    assert reemplazo.recuperar(str(app)) == reemplazo.DESHECHO
    assert leer_arbol(py) == viejo
    assert not (py / "Lib" / "site-packages" / "c").exists() and sin_restos(app)


# ─── Registro, herramientas, ffmpeg y qjs ─────────────────────────────────────

class RegistroFalso:
    HKEY_CURRENT_USER, KEY_SET_VALUE, REG_SZ = "HKCU", 2, 1

    def __init__(self, existe: bool):
        self.existe, self.valores = existe, {}

    def OpenKey(self, raiz, clave, _reservado, _permiso):
        if not self.existe:
            raise FileNotFoundError(clave)
        from contextlib import nullcontext
        return nullcontext((raiz, clave))

    def SetValueEx(self, clave, nombre, _reservado, _tipo, valor):
        self.valores[(*clave, nombre)] = valor


def test_version_en_aplicaciones_instaladas():
    registro = RegistroFalso(True)
    actualizador.anotar_version_instalada("1.1.0", registro)
    assert registro.valores == {("HKCU", actualizador.CLAVE_DESINSTALAR, "DisplayVersion"): "1.1.0"}
    sin_entrada = RegistroFalso(False)
    actualizador.anotar_version_instalada("1.1.0", sin_entrada)
    assert sin_entrada.valores == {}


def test_herramientas_primeras_en_el_path(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", "otra")
    config.sumar_herramientas(str(tmp_path / "app"))
    assert os.environ["PATH"] == "otra"
    (tmp_path / "herramientas").mkdir()
    config.sumar_herramientas(str(tmp_path / "app"))
    assert os.environ["PATH"] == f"{tmp_path / 'herramientas'}{os.pathsep}otra"


@pytest.mark.parametrize("hay, esperados", [
    ({"qjs"}, ["quickjs"]), ({"node", "qjs"}, ["node", "quickjs"]), (set(), None),
])
def test_motores_de_javascript(monkeypatch, hay, esperados):
    monkeypatch.setattr(videos.shutil, "which", lambda n: n if n in hay else None)
    opciones = videos.opciones_base()
    assert (list(opciones["js_runtimes"]) if "js_runtimes" in opciones else None) == esperados


def test_sin_ffmpeg_error_claro(monkeypatch, tmp_path):
    import yt_dlp
    monkeypatch.setattr(videos.shutil, "which", lambda _n: None)
    info = {"id": "x", "title": "x", "extractor": "p", "extractor_key": "P", "webpage_url": "http://127.0.0.1:9/x",
            "formats": [{"format_id": "v", "height": 1080, "vcodec": "avc1", "acodec": "none", "ext": "mp4",
                         "url": "http://127.0.0.1:9/v"},
                        {"format_id": "a", "vcodec": "none", "acodec": "mp4a", "ext": "m4a",
                         "url": "http://127.0.0.1:9/a"}]}
    with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "format": "bv*+ba/b",
                           "outtmpl": str(tmp_path / "%(id)s.%(ext)s")}) as ydl:
        videos.exigir_ffmpeg(ydl)
        with pytest.raises(Exception, match="hace falta ffmpeg") as error:
            ydl.process_ie_result(json.loads(json.dumps(info)), download=True)
    assert "winget install ffmpeg" in videos.explicar(error.value)
    assert list(tmp_path.iterdir()) == []
