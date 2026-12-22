"""
Tiniebla Downloader - Actualizador (estilo ERIK)
================================================
Busca y deja lista la versión nueva mientras el programa sigue bajando; lo único que corta es el reinicio.
Lo usa ui/dialogo_actualizar.py. Sin interfaz: avisa por el callback `avisar(paso, fraccion|None, texto)`.

De dónde sale la versión nueva: GitHub (`origin/main`), si la carpeta es un clon con Git.
No pide usuario ni clave: si hace falta, falla y todo sigue como estaba.

En orden: baja → arma una copia aparte → instala dependencias si cambió requirements.txt → revisa que la copia
compile e importe → recién ahí avanza la carpeta. Si algo falla antes del último paso, no se toca nada.
"""
import ast
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from dataclasses import dataclass
from typing import Callable

from tdl.config import APP_VERSION, RAIZ_PROYECTO

RAMA = "main"
REMOTA = f"origin/{RAMA}"
PARAMETRO_REINICIO = "--reinicio-de="
PASOS = ("Bajar la versión nueva", "Preparar las dependencias", "Revisar que arranque", "Instalar")
PASO_BAJAR, PASO_DEPENDENCIAS, PASO_REVISAR, PASO_INSTALAR = range(len(PASOS))
TOPES = (450, 700, 920, 1000)    # hasta dónde llega la barra (por mil) al terminar cada paso
MODULOS_REVISION = ("tdl.config", "tdl.changelog", "tdl.motor", "tdl.actualizador", "ui.ventana")
CARPETAS_CODIGO = ("tdl", "ui", "main.py")

Avisar = Callable[[int, "float | None", str], None]


class ErrorActualizacion(RuntimeError):
    pass


class Cancelada(Exception):
    pass


@dataclass(frozen=True)
class Estado:
    instalada: str = APP_VERSION
    nueva: str = ""
    hay_nueva: bool = False
    falta_reiniciar: bool = False
    novedades: tuple = ()          # ((numero, titulo, resumen, ((tipo, texto), ...)), ...)
    error: str = ""


def tupla_version(texto: str) -> tuple:
    return tuple(int(n) for n in re.findall(r"\d+", texto or ""))


def leer_version(codigo_config: str) -> str:
    m = re.search(r'^APP_VERSION\s*=\s*["\']([^"\']+)["\']', codigo_config or "", re.M)
    return m.group(1) if m else ""


def version_en_carpeta(raiz: str) -> str:
    try:
        with open(os.path.join(raiz, "tdl", "config.py"), encoding="utf-8") as f:
            return leer_version(f.read())
    except OSError:
        return ""


def novedades_desde(codigo_changelog: str, instalada: str) -> tuple:
    """Las versiones más nuevas que la instalada, leídas de tdl/changelog.py sin ejecutarlo."""
    try:
        arbol = ast.parse(codigo_changelog)
    except (SyntaxError, ValueError):
        return ()
    encontradas = []
    for nodo in ast.walk(arbol):
        if not (isinstance(nodo, ast.Call) and getattr(nodo.func, "id", "") == "Version"):
            continue
        datos = {}
        for k in nodo.keywords:
            try:
                datos[k.arg] = ast.literal_eval(k.value)
            except ValueError:
                pass
        if datos.get("numero") and tupla_version(datos["numero"]) > tupla_version(instalada):
            encontradas.append((datos["numero"], datos.get("titulo", ""), datos.get("resumen", ""),
                                tuple(datos.get("cambios", ()))))
    return tuple(sorted(encontradas, key=lambda v: tupla_version(v[0]), reverse=True))


def _sin_ventana() -> dict:
    return {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}


def python_de_consola() -> str:
    exe = sys.executable or "python"
    candidato = os.path.join(os.path.dirname(exe), "python.exe")
    return candidato if os.path.isfile(candidato) else exe


def ruta_git() -> str | None:
    encontrado = shutil.which("git")
    if encontrado:
        return encontrado
    candidato = os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Git", "cmd", "git.exe")
    return candidato if os.path.isfile(candidato) else None


def _entorno_git() -> dict:
    return {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "Never", "LC_ALL": "C"}


def correr(comando: list[str], cancelar: threading.Event, timeout: float, al_leer=None, cwd=None, env=None):
    """Corre un comando entregando cada línea a `al_leer`. Devuelve (código, últimas líneas)."""
    proceso = subprocess.Popen(comando, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, **_sin_ventana())
    lineas: list[str] = []

    def una(p: bytes):
        texto = p.decode("utf-8", "replace").strip()
        if texto:
            lineas.append(texto)
            if al_leer:
                al_leer(texto)

    def leer():
        resto = b""
        while True:
            bloque = proceso.stdout.read1(4096)
            if not bloque:
                break
            partes = re.split(rb"[\r\n]+", resto + bloque)
            resto = partes.pop()
            for p in partes:
                una(p)
        una(resto)
    lector = threading.Thread(target=leer, daemon=True)
    lector.start()
    limite = time.monotonic() + timeout
    while proceso.poll() is None:
        if cancelar.is_set() or time.monotonic() > limite:
            proceso.kill()
            proceso.wait(10)
            if cancelar.is_set():
                raise Cancelada()
            raise ErrorActualizacion(f"«{os.path.basename(comando[0])}» tardó demasiado y se cortó.")
        time.sleep(0.05)
    lector.join(5)
    return proceso.returncode, "\n".join(lineas[-40:])


class Actualizador:
    def __init__(self, raiz: str = RAIZ_PROYECTO, instalada: str = APP_VERSION):
        self.raiz = raiz
        self.instalada = instalada
        self.cancelar = threading.Event()

    def _git(self, *args, timeout: float = 60) -> subprocess.CompletedProcess:
        git = ruta_git()
        if not git:
            raise ErrorActualizacion("No hay Git en esta PC.")
        try:
            return subprocess.run([git, "-C", self.raiz, *args], capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", timeout=timeout, env=_entorno_git(), stdin=subprocess.DEVNULL,
                                  **_sin_ventana())
        except (OSError, subprocess.SubprocessError) as e:
            raise ErrorActualizacion(f"Git no respondió: {e}") from e

    def _ok(self, *args) -> bool:
        return self._git(*args).returncode == 0

    def tiene_origen(self) -> bool:
        return (os.path.exists(os.path.join(self.raiz, ".git")) and ruta_git() is not None
                and self._git("remote", "get-url", "origin").returncode == 0)

    def _traer(self, avisar: Avisar | None = None) -> None:
        def al_leer(linea):
            m = re.search(r"(Receiving|Resolving)\D*(\d+)%", linea)
            if m and avisar:
                base, tramo = (0.0, 0.7) if m.group(1) == "Receiving" else (0.7, 0.2)
                avisar(PASO_BAJAR, base + tramo * int(m.group(2)) / 100, linea)
        codigo, salida = correr([ruta_git(), "-C", self.raiz, "fetch", "--progress", "--no-tags", "origin",
                                 f"+refs/heads/{RAMA}:refs/remotes/{REMOTA}"], self.cancelar, 600, al_leer,
                                env=_entorno_git())
        if codigo != 0:
            raise ErrorActualizacion(f"No se pudo conectar con GitHub: {salida.splitlines()[-1] if salida else codigo}")

    def _remoto(self, ruta: str) -> str:
        r = self._git("show", f"{REMOTA}:{ruta}")
        return r.stdout if r.returncode == 0 else ""

    def buscar(self) -> Estado:
        """¿Hay versión nueva? Nunca lanza: los problemas van en `error`."""
        en_carpeta = version_en_carpeta(self.raiz)
        falta = bool(en_carpeta) and en_carpeta != self.instalada
        if not self.tiene_origen():
            return Estado(self.instalada, en_carpeta, False, falta,
                          error="Esta copia no está conectada a GitHub todavía: no hay de dónde bajar versiones.")
        try:
            self._traer()
            if self._ok("merge-base", "--is-ancestor", REMOTA, "HEAD"):
                return Estado(self.instalada, en_carpeta, False, falta)
            if not self._ok("merge-base", "--is-ancestor", "HEAD", REMOTA):
                raise ErrorActualizacion("Esta carpeta tiene commits propios que no están en GitHub: no se pisan.")
            nueva = leer_version(self._remoto("tdl/config.py"))
            return Estado(self.instalada, nueva, True, False,
                          novedades_desde(self._remoto("tdl/changelog.py"), self.instalada))
        except (ErrorActualizacion, Cancelada) as e:
            return Estado(self.instalada, en_carpeta, False, falta, error=str(e))

    def actualizar(self, avisar: Avisar) -> str:
        """Deja la versión nueva en la carpeta y devuelve su número. Lanza ErrorActualizacion o Cancelada."""
        self.cancelar.clear()
        trabajo = tempfile.mkdtemp(prefix="tdl_actualizar_")
        copia = os.path.join(trabajo, "copia")
        try:
            avisar(PASO_BAJAR, 0.0, "Conectando con GitHub…")
            self._traer(avisar)
            zip_nuevo = os.path.join(trabajo, "nueva.zip")
            r = self._git("archive", "--format=zip", "-o", zip_nuevo, REMOTA, timeout=600)
            if r.returncode != 0:
                raise ErrorActualizacion(f"Git no pudo armar la copia: {r.stderr.strip()[-300:]}")
            with zipfile.ZipFile(zip_nuevo) as zf:
                zf.extractall(copia)
            version = version_en_carpeta(copia)
            if not version or not os.path.isfile(os.path.join(copia, "main.py")):
                raise ErrorActualizacion("La copia bajada está incompleta.")
            avisar(PASO_BAJAR, 1.0, f"Versión {version} bajada")
            self._seguir()

            if _requisitos(copia) != _requisitos(self.raiz):
                avisar(PASO_DEPENDENCIAS, None, "Instalando lo que pide la versión nueva…")
                codigo, salida = correr([python_de_consola(), "-m", "pip", "install", "--disable-pip-version-check",
                                         "--no-input", "-r", os.path.join(copia, "requirements.txt")],
                                        self.cancelar, 1800, lambda ln: avisar(PASO_DEPENDENCIAS, None, ln[:120]),
                                        cwd=copia)
                if codigo != 0:
                    raise ErrorActualizacion(f"No se pudieron instalar las dependencias:\n{salida[-500:]}")
            avisar(PASO_DEPENDENCIAS, 1.0, "Listas")

            avisar(PASO_REVISAR, None, "Probando la versión nueva…")
            codigo, salida = self._probar(copia)
            if codigo != 0:
                ultima = salida.splitlines()[-1] if salida else f"código {codigo}"
                raise ErrorActualizacion(f"La versión nueva no arranca en esta PC, así que no se instaló.\n{ultima}")
            avisar(PASO_REVISAR, 1.0, "Arranca bien")
            self._seguir()

            avisar(PASO_INSTALAR, None, "Instalando…")
            borrados = [a for a in self._git("ls-files", "-z", "-d").stdout.split("\0") if a]
            if borrados:
                self._git("checkout", "--", *borrados)
            r = self._git("merge", "--ff-only", REMOTA)
            if r.returncode != 0:
                raise ErrorActualizacion("Hay archivos cambiados a mano en la carpeta y no se pisan:\n"
                                         + (r.stderr or r.stdout).strip()[-300:])
            avisar(PASO_INSTALAR, 1.0, f"Versión {version} instalada")
            return version
        except (ErrorActualizacion, Cancelada):
            raise
        except Exception as e:
            raise ErrorActualizacion(f"Error inesperado: {e}") from e
        finally:
            shutil.rmtree(trabajo, ignore_errors=True)

    def _seguir(self):
        if self.cancelar.is_set():
            raise Cancelada()

    def _probar(self, copia: str):
        programa = ("import compileall, importlib, os, sys\n"
                    "sys.path.insert(0, os.getcwd())\n"
                    f"for c in {list(CARPETAS_CODIGO)!r}:\n"
                    "    if os.path.exists(c):\n"
                    "        ok = compileall.compile_dir(c, quiet=1) if os.path.isdir(c) else compileall.compile_file(c, quiet=1)\n"
                    "        if not ok: sys.exit('no compila: ' + c)\n"
                    f"for m in {list(MODULOS_REVISION)!r}:\n"
                    "    importlib.import_module(m)\n"
                    "sys.stdout.flush(); os._exit(0)\n")
        datos = os.path.join(copia, "_datos_revision")
        os.makedirs(datos, exist_ok=True)
        env = {**os.environ, "TDL_DATA_DIR": datos, "QT_QPA_PLATFORM": "offscreen", "PYTHONIOENCODING": "utf-8"}
        env.pop("PYTHONPATH", None)
        return correr([python_de_consola(), "-c", programa], self.cancelar, 300, cwd=copia, env=env)


def _requisitos(raiz: str) -> list[str]:
    try:
        with open(os.path.join(raiz, "requirements.txt"), encoding="utf-8") as f:
            return [ln.strip() for ln in f if ln.strip() and not ln.strip().startswith("#")]
    except OSError:
        return []


def lanzar_reinicio() -> None:
    """Abre la versión nueva, que espera a que esta se cierre (ver esperar_a_la_anterior)."""
    exe = sys.executable
    pythonw = os.path.join(os.path.dirname(exe), "pythonw.exe")
    subprocess.Popen([pythonw if os.path.isfile(pythonw) else exe, os.path.join(RAIZ_PROYECTO, "main.py"),
                      f"{PARAMETRO_REINICIO}{os.getpid()}"], cwd=RAIZ_PROYECTO, **_sin_ventana())


def esperar_a_la_anterior(argumentos: list[str], segundos: float = 45) -> None:
    texto = next((a[len(PARAMETRO_REINICIO):] for a in argumentos if a.startswith(PARAMETRO_REINICIO)), "")
    if not texto.isdigit() or sys.platform != "win32":
        return
    import ctypes
    from ctypes import wintypes
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    proceso = kernel32.OpenProcess(0x00100000, False, int(texto))
    if proceso:
        try:
            kernel32.WaitForSingleObject(proceso, int(segundos * 1000))
        finally:
            kernel32.CloseHandle(proceso)
