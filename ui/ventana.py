"""
Tiniebla Downloader - Ventana principal
=======================================
Cabecera con la marca y las acciones, pestañas (Descargas, LinkGrabber, Novedades) y barra de estado.
Un reloj de medio segundo le da cuerda al motor (`Gestor.tick`) y refresca la tabla.
"""
import os

from PySide6.QtCore import QModelIndex, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QColor, QDesktopServices, QIcon, QKeySequence, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QFrame, QHBoxLayout, QHeaderView, QLabel, QMainWindow,
                               QMenu, QMessageBox, QPushButton, QSystemTrayIcon, QTableView, QTabWidget,
                               QVBoxLayout, QWidget)

from tdl import formato
from tdl.config import APP_NOMBRE, APP_VERSION, CARPETA_ASSETS, ESTUDIO, ICONO, Ajustes
from tdl.motor import BAJANDO, COLA, ERROR, LISTA, PAUSADA, Gestor
from ui import tema
from ui.bordes import Bordes
from ui.dialogo_actualizar import DialogoActualizar, Vigia, reiniciar_app
from ui.dialogos import DialogoAcerca, DialogoAjustes, pestania_novedades
from ui.pestania_grabber import PestaniaGrabber
from ui.tabla_descargas import COL_NOMBRE, COL_PROGRESO, COLUMNAS, DelegadoProgreso, ModeloDescargas

MS_RELOJ = 500


class Ventana(QMainWindow):
    def __init__(self, ajustes: Ajustes):
        super().__init__()
        self.ajustes = ajustes
        self.gestor = Gestor(ajustes)
        self.gestor.al_terminar = self._termino
        self._cerrada = False
        self._ignorar_portapapeles = False
        self._terminadas_pendientes: list = []
        self.setWindowTitle(f"{APP_NOMBRE} {APP_VERSION}")
        self.setWindowIcon(QIcon(ICONO))
        self.resize(1180, 700)
        self.setAcceptDrops(True)

        central = QWidget()
        lay = QVBoxLayout(central)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self._cabecera())
        linea = QFrame()
        linea.setObjectName("lineaCabecera")
        lay.addWidget(linea)

        self.pestanias = QTabWidget()
        self.pestanias.setObjectName("pestanias")
        self.pestanias.setDocumentMode(True)
        self.pestanias.addTab(self._pestania_descargas(), "Descargas")
        self.grabber = PestaniaGrabber(ajustes)
        self.grabber.pedido.connect(self._agregar_enlaces)
        self.grabber.cantidad_cambio.connect(self._rotular_grabber)
        self.pestanias.addTab(self.grabber, "LinkGrabber")
        self.pestanias.addTab(pestania_novedades(), "Novedades")
        lay.addWidget(self.pestanias, 1)
        lay.addWidget(self._barra_estado())
        self.setCentralWidget(central)
        self.bordes = Bordes(central, QColor(tema.COLOR_PESTANIA["descargas"]))
        self.pestanias.currentChanged.connect(self._cambio_pestania)
        self._cambio_pestania(0)

        self.bandeja = QSystemTrayIcon(QIcon(ICONO), self)
        self.bandeja.setToolTip(APP_NOMBRE)
        self.bandeja.activated.connect(lambda _r: (self.showNormal(), self.activateWindow()))
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.bandeja.show()

        QApplication.clipboard().dataChanged.connect(self._portapapeles)

        self.vigia = Vigia(ajustes, self)
        self.vigia.cambio.connect(self._estado_actualizacion)

        self.reloj = QTimer(self)
        self.reloj.timeout.connect(self._tick)
        self.reloj.start(MS_RELOJ)
        self._tick()

    # ─── Armado ───────────────────────────────────────────────────────────────

    def _cabecera(self) -> QWidget:
        cab = QWidget()
        cab.setObjectName("cabecera")
        fila = QHBoxLayout(cab)
        fila.setContentsMargins(16, 8, 16, 8)
        logo = QLabel()
        logo.setPixmap(QPixmap(os.path.join(CARPETA_ASSETS, "icono.png")).scaled(
            40, 40, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        nombre = QLabel(APP_NOMBRE.upper())
        nombre.setObjectName("logoTexto")
        nombre.setFont(tema.fuente_titulo(13))
        rotulo = QLabel(f"v{APP_VERSION} · {ESTUDIO}")
        rotulo.setObjectName("rotulo")
        textos = QVBoxLayout()
        textos.setSpacing(0)
        textos.addWidget(nombre)
        textos.addWidget(rotulo)
        fila.addWidget(logo)
        fila.addSpacing(6)
        fila.addLayout(textos)
        fila.addStretch()

        self.boton_actualizar = QPushButton(f"Actualizar {APP_NOMBRE}")
        self.boton_actualizar.setProperty("variant", "purple")
        self.boton_actualizar.clicked.connect(self._abrir_actualizar)
        self.boton_actualizar.hide()
        fila.addWidget(self.boton_actualizar)

        for texto, accion, rol in (("+ Agregar links", self._ir_al_grabber, "success"),
                                   ("Iniciar todo", self.gestor.iniciar_todo, ""),
                                   ("Pausar todo", self.gestor.pausar_todo, ""),
                                   ("Abrir carpeta", lambda: self._abrir(self.ajustes.carpeta_descargas), ""),
                                   ("Ajustes", self._ajustes, ""),
                                   ("Acerca de", lambda: DialogoAcerca(self).exec(), "")):
            b = QPushButton(texto)
            if rol:
                b.setProperty("variant", rol)
            b.clicked.connect(accion)
            fila.addWidget(b)
        return cab

    def _pestania_descargas(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(12, 12, 12, 12)
        self.modelo = ModeloDescargas(self.gestor, self)
        self.tabla = QTableView()
        self.tabla.setModel(self.modelo)
        self.tabla.setItemDelegateForColumn(COL_PROGRESO, DelegadoProgreso(self.tabla))
        self.tabla.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tabla.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tabla.setAlternatingRowColors(True)
        self.tabla.setShowGrid(False)
        self.tabla.verticalHeader().hide()
        self.tabla.verticalHeader().setDefaultSectionSize(30)
        self.tabla.setWordWrap(False)
        self.tabla.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tabla.customContextMenuRequested.connect(self._menu)
        self.tabla.doubleClicked.connect(self._doble_clic)
        cab = self.tabla.horizontalHeader()
        cab.setSectionResizeMode(COL_NOMBRE, QHeaderView.Stretch)
        for col, ancho in zip(range(1, len(COLUMNAS)), (120, 90, 150, 95, 85, 260)):
            cab.setSectionResizeMode(col, QHeaderView.Interactive)
            cab.resizeSection(col, ancho)

        borrar = QAction(self.tabla)
        borrar.setShortcut(QKeySequence.Delete)
        borrar.triggered.connect(lambda: self._quitar(False))
        self.tabla.addAction(borrar)

        self.vacio = QLabel("Todavía no hay descargas.\nCopiá un link o arrastralo acá, o usá «+ Agregar links».")
        self.vacio.setAlignment(Qt.AlignCenter)
        self.vacio.setStyleSheet(f"color:{tema.APAGADO2};font-size:12pt;background:transparent")

        abajo = QHBoxLayout()
        for texto, accion in (("Iniciar", lambda: self._sobre_seleccion(self.gestor.iniciar)),
                              ("Pausar", lambda: self._sobre_seleccion(self.gestor.pausar)),
                              ("Quitar", lambda: self._quitar(False)),
                              ("Quitar terminadas", self.gestor.quitar_terminadas)):
            b = QPushButton(texto)
            b.clicked.connect(accion)
            abajo.addWidget(b)
        abajo.addStretch()
        lay.addWidget(self.tabla, 1)
        lay.addWidget(self.vacio, 1)
        lay.addLayout(abajo)
        return w

    def _barra_estado(self) -> QWidget:
        barra = QWidget()
        barra.setObjectName("barraEstado")
        fila = QHBoxLayout(barra)
        fila.setContentsMargins(16, 6, 16, 6)
        self.estado_izq = QLabel("")
        self.estado_der = QLabel("")
        fila.addWidget(self.estado_izq)
        fila.addStretch()
        fila.addWidget(self.estado_der)
        return barra

    # ─── Reloj ────────────────────────────────────────────────────────────────

    def _tick(self):
        self.gestor.tick()
        self.modelo.refrescar()
        hay = bool(self.gestor.descargas)
        self.tabla.setVisible(hay)
        self.vacio.setVisible(not hay)
        cuenta = {e: 0 for e in (BAJANDO, COLA, PAUSADA, LISTA, ERROR)}
        for d in self.gestor.descargas:
            if d.estado in cuenta:
                cuenta[d.estado] += 1
        vel = self.gestor.velocidad_total()
        self.estado_izq.setText(
            f"↓ {formato.velocidad(vel)}   ·   {cuenta[BAJANDO]} bajando · {cuenta[COLA]} en cola · "
            f"{cuenta[PAUSADA]} en pausa · {cuenta[LISTA]} terminadas" + (f" · {cuenta[ERROR]} con error"
                                                                         if cuenta[ERROR] else ""))
        limite = f"{self.ajustes.limite_kbs} KB/s" if self.ajustes.limite_kbs else "sin límite"
        self.estado_der.setText(f"Límite: {limite}   ·   {self.ajustes.carpeta_descargas}")
        self.setWindowTitle(f"{APP_NOMBRE} — {formato.velocidad(vel)}" if vel > 1 else f"{APP_NOMBRE} {APP_VERSION}")
        if self._terminadas_pendientes:
            nombres, self._terminadas_pendientes = self._terminadas_pendientes, []
            if self.bandeja.isVisible() and not self.isActiveWindow():
                texto = nombres[0] if len(nombres) == 1 else f"{len(nombres)} descargas terminadas"
                self.bandeja.showMessage("Descarga terminada", texto, QIcon(ICONO), 4000)

    def _termino(self, d):
        # Lo llama el hilo de la descarga: solo se anota, el aviso sale en el próximo tick
        self._terminadas_pendientes.append(d.nombre)

    # ─── Acciones ─────────────────────────────────────────────────────────────

    def _seleccionadas(self):
        filas = sorted({i.row() for i in self.tabla.selectionModel().selectedRows()})
        return [d for d in (self.modelo.descarga(f) for f in filas) if d is not None]

    def _sobre_seleccion(self, accion):
        for d in self._seleccionadas():
            accion(d)
        self._tick()

    def _quitar(self, borrar_archivos: bool):
        elegidas = self._seleccionadas()
        if not elegidas:
            return
        if borrar_archivos:
            r = QMessageBox.question(self, "Borrar archivos",
                                     f"¿Quitar {len(elegidas)} descarga(s) y borrar sus archivos del disco?\n"
                                     "Esto no se puede deshacer.")
            if r != QMessageBox.Yes:
                return
        for d in elegidas:
            self.gestor.quitar(d, borrar_archivos)
        self._tick()

    def _menu(self, punto):
        elegidas = self._seleccionadas()
        if not elegidas:
            return
        m = QMenu(self)
        m.addAction("Iniciar", lambda: self._sobre_seleccion(self.gestor.iniciar))
        m.addAction("Pausar", lambda: self._sobre_seleccion(self.gestor.pausar))
        m.addAction("Empezar de cero", lambda: self._sobre_seleccion(self.gestor.reintentar))
        m.addSeparator()
        d = elegidas[0]
        if d.estado == LISTA:
            m.addAction("Abrir archivo", lambda: self._abrir(d.extraida_en if d.extraida_en and not
                                                              os.path.exists(d.ruta) else d.ruta))
        m.addAction("Abrir carpeta", lambda: self._abrir(d.extraida_en or d.carpeta))
        m.addAction("Copiar link", lambda: self._copiar("\n".join(x.url for x in elegidas)))
        m.addSeparator()
        m.addAction("Quitar de la lista", lambda: self._quitar(False))
        m.addAction("Quitar y borrar archivos…", lambda: self._quitar(True))
        m.exec(self.tabla.viewport().mapToGlobal(punto))

    def _doble_clic(self, indice: QModelIndex):
        d = self.modelo.descarga(indice.row())
        if d is None:
            return
        if d.estado == LISTA:
            self._abrir(d.ruta if os.path.exists(d.ruta) else (d.extraida_en or d.carpeta))
        elif d.estado in (PAUSADA, ERROR):
            self.gestor.iniciar(d)
        else:
            self.gestor.pausar(d)

    def _abrir(self, ruta: str):
        if ruta and not os.path.exists(ruta) and ruta == self.ajustes.carpeta_descargas:
            os.makedirs(ruta, exist_ok=True)
        if ruta and os.path.exists(ruta):
            QDesktopServices.openUrl(QUrl.fromLocalFile(ruta))

    def _copiar(self, texto: str):
        self._ignorar_portapapeles = True
        QApplication.clipboard().setText(texto)

    def _ir_al_grabber(self):
        self.pestanias.setCurrentWidget(self.grabber)
        self.grabber.texto.setFocus()

    def _agregar_enlaces(self, enlaces, paquete: str, empezar: bool):
        for e in enlaces:
            self.gestor.agregar(e.url, nombre=e.nombre if e.tipo == "http" else e.nombre, tipo=e.tipo,
                                paquete=paquete or e.paquete, tamanio=e.tamanio, iniciar=empezar)
        self.pestanias.setCurrentIndex(0)
        self._tick()

    def _cambio_pestania(self, indice: int):
        clave = ("descargas", "grabber", "novedades")[indice] if 0 <= indice < 3 else "descargas"
        self.pestanias.setProperty("tab_accent", clave)
        self.pestanias.style().unpolish(self.pestanias)
        self.pestanias.style().polish(self.pestanias)
        self.pestanias.tabBar().style().unpolish(self.pestanias.tabBar())
        self.pestanias.tabBar().style().polish(self.pestanias.tabBar())
        self.bordes.a_color(tema.COLOR_PESTANIA[clave])

    def _rotular_grabber(self, n: int):
        self.pestanias.setTabText(1, f"LinkGrabber ({n})" if n else "LinkGrabber")

    def _portapapeles(self):
        if self._ignorar_portapapeles:
            self._ignorar_portapapeles = False
            return
        if not self.ajustes.vigilar_portapapeles:
            return
        n = self.grabber.agregar_texto(QApplication.clipboard().text() or "")
        if n and self.bandeja.isVisible() and not self.isActiveWindow():
            self.bandeja.showMessage("LinkGrabber", f"{n} link(s) nuevos para revisar", QIcon(ICONO), 3000)

    def _ajustes(self):
        if DialogoAjustes(self.ajustes, self).exec():
            self.gestor.aplicar_ajustes()
            self.grabber.vigia.setChecked(self.ajustes.vigilar_portapapeles)

    # ─── Arrastrar y soltar ───────────────────────────────────────────────────

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() or e.mimeData().hasText():
            e.acceptProposedAction()

    def dropEvent(self, e):
        datos = e.mimeData()
        texto = "\n".join(u.toString() for u in datos.urls() if not u.isLocalFile()) if datos.hasUrls() else ""
        texto += "\n" + (datos.text() or "")
        if self.grabber.agregar_texto(texto):
            self._ir_al_grabber()

    # ─── Actualizaciones ──────────────────────────────────────────────────────

    def _estado_actualizacion(self, estado):
        mostrar = estado.hay_nueva or estado.falta_reiniciar
        self.boton_actualizar.setVisible(mostrar)
        if estado.hay_nueva:
            self.boton_actualizar.setText(f"Actualizar {APP_NOMBRE} · {estado.nueva}")
            self.boton_actualizar.setToolTip("Hay una versión nueva. Tocá para ver qué trae.")
        elif estado.falta_reiniciar:
            self.boton_actualizar.setText("Reiniciar para terminar de actualizar")

    def _abrir_actualizar(self):
        dialogo = DialogoActualizar(self.vigia.estado, self)
        dialogo.reiniciar.connect(lambda: reiniciar_app(QApplication.instance(), self))
        dialogo.exec()

    # ─── Cierre ───────────────────────────────────────────────────────────────

    def cerrar_de_verdad(self):
        if self._cerrada:
            return
        self._cerrada = True
        self.reloj.stop()
        self.grabber.cerrar()
        self.gestor.cerrar()
        self.bandeja.hide()

    def closeEvent(self, e):
        self.cerrar_de_verdad()
        e.accept()
