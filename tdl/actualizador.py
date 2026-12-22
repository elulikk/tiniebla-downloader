"""
Tiniebla Downloader - Actualizador (estilo ERIK)
================================================
Busca y deja lista la versión nueva mientras el programa sigue bajando; lo único que corta es el reinicio.
Lo usa ui/dialogo_actualizar.py. Sin interfaz: avisa por el callback `avisar(paso, fraccion|None, texto)`.

De dónde sale la versión nueva: GitHub, rama `main`. No pide usuario ni clave.
- Si la carpeta es un clon (tiene `.git`), con Git.
- Si no (la copia instalada con el Setup), por HTTPS: el zip del commit exacto. El reemplazo de los archivos
  está en tdl/reemplazo.py, con vuelta atrás si algo falla o se corta.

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
import zlib
from dataclasses import dataclass
from typing import Callable

from tdl import reemplazo
from tdl.config import APP_VERSION, RAIZ_PROYECTO

RAMA = "main"
REMOTA = f"origin/{RAMA}"
PARAMETRO_REINICIO = "--reinicio-de="
PASOS = ("Bajar la versión nueva", "Preparar las dependencias", "Revisar que arranque", "Instalar")
PASO_BAJAR, PASO_DEPENDENCIAS, PASO_REVISAR, PASO_INSTALAR = range(len(PASOS))
TOPES = (450, 700, 920, 1000)    # hasta dónde llega la barra (por mil) al terminar cada paso
MODULOS_REVISION = ("tdl.config", "tdl.changelog", "tdl.motor", "tdl.actualizador", "ui.ventana")
CARPETAS_CODIGO = ("tdl", "ui", "main.py")

CLAVE_DESINSTALAR = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\TinieblaDownloader"
TOPE_ZIP = 300 * 1024 * 1024       # ni el zip ni lo que trae adentro pueden pasar de esto
RESERVADOS = {"con", "prn", "aux", "nul", *(f"{n}{i}" for n in ("com", "lpt") for i in range(1, 10))}

Avisar = Callable[[int, "float | None", str], None]


@dataclass(frozen=True)
class Servidor:
    """Direcciones de GitHub para la copia sin Git (las pruebas ponen un servidor local)."""
    api: str = "https://api.github.com"
    crudo: str = "https://raw.githubusercontent.com"
    zips: str = "https://codeload.github.com"
    repo: str = "elulikk/tiniebla-downloader"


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
    commit: str = ""               # copia sin Git: el commit que se leyó, para bajar exactamente ese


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


def carpeta_python_propia(raiz: str) -> str | None:
    """El Python que instaló el Setup (`INSTDIR\\python`), si es el que está corriendo."""
    propia = os.path.join(os.path.dirname(os.path.abspath(raiz)), "python")
    return propia if os.path.normcase(os.path.abspath(sys.prefix)) == os.path.normcase(propia) else None


def esta_instalada(raiz: str) -> bool:
    arriba = os.path.dirname(os.path.abspath(raiz))
    return (os.path.isfile(os.path.join(arriba, "Desinstalar.exe"))
            or os.path.isfile(os.path.join(arriba, "python", "python.exe")))


def anotar_version_instalada(version: str, registro=None) -> None:
    """La versión que muestra «Aplicaciones instaladas» de Windows, si el Setup dejó la entrada."""
    if registro is None:
        if sys.platform != "win32":
            return
        import winreg as registro
    try:
        with registro.OpenKey(registro.HKEY_CURRENT_USER, CLAVE_DESINSTALAR, 0, registro.KEY_SET_VALUE) as clave:
            registro.SetValueEx(clave, "DisplayVersion", 0, registro.REG_SZ, version)
    except OSError:
        pass


def _parte_valida(parte: str) -> bool:
    return (parte not in ("", ".", "..") and not parte.endswith((".", " ")) and not any(c in '<>:"|?*' for c in parte)
            and all(ord(c) >= 32 for c in parte) and parte.split(".")[0].lower() not in RESERVADOS)


def extraer_zip(archivo: str, destino: str) -> None:
    """Extrae el zip de GitHub (todo adentro de una sola carpeta, que se saca). Ante una ruta rara, no extrae nada."""
    try:
        with zipfile.ZipFile(archivo) as zf:
            miembros = zf.infolist()
            if len(miembros) > 20000 or sum(m.file_size for m in miembros) > TOPE_ZIP:
                raise ErrorActualizacion("Lo que se bajó es demasiado grande para ser el programa.")
            plan, vistos, raices = [], set(), set()
            for m in miembros:
                # orig_filename: el nombre tal cual viene, antes de que zipfile lo «arregle»
                nombre = m.orig_filename.replace("\\", "/")
                partes = nombre.rstrip("/").split("/")
                enlace = (m.external_attr >> 16) & 0o170000 == 0o120000
                if enlace or not all(_parte_valida(p) for p in partes):
                    raise ErrorActualizacion(f"Lo que se bajó trae una ruta peligrosa y se descartó: {nombre[:120]}")
                raices.add(partes[0])
                if nombre.endswith("/") or len(partes) < 2:
                    continue
                relativo = os.path.join(*partes[1:])
                if relativo.lower() in vistos:
                    raise ErrorActualizacion(f"Lo que se bajó trae un archivo repetido: {nombre[:120]}")
                vistos.add(relativo.lower())
                if not reemplazo.IGNORAR.intersection(partes[1:]):
                    plan.append((m, relativo))
            if len(raices) != 1:
                raise ErrorActualizacion("Lo que se bajó no tiene la forma esperada.")
            for m, relativo in plan:
                final = os.path.join(destino, relativo)
                os.makedirs(os.path.dirname(final), exist_ok=True)
                with zf.open(m) as origen, open(final, "wb") as salida:
                    shutil.copyfileobj(origen, salida)
    except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, RuntimeError) as e:
        if isinstance(e, ErrorActualizacion):
            raise
        raise ErrorActualizacion(f"Lo que se bajó está dañado: {e}") from e
    except OSError as e:
        raise ErrorActualizacion(f"No se pudo descomprimir lo que se bajó: {e}") from e


class Actualizador:
    def __init__(self, raiz: str = RAIZ_PROYECTO, instalada: str = APP_VERSION, servidor: Servidor = Servidor(),
                 carpeta_python: str | None = None, anotar_version: Callable[[str], None] = anotar_version_instalada):
        self.raiz = raiz
        self.instalada = instalada
        self.servidor = servidor
        self.carpeta_python = carpeta_python or carpeta_python_propia(raiz)
        self.anotar_version = anotar_version
        self.commit = ""           # copia sin Git: cuál bajar; vacío = el último de main
        self.cancelar = threading.Event()

    def con_git(self) -> bool:
        return os.path.exists(os.path.join(self.raiz, ".git"))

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
        if not self.con_git():
            return self._buscar_https(en_carpeta, falta)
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
        if not self.con_git():
            return self._actualizar_https(avisar)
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
                self._instalar_dependencias(copia, avisar)
            avisar(PASO_DEPENDENCIAS, 1.0, "Listas")
            self._revisar(copia, avisar)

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

    def _instalar_dependencias(self, copia: str, avisar: Avisar) -> None:
        avisar(PASO_DEPENDENCIAS, None, "Instalando lo que pide la versión nueva…")
        codigo, salida = correr([python_de_consola(), "-m", "pip", "install", "--disable-pip-version-check",
                                 "--no-input", "-r", os.path.join(copia, "requirements.txt")],
                                self.cancelar, 1800, lambda ln: avisar(PASO_DEPENDENCIAS, None, ln[:120]), cwd=copia)
        if codigo != 0:
            raise ErrorActualizacion(f"No se pudieron instalar las dependencias:\n{salida[-500:]}")

    def _revisar(self, copia: str, avisar: Avisar) -> None:
        avisar(PASO_REVISAR, None, "Probando la versión nueva…")
        codigo, salida = self._probar(copia)
        if codigo != 0:
            ultima = salida.splitlines()[-1] if salida else f"código {codigo}"
            raise ErrorActualizacion(f"La versión nueva no arranca en esta PC, así que no se instaló.\n{ultima}")
        avisar(PASO_REVISAR, 1.0, "Arranca bien")
        self._seguir()

    # ─── Sin Git (la copia instalada) ─────────────────────────────────────────

    def _pedir(self, url: str, **kwargs):
        import requests
        cabeceras = {"User-Agent": "TinieblaDownloader", "Cache-Control": "no-cache", **kwargs.pop("headers", {})}
        try:
            r = requests.get(url, headers=cabeceras, timeout=(15, 30), **kwargs)
        except requests.RequestException as e:
            raise ErrorActualizacion(f"No se pudo conectar con GitHub: {e}") from e
        if r.status_code == 429 or (r.status_code == 403 and r.headers.get("x-ratelimit-remaining") == "0"):
            r.close()
            raise ErrorActualizacion("GitHub no deja consultar más por ahora (demasiadas consultas). Probá más tarde.")
        if r.status_code != 200:
            r.close()
            raise ErrorActualizacion(f"GitHub respondió con el error {r.status_code}.")
        return r

    def _ultimo_commit(self) -> str:
        """La única consulta a la API (tiene límite por hora); el resto son descargas comunes."""
        s = self.servidor
        texto = self._pedir(f"{s.api}/repos/{s.repo}/commits/{RAMA}",
                            headers={"Accept": "application/vnd.github.sha"}).text.strip()
        if not re.fullmatch(r"[0-9a-f]{40}", texto):
            raise ErrorActualizacion("GitHub respondió algo inesperado.")
        return texto

    def _archivo_de(self, commit: str, ruta: str) -> str:
        s = self.servidor
        return self._pedir(f"{s.crudo}/{s.repo}/{commit}/{ruta}").content.decode("utf-8", "replace")

    def _buscar_https(self, en_carpeta: str, falta: bool) -> Estado:
        try:
            commit = self._ultimo_commit()
            nueva = leer_version(self._archivo_de(commit, "tdl/config.py"))
            if not nueva:
                raise ErrorActualizacion("No se pudo leer qué versión hay en GitHub.")
            if tupla_version(nueva) <= max(tupla_version(self.instalada), tupla_version(en_carpeta)):
                return Estado(self.instalada, en_carpeta, False, falta)
            novedades = novedades_desde(self._archivo_de(commit, "tdl/changelog.py"), self.instalada)
            return Estado(self.instalada, nueva, True, False, novedades, commit=commit)
        except ErrorActualizacion as e:
            return Estado(self.instalada, en_carpeta, False, falta, error=str(e))

    def _bajar_zip(self, commit: str, destino: str, avisar: Avisar) -> None:
        import requests
        s = self.servidor
        r = self._pedir(f"{s.zips}/{s.repo}/zip/{commit}", stream=True, headers={"Accept-Encoding": "identity"})
        total, bajado = int(r.headers.get("content-length") or 0), 0
        try:
            with r, open(destino, "wb") as f:
                for bloque in r.iter_content(64 * 1024):
                    self._seguir()
                    f.write(bloque)
                    bajado += len(bloque)
                    if bajado > TOPE_ZIP:
                        raise ErrorActualizacion("Lo que se está bajando es demasiado grande.")
                    avisar(PASO_BAJAR, min(0.95, bajado / total) if total else None,
                           f"Bajando… {bajado / 1048576:.1f} MB")
        except requests.RequestException as e:
            raise ErrorActualizacion(f"Se cortó la descarga: {e}") from e
        if total and bajado != total:
            raise ErrorActualizacion("Se cortó la descarga: llegó incompleta.")

    def _actualizar_https(self, avisar: Avisar) -> str:
        try:
            with reemplazo.Candado(self.raiz) as libre:
                if not libre:
                    raise ErrorActualizacion("Ya hay otra actualización en marcha.")
                if reemplazo.deshacer(self.raiz) == reemplazo.FALLO:
                    raise ErrorActualizacion("Quedó una actualización a medias. Cerrá Tiniebla Downloader, "
                                             "volvé a abrirlo y probá de nuevo.")
                try:
                    return self._instalar_https(avisar)
                except BaseException as e:
                    if reemplazo.deshacer(self.raiz) == reemplazo.FALLO:
                        raise ErrorActualizacion(f"{e}\nNo se pudo volver atrás del todo: cerrá Tiniebla "
                                                 "Downloader y volvé a abrirlo para terminar.") from e
                    raise
                finally:
                    reemplazo.limpiar(self.raiz)
        except (ErrorActualizacion, Cancelada):
            raise
        except OSError as e:
            raise ErrorActualizacion(f"No se pudo escribir en la carpeta del programa: {e}") from e
        except Exception as e:
            raise ErrorActualizacion(f"Error inesperado: {e}") from e

    def _instalar_https(self, avisar: Avisar) -> str:
        trabajo = reemplazo.carpeta_trabajo(self.raiz)
        shutil.rmtree(trabajo, ignore_errors=True)
        copia = os.path.join(trabajo, "nuevo")
        os.makedirs(copia)

        avisar(PASO_BAJAR, 0.0, "Conectando con GitHub…")
        commit = self.commit or self._ultimo_commit()
        zip_nuevo = os.path.join(trabajo, "nueva.zip")
        self._bajar_zip(commit, zip_nuevo, avisar)
        extraer_zip(zip_nuevo, copia)
        os.remove(zip_nuevo)
        version = version_en_carpeta(copia)
        if not version or not os.path.isfile(os.path.join(copia, "main.py")):
            raise ErrorActualizacion("La copia bajada está incompleta.")
        if tupla_version(version) <= tupla_version(version_en_carpeta(self.raiz)):
            raise ErrorActualizacion(f"Lo que hay en GitHub ({version}) no es más nuevo que lo instalado.")
        avisar(PASO_BAJAR, 1.0, f"Versión {version} bajada")
        self._seguir()

        if _requisitos(copia) != _requisitos(self.raiz):
            if self.carpeta_python:
                avisar(PASO_DEPENDENCIAS, None, "Guardando cómo está ahora…")
                reemplazo.fotografiar_python(self.raiz, self.carpeta_python)
            self._instalar_dependencias(copia, avisar)
        avisar(PASO_DEPENDENCIAS, 1.0, "Listas")
        self._revisar(copia, avisar)

        avisar(PASO_INSTALAR, None, "Instalando…")
        instalada = esta_instalada(self.raiz)
        reemplazo.aplicar(self.raiz, borrar_todo=instalada)
        reemplazo.confirmar(self.raiz)
        if instalada:
            self.anotar_version(version)
        avisar(PASO_INSTALAR, 1.0, f"Versión {version} instalada")
        return version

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
