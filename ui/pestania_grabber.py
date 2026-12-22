"""
Tiniebla Downloader - Pestaña LinkGrabber
=========================================
Pegás texto (o copiás links con el vigía del portapapeles prendido) y acá aparecen los links revisados:
nombre, tamaño, si es video, si está caído. Elegís cuáles y los mandás a la lista de descargas.
"""
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QIcon
from PySide6.QtWidgets import (QAbstractItemView, QHBoxLayout, QLabel, QLineEdit,
                               QPlainTextEdit, QPushButton, QSplitter, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
                               QWidget)

from tdl import favicon, formato, linkgrabber, red, videos
from tdl.linkgrabber import Enlace
from ui import iconos, tema
from ui.columnas import Columnas
from ui.elegir import DialogoArchivos, DialogoFormato
from ui.tabla_descargas import NOMBRES_TIPO

C_NOMBRE, C_TIPO, C_FORMATO, C_TAMANIO, C_ESTADO, C_URL = range(6)


class _Puente(QObject):
    """Lleva los resultados de los hilos de revisión al hilo de la interfaz."""
    listo = Signal(str, object)    # url original, [Enlace]


class PestaniaGrabber(QWidget):
    pedido = Signal(object, str, bool)   # [Enlace], paquete, empezar ya
    cantidad_cambio = Signal(int)

    def __init__(self, ajustes, favicones, parent=None):
        super().__init__(parent)
        self.favicones = favicones
        favicones.llego.connect(self._llego_favicon)
        self.ajustes = ajustes
        self._vistos: set[str] = set()
        self._pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="tdl-grabber")
        self._puente = _Puente()
        self._puente.listo.connect(self._llego)
        self._items_por_url: dict[str, QTreeWidgetItem] = {}

        self.texto = QPlainTextEdit()
        self.texto.setObjectName("entradaLinks")
        self.texto.setPlaceholderText("Pegá acá links o cualquier texto que los tenga (un mail, una página, una lista)…")
        self.texto.setMaximumHeight(120)

        arriba = QWidget()
        la = QVBoxLayout(arriba)
        la.setContentsMargins(0, 0, 0, 0)
        la.addWidget(self.texto)

        self.arbol = QTreeWidget()
        self.arbol.setHeaderLabels(["Nombre", "Tipo", "Formato", "Tamaño", "Estado", "Link"])
        self.arbol.setObjectName("listaPrincipal")
        self.arbol.setRootIsDecorated(False)
        self.arbol.setAlternatingRowColors(True)
        self.arbol.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.arbol.itemDoubleClicked.connect(self._doble_clic)
        self.columnas = Columnas(self.arbol, "grabber",
                                 {C_TIPO: 90, C_FORMATO: 230, C_TAMANIO: 90, C_ESTADO: 260, C_URL: 340}, C_NOMBRE)

        self.paquete = QLineEdit()
        self.paquete.setPlaceholderText("Paquete (subcarpeta, opcional)")
        self.paquete.setMaximumWidth(260)
        agregar = QPushButton("Agregar y empezar")
        agregar.setProperty("variant", "success")
        agregar.clicked.connect(lambda: self.mandar(True))
        self.resumen = QLabel("")
        self.resumen.setObjectName("rotulo")
        abajo = QHBoxLayout()
        abajo.setContentsMargins(8, 4, 8, 4)
        abajo.setSpacing(6)
        abajo.addWidget(self.paquete)
        abajo.addWidget(agregar)
        abajo.addStretch()
        abajo.addWidget(self.resumen)

        abajo_w = QWidget()
        lb = QVBoxLayout(abajo_w)
        lb.setContentsMargins(0, 0, 0, 0)
        lb.setSpacing(0)
        lb.addWidget(self.arbol)
        lb.addLayout(abajo)

        divisor = QSplitter(Qt.Vertical)
        divisor.addWidget(arriba)
        divisor.addWidget(abajo_w)
        divisor.setStretchFactor(1, 1)
        divisor.setHandleWidth(1)
        divisor.setSizes([64, 800])
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(divisor)

    # ─── Entrada de links ─────────────────────────────────────────────────────

    def buscar_en_texto(self):
        n = self.agregar_texto(self.texto.toPlainText())
        if n:
            self.texto.clear()
        self.resumen.setText(f"{n} links nuevos" if n else "No encontré links nuevos en el texto")

    def agregar_texto(self, texto: str) -> int:
        """Busca links en `texto` y revisa los que no estaban. Devuelve cuántos agregó."""
        return self.agregar_links(linkgrabber.extraer_links(texto))

    def agregar_links(self, links: list[str]) -> int:
        nuevos = [u for u in links if u not in self._vistos]
        for url in nuevos:
            self._vistos.add(url)
            item = QTreeWidgetItem([linkgrabber.red.nombre_desde_url(url) or red.ocultar_clave(url), "", "", "", "Revisando…",
                                    red.ocultar_clave(url)])
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(C_NOMBRE, Qt.Unchecked)
            item.setForeground(C_ESTADO, QBrush(QColor(tema.APAGADO)))
            self.arbol.addTopLevelItem(item)
            self._items_por_url[url] = item
            self._pool.submit(self._revisar, url)
        self._contar()
        return len(nuevos)

    def _revisar(self, url: str):
        self._puente.listo.emit(url, linkgrabber.revisar(url, self.ajustes))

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
        item = QTreeWidgetItem([red.ocultar_clave(e.nombre or e.url), NOMBRES_TIPO.get(e.tipo, e.tipo), self._formato(e),
                                formato.tamanio(e.tamanio) if e.tamanio else "", red.ocultar_clave(estado),
                                red.ocultar_clave(e.url)])
        item.setData(C_NOMBRE, Qt.UserRole, e)
        self._pintar(item, e)
        item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
        item.setCheckState(C_NOMBRE, Qt.Checked if e.estado == "ok" else Qt.Unchecked)
        item.setToolTip(C_NOMBRE, red.ocultar_clave(e.url))
        return item

    def _pintar(self, item, e: Enlace) -> None:
        """Lo que depende del tema."""
        color = tema.COLOR_TIPO.get(e.tipo, tema.APAGADO)
        item.setIcon(C_TIPO, QIcon(iconos.pixmap({"http": "archivo"}.get(e.tipo, e.tipo), color, 16)))
        item.setForeground(C_TIPO, QBrush(QColor(color)))
        item.setForeground(C_ESTADO, QBrush(QColor(tema.VERDE if e.estado == "ok" else tema.ROJO)))
        for c in (C_TAMANIO, C_FORMATO, C_URL):
            item.setForeground(c, QBrush(QColor(tema.APAGADO)))
        self._poner_favicon(item, e)

    def retemar(self) -> None:
        for i in range(self.arbol.topLevelItemCount()):
            item = self.arbol.topLevelItem(i)
            e = item.data(C_NOMBRE, Qt.UserRole)
            if e is None:
                item.setForeground(C_ESTADO, QBrush(QColor(tema.APAGADO)))
            else:
                self._pintar(item, e)

    def _poner_favicon(self, item, e: Enlace):
        icono = self.favicones.de(e.url)
        if icono:
            item.setIcon(C_NOMBRE, QIcon(icono))

    def _llego_favicon(self, servidor: str):
        for it in self._items():
            e = it.data(C_NOMBRE, Qt.UserRole)
            if e is not None and favicon.sitio(e.url) == servidor:
                self._poner_favicon(it, e)

    # ─── Formato de cada video y archivos de cada torrent ─────────────────────

    def _formato(self, e: Enlace) -> str:
        if e.estado != "ok":
            return ""
        if e.tipo == "video":
            return videos.describir(e.extra.get("opciones") or videos.opciones_de(self.ajustes))
        if e.tipo == "torrent" and e.extra.get("excluidos"):
            return f"{len(e.extra['archivos']) - len(e.extra['excluidos'])} de {len(e.extra['archivos'])} archivos"
        return ""

    def refrescar_formatos(self) -> None:
        """Cambiaron las preferencias: se actualizan los que no tienen un formato elegido a mano."""
        for it in self._items():
            e = it.data(C_NOMBRE, Qt.UserRole)
            if e is not None:
                it.setText(C_FORMATO, self._formato(e))

    def elegido(self) -> Enlace | None:
        """El link seleccionado, si es uno solo y está revisado."""
        items = self.arbol.selectedItems()
        return items[0].data(C_NOMBRE, Qt.UserRole) if len(items) == 1 else None

    def elegir_formato(self) -> None:
        e = self.elegido()
        if e is None or e.tipo != "video":
            return
        dialogo = DialogoFormato(e.url, e.nombre, e.extra.get("opciones") or videos.opciones_de(self.ajustes),
                                 e.extra.get("formatos"), self.ajustes, self)
        if dialogo.exec():
            e.extra["opciones"] = dialogo.opciones
            self.refrescar_formatos()

    def elegir_archivos(self) -> None:
        e = self.elegido()
        if e is None or not e.extra.get("archivos"):
            return
        dialogo = DialogoArchivos(e.nombre, e.extra["archivos"], e.extra.get("excluidos", []), self)
        if dialogo.exec():
            e.extra["excluidos"], e.tamanio = dialogo.excluidos, dialogo.tamanio
            self.refrescar_formatos()
            self.arbol.selectedItems()[0].setText(C_TAMANIO, formato.tamanio(e.tamanio))

    def _doble_clic(self, *_):
        e = self.elegido()
        if e is not None:
            (self.elegir_archivos if e.tipo == "torrent" else self.elegir_formato)()

    # ─── Salida ───────────────────────────────────────────────────────────────

    def _items(self):
        return [self.arbol.topLevelItem(i) for i in range(self.arbol.topLevelItemCount())]

    def mandar(self, empezar: bool):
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

    def marcar_todo(self, marcado: bool = True):
        for it in self._items():
            if it.data(C_NOMBRE, Qt.UserRole) is not None:
                it.setCheckState(C_NOMBRE, Qt.Checked if marcado else Qt.Unchecked)

    def quitar_caidos(self):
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
