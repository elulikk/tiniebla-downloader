"""
Tiniebla Downloader - Armar el instalador
=========================================
    python instalador/armar.py            baja lo que falte, arma la carpeta y compila el Setup
    python instalador/armar.py --fijar    rehace requisitos-fijos.txt (cuando cambia requirements.txt)

Solo usa la biblioteca estándar. Necesita NSIS 3 (winget install NSIS.NSIS) y Git.
Las descargas son de fuentes oficiales, con versión y SHA-256 fijos, y quedan en instalador/_cache.
El código sale de `git archive HEAD`: lo que no está commiteado no entra.
El Setup queda en instalador/_salida.
"""
import argparse
import hashlib
import io
import os
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

AQUI = Path(__file__).resolve().parent
RAIZ = AQUI.parent
CACHE = AQUI / "_cache"
SALIDA = AQUI / "_salida"
FIJOS = AQUI / "requisitos-fijos.txt"

PYTHON = "3.13.17"
FFMPEG = "9.1"
QUICKJS = "0.18.0"
PIP = "26.3.1"

# nombre en la caché: (url, sha256)
DESCARGAS = {
    f"python-{PYTHON}-embed-amd64.zip": (
        f"https://www.python.org/ftp/python/{PYTHON}/python-{PYTHON}-embed-amd64.zip",
        "9e35319bffedab8b36ad44d8f377cb4f1733bcec257a0b6d04d94f01486ddb38"),
    f"pip-{PIP}-py3-none-any.whl": (
        "https://files.pythonhosted.org/packages/81/58/"
        "267b69da183283de67d6f1567dca30b7725f556a5a96451a096e426097e4/pip-26.3.1-py3-none-any.whl",
        "5a08f47025d7d2502ca1434017098ba9ad26ab253cbfde8065aa4accc0d22afb"),
    # La compilación de gyan.dev, una de las que enlaza ffmpeg.org. La completa porque la «essentials» no trae
    # libsvtav1 (convertir a AV1); la compartida para no cargar dos veces las mismas librerías.
    f"ffmpeg-{FFMPEG}-full_build-shared.zip": (
        f"https://github.com/GyanD/codexffmpeg/releases/download/{FFMPEG}/ffmpeg-{FFMPEG}-full_build-shared.zip",
        "d010a19b78d5eae62dca8d4c7f195acd56dae8ed6fb85f72821edd9437da2898"),
    f"qjs-v{QUICKJS}-windows-x86_64.exe": (
        f"https://github.com/quickjs-ng/quickjs/releases/download/v{QUICKJS}/qjs-windows-x86_64.exe",
        "ff03398d74ea6e6bd3a8e58058f7003225abcac229d7d57775b7aaae812a49c7"),
    f"quickjs-ng-v{QUICKJS}-LICENSE.txt": (
        f"https://raw.githubusercontent.com/quickjs-ng/quickjs/v{QUICKJS}/LICENSE",
        "96f73f9d2a16c21a36b418f06073be26e7d6d5e7c1bc99756b21a4f2c74ef171"),
}

# Del código no va al instalador
FUERA_DEL_CODIGO = ("tests/", "instalador/", ".claude/", ".git", "pytest.ini")

# Los que pide tdl/videos.py al convertir
CODIFICADORES = ("libsvtav1", "libvpx-vp9", "libx265", "libx264", "libopus", "libmp3lame")

# PySide6: lo que la app usa. Todo lo demás se saca.
MODULOS_QT = ("QtCore", "QtGui", "QtWidgets", "QtSvg", "QtMultimedia", "QtMultimediaWidgets",
              "QtNetwork")                 # QtNetwork lo pide QtMultimedia
PLUGINS_QT = {
    "platforms": ("qwindows.dll", "qoffscreen.dll"),
    "styles": None,                       # None = todos
    "imageformats": ("qgif.dll", "qico.dll", "qjpeg.dll", "qsvg.dll", "qwebp.dll"),
    "iconengines": None,
    "multimedia": None,
}
CARPETAS_QT_AFUERA = ("qml", "translations", "include", "typesystems", "glue", "scripts", "metatypes",
                      "resources", "examples", "lib", "QtAsyncio", "doc", "modules")

# Las del redistribuible de Visual C++: en una PC limpia no están en System32
_VC = re.compile(r"^(msvcp|vcruntime|concrt|vcomp|vccorlib)\d+", re.I)


def decir(texto: str) -> None:
    print(f"» {texto}", flush=True)


def correr(*comando, **kw) -> None:
    subprocess.run([str(c) for c in comando], check=True, **kw)


def sha256(ruta: Path) -> str:
    h = hashlib.sha256()
    with open(ruta, "rb") as f:
        while bloque := f.read(1 << 20):
            h.update(bloque)
    return h.hexdigest()


def bajar(nombre: str) -> Path:
    url, esperado = DESCARGAS[nombre]
    destino = CACHE / nombre
    if not destino.is_file() or sha256(destino) != esperado:
        decir(f"Bajando {nombre}…")
        CACHE.mkdir(exist_ok=True)
        parcial = destino.with_name(destino.name + ".parcial")
        pedido = urllib.request.Request(url, headers={"User-Agent": "armar-instalador"})
        with urllib.request.urlopen(pedido, timeout=120) as r, open(parcial, "wb") as f:
            shutil.copyfileobj(r, f, 1 << 20)
        real = sha256(parcial)
        if real != esperado:
            sys.exit(f"{nombre}: el SHA-256 no coincide (esperado {esperado}, llegó {real}). No se usa.")
        os.replace(parcial, destino)
    return destino


# ─── Python embebible ─────────────────────────────────────────────────────────

def entorno_limpio() -> dict:
    """Sin PYTHON* ni ajustes de pip de esta PC."""
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("PYTHON", "PIP_"))}
    env["PIP_CONFIG_FILE"] = os.devnull
    env["PIP_DISABLE_PIP_VERSION_CHECK"] = "1"
    return env


def armar_python(destino: Path) -> Path:
    decir(f"Python {PYTHON} embebible + pip {PIP}")
    with zipfile.ZipFile(bajar(f"python-{PYTHON}-embed-amd64.zip")) as z:
        z.extractall(destino)
    version = "".join(PYTHON.split(".")[:2])
    (destino / f"python{version}._pth").write_text(
        f"python{version}.zip\n.\nLib\\site-packages\n\nimport site\n", encoding="ascii")
    (destino / "Lib" / "site-packages").mkdir(parents=True)
    exe = destino / "python.exe"
    rueda = bajar(f"pip-{PIP}-py3-none-any.whl")
    # pip se instala a sí mismo desde su rueda (por -c: llamado como «pip» se niega a tocarse)
    correr(exe, "-c", "import sys; sys.path.insert(0, sys.argv[1]); from pip._internal.cli.main import main; "
                      "sys.exit(main(['install', '--no-index', '--no-warn-script-location', '-q', sys.argv[1]]))",
           rueda, env=entorno_limpio())
    return exe


def instalar_dependencias(exe: Path) -> None:
    ruedas = CACHE / "ruedas"
    pip = (exe, "-m", "pip")
    comunes = ("--require-hashes", "--only-binary=:all:", "-r", FIJOS)
    decir("Dependencias de PyPI (con hashes)")
    correr(*pip, "download", "-q", "-d", ruedas, *comunes, env=entorno_limpio())
    correr(*pip, "install", "-q", "--no-index", "--find-links", ruedas, "--no-warn-script-location",
           "--no-compile", *comunes, env=entorno_limpio())
    # requirements.txt manda: si lo fijado no alcanza, se corta acá
    r = subprocess.run([str(c) for c in (*pip, "install", "--no-index", "--dry-run", "-q",
                                         "-r", RAIZ / "requirements.txt")], env=entorno_limpio())
    if r.returncode != 0:
        sys.exit("requisitos-fijos.txt no cumple requirements.txt: corré «python instalador/armar.py --fijar».")
    correr(*pip, "check", env=entorno_limpio())


def fijar() -> None:
    """Resuelve requirements.txt para Python 3.13 de 64 bits y anota versión y SHA-256 de cada rueda."""
    with tempfile.TemporaryDirectory() as t:
        t = Path(t)
        exe = armar_python(t / "python")
        correr(exe, "-m", "pip", "download", "-q", "--only-binary=:all:", "-d", t / "ruedas",
               "-r", RAIZ / "requirements.txt", env=entorno_limpio())
        lineas = ["# Lo arma «python instalador/armar.py --fijar» a partir de requirements.txt. No editar a mano."]
        for rueda in sorted((t / "ruedas").glob("*.whl"), key=lambda p: p.name.lower()):
            nombre, version = rueda.name.split("-")[:2]
            lineas.append(f"{nombre.replace('_', '-').lower()}=={version} --hash=sha256:{sha256(rueda)}")
    FIJOS.write_text("\n".join(lineas) + "\n", encoding="utf-8", newline="\n")
    decir(f"{FIJOS.name}: {len(lineas) - 1} paquetes")


# ─── Achicar y completar ──────────────────────────────────────────────────────

def importadas(ruta: Path) -> set[str]:
    """Las DLL que pide un .exe/.dll/.pyd (tabla de imports y de carga diferida del formato PE)."""
    datos = ruta.read_bytes()
    pe = struct.unpack_from("<I", datos, 0x3C)[0]
    secciones, largo_opcional = struct.unpack_from("<H12xH", datos, pe + 6)
    opcional = pe + 24
    directorios = opcional + (112 if struct.unpack_from("<H", datos, opcional)[0] == 0x20B else 96)
    tabla = [struct.unpack_from("<8xIIII", datos, opcional + largo_opcional + 40 * i) for i in range(secciones)]

    def donde(rva: int) -> int:
        for tam_virtual, virtual, tam, crudo in tabla:
            if virtual <= rva < virtual + max(tam_virtual, tam):
                return rva - virtual + crudo
        raise ValueError(f"{ruta.name}: dirección fuera de las secciones")

    nombres = set()
    for indice, paso, campo in ((1, 20, 12), (13, 32, 4)):
        rva = struct.unpack_from("<I", datos, directorios + 8 * indice)[0]
        if not rva:
            continue
        pos = donde(rva)
        while nombre := struct.unpack_from("<I", datos, pos + campo)[0]:
            inicio = donde(nombre)
            nombres.add(datos[inicio:datos.index(b"\0", inicio)].decode("ascii").lower())
            pos += paso
    return nombres


def achicar_qt(sitio: Path) -> None:
    decir("Achicando PySide6")
    qt = sitio / "PySide6"
    for nombre in CARPETAS_QT_AFUERA:
        shutil.rmtree(qt / nombre, ignore_errors=True)
    for f in list(qt.iterdir()):
        if f.is_file() and (f.suffix in (".exe", ".pyi", ".lib") or
                            (f.suffix == ".pyd" and f.name.split(".")[0] not in MODULOS_QT)):
            f.unlink()
    for carpeta in (qt / "plugins").iterdir():
        if carpeta.name not in PLUGINS_QT:
            shutil.rmtree(carpeta)
        elif PLUGINS_QT[carpeta.name] is not None:
            for f in carpeta.iterdir():
                if f.name not in PLUGINS_QT[carpeta.name]:
                    f.unlink()
    # De las DLL quedan solo las que alguien de lo anterior pide, directa o indirectamente
    sueltas = {f.name.lower(): f for f in qt.glob("*.dll")}
    pendientes = [*qt.glob("*.pyd"), *qt.glob("plugins/*/*.dll"), *(sitio / "shiboken6").glob("*.pyd"),
                  *(sitio / "shiboken6").glob("*.dll"), *qt.glob("pyside6*.dll")]
    vistas = {p.name.lower() for p in pendientes}
    while pendientes:
        for dll in importadas(pendientes.pop()):
            if dll in sueltas and dll not in vistas:
                vistas.add(dll)
                pendientes.append(sueltas[dll])
    for nombre, f in sueltas.items():
        if nombre not in vistas and not _VC.match(nombre):
            f.unlink()


def copiar_visual_c(python: Path) -> None:
    """msvcp140 y compañía junto a python.exe, sacadas de las ruedas de PyPI (la más nueva de cada una)."""
    decir("DLL de Visual C++")
    candidatas: dict[str, list[Path]] = {}
    for f in (python / "Lib" / "site-packages").rglob("*.dll"):
        if _VC.match(f.name) and re.fullmatch(r"[a-z0-9_]+\.dll", f.name, re.I):
            candidatas.setdefault(f.name.lower(), []).append(f)
    for nombre, rutas in candidatas.items():
        if not (python / nombre).exists():
            shutil.copy2(max(rutas, key=lambda p: p.stat().st_size), python / nombre)


def revisar_dll(python: Path) -> None:
    """Que ningún binario pida una DLL que en una PC limpia no esté."""
    sistema = Path(os.environ["SystemRoot"]) / "System32"
    propias = {f.name.lower() for f in python.rglob("*.dll")} | {f.name.lower() for f in python.rglob("*.pyd")}
    raiz = {f.name.lower() for f in python.glob("*.dll")}
    faltan: dict[str, list[str]] = {}
    for f in python.rglob("*"):
        if f.suffix.lower() not in (".exe", ".dll", ".pyd") or "site-packages\\pip\\" in str(f):
            continue
        for dll in importadas(f):
            if dll.startswith(("api-ms-win-", "ext-ms-")):
                continue
            if _VC.match(dll):
                esta = dll in raiz or (f.parent / dll).exists()
            else:
                esta = dll in propias or (sistema / dll).exists()
            if not esta:
                faltan.setdefault(dll, []).append(f.name)
    if faltan:
        sys.exit("Faltan DLL:\n" + "\n".join(f"  {d}: {', '.join(sorted(set(q))[:5])}" for d, q in faltan.items()))
    decir("Todas las DLL que se piden están")


def probar_importaciones(exe: Path) -> None:
    """Lo mismo que prueba el instalador, más todo lo que la app importa de Qt."""
    decir("Probando que el Python armado importe todo")
    correr(exe, "-B", "-c", "from PySide6 import QtCore, QtGui, QtWidgets, QtSvg, QtMultimedia, "
                            "QtMultimediaWidgets; import libtorrent, curl_cffi, py7zr, yt_dlp, requests; "
                            "from Cryptodome.Cipher import AES", env=entorno_limpio())


def limpiar_python(python: Path) -> None:
    # Los .exe de Scripts guardan la ruta de esta PC: no sirven instalados
    shutil.rmtree(python / "Scripts", ignore_errors=True)
    for cache in list(python.rglob("__pycache__")):
        shutil.rmtree(cache, ignore_errors=True)


# ─── Herramientas y código ────────────────────────────────────────────────────

def armar_herramientas(destino: Path) -> None:
    decir(f"ffmpeg {FFMPEG} y quickjs-ng {QUICKJS}")
    destino.mkdir()
    quiero = {"ffmpeg.exe": "ffmpeg.exe", "ffprobe.exe": "ffprobe.exe",
              "LICENSE": "ffmpeg-LICENSE.txt", "README.txt": "ffmpeg-README.txt"}
    with zipfile.ZipFile(bajar(f"ffmpeg-{FFMPEG}-full_build-shared.zip")) as z:
        for miembro in z.namelist():
            nombre = miembro.rsplit("/", 1)[-1]
            if nombre.endswith(".dll"):
                quiero[nombre] = nombre
            if nombre in quiero:
                with z.open(miembro) as origen, open(destino / quiero.pop(nombre), "wb") as f:
                    shutil.copyfileobj(origen, f, 1 << 20)
    if quiero:
        sys.exit(f"En el zip de ffmpeg faltan: {', '.join(quiero)}")
    codificadores = subprocess.run([str(destino / "ffmpeg.exe"), "-hide_banner", "-encoders"],
                                   capture_output=True, text=True, check=True).stdout
    faltan = [c for c in CODIFICADORES if c not in codificadores]
    if faltan:
        sys.exit(f"A este ffmpeg le faltan codificadores que la app usa: {', '.join(faltan)}")
    shutil.copyfile(bajar(f"qjs-v{QUICKJS}-windows-x86_64.exe"), destino / "qjs.exe")
    shutil.copyfile(bajar(f"quickjs-ng-v{QUICKJS}-LICENSE.txt"), destino / "quickjs-ng-LICENSE.txt")


def armar_codigo(destino: Path) -> str:
    decir("Código (git archive HEAD)")
    tar = subprocess.run(["git", "-C", str(RAIZ), "archive", "--format=tar", "HEAD"], check=True,
                         capture_output=True).stdout
    with tarfile.open(fileobj=io.BytesIO(tar)) as t:
        t.extractall(destino, filter="data", members=[
            m for m in t.getmembers()
            if not (m.name + "/" if m.isdir() else m.name).startswith(FUERA_DEL_CODIGO)
            and not m.name.endswith(".bat")])
    config = (destino / "tdl" / "config.py").read_text(encoding="utf-8")
    return re.search(r'^APP_VERSION\s*=\s*"([^"]+)"', config, re.M).group(1)


# ─── NSIS ─────────────────────────────────────────────────────────────────────

def buscar_makensis() -> str:
    for candidato in (shutil.which("makensis"), *(Path(os.environ.get(v, "")) / "NSIS" / "makensis.exe"
                                                  for v in ("ProgramFiles(x86)", "ProgramFiles"))):
        if candidato and Path(candidato).is_file():
            return str(candidato)
    sys.exit("No está NSIS: winget install NSIS.NSIS")


def peso(carpeta: Path) -> int:
    return sum(f.stat().st_size for f in carpeta.rglob("*") if f.is_file())


def armar() -> None:
    inicio = time.monotonic()
    makensis = buscar_makensis()
    sucio = subprocess.run(["git", "-C", str(RAIZ), "status", "--porcelain", "--", ".", ":!instalador"],
                           capture_output=True, text=True).stdout.strip()
    if sucio:
        decir("Ojo: hay cambios sin commitear, y esos no entran en el Setup.")
    # En %TEMP% para que las rutas de site-packages no pasen de 260 caracteres
    with tempfile.TemporaryDirectory(prefix="tdl_", ignore_cleanup_errors=True) as t:
        t = Path(t)
        arbol, dibujos = t / "arbol", t / "dibujos"
        arbol.mkdir()
        dibujos.mkdir()
        version = armar_codigo(arbol / "app")
        exe = armar_python(arbol / "python")
        instalar_dependencias(exe)
        sitio = arbol / "python" / "Lib" / "site-packages"
        achicar_qt(sitio)
        copiar_visual_c(arbol / "python")
        revisar_dll(arbol / "python")
        probar_importaciones(exe)
        armar_herramientas(arbol / "herramientas")
        revisar_dll(arbol / "herramientas")
        decir("Imágenes del instalador (con el Python recién armado)")
        correr(exe, "-B", AQUI / "dibujos.py", dibujos, RAIZ / "assets", version, env=entorno_limpio())
        limpiar_python(arbol / "python")
        SALIDA.mkdir(exist_ok=True)
        setup = SALIDA / f"TinieblaDownloader-Setup-{version}.exe"
        total = peso(arbol)
        decir(f"Compilando {setup.name} ({total / 1e6:.0f} MB instalados)…")
        correr(makensis, "/V2", "/INPUTCHARSET", "UTF8", f"/DVERSION={version}", f"/DARBOL={arbol}",
               f"/DDIBUJOS={dibujos}", f"/DICONO={RAIZ / 'assets' / 'icono.ico'}", f"/DSALIDA={setup}",
               f"/DMEGA={total // 1_000_000}", AQUI / "tiniebla.nsi")
    decir(f"Listo: {setup}")
    decir(f"{setup.stat().st_size / 1e6:.1f} MB · SHA-256 {sha256(setup)} · {time.monotonic() - inicio:.0f} s")


if __name__ == "__main__":
    for consola in (sys.stdout, sys.stderr):
        consola.reconfigure(encoding="utf-8", errors="replace")
    opciones = argparse.ArgumentParser(description="Arma el instalador de Tiniebla Downloader.")
    opciones.add_argument("--fijar", action="store_true", help="rehacer requisitos-fijos.txt")
    fijar() if opciones.parse_args().fijar else armar()
