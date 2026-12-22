"""
Tiniebla Downloader - Panel inferior: los datos de la descarga elegida
======================================================================
General, Archivos y (si es torrent) Pares. Solo se refresca la solapa a la vista, y las filas se actualizan en
el lugar para no perder la selección ni el desplazamiento.
"""
import os
import time

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QGridLayout, QHBoxLayout, QLabel, QPushButton,
                               QScrollArea, QStackedWidget, QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from tdl import formato, red, torrents, vista_previa
from tdl.motor import BAJANDO, NOMBRES_ESTADO, PRIORIDADES
from ui.columnas import Columnas
from ui.tabla_descargas import detalles, estado_visible, tipo_visible

MAXIMO_ARCHIVOS = 500
_CAMPOS = (("Estado", "Progreso", "Tamaño", "Bajado", "Velocidad", "Restante"),
           ("Tipo", "Detalles", "Prioridad", "Límite", "Etiquetas", "Paquete"),
           ("Agregada", "Carpeta", "Extraída en", "Link"))


def lista(columnas: list[str], clave: str, anchos: dict[int, int], nombre: int = 0) -> QTreeWidget:
    t = QTreeWidget()
    t.setHeaderLabels(columnas)
    t.setRootIsDecorated(False)
    t.setUniformRowHeights(True)
    t.setAlternatingRowColors(True)
    t.setSelectionMode(QAbstractItemView.SingleSelection)
    Columnas(t, clave, anchos, nombre, minimo=150)
    return t


def llenar(t: QTreeWidget, filas: list[list[str]]) -> None:
    """Cambia solo el texto que cambió; agrega o saca filas por el final."""
    for n, textos in enumerate(filas):
        if n >= t.topLevelItemCount():
            t.addTopLevelItem(QTreeWidgetItem(textos))
            continue
        item = t.topLevelItem(n)
        for c, texto in enumerate(textos):
            if item.text(c) != texto:
                item.setText(c, texto)
    while t.topLevelItemCount() > len(filas):
        t.takeTopLevelItem(t.topLevelItemCount() - 1)


def filas_de_pares(d) -> list[list[str]]:
    return [[p["ip"], p["cliente"], f"{p['progreso'] * 100:.0f}%",
             formato.velocidad(p["bajada"]) if p["bajada"] else "",
             formato.velocidad(p["subida"]) if p["subida"] else ""] for p in torrents.pares(d)]


def datos_generales(d) -> dict[str, str]:
    bajando = d.estado == BAJANDO
    estado = estado_visible(d)
    estado = "Sembrando" if estado == "sembrando" else NOMBRES_ESTADO.get(estado, estado)
    return {
        "Estado": f"{estado} · {d.detalle}" if d.detalle else estado,
        "Progreso": f"{d.fraccion * 100:.1f}%",
        "Tamaño": formato.tamanio(d.tamanio),
        "Bajado": formato.tamanio(d.bajado),
        "Velocidad": formato.velocidad(d.velocidad) if bajando else "",
        "Restante": formato.tiempo((d.tamanio - d.bajado) / d.velocidad)
        if bajando and d.tamanio and d.velocidad > 1 else "",
        "Tipo": tipo_visible(d), "Detalles": detalles(d), "Prioridad": PRIORIDADES.get(d.prioridad, ""),
        "Límite": f"{d.limite_kbs} KB/s" if d.limite_kbs else "Sin límite propio",
        "Etiquetas": ", ".join(d.etiquetas), "Paquete": d.paquete,
        "Agregada": time.strftime("%d/%m/%Y %H:%M", time.localtime(d.agregada)),
        "Carpeta": d.carpeta, "Extraída en": d.extraida_en, "Link": red.ocultar_clave(d.url)[:400]}


class PanelDetalles(QStackedWidget):
    vista_cambio = Signal(bool)         # se abrió o se soltó algo en el reproductor
    pidio_vista = Signal()

    def __init__(self, ajustes, parent=None):
        super().__init__(parent)
        self.ajustes = ajustes
        self.reproductor = None         # se crea con la primera vista previa: QtMultimedia tarda en cargar
        self.setObjectName("panelDetalles")
        self.descarga = None
        self._archivos_de = None
        vacio = QLabel("Elegí una descarga para ver sus datos.")
        vacio.setAlignment(Qt.AlignCenter)
        vacio.setObjectName("rotulo")
        self.addWidget(vacio)

        self.solapas = QTabWidget()
        self.solapas.setObjectName("solapasDetalle")
        self.addWidget(self.solapas)

        general = QWidget()
        g = QVBoxLayout(general)
        g.setContentsMargins(12, 8, 12, 8)
        g.setSpacing(6)
        self.nombre = QLabel()
        self.nombre.setStyleSheet("font-weight:bold;font-size:10.5pt")
        self.nombre.setTextFormat(Qt.PlainText)
        self.nombre.setWordWrap(True)
        g.addWidget(self.nombre)
        columnas = QHBoxLayout()
        columnas.setSpacing(24)
        g.addLayout(columnas)
        g.addStretch()
        self.valores: dict[str, QLabel] = {}
        # Cada columna con su grilla: un texto de varios renglones no separa los de al lado
        for columna, peso in zip(_CAMPOS, (3, 3, 5)):
            grilla = QGridLayout()
            grilla.setHorizontalSpacing(8)
            grilla.setVerticalSpacing(3)
            for f, campo in enumerate(columna):
                rotulo = QLabel(campo)
                rotulo.setObjectName("rotulo")
                valor = QLabel()
                valor.setTextFormat(Qt.PlainText)
                valor.setTextInteractionFlags(Qt.TextSelectableByMouse)
                valor.setWordWrap(True)
                valor.setMinimumWidth(10)       # un link largo no tiene que ensanchar la ventana
                grilla.addWidget(rotulo, f, 0, Qt.AlignRight | Qt.AlignTop)
                grilla.addWidget(valor, f, 1, Qt.AlignTop)
                self.valores[campo] = valor
            grilla.setColumnStretch(1, 1)
            grilla.setRowStretch(len(columna), 1)
            columnas.addLayout(grilla, peso)
        rollo = QScrollArea()
        rollo.setWidgetResizable(True)
        rollo.setFrameShape(QScrollArea.NoFrame)
        rollo.setWidget(general)

        self.archivos = lista(["Archivo", "Tamaño", "Bajado"], "detalle_archivos", {1: 110, 2: 90})
        self.pares = lista(["Dirección", "Programa", "Tiene", "Nos baja a", "Le subimos a"], "detalle_pares",
                           {0: 160, 2: 80, 3: 110, 4: 120}, nombre=1)
        self.solapas.addTab(rollo, "General")
        self.solapas.addTab(self.archivos, "Archivos")
        self.solapas.addTab(self.pares, "Pares")
        self.zona_reproductor = QStackedWidget()
        invitacion = QWidget()
        li = QVBoxLayout(invitacion)
        self.texto_vista = QLabel()
        self.texto_vista.setObjectName("rotulo")
        self.texto_vista.setAlignment(Qt.AlignCenter)
        self.boton_vista = QPushButton("Vista previa")
        self.boton_vista.clicked.connect(lambda _=False: self.pidio_vista.emit())
        li.addStretch()
        li.addWidget(self.texto_vista)
        li.addWidget(self.boton_vista, 0, Qt.AlignHCenter)
        li.addStretch()
        self.hogar = QWidget()
        QVBoxLayout(self.hogar).setContentsMargins(0, 0, 0, 0)
        self.zona_reproductor.addWidget(invitacion)
        self.zona_reproductor.addWidget(self.hogar)
        self.solapas.addTab(self.zona_reproductor, "Reproductor")
        self.solapas.currentChanged.connect(lambda _i: self.refrescar())

    def mostrar_descarga(self, d) -> None:
        if d is not self.descarga:
            if self.reproductor is not None and self.reproductor.d is not d:
                self.soltar_vista()
            self.descarga, self._archivos_de = d, None
            self.archivos.clear()
            self.pares.clear()
            es_torrent = d is not None and d.tipo == "torrent"
            self.solapas.setTabVisible(2, es_torrent)
            self.setCurrentIndex(0 if d is None else 1)
        self.refrescar()

    def abrir_vista(self, d) -> None:
        if self.reproductor is None:
            from ui.vista_previa import Reproductor      # carga QtMultimedia recién acá
            self.reproductor = Reproductor(self.ajustes, self.hogar)
            self.hogar.layout().addWidget(self.reproductor)
            self.reproductor.suelto.connect(self._vista_suelta)
        self.mostrar_descarga(d)
        self.solapas.setCurrentWidget(self.zona_reproductor)
        self.zona_reproductor.setCurrentWidget(self.hogar)
        self.vista_cambio.emit(True)
        self.reproductor.abrir(d)
        self.reproductor.setFocus()

    def viendo(self):
        """La descarga abierta en el reproductor, o None."""
        return self.reproductor.d if self.reproductor is not None else None

    def soltar_vista(self, final: bool = False) -> None:
        if self.reproductor is not None:
            self.reproductor.soltar(final)

    def _vista_suelta(self) -> None:
        self.zona_reproductor.setCurrentIndex(0)
        self.vista_cambio.emit(False)

    def refrescar(self) -> None:
        if self.reproductor is not None:
            self.reproductor.actualizar()
        d = self.descarga
        if d is None or not self.isVisible():
            return
        solapa = self.solapas.currentIndex()
        if solapa == 0:
            self._poner(self.nombre, d.nombre or red.ocultar_clave(d.url))
            for campo, texto in datos_generales(d).items():
                self._poner(self.valores[campo], texto or "—")
        elif solapa == 1:
            self._refrescar_archivos(d)
        elif self.solapas.currentWidget() is self.pares and d.tipo == "torrent":
            llenar(self.pares, filas_de_pares(d))
        elif self.solapas.currentWidget() is self.zona_reproductor:
            puede = vista_previa.se_puede(d) and not d.moviendo
            self.boton_vista.setVisible(puede)
            self._poner(self.texto_vista, "Para verlo acá:" if puede else
                        "No hay nada para ver: no es un video, audio ni imagen, o todavía no bajó nada.")

    @staticmethod
    def _poner(etiqueta: QLabel, texto: str) -> None:
        if etiqueta.text() != texto:
            etiqueta.setText(texto)

    def _refrescar_archivos(self, d) -> None:
        if d.tipo == "torrent":
            llenar(self.archivos, [[os.path.relpath(r, d.carpeta), formato.tamanio(t),
                                    f"{(h / t * 100 if t else 100):.0f}%"] for r, t, h in torrents.archivos(d)])
            return
        # Recorrer una carpeta en cada tick sería caro: se hace al elegir y cuando cambia el estado
        clave = (d.id, d.estado, d.carpeta, d.nombre, d.extraida_en)
        if clave == self._archivos_de:
            return
        self._archivos_de = clave
        llenar(self.archivos, self._en_disco(d))

    @staticmethod
    def _en_disco(d) -> list[list[str]]:
        filas = []

        def sumar(ruta: str, texto: str, bajado: str = "100%"):
            try:
                filas.append([texto, formato.tamanio(os.path.getsize(ruta)), bajado])
            except OSError:
                pass
        if d.estado == "lista":
            if d.nombre and os.path.isfile(d.ruta):
                sumar(d.ruta, d.nombre)
            if d.extraida_en and os.path.isdir(d.extraida_en):
                for base, _carpetas, archivos in os.walk(d.extraida_en):
                    for a in archivos:
                        if len(filas) < MAXIMO_ARCHIVOS:
                            sumar(os.path.join(base, a), os.path.relpath(os.path.join(base, a), d.carpeta))
        elif d.nombre:
            filas.append([d.nombre, formato.tamanio(d.tamanio), f"{d.fraccion * 100:.0f}%"])
        return filas or [["Todavía no hay archivos en el disco" if d.estado != "lista" else
                          "No encontré los archivos en la carpeta", "", ""]]
