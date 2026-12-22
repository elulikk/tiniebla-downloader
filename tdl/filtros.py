"""
Tiniebla Downloader - Filtros de la lista
=========================================
Qué descargas se ven según el estado, el tipo y la etiqueta, y cuántas hay de cada uno. «» es «todas».
"""
from tdl.motor import BAJANDO, COLA, ERROR, ESPERA, EXTRAYENDO, LISTA, PAUSADA

SEMBRANDO = "sembrando"
SIN_ETIQUETA = "\0sin"
ESTADOS = (("", "Todas"), (BAJANDO, "Bajando"), (COLA, "En cola"), (PAUSADA, "Pausadas"), (ESPERA, "Esperando"),
           (EXTRAYENDO, "Extrayendo"), (LISTA, "Terminadas"), (SEMBRANDO, "Sembrando"), (ERROR, "Con error"))
TIPOS = (("", "Todos"), ("http", "Archivos"), ("video", "Videos"), ("torrent", "Torrents"))


def cumple_estado(d, estado: str) -> bool:
    if not estado:
        return True
    if estado == SEMBRANDO:
        return d.estado == LISTA and bool(d.opciones.get("sembrar"))
    return d.estado == estado


def cumple_etiqueta(d, etiqueta: str) -> bool:
    if not etiqueta:
        return True
    return not d.etiquetas if etiqueta == SIN_ETIQUETA else etiqueta in d.etiquetas


def cumple(d, estado: str = "", tipo: str = "", etiqueta: str = "") -> bool:
    return cumple_estado(d, estado) and tipo in ("", d.tipo) and cumple_etiqueta(d, etiqueta)


def etiquetas_en_uso(descargas) -> list[str]:
    return sorted({e for d in descargas for e in d.etiquetas}, key=str.lower)


def contar(descargas) -> dict:
    """{"estado": {clave: n}, "tipo": {...}, "etiqueta": {...}}, con todas las claves aunque den cero."""
    descargas = list(descargas)
    etiquetas = ["", SIN_ETIQUETA, *etiquetas_en_uso(descargas)]
    return {"estado": {e: sum(cumple_estado(d, e) for d in descargas) for e, _ in ESTADOS},
            "tipo": {t: sum(t in ("", d.tipo) for d in descargas) for t, _ in TIPOS},
            "etiqueta": {e: sum(cumple_etiqueta(d, e) for d in descargas) for e in etiquetas}}
