"""El motor contra servidores difíciles (servidor local de test_motor_falso.py)."""
import collections
import gzip
import os
import time
from email.utils import formatdate

import pytest
import requests

from test_motor_falso import DATOS, Ruta, basica, entorno, esperar, hasta, igual  # noqa: F401

from tdl import motor, red


def bajar(entorno, ruta: Ruta, nombre: str = "a.bin"):
    gestor, base, srv = entorno
    srv.rutas["/" + nombre] = ruta
    d = gestor.agregar(f"{base}/{nombre}")
    esperar(gestor, d)
    return d


def bien(d, datos=DATOS):
    assert d.estado == "lista", d.detalle
    assert igual(d.ruta, datos)
    assert not os.path.exists(d.ruta_parcial)


@pytest.mark.parametrize("estado", [429, 503])
def test_limite_de_conexiones_baja_hasta_una(entorno, estado):
    ruta = Ruta(maximo_a_la_vez=1, estado_exceso=estado, lento=0.002)
    bien(bajar(entorno, ruta))
    assert ruta.pico == 1


def test_403_en_conexiones_paralelas(entorno):
    ruta = Ruta(maximo_a_la_vez=2, estado_exceso=403, lento=0.002)
    bien(bajar(entorno, ruta))


def test_corte_en_algunos_segmentos(entorno):
    # Todo segmento que no sea el primero se corta sin dar ni un byte mientras sea el primer intento
    vistos = collections.Counter()

    def cortar(n, rango):
        vistos[rango] += 1
        return 0 if rango and rango[0] > 0 and vistos[rango] == 1 else None

    bien(bajar(entorno, Ruta(cortar=cortar)))


def test_cortes_a_mitad(entorno):
    bien(bajar(entorno, Ruta(cortar=lambda n, rango: 50_000 if 1 < n < 9 else None)))


@pytest.mark.parametrize("estado", [200, 403, 416])
def test_dice_aceptar_rangos_y_no(entorno, estado):
    def antes(h, n, rango):
        if rango and n > 1:       # el sondeo (bytes=0-) anda, los pedazos no
            return (estado, {}, DATOS if estado == 200 else b"")

    d = bajar(entorno, Ruta(antes=antes))
    bien(d)
    assert not d.segmentos


@pytest.mark.parametrize("estado", [403, 416])
def test_rechaza_hasta_el_sondeo_con_rango(entorno, estado):
    d = bajar(entorno, Ruta(antes=lambda h, n, rango: (estado, {}) if rango else None))
    bien(d)
    assert not d.acepta_rangos


def test_content_range_corrido(entorno):
    def antes(h, n, rango):
        if rango and rango[0] > 0:     # devuelve siempre desde el principio
            return (206, {"Content-Range": f"bytes 0-{len(DATOS) - 1}/{len(DATOS)}"}, DATOS)

    bien(bajar(entorno, Ruta(antes=antes)))


@pytest.mark.parametrize("retry", ["0", "fecha"])
def test_retry_after_corto(entorno, retry):
    valor = formatdate(time.time() - 5, usegmt=True) if retry == "fecha" else retry
    ruta = Ruta(antes=lambda h, n, rango: (429, {"Retry-After": valor}) if n < 3 else None)
    bien(bajar(entorno, ruta))


def test_retry_after_largo_queda_esperando(entorno):
    gestor, base, srv = entorno
    srv.rutas["/a.bin"] = Ruta(antes=lambda h, n, rango: (503, {"Retry-After": "600"}))
    d = gestor.agregar(f"{base}/a.bin")
    esperar(gestor, d, ("espera", "error"))
    assert d.estado == "espera" and "ocupado" in d.detalle and "sigue en" in d.detalle
    assert 590 < d.espera_hasta - time.time() <= 600
    assert motor.NOMBRES_ESTADO[d.estado] == "Esperando"


def test_retry_after_como_fecha():
    r = requests.Response()
    r.headers["Retry-After"] = formatdate(time.time() + 120, usegmt=True)
    assert 110 < red.segundos_de_espera(r) <= 121
    r.headers["Retry-After"] = "cualquier cosa"
    assert red.segundos_de_espera(r) is None


def test_5xx_pasajero(entorno):
    bien(bajar(entorno, Ruta(antes=lambda h, n, rango: (500, {}) if n in (1, 3, 4) else None)))


def test_5xx_permanente(entorno):
    d = bajar(entorno, Ruta(antes=lambda h, n, rango: (502, {})))
    assert d.estado == "error" and "502" in d.detalle and "reintentos" in d.detalle


@pytest.mark.parametrize("campo", ["ETag", "Last-Modified", "tamaño"])
def test_no_reanuda_sobre_otro_archivo(entorno, campo):
    gestor, base, srv = entorno
    viejo = {"ETag": '"v1"', "Last-Modified": "Mon, 01 Jan 2024 00:00:00 GMT"}.get(campo)
    ruta = srv.rutas["/a.bin"] = Ruta(lento=0.01, cabeceras={campo: viejo} if viejo else {})
    d = gestor.agregar(f"{base}/a.bin")
    hasta(gestor, lambda: d.bajado > 100_000)
    gestor.pausar(d)
    esperar(gestor, d, ("pausada",))
    nuevo = os.urandom(len(DATOS) + (999 if campo == "tamaño" else 0))
    ruta.cuerpo, ruta.lento = nuevo, 0
    if viejo:
        ruta.cabeceras = {campo: '"v2"' if campo == "ETag" else "Tue, 02 Jan 2024 00:00:00 GMT"}
    gestor.iniciar(d)
    esperar(gestor, d)
    bien(d, nuevo)
    assert "cambió" in d.detalle


def test_mismo_archivo_reanuda(entorno):
    gestor, base, srv = entorno
    ruta = srv.rutas["/a.bin"] = Ruta(lento=0.01, cabeceras={"ETag": '"v1"'})
    d = gestor.agregar(f"{base}/a.bin")
    hasta(gestor, lambda: d.bajado > 200_000)
    gestor.cerrar()
    ruta.lento = 0
    del ruta.pedidos[:]
    otro = motor.Gestor(gestor.ajustes)
    d2 = otro.buscar(d.id)
    assert d2.firma == {"etag": '"v1"'}
    esperar(otro, d2)
    bien(d2)
    assert any(rango and rango[0] not in (0, *(s[0] for s in d2.segmentos)) for rango, _ in ruta.pedidos)


def test_html_en_lugar_del_archivo(entorno):
    d = bajar(entorno, Ruta(cuerpo=b"<html>Inicie sesion</html>", tipo="text/html; charset=utf-8"))
    assert d.estado == "error" and "página web" in d.detalle
    assert not os.path.exists(d.ruta) if d.nombre else True


def test_html_a_mitad_de_camino(entorno):
    login = b"<html>Inicie sesion</html>"

    def antes(h, n, rango):
        if n > 1:
            return (200, {"Content-Type": "text/html"}, login)

    d = bajar(entorno, Ruta(antes=antes))
    assert d.estado == "error" and "página web" in d.detalle


def test_una_pagina_pedida_como_pagina_se_baja(entorno):
    pagina = b"<html>hola</html>"
    bien(bajar(entorno, Ruta(cuerpo=pagina, tipo="text/html"), "hoja.html"), pagina)


def test_gzip_aunque_se_pidio_sin_comprimir(entorno):
    original = b"tiniebla " * 200_000
    comprimido = gzip.compress(original)

    def antes(h, n, rango):
        return (200, {"Content-Encoding": "gzip", "Accept-Ranges": "bytes"}, comprimido)

    d = bajar(entorno, Ruta(antes=antes), "texto.txt")
    bien(d, original)
    assert d.tamanio == len(original)


def test_403_sin_referer(entorno):
    def antes(h, n, rango):
        if not h.headers.get("Referer"):
            return (403, {})

    ruta = Ruta(antes=antes)
    d = bajar(entorno, ruta)
    bien(d)
    assert ruta.pedidos[1][1]["Referer"] == d.url.rsplit("/", 1)[0] + "/"
    assert len([1 for _, h in ruta.pedidos if "Referer" not in h]) == 1     # se prueba una sola vez


def _con_clave(entorno, clave_correcta: str):
    gestor, base, srv = entorno

    def antes(h, n, rango):
        if h.headers.get("Authorization") != basica("ana", clave_correcta):
            return (401, {})

    srv.rutas["/a.bin"] = Ruta(antes=antes)
    d = gestor.agregar(base.replace("://", "://ana:s3creta@") + "/a.bin")
    esperar(gestor, d)
    return d


def test_usuario_y_clave_en_el_link(entorno):
    bien(_con_clave(entorno, "s3creta"))


def test_clave_mala_no_se_muestra(entorno):
    d = _con_clave(entorno, "otra")
    assert d.estado == "error" and "401" in d.detalle and "s3creta" not in d.detalle


def test_ocultar_clave():
    assert red.ocultar_clave("falló https://ana:cl@ve@sitio.com/x") == "falló https://ana:***@sitio.com/x"
    assert red.ocultar_clave("https://sitio.com/a@b") == "https://sitio.com/a@b"
    assert red.sitio("https://ana:clave@sitio.com:8443/x/y") == "https://sitio.com:8443/"


def test_sin_internet(entorno):
    gestor, _, _ = entorno
    d = gestor.agregar("http://no-existe.invalid/a.bin")
    esperar(gestor, d)
    assert d.estado == "error" and ("internet" in d.detalle or "servidor" in d.detalle), d.detalle


def test_certificado_invalido():
    e = requests.exceptions.SSLError("[SSL: CERTIFICATE_VERIFY_FAILED] self-signed certificate")
    assert "certificado" in red.texto_error(e)
    assert not red.se_puede_reintentar(e)


def test_sin_espacio(entorno, monkeypatch):
    uso = collections.namedtuple("uso", "total used free")
    monkeypatch.setattr(motor.shutil, "disk_usage", lambda carpeta: uso(10, 0, 10))
    d = bajar(entorno, Ruta())
    assert d.estado == "error" and "espacio" in d.detalle
    assert not os.path.exists(d.ruta_parcial)


def test_disco_lleno_al_escribir():
    assert red.texto_error(OSError(28, "No space left on device")) == "No hay espacio en el disco."


def test_estado_de_la_v010(entorno):
    import json
    gestor, base, srv = entorno
    srv.rutas["/a.bin"] = Ruta()
    os.makedirs(gestor.ajustes.carpeta_descargas)
    mitad = len(DATOS) // 2
    with open(os.path.join(gestor.ajustes.carpeta_descargas, "a.bin.tdpart"), "wb") as f:
        f.write(DATOS[:mitad] + bytes(len(DATOS) - mitad))
    viejo = {"url": f"{base}/a.bin", "carpeta": gestor.ajustes.carpeta_descargas, "nombre": "a.bin",
             "estado": "bajando", "tamanio": len(DATOS), "bajado": mitad, "acepta_rangos": True,
             "segmentos": [[0, len(DATOS) - 1, mitad]], "id": "viejo0000001"}
    with open(gestor.ruta_estado(), "w", encoding="utf-8") as f:
        json.dump({"descargas": [viejo]}, f)
    nuevo = motor.Gestor(gestor.ajustes)
    d = nuevo.buscar("viejo0000001")
    esperar(nuevo, d)
    bien(d)
    assert srv.rutas["/a.bin"].pedidos[-1][0][0] == mitad
