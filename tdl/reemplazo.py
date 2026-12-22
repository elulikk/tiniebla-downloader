"""
Tiniebla Downloader - Reemplazo seguro de la versión instalada (sin Git)
========================================================================
Cambia los archivos del programa de a uno (cada cambio es atómico) con un diario que permite volver atrás si
algo falla o se corta en el medio. No renombra la carpeta: el programa está corriendo desde ahí y Windows no
deja, y además así `main.py` nunca falta y siempre puede arreglar un reemplazo a medias al abrir.

SOLO biblioteca estándar y sin importar nada más del programa: `main.py` usa este archivo antes que todo lo
demás, incluso si las dependencias quedaron a medio instalar. El formato del diario tiene que seguir siendo
compatible entre versiones.

La carpeta de trabajo va al lado de la del código (mismo disco):
    nuevo/        la versión bajada
    respaldo/     los archivos anteriores de los que se van a tocar
    python_foto/  enlaces duros al Python anterior, por si las dependencias fallan
    diario.json   existe mientras haya algo a medias; borrarlo es dar la versión nueva por instalada
"""
import filecmp
import json
import os
import shutil
import time

IGNORAR = {".git", ".venv", "venv", "__pycache__", ".pytest_cache", ".claude", "_datos_revision"}
CARPETAS_PROPIAS = ("tdl", "ui", "assets", "docs", "tests")    # donde se puede borrar en una copia sin instalador
NADA, DESHECHO, FALLO = "nada", "deshecho", "fallo"
INTENTOS = 8


def carpeta_trabajo(raiz: str) -> str:
    raiz = os.path.abspath(raiz)
    return os.path.join(os.path.dirname(raiz), f".actualizacion_{os.path.basename(raiz)}")


def ruta_diario(raiz: str) -> str:
    return os.path.join(carpeta_trabajo(raiz), "diario.json")


class Candado:
    """Para que dos ventanas no actualicen (ni deshagan) a la vez. Windows lo suelta solo si el proceso muere."""

    def __init__(self, raiz: str, espera: float = 0):
        self.ruta = carpeta_trabajo(raiz) + ".candado"
        self.espera = espera
        self.archivo = None

    def __enter__(self) -> bool:
        if os.name != "nt":
            return True
        import msvcrt
        limite = time.monotonic() + self.espera
        try:
            self.archivo = open(self.ruta, "a+b")
        except OSError:
            return False
        while True:
            try:
                self.archivo.seek(0)
                msvcrt.locking(self.archivo.fileno(), msvcrt.LK_NBLCK, 1)
                return True
            except OSError:
                if time.monotonic() >= limite:
                    self.archivo.close()
                    self.archivo = None
                    return False
                time.sleep(0.1)

    def __exit__(self, *_):
        if self.archivo:
            import msvcrt
            self.archivo.seek(0)
            msvcrt.locking(self.archivo.fileno(), msvcrt.LK_UNLCK, 1)
            self.archivo.close()
            try:
                os.remove(self.ruta)
            except OSError:
                pass


def _insistir(accion) -> None:
    """Un antivirus o un indexador pueden tener un archivo agarrado un momento."""
    for intento in range(INTENTOS):
        try:
            return accion()
        except PermissionError:
            if intento == INTENTOS - 1:
                raise
            time.sleep(0.05 * (intento + 1))


def archivos_de(carpeta: str) -> list[str]:
    encontrados = []
    for actual, subcarpetas, nombres in os.walk(carpeta):
        subcarpetas[:] = [s for s in subcarpetas if s not in IGNORAR]
        encontrados += [os.path.relpath(os.path.join(actual, n), carpeta) for n in nombres]
    return encontrados


def _asegurar_disco(ruta: str) -> None:
    with open(ruta, "rb+") as f:
        os.fsync(f.fileno())


def _copiar(origen: str, destino: str) -> None:
    os.makedirs(os.path.dirname(destino), exist_ok=True)
    shutil.copy2(origen, destino)
    try:
        _asegurar_disco(destino)
    except OSError:
        pass                                    # archivo de solo lectura: la copia igual está hecha


def leer_diario(raiz: str) -> dict | None:
    try:
        with open(ruta_diario(raiz), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def anotar(raiz: str, **datos) -> None:
    """Suma datos al diario, de forma que nunca quede a medio escribir."""
    diario = {**(leer_diario(raiz) or {}), **datos}
    os.makedirs(carpeta_trabajo(raiz), exist_ok=True)
    temporal = ruta_diario(raiz) + ".tmp"
    with open(temporal, "w", encoding="utf-8") as f:
        json.dump(diario, f)
        f.flush()
        os.fsync(f.fileno())
    _insistir(lambda: os.replace(temporal, ruta_diario(raiz)))


# ─── Python (dependencias) ────────────────────────────────────────────────────

def fotografiar_python(raiz: str, carpeta_python: str) -> None:
    """Foto del Python antes de que pip lo toque. Con enlaces duros no ocupa lugar: pip no escribe encima de un
    archivo, lo borra y crea otro, así que el viejo sigue vivo en la foto."""
    foto = os.path.join(carpeta_trabajo(raiz), "python_foto")
    shutil.rmtree(foto, ignore_errors=True)
    for relativo in archivos_de(carpeta_python):
        origen, destino = os.path.join(carpeta_python, relativo), os.path.join(foto, relativo)
        os.makedirs(os.path.dirname(destino), exist_ok=True)
        try:
            os.link(origen, destino)
        except OSError:
            shutil.copy2(origen, destino)
    anotar(raiz, python=os.path.abspath(carpeta_python))


def _sacar(ruta: str, basura: str) -> None:
    """Borra un archivo; si está en uso (una DLL cargada), al menos lo corre del medio."""
    try:
        os.remove(ruta)
    except FileNotFoundError:
        pass
    except OSError:
        os.makedirs(basura, exist_ok=True)
        _insistir(lambda: os.replace(ruta, os.path.join(basura, f"{time.monotonic_ns()}_{os.path.basename(ruta)}")))


def _podar(raiz: str, carpetas: set[str]) -> None:
    """Saca las carpetas que quedaron sin nada (salvo __pycache__)."""
    for carpeta in sorted(carpetas, key=len, reverse=True):
        actual = os.path.join(raiz, carpeta)
        while os.path.normcase(actual) != os.path.normcase(raiz) and os.path.isdir(actual):
            if set(os.listdir(actual)) - {"__pycache__"}:
                break
            shutil.rmtree(actual, ignore_errors=True)
            actual = os.path.dirname(actual)


def _restaurar_python(raiz: str, carpeta_python: str) -> None:
    trabajo = carpeta_trabajo(raiz)
    foto, basura = os.path.join(trabajo, "python_foto"), os.path.join(trabajo, "basura")
    if not os.path.isdir(foto):
        return
    antes = archivos_de(foto)
    conocidos = {os.path.normcase(r) for r in antes}
    sobrantes = [r for r in archivos_de(carpeta_python) if os.path.normcase(r) not in conocidos]
    for relativo in sobrantes:
        _sacar(os.path.join(carpeta_python, relativo), basura)
    _podar(carpeta_python, {os.path.dirname(r) for r in sobrantes})
    for relativo in antes:
        viejo, actual = os.path.join(foto, relativo), os.path.join(carpeta_python, relativo)
        if os.path.exists(actual):
            if os.path.samefile(actual, viejo):
                continue
            _sacar(actual, basura)
        os.makedirs(os.path.dirname(actual), exist_ok=True)
        try:
            os.link(viejo, actual)
        except OSError:
            shutil.copy2(viejo, actual)


# ─── Archivos del programa ────────────────────────────────────────────────────

def planear(raiz: str, nuevo: str, borrar_todo: bool) -> tuple[list, list, list]:
    """(a cambiar, a agregar, a borrar). Con `borrar_todo` (copia instalada) se va todo lo que ya no viene."""
    vienen = archivos_de(nuevo)
    cambiar, agregar = [], []
    for relativo in vienen:
        destino = os.path.join(raiz, relativo)
        if not os.path.isfile(destino):
            agregar.append(relativo)
        elif not filecmp.cmp(os.path.join(nuevo, relativo), destino, shallow=False):
            cambiar.append(relativo)
    conocidos = {os.path.normcase(r) for r in vienen}
    borrar = []
    for relativo in archivos_de(raiz):
        if os.path.normcase(relativo) in conocidos:
            continue
        partes = relativo.split(os.sep)
        propio = partes[0] in CARPETAS_PROPIAS if len(partes) > 1 else relativo.endswith(".py")
        if borrar_todo or propio:
            borrar.append(relativo)
    # main.py al final: mientras dura el cambio, abre el de la versión que todavía se puede restaurar
    cambiar.sort(key=lambda r: r == "main.py")
    return cambiar, agregar, borrar


def aplicar(raiz: str, borrar_todo: bool) -> None:
    """Pasa `nuevo/` a la carpeta del programa. Si lanza, hay que llamar a `deshacer`."""
    trabajo = carpeta_trabajo(raiz)
    nuevo, respaldo = os.path.join(trabajo, "nuevo"), os.path.join(trabajo, "respaldo")
    cambiar, agregar, borrar = planear(raiz, nuevo, borrar_todo)
    shutil.rmtree(respaldo, ignore_errors=True)
    for relativo in cambiar + borrar:
        _copiar(os.path.join(raiz, relativo), os.path.join(respaldo, relativo))
    for relativo in cambiar + agregar:
        _asegurar_disco(os.path.join(nuevo, relativo))
    anotar(raiz, cambiados=cambiar + borrar, agregados=agregar)

    for relativo in borrar:
        _insistir(lambda: os.remove(os.path.join(raiz, relativo)))
    _podar(raiz, {os.path.dirname(r) for r in borrar})
    for relativo in sorted(cambiar + agregar, key=lambda r: r == "main.py"):
        destino = os.path.join(raiz, relativo)
        os.makedirs(os.path.dirname(destino), exist_ok=True)
        _insistir(lambda: os.replace(os.path.join(nuevo, relativo), destino))


def confirmar(raiz: str) -> None:
    """La versión nueva queda instalada: desde acá ya no se vuelve atrás."""
    if os.path.exists(ruta_diario(raiz)):
        _insistir(lambda: os.remove(ruta_diario(raiz)))


def deshacer(raiz: str) -> str:
    """Vuelve a la versión anterior si hay algo a medias. Se puede repetir si se corta. No toma el candado."""
    diario = leer_diario(raiz)
    if diario is None:
        return NADA
    respaldo = os.path.join(carpeta_trabajo(raiz), "respaldo")
    fallas = 0
    for relativo in diario.get("agregados", []):
        try:
            if os.path.isfile(os.path.join(raiz, relativo)):
                _insistir(lambda: os.remove(os.path.join(raiz, relativo)))
        except OSError:
            fallas += 1
    _podar(raiz, {os.path.dirname(r) for r in diario.get("agregados", [])})
    for relativo in diario.get("cambiados", []):
        guardado, destino = os.path.join(respaldo, relativo), os.path.join(raiz, relativo)
        if not os.path.isfile(guardado):
            continue                            # ya se restauró en un intento anterior
        try:
            if os.path.isfile(destino) and filecmp.cmp(guardado, destino, shallow=False):
                continue                        # no se llegó a tocar (quizá es el que estaba en uso)
            os.makedirs(os.path.dirname(destino), exist_ok=True)
            _insistir(lambda: os.replace(guardado, destino))
        except OSError:
            fallas += 1
    if diario.get("python"):
        try:
            _restaurar_python(raiz, diario["python"])
        except OSError:
            fallas += 1
    if fallas:
        return FALLO                            # el diario queda para probar de nuevo al abrir
    try:
        confirmar(raiz)
    except OSError:
        return FALLO
    return DESHECHO


def limpiar(raiz: str) -> None:
    if not os.path.exists(ruta_diario(raiz)):
        shutil.rmtree(carpeta_trabajo(raiz), ignore_errors=True)


def recuperar(raiz: str) -> str:
    """Al abrir el programa: deshace un reemplazo que quedó a medias. Nunca lanza."""
    try:
        if not os.path.isdir(carpeta_trabajo(raiz)):
            return NADA
        diario = leer_diario(raiz)
        # Con archivos a medio cambiar conviene esperar a quien lo esté haciendo; con pip corriendo, no
        with Candado(raiz, 10 if diario and "cambiados" in diario else 0) as libre:
            if not libre:
                return NADA
            resultado = deshacer(raiz)
            limpiar(raiz)
            return resultado
    except Exception:
        return FALLO
