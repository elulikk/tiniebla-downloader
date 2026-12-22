"""
Tiniebla Downloader - Auto-extracción
=====================================
Descomprime lo que se terminó de bajar en una carpeta con el nombre del archivo.
- .zip y .tar(.gz/.bz2/.xz) con Python.
- .7z con py7zr si está instalado; si no, con 7-Zip.
- .rar (y .7z en partes) con 7-Zip (7z.exe), que es lo único que los abre bien en Windows.
De un archivo en partes se extrae solo la primera (.part1.rar, .7z.001); las otras partes se saltean.
"""
import os
import re
import shutil
import subprocess
import tarfile
import threading
import zipfile
from typing import Callable

Avisar = Callable[[float], None]

_SALTEAR = re.compile(r"\.part(?!0*1\.rar$)\d+\.rar$|\.r\d\d$|\.(7z|zip)\.(?!0*1$)\d{3}$", re.I)
_TAR = (".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tbz2", ".tar.xz", ".txz")


class ErrorExtraccion(RuntimeError):
    pass


def tipo_de(nombre: str) -> str:
    """«zip», «tar», «7z», «rar» o "" si no es un archivo comprimido (o es una parte que no va primera)."""
    bajo = nombre.lower()
    if _SALTEAR.search(bajo):
        return ""
    if bajo.endswith(".zip"):
        return "zip"
    if bajo.endswith(_TAR):
        return "tar"
    if bajo.endswith(".7z") or re.search(r"\.7z\.0*1$", bajo):
        return "7z"
    if bajo.endswith(".rar"):
        return "rar"
    return ""


def es_comprimido(nombre: str) -> bool:
    return bool(tipo_de(nombre))


def ruta_7z() -> str | None:
    for candidato in (shutil.which("7z"), shutil.which("7za"),
                      os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "7-Zip", "7z.exe"),
                      os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), "7-Zip", "7z.exe")):
        if candidato and os.path.isfile(candidato):
            return candidato
    return None


def carpeta_destino(ruta: str) -> str:
    """Junto al archivo, con su nombre sin extensión (sin pisar una carpeta que ya exista)."""
    carpeta, nombre = os.path.split(ruta)
    base = re.sub(r"(\.part0*1)?\.(zip|7z|rar|tar|tgz|tbz2|txz|tar\.(gz|bz2|xz))(\.0*1)?$", "", nombre, flags=re.I)
    destino = os.path.join(carpeta, base or "extraido")
    n = 1
    while os.path.exists(destino):
        destino = os.path.join(carpeta, f"{base} ({n})")
        n += 1
    return destino


def _dentro(destino: str, relativo: str) -> bool:
    final = os.path.realpath(os.path.join(destino, relativo))
    return os.path.commonpath([final, os.path.realpath(destino)]) == os.path.realpath(destino)


def extraer(ruta: str, avisar: Avisar | None = None, parar: threading.Event | None = None) -> str:
    """Extrae `ruta` y devuelve la carpeta donde quedó. Si falla, borra lo que alcanzó a sacar."""
    tipo = tipo_de(os.path.basename(ruta))
    if not tipo:
        raise ErrorExtraccion("No es un archivo comprimido.")
    avisar = avisar or (lambda _p: None)
    parar = parar or threading.Event()
    destino = carpeta_destino(ruta)
    os.makedirs(destino)
    try:
        if tipo == "zip":
            _zip(ruta, destino, avisar, parar)
        elif tipo == "tar":
            _tar(ruta, destino, avisar, parar)
        elif tipo == "7z" and not re.search(r"\.0*1$", ruta) and _hay_py7zr():
            _py7zr(ruta, destino, avisar)
        else:
            _con_7zip(ruta, destino, avisar, parar)
    except BaseException:
        shutil.rmtree(destino, ignore_errors=True)
        raise
    avisar(1.0)
    return destino


def _zip(ruta, destino, avisar, parar):
    try:
        with zipfile.ZipFile(ruta) as zf:
            miembros = zf.infolist()
            if any(m.flag_bits & 0x1 for m in miembros):
                raise ErrorExtraccion("El .zip tiene contraseña.")
            total = sum(m.file_size for m in miembros) or 1
            hecho = 0
            for m in miembros:
                if parar.is_set():
                    raise ErrorExtraccion("Extracción cancelada.")
                if not _dentro(destino, m.filename):
                    raise ErrorExtraccion(f"El .zip quiere escribir fuera de su carpeta ({m.filename}).")
                zf.extract(m, destino)
                hecho += m.file_size
                avisar(hecho / total)
    except zipfile.BadZipFile as e:
        raise ErrorExtraccion(f"El .zip está dañado: {e}") from e


def _tar(ruta, destino, avisar, parar):
    try:
        with tarfile.open(ruta) as tf:
            miembros = tf.getmembers()
            for i, m in enumerate(miembros, 1):
                if parar.is_set():
                    raise ErrorExtraccion("Extracción cancelada.")
                tf.extract(m, destino, filter="data")
                avisar(i / len(miembros))
    except (tarfile.TarError, OSError) as e:
        raise ErrorExtraccion(f"No se pudo abrir el archivo: {e}") from e


def _hay_py7zr() -> bool:
    try:
        import py7zr  # noqa: F401
        return True
    except ImportError:
        return False


def _py7zr(ruta, destino, avisar):
    import py7zr
    try:
        with py7zr.SevenZipFile(ruta) as sz:
            if sz.needs_password():
                raise ErrorExtraccion("El .7z tiene contraseña.")
            for nombre in sz.getnames():
                if not _dentro(destino, nombre):
                    raise ErrorExtraccion(f"El .7z quiere escribir fuera de su carpeta ({nombre}).")
            avisar(0.1)
            sz.extractall(destino)
    except py7zr.exceptions.ArchiveError as e:
        raise ErrorExtraccion(f"El .7z está dañado: {e}") from e


def _con_7zip(ruta, destino, avisar, parar):
    exe = ruta_7z()
    if not exe:
        raise ErrorExtraccion("Para abrir este archivo hace falta 7-Zip (https://www.7-zip.org).")
    # -p- : si pide contraseña, falla en vez de quedarse esperando. -bsp1: progreso en la salida.
    proceso = subprocess.Popen([exe, "x", "-y", "-p-", "-bsp1", "-bso0", f"-o{destino}", ruta],
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    salida = []
    resto = b""
    while True:
        bloque = proceso.stdout.read1(1024) if hasattr(proceso.stdout, "read1") else proceso.stdout.read(1024)
        if not bloque:
            break
        if parar.is_set():
            proceso.kill()
            raise ErrorExtraccion("Extracción cancelada.")
        partes = re.split(rb"[\r\n\x08]+", resto + bloque)
        resto = partes.pop()
        for parte in partes:
            texto = parte.decode("utf-8", "replace").strip()
            m = re.match(r"(\d+)%", texto)
            if m:
                avisar(int(m.group(1)) / 100)
            elif texto:
                salida.append(texto)
    codigo = proceso.wait()
    if codigo != 0:
        texto = " ".join(salida[-4:])
        if "password" in texto.lower() or "Wrong password" in texto:
            raise ErrorExtraccion("El archivo tiene contraseña.")
        raise ErrorExtraccion(f"7-Zip no pudo extraerlo (código {codigo}). {texto[-200:]}")
