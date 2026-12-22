"""
FTP y FTPS (TLS explícito, con AUTH TLS y certificado verificado): archivos y carpetas, con usuario y clave en
la url o anónimo. Baja con su propio código y retoma con REST.
"""
import ftplib
import os
import posixpath
import re
import ssl
from contextlib import contextmanager
from urllib.parse import quote, unquote, urlsplit

from tdl import red
from tdl.plugins import _comun
from tdl.plugins.base import Enlace, EsperarServidor, LinkCaido, Plugin

_PROFUNDIDAD = 5
_BLOQUE = 64 * 1024
_REINTENTOS = 5
_UNIX = re.compile(r"^([-dl])\S{9,}\s+\d+\s+\S+(?:\s+\S+)?\s+(\d+)\s+\w{3}\s+\d{1,2}\s+[\d:]{4,5}\s(.+)$")
_DOS = re.compile(r"^\d{2}-\d{2}-\d{2,4}\s+\d{1,2}:\d{2}\s*(?:[AP]M)?\s+(<DIR>|\d+)\s+(.+)$", re.I)


class _FTPSeguro(ftplib.FTP_TLS):
    """FTP_TLS que reusa la sesión TLS en el canal de datos (muchos servidores lo exigen)."""

    def ntransfercmd(self, cmd, rest=None):
        conexion, tamanio = ftplib.FTP.ntransfercmd(self, cmd, rest)
        if self._prot_p:
            conexion = self.context.wrap_socket(conexion, server_hostname=self.host, session=self.sock.session)
        return conexion, tamanio


def _ruta(url: str) -> str:
    ruta = unquote(urlsplit(url).path) or "/"
    if "\r" in ruta or "\n" in ruta:
        raise LinkCaido("El link FTP no es válido")
    return ruta


def _url_de(url: str, ruta: str) -> str:
    partes = urlsplit(url)
    return f"{partes.scheme.lower()}://{partes.netloc}{quote(ruta)}"


def _traducir(e: Exception) -> Exception:
    mensaje = str(e)
    if mensaje.startswith("530"):
        return LinkCaido("El servidor FTP no aceptó el usuario o la clave")
    if mensaje.startswith(("421", "425")) or "too many" in mensaje.lower():
        return EsperarServidor("El servidor FTP no acepta más conexiones por ahora.", 120)
    if isinstance(e, ftplib.error_temp):
        return EsperarServidor(f"El servidor FTP pide esperar: {mensaje}", 60)
    return LinkCaido(f"FTP: {mensaje or e.__class__.__name__}")


@contextmanager
def _conectar(url: str, codificacion: str = "utf-8"):
    partes = urlsplit(url)
    if not partes.hostname:
        raise LinkCaido("El link FTP no tiene servidor")
    if partes.scheme.lower() == "ftps":
        ftp = _FTPSeguro(context=ssl.create_default_context(), encoding=codificacion)
    else:
        ftp = ftplib.FTP(encoding=codificacion)
    try:
        ftp.connect(partes.hostname, partes.port or 21, timeout=red.TIEMPO_LECTURA)
        ftp.login(unquote(partes.username or "") or "anonymous",
                  unquote(partes.password or "") if partes.username else "anonymous@")
        if isinstance(ftp, ftplib.FTP_TLS):
            ftp.prot_p()
        yield ftp
    finally:
        try:
            if ftp.sock:
                ftp.quit()
        except (*ftplib.all_errors, ValueError):
            pass
        ftp.close()


def interpretar_listado(lineas: list[str]) -> list[tuple[str, bool, int]]:
    """(nombre, es_carpeta, tamaño) de un LIST de estilo Unix o DOS. Los accesos simbólicos se saltean."""
    salida = []
    for linea in lineas:
        m = _UNIX.match(linea)
        if m:
            if m.group(1) != "l":
                salida.append((m.group(3), m.group(1) == "d", int(m.group(2))))
            continue
        m = _DOS.match(linea)
        if m:
            es_carpeta = m.group(1).upper() == "<DIR>"
            salida.append((m.group(2), es_carpeta, 0 if es_carpeta else int(m.group(1))))
    return salida


def _listar(ftp, ruta: str) -> list[tuple[str, bool, int]]:
    try:
        entradas = [(n, d["type"] == "dir", int(d.get("size") or 0))
                    for n, d in ftp.mlsd(ruta) if d.get("type") in ("file", "dir")]
    except ftplib.error_perm as e:
        if not str(e).startswith(("500", "501", "502", "504")):      # no tiene MLSD: se usa LIST
            raise
        ftp.cwd(ruta)
        lineas: list[str] = []
        ftp.retrlines("LIST", lineas.append)
        entradas = interpretar_listado(lineas)
    # Los nombres vienen de afuera: nada de rutas ni saltos de línea metidos en un comando
    return [e for e in entradas if e[0] not in ("", ".", "..") and not re.search(r"[/\\\r\n]", e[0])]


class Ftp(Plugin):
    nombre, titulo = "ftp", "FTP"
    patrones = (r"ftps?://[^/]+",)
    propio = True

    def revisar(self, url, s):
        try:
            try:
                return self._revisar(url, "utf-8")
            except UnicodeDecodeError:      # servidores viejos que mandan los nombres en latin-1
                return self._revisar(url, "latin-1")
        except (ftplib.error_reply, ftplib.error_temp, ftplib.error_perm, ftplib.error_proto) as e:
            raise _traducir(e) from e
        except (OSError, EOFError) as e:
            raise LinkCaido(f"No se pudo conectar: {e.__class__.__name__}") from e

    def _revisar(self, url: str, codificacion: str) -> list[Enlace]:
        ruta = _ruta(url)
        with _conectar(url, codificacion) as ftp:
            ftp.voidcmd("TYPE I")
            try:
                ftp.cwd(ruta)
                es_carpeta = True
            except ftplib.error_perm:
                es_carpeta = False
            if not es_carpeta:
                tamanio = ftp.size(ruta)
                return [Enlace(url, red.nombre_seguro(posixpath.basename(ruta)), tamanio or 0, estado="ok",
                               plugin=self.nombre)]
            raiz = ftp.pwd() if ruta == "/" else ruta.rstrip("/")
            enlaces: list[Enlace] = []
            paquete = posixpath.basename(raiz.rstrip("/")) or urlsplit(url).hostname
            self._recorrer(ftp, url, raiz, paquete, 0, enlaces)
        if not enlaces:
            raise LinkCaido("La carpeta está vacía")
        return enlaces

    def _recorrer(self, ftp, url, carpeta, paquete, nivel, enlaces) -> None:
        for nombre, es_carpeta, tamanio in sorted(_listar(ftp, carpeta)):
            if len(enlaces) >= _comun.MAXIMO_ARCHIVOS:
                return
            ruta = posixpath.join(carpeta, nombre)
            if not es_carpeta:
                enlaces.append(Enlace(_url_de(url, ruta), red.nombre_seguro(nombre), tamanio, estado="ok",
                                      paquete=paquete, plugin=self.nombre))
            elif nivel < _PROFUNDIDAD:
                try:
                    self._recorrer(ftp, url, ruta, f"{paquete} - {nombre}", nivel + 1, enlaces)
                except ftplib.error_perm:       # una subcarpeta sin permiso no voltea el resto
                    continue

    def bajar(self, d, gestor, parar):
        if not d.nombre:
            d.nombre = red.nombre_libre(d.carpeta, red.nombre_seguro(posixpath.basename(_ruta(d.url))))
        intento, codificacion = 0, "utf-8"
        while not parar.is_set():
            antes = os.path.getsize(d.ruta_parcial) if os.path.isfile(d.ruta_parcial) else 0
            try:
                self._transferir(d, gestor, parar, codificacion)
                return
            except ftplib.error_perm as e:
                if str(e).startswith("550") and codificacion == "utf-8":
                    codificacion = "latin-1"
                    continue
                raise _traducir(e) from e
            except (*ftplib.all_errors, UnicodeDecodeError) as e:
                ahora = os.path.getsize(d.ruta_parcial) if os.path.isfile(d.ruta_parcial) else 0
                intento = 1 if ahora > antes else intento + 1       # si avanzó, la cuenta vuelve a empezar
                if intento > _REINTENTOS:
                    if isinstance(e, ftplib.error_temp):
                        raise _traducir(e) from e
                    raise RuntimeError(f"Se cortó la conexión {_REINTENTOS} veces: {e.__class__.__name__}") from e
                d.detalle = f"Reintentando ({intento}/{_REINTENTOS})…"
                parar.wait(min(2 ** intento, 20))

    def _transferir(self, d, gestor, parar, codificacion: str) -> None:
        ruta = _ruta(d.url)
        with _conectar(d.url, codificacion) as ftp:
            ftp.voidcmd("TYPE I")
            tamanio = ftp.size(ruta) or 0
            ya = os.path.getsize(d.ruta_parcial) if os.path.isfile(d.ruta_parcial) else 0
            if tamanio and ya > tamanio:
                ya = 0
            d.tamanio, d.bajado, d.detalle = tamanio, ya, ""
            if tamanio and ya == tamanio:
                return
            try:
                datos = ftp.transfercmd(f"RETR {ruta}", rest=ya or None)
            except ftplib.error_perm as e:
                if not ya or str(e).startswith("550"):
                    raise
                ya = d.bajado = 0       # no acepta REST: desde el principio
                datos = ftp.transfercmd(f"RETR {ruta}")
            with datos, open(d.ruta_parcial, "ab" if ya else "wb") as f:
                while bloque := datos.recv(_BLOQUE):
                    if parar.is_set():
                        ftp.close()     # sin esperar la respuesta del servidor
                        return
                    f.write(bloque)
                    d.bajado += len(bloque)
                    gestor.limitador.consumir(len(bloque))
                if isinstance(datos, ssl.SSLSocket):
                    datos.unwrap()
            ftp.voidresp()
            if tamanio and d.bajado != tamanio:
                raise EOFError("la transferencia quedó incompleta")
