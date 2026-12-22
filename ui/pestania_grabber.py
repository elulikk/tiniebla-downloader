"""
Tiniebla Downloader - Pestaña LinkGrabber
=========================================
Pegás texto (o copiás links con el vigía del portapapeles prendido) y acá aparecen los links revisados:
nombre, tamaño, si es video, si está caído. Elegís cuáles y los mandás a la lista de descargas.
"""
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QPlainTextEdit, QPushButton, QSplitter, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
                               QWidget)

from tdl import formato, linkgrabber
from tdl.linkgrabber import Enlace
from ui import tema

C_NOMBRE, C_TAMANIO, C_TIPO, C_ESTADO, C_URL = range(5)


class _Puente(QObject):
    """Lleva los resultados de los hilos de revisión al hilo de la interfaz."""
    listo = Signal(str, object)    # url original, [Enlace]


class PestaniaGrabber(QWidget):
    pedido = Signal(object, str, bool)   # [Enlace], paquete, empezar ya
    cantidad_cambio = Signal(int)

    def __init__(self, ajustes, parent=None):
        super().__init__(parent)
        self.ajustes = ajustes
        self._vistos: set[str] = set()
        self._pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="tdl-grabber")
        self._puente = _Puente()
        self._puente.listo.connect(self._llego)
        self._items_por_url: dict[str, QTreeWidgetItem] = {}

        self.texto = QPlainTextEdit()
        self.texto.setPlaceholderText("Pegá acá links o cualquier texto que los tenga (un mail, una página, una lista)…")
        self.texto.setMaximumHeight(120)
        buscar = QPushButton("Buscar links")
        buscar.setProperty("variant", "primary")
        buscar.clicked.connect(self._buscar_en_texto)
        self.vigia = QCheckBox("Vigilar el portapapeles")
        self.vigia.setToolTip("Si copiás un link en cualquier programa, aparece acá solo.")
        self.vigia.setChecked(ajustes.vigilar_portapapeles)
        self.vigia.toggled.connect(self._cambio_vigia)
        arriba_botones = QHBoxLayout()
        arriba_botones.addWidget(buscar)
        arriba_botones.addWidget(self.vigia)
        arriba_botones.addStretch()

        arriba = QWidget()
        la = QVBoxLayout(arriba)
        la.setContentsMargins(0, 0, 0, 0)
        la.addWidget(self.texto)
        la.addLayout(arriba_botones)

        self.arbol = QTreeWidget()
        self.arbol.setHeaderLabels(["Nombre", "Tamaño", "Tipo", "Estado", "Link"])
        self.arbol.setRootIsDecorated(False)
        self.arbol.setAlternatingRowColors(True)
        self.arbol.setSelectionMode(QAbstractItemView.ExtendedSelection)
        cab = self.arbol.header()
        cab.setSectionResizeMode(C_NOMBRE, QHeaderView.Stretch)
        for c, ancho in ((C_TAMANIO, 90), (C_TIPO, 70), (C_ESTADO, 230), (C_URL, 260)):
            cab.setSectionResizeMode(c, QHeaderView.Interactive)
            cab.resizeSection(c, ancho)

        self.paquete = QLineEdit()
        self.paquete.setPlaceholderText("Paquete (subcarpeta, opcional)")
        self.paquete.setMaximumWidth(260)
        agregar = QPushButton("Agregar y empezar")
        agregar.setProperty("variant", "success")
        agregar.clicked.connect(lambda: self._mandar(True))
        en_pausa = QPushButton("Agregar en pausa")
        en_pausa.clicked.connect(lambda: self._mandar(False))
        marcar = QPushButton("Marcar todo")
        marcar.clicked.connect(lambda: self._marcar_todo(True))
        caidos = QPushButton("Quitar caídos")
        caidos.clicked.connect(self._quitar_caidos)
        vaciar = QPushButton("Vaciar")
        vaciar.clicked.connect(self.vaciar)
        self.resumen = QLabel("")
        self.resumen.setObjectName("rotulo")
        abajo = QHBoxLayout()
        abajo.addWidget(self.paquete)
        abajo.addWidget(agregar)
        abajo.addWidget(en_pausa)
        abajo.addSpacing(12)
        abajo.addWidget(marcar)
        abajo.addWidget(caidos)
        abajo.addWidget(vaciar)
        abajo.addStretch()
        abajo.addWidget(self.resumen)

        abajo_w = QWidget()
        lb = QVBoxLayout(abajo_w)
        lb.setContentsMargins(0, 0, 0, 0)
        lb.addWidget(self.arbol)
        lb.addLayout(abajo)

        divisor = QSplitter(Qt.Vertical)
        divisor.addWidget(arriba)
        divisor.addWidget(abajo_w)
        divisor.setStretchFactor(1, 1)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.addWidget(divisor)

    # ─── Entrada de links ─────────────────────────────────────────────────────

    def _cambio_vigia(self, prendido: bool):
        self.ajustes.vigilar_portapapeles = prendido
        self.ajustes.guardar()

    def _buscar_en_texto(self):
        n = self.agregar_texto(self.texto.toPlainText())
        if n:
            self.texto.clear()
        self.resumen.setText(f"{n} links nuevos" if n else "No encontré links nuevos en el texto")

    def agregar_texto(self, texto: str) -> int:
        """Busca links en `texto` y revisa los que no estaban. Devuelve cuántos agregó."""
        nuevos = [u for u in linkgrabber.extraer_links(texto) if u not in self._vistos]
        for url in nuevos:
            self._vistos.add(url)
            item = QTreeWidgetItem([linkgrabber.red.nombre_desde_url(url) or url, "", "", "Revisando…", url])
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(C_NOMBRE, Qt.Unchecked)
            item.setForeground(C_ESTADO, QBrush(QColor(tema.APAGADO)))
            self.arbol.addTopLevelItem(item)
            self._items_por_url[url] = item
            self._pool.submit(self._revisar, url)
        self._contar()
        return len(nuevos)

    def _revisar(self, url: str):
        self._puente.listo.emit(url, linkgrabber.revisar(url))

    def _llego(self, url: str, enlaces: list):
        item = self._items_por_url.pop(url, None)
        if item is None:      # lo vaciaron mientras se revisaba
            return
        indice = self.arbol.indexOfTopLevelItem(item)
        self.arbol.takeTopLevelItem(indice)
        for i, e in enumerate(enlaces):
            if i > 0 and e.url in self._vistos:
                continue
            self._vistos.add(e.url)
            self.arbol.insertTopLevelItem(indice + i, self._item(e))
        self._contar()

    def _item(self, e: Enlace) -> QTreeWidgetItem:
        estado = {"ok": "En línea", "caido": "Caído"}.get(e.estado, e.estado)
        if e.detalle:
            estado = f"{estado} · {e.detalle}"
        item = QTreeWidgetItem([e.nombre or e.url, formato.tamanio(e.tamanio) if e.tamanio else "",
                                "Video" if e.tipo == "video" else "Archivo", estado, e.url])
        item.setData(C_NOMBRE, Qt.UserRole, e)
        item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
        item.setCheckState(C_NOMBRE, Qt.Checked if e.estado == "ok" else Qt.Unchecked)
        item.setToolTip(C_NOMBRE, e.url)
        item.setForeground(C_ESTADO, QBrush(QColor(tema.VERDE if e.estado == "ok" else tema.ROJO)))
        for c in (C_TAMANIO, C_TIPO, C_URL):
            item.setForeground(c, QBrush(QColor(tema.APAGADO)))
        return item

    # ─── Salida ───────────────────────────────────────────────────────────────

    def _items(self):
        return [self.arbol.topLevelItem(i) for i in range(self.arbol.topLevelItemCount())]

    def _mandar(self, empezar: bool):
        elegidos = [it for it in self._items()
                    if it.checkState(C_NOMBRE) == Qt.Checked and it.data(C_NOMBRE, Qt.UserRole) is not None]
        if not elegidos:
            self.resumen.setText("Marcá al menos un link revisado")
            return
        enlaces = [it.data(C_NOMBRE, Qt.UserRole) for it in elegidos]
        self.pedido.emit(enlaces, self.paquete.text().strip(), empezar)
        for it in elegidos:
            self.arbol.takeTopLevelItem(self.arbol.indexOfTopLevelItem(it))
        self.resumen.setText(f"{len(enlaces)} enviados a Descargas")
        self._contar()

    def _marcar_todo(self, marcado: bool):
        for it in self._items():
            if it.data(C_NOMBRE, Qt.UserRole) is not None:
                it.setCheckState(C_NOMBRE, Qt.Checked if marcado else Qt.Unchecked)

    def _quitar_caidos(self):
        for it in self._items():
            e = it.data(C_NOMBRE, Qt.UserRole)
            if e is not None and e.estado == "caido":
                self.arbol.takeTopLevelItem(self.arbol.indexOfTopLevelItem(it))
        self._contar()

    def vaciar(self):
        self.arbol.clear()
        self._items_por_url.clear()
        self._vistos.clear()
        self._contar()

    def _contar(self):
        self.cantidad_cambio.emit(self.arbol.topLevelItemCount())

    def cerrar(self):
        self._pool.shutdown(wait=False, cancel_futures=True)
