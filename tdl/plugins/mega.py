"""
MEGA: archivos y carpetas. La clave viaja en el link (después del #) y nunca se manda al servidor: los
atributos se descifran con AES-CBC y el contenido con AES-CTR mientras baja. No se verifica el MAC del archivo.
"""
import base64
import binascii
import json
import random
import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from Cryptodome.Cipher import AES

from tdl import red
from tdl.plugins import _comun
from tdl.plugins.base import Directo, Enlace, EsperarServidor, LinkCaido, Plugin

_API = "https://g.api.mega.co.nz/cs"
_ESPERAS = {-3: 30, -4: 120, -6: 300, -17: 3600, -18: 300, -509: 3600}
_ERRORES = {-2: "el link está mal escrito", -9: "el archivo no existe", -11: "no hay permiso para verlo",
            -14: "la clave no es válida", -16: "fue bloqueado", -19: "demasiadas conexiones"}


def de_base64(texto: str) -> bytes:
    texto = texto.replace("-", "+").replace("_", "/").replace(",", "")
    try:
        return base64.b64decode(texto + "=" * (-len(texto) % 4))
    except (binascii.Error, ValueError):
        raise LinkCaido("La clave del link de MEGA está incompleta o mal escrita") from None


def clave_de_archivo(clave: bytes) -> tuple[bytes, bytes]:
    """De los 32 bytes de la clave de un archivo: (clave AES de 16 bytes, nonce de 8 para el CTR)."""
    if len(clave) != 32:
        raise LinkCaido("La clave del link de MEGA está incompleta")
    return bytes(a ^ b for a, b in zip(clave[:16], clave[16:])), clave[16:24]


def descifrador(aes: bytes, nonce: bytes):
    """El `descifrar(desde)` del contrato: sirve desde cualquier posición, sea o no múltiplo de 16."""
    def desde_posicion(desde: int = 0):
        cifra = AES.new(aes, AES.MODE_CTR, nonce=nonce, initial_value=desde // 16)
        cifra.decrypt(bytes(desde % 16))      # avanza dentro del bloque
        return cifra.decrypt
    return desde_posicion


def atributos(cifrados: str, aes: bytes) -> dict | None:
    """Los atributos (el nombre) de un nodo, o None si la clave no es la que corresponde."""
    datos = de_base64(cifrados)
    if not datos or len(datos) % 16:
        return None
    claro = AES.new(aes, AES.MODE_CBC, iv=bytes(16)).decrypt(datos)
    if not claro.startswith(b"MEGA{"):
        return None
    try:
        return json.JSONDecoder().raw_decode(claro[4:].decode("utf-8", "replace"))[0]
    except ValueError:
        return None


@dataclass
class _Link:
    carpeta: bool
    ident: str
    clave: str
    nodo: str = ""              # archivo o subcarpeta dentro de una carpeta
    nodo_es_archivo: bool = False


def analizar(url: str) -> _Link:
    partes = urlsplit(url)
    fragmento = partes.fragment
    m = re.match(r"^(F?)!([\w-]+)!([\w-]+)(?:[!?]([\w-]+))?", fragmento)          # formato viejo
    if m:
        return _Link(bool(m.group(1)), m.group(2), m.group(3), m.group(4) or "")
    ruta = re.match(r"^/(file|folder|embed)/([\w-]+)", partes.path)
    m = re.match(r"^([\w-]+)(?:/(file|folder)/([\w-]+))?", fragmento)
    if not ruta or not m:
        raise LinkCaido("Al link de MEGA le falta la clave (la parte después del #)")
    return _Link(ruta.group(1) == "folder", ruta.group(2), m.group(1), m.group(3) or "", m.group(2) == "file")


@dataclass
class _Nodo:
    ident: str
    padre: str
    es_archivo: bool
    nombre: str
    tamanio: int
    clave: bytes


class Mega(Plugin):
    nombre, titulo = "mega", "MEGA"
    patrones = (
        r"https?://(?:www\.)?mega(?:\.co)?\.nz/(?:file|folder|embed)/[\w-]+#",
        r"https?://(?:www\.)?mega(?:\.co)?\.nz/(?:embed)?#F?![\w-]+![\w-]+",
    )

    def _api(self, s, pedido: dict, carpeta: str = "") -> dict:
        parametros = {"id": random.randint(1, 2**31)}
        if carpeta:
            parametros["n"] = carpeta
        r = s.post(_API, params=parametros, json=[pedido], timeout=_comun.TIEMPO)
        if r.status_code == 402:
            raise EsperarServidor("MEGA pide una verificación antibots. Probá más tarde.", 900)
        _comun.controlar(r, self.titulo)
        try:
            respuesta = r.json()
        except ValueError:
            raise EsperarServidor("MEGA no contestó bien.", 60) from None
        if isinstance(respuesta, list) and respuesta:
            respuesta = respuesta[0]
        if isinstance(respuesta, int):
            if respuesta in _ESPERAS:
                raise EsperarServidor(f"MEGA pide esperar (error {respuesta}: límite o cuota).",
                                      _ESPERAS[respuesta])
            raise LinkCaido(f"MEGA: {_ERRORES.get(respuesta, f'error {respuesta}')}")
        if not isinstance(respuesta, dict):
            raise EsperarServidor("MEGA no contestó bien.", 60)
        return respuesta

    def _nodos(self, s, link: _Link) -> dict[str, _Nodo]:
        maestra = de_base64(link.clave)
        if len(maestra) != 16:
            raise LinkCaido("La clave de la carpeta de MEGA está incompleta")
        cifra = AES.new(maestra, AES.MODE_ECB)
        nodos: dict[str, _Nodo] = {}
        for n in self._api(s, {"a": "f", "c": 1, "r": 1, "ca": 1}, link.ident).get("f", []):
            if n.get("t") not in (0, 1):
                continue
            for entrada in n.get("k", "").split("/"):       # puede venir una clave por cada dueño
                _, _, cifrada = entrada.partition(":")
                datos = de_base64(cifrada)
                if len(datos) != (32 if n["t"] == 0 else 16):
                    continue
                clave = cifra.decrypt(datos)
                aes = clave_de_archivo(clave)[0] if n["t"] == 0 else clave
                a = atributos(n.get("a", ""), aes)
                if a:
                    nodos[n["h"]] = _Nodo(n["h"], n.get("p", ""), n["t"] == 0, str(a.get("n") or n["h"]),
                                          int(n.get("s") or 0), clave)
                    break
        if not nodos:
            raise LinkCaido("La clave no corresponde a la carpeta de MEGA")
        return nodos

    @staticmethod
    def _camino(nodos: dict, nodo: _Nodo) -> list[str]:
        """Los nombres de las carpetas que contienen al nodo, desde la raíz."""
        camino, vistos, padre = [], set(), nodo.padre
        while padre in nodos and padre not in vistos:
            vistos.add(padre)
            camino.append(nodos[padre].nombre)
            padre = nodos[padre].padre
        return camino[::-1]

    def revisar(self, url, s):
        link = analizar(url)
        if not link.carpeta:
            aes, _ = clave_de_archivo(de_base64(link.clave))
            info = self._api(s, {"a": "g", "p": link.ident, "ssl": 2})
            a = atributos(info.get("at", ""), aes)
            if not a:
                raise LinkCaido("La clave del link de MEGA no corresponde al archivo")
            return [Enlace(url, red.nombre_seguro(str(a.get("n", "")), link.ident), int(info.get("s") or 0),
                           estado="ok", plugin=self.nombre)]
        nodos = self._nodos(s, link)
        enlaces = []
        for nodo in nodos.values():
            if not nodo.es_archivo:
                continue
            if link.nodo:       # el link apunta a un archivo o a una subcarpeta de adentro
                ancestro, vistos = nodo.ident, set()
                while ancestro in nodos and ancestro != link.nodo and ancestro not in vistos:
                    vistos.add(ancestro)
                    ancestro = nodos[ancestro].padre
                if ancestro != link.nodo:
                    continue
            estable = f"https://mega.nz/folder/{link.ident}#{link.clave}/file/{nodo.ident}"
            enlaces.append(Enlace(estable, red.nombre_seguro(nodo.nombre, nodo.ident), nodo.tamanio, estado="ok",
                                  paquete=" - ".join(self._camino(nodos, nodo)), plugin=self.nombre))
            if len(enlaces) >= _comun.MAXIMO_ARCHIVOS:
                break
        if not enlaces:
            raise LinkCaido("La carpeta está vacía o el archivo ya no está")
        return enlaces

    def resolver(self, url, s):
        link = analizar(url)
        if link.carpeta:
            if not link.nodo:
                raise LinkCaido("Las carpetas se agregan desde el LinkGrabber, archivo por archivo")
            nodo = self._nodos(s, link).get(link.nodo)
            if not nodo or not nodo.es_archivo:
                raise LinkCaido("El archivo ya no está en la carpeta")
            aes, nonce = clave_de_archivo(nodo.clave)
            info = self._api(s, {"a": "g", "g": 1, "n": nodo.ident, "ssl": 2}, link.ident)
        else:
            aes, nonce = clave_de_archivo(de_base64(link.clave))
            info = self._api(s, {"a": "g", "g": 1, "p": link.ident, "ssl": 2})
        directo = info.get("g")
        if isinstance(directo, list):
            directo = directo[0] if directo else ""
        if not directo:
            if info.get("tl"):
                raise EsperarServidor("MEGA: se agotó la cuota de transferencia.", _comun.segundos_de(info["tl"], 3600))
            raise LinkCaido(f"MEGA: {_ERRORES.get(info.get('e'), 'no entrega el archivo')}")
        a = atributos(info.get("at", ""), aes)
        if not a:
            raise LinkCaido("La clave del link de MEGA no corresponde al archivo")
        return Directo(directo, red.nombre_seguro(str(a.get("n", "")), link.ident), int(info.get("s") or 0),
                       max_conexiones=4, descifrar=descifrador(aes, nonce))
