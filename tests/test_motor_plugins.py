"""El motor usando plugins: cabeceras y tope, descifrado, link que vence, protocolo propio y esperas."""
import json
import os
import time

import pytest

from test_motor_falso import DATOS, Ruta, entorno, esperar, hasta, igual  # noqa: F401

from tdl import motor, plugins
from tdl.plugins.base import Directo, EsperarServidor, LinkCaido, Plugin

CLAVE = 0x5A


def cifrar(datos: bytes, desde: int = 0) -> bytes:
    """XOR que depende de la posición: si se descifra desde el lugar equivocado, sale mal."""
    return bytes(b ^ ((desde + i) * 7 + CLAVE) % 256 for i, b in enumerate(datos))


class Falso(Plugin):
    nombre = "falso"

    def __init__(self, base: str, **directo):
        self.base, self.directo, self.llamadas = base, directo, 0

    def resolver(self, url, s):
        self.llamadas += 1
        return Directo(f"{self.base}/directo{self.llamadas}", **self.directo)


@pytest.fixture()
def con(entorno, monkeypatch):
    """Registra el plugin falso y agrega una descarga que lo usa."""
    gestor, base, srv = entorno

    def armar(plugin, rutas: dict | None = None):
        monkeypatch.setattr(plugins, "_plugins", [plugin])
        srv.rutas.update(rutas or {})
        return gestor.agregar("https://publico.example/f/abc", plugin=plugin.nombre)

    return gestor, base, srv, armar


def bien(d):
    assert d.estado == "lista", d.detalle
    assert igual(d.ruta)
    assert d.url == "https://publico.example/f/abc"
    assert not os.path.exists(d.ruta_parcial)


def test_cabeceras_nombre_y_tope(con):
    gestor, base, srv, armar = con
    ruta = Ruta(lento=0.002)
    p = Falso(base, nombre="del plugin?.bin", cabeceras={"Cookie": "k=1"}, max_conexiones=2)
    d = armar(p, {"/directo1": ruta})
    esperar(gestor, d)
    bien(d)
    assert d.nombre == "del plugin_.bin" and len(d.segmentos) == 2 and ruta.pico <= 2
    assert all(h.get("Cookie") == "k=1" for _, h in ruta.pedidos)
    with open(gestor.ruta_estado(), encoding="utf-8") as f:
        assert "directo1" not in f.read()           # el link directo no se guarda


@pytest.mark.parametrize("rangos", [True, False])
def test_descifra_y_reanuda(con, rangos):
    gestor, base, srv, armar = con
    ruta = Ruta(cuerpo=cifrar(DATOS), lento=0.01, rangos=rangos, anunciar_rangos=rangos)
    p = Falso(base, nombre="x.bin", descifrar=lambda desde: _descifrador(desde))
    d = armar(p, {"/directo1": ruta, "/directo2": ruta})
    hasta(gestor, lambda: d.bajado > 150_000)
    gestor.pausar(d)
    esperar(gestor, d, ("pausada",))
    ruta.lento = 0
    gestor.iniciar(d)
    esperar(gestor, d)
    bien(d)
    assert p.llamadas == 2                  # se vuelve a resolver al reanudar


def _descifrador(desde: int):
    posicion = [desde]

    def descifrar(bloque: bytes) -> bytes:
        salida = cifrar(bloque, posicion[0])
        posicion[0] += len(bloque)
        return salida

    return descifrar


@pytest.mark.parametrize("estado", [401, 403, 404, 410])
@pytest.mark.parametrize("rangos", [True, False])
def test_link_que_vence_a_mitad(con, estado, rangos):
    gestor, base, srv, armar = con

    def antes(h, n, rango):
        if n > 1:                    # anduvo el sondeo; después venció
            return (estado, {})

    viejo = Ruta(antes=antes, rangos=rangos, anunciar_rangos=rangos)
    nuevo = Ruta(rangos=rangos, anunciar_rangos=rangos)
    p = Falso(base)
    d = armar(p, {"/directo1": viejo, "/directo2": nuevo})
    esperar(gestor, d)
    bien(d)
    assert p.llamadas == 2


def test_vence_con_descarga_empezada_y_sigue_donde_estaba(con):
    gestor, base, srv, armar = con
    gestor.ajustes.segmentos = 1
    corte = 300_000

    def antes(h, n, rango):
        if n > 2:
            return (410, {})

    viejo = Ruta(antes=antes, cortar=lambda n, rango: corte if n == 2 else None)
    nuevo = Ruta()
    d = armar(Falso(base), {"/directo1": viejo, "/directo2": nuevo})
    esperar(gestor, d)
    bien(d)
    assert nuevo.pedidos[0][0][0] >= corte - 64 * 1024 > 0


def test_vencido_que_no_revive(con):
    gestor, base, srv, armar = con
    p = Falso(base)
    d = armar(p, {})                 # todos los directos dan 404
    esperar(gestor, d)
    assert d.estado == "error" and "404" in d.detalle and p.llamadas == 2


def test_link_caido_del_plugin(con):
    gestor, _, _, armar = con

    class Caido(Plugin):
        nombre = "caido"

        def resolver(self, url, s):
            raise LinkCaido("El archivo es privado")

    d = armar(Caido())
    esperar(gestor, d)
    assert d.estado == "error" and d.detalle == "El archivo es privado"


def test_plugin_que_falta(con):
    gestor, *_ = con
    d = gestor.agregar("https://publico.example/x", plugin="no-esta")
    esperar(gestor, d)
    assert d.estado == "error" and "no-esta" in d.detalle


class Propio(Plugin):
    nombre, propio = "propio", True

    def __init__(self):
        self.empezo_en = []

    def bajar(self, d, gestor, parar):
        ya = os.path.getsize(d.ruta_parcial) if os.path.isfile(d.ruta_parcial) else 0
        self.empezo_en.append(ya)
        d.tamanio = len(DATOS)
        with open(d.ruta_parcial, "ab") as f:
            for i in range(ya, len(DATOS), 32 * 1024):
                if parar.is_set():
                    return
                f.write(DATOS[i:i + 32 * 1024])
                d.bajado = f.tell()
                gestor.limitador.consumir(32 * 1024)
                time.sleep(0.01)


def test_protocolo_propio(con):
    gestor, _, _, armar = con
    p = Propio()
    d = armar(p)
    os.makedirs(d.carpeta, exist_ok=True)
    with open(os.path.join(d.carpeta, "abc"), "wb") as f:     # no se pisa lo que ya estaba
        f.write(b"otro")
    hasta(gestor, lambda: d.bajado > 200_000)
    gestor.pausar(d)
    esperar(gestor, d, ("pausada",))
    gestor.iniciar(d)
    esperar(gestor, d)
    bien(d)
    assert d.nombre == "abc (1)" and p.empezo_en[1] > 0


class Paciente(Falso):
    def __init__(self, base, segundos, veces=1):
        super().__init__(base)
        self.segundos, self.veces = segundos, veces

    def resolver(self, url, s):
        if self.llamadas < self.veces:
            self.llamadas += 1
            raise EsperarServidor("Límite de descargas", self.segundos)
        return super().resolver(url, s)


def test_espera_libera_el_lugar_y_vuelve_sola(con):
    gestor, base, srv, armar = con
    gestor.ajustes.simultaneas = 1
    srv.rutas["/otro.bin"] = Ruta()
    d = armar(Paciente(base, 1.5), {"/directo2": Ruta()})
    otra = gestor.agregar(f"{base}/otro.bin")
    esperar(gestor, d, ("espera", "error"))
    assert "Límite de descargas · sigue en" in d.detalle
    esperar(gestor, otra)
    assert otra.estado == "lista" and d.estado == "espera"      # usó el lugar libre
    esperar(gestor, d)
    bien(d)


def test_espera_se_pausa_e_inicia_a_mano_y_sobrevive(con):
    gestor, base, srv, armar = con
    d = armar(Paciente(base, 3600), {"/directo2": Ruta()})
    esperar(gestor, d, ("espera", "error"))
    gestor.pausar(d)
    assert d.estado == "pausada" and d.detalle == ""
    gestor.iniciar(d)
    esperar(gestor, d)
    bien(d)

    p = Paciente(base, 3600)
    d = armar(p, {})
    esperar(gestor, d, ("espera", "error"))
    gestor.cerrar()
    with open(gestor.ruta_estado(), encoding="utf-8") as f:
        assert json.load(f)["descargas"][-1]["estado"] == "espera"
    otro = motor.Gestor(gestor.ajustes)
    d2 = otro.buscar(d.id)
    otro.tick()
    assert d2.estado == "espera" and "sigue en" in d2.detalle and p.llamadas == 1
    srv.rutas["/directo2"] = Ruta()
    d2.espera_hasta = time.time() - 1          # pasó la hora
    esperar(otro, d2)
    assert d2.estado == "lista" and igual(d2.ruta)
