"""
Tiniebla Downloader - Ventana principal
=======================================
Ribbon arriba (Descargas, LinkGrabber, Video, Torrents, Conexión, Programa), el contenido abajo y barra de estado.
Video y Torrents cambian los botones pero no la lista: todo vive en la misma.
Un reloj de medio segundo le da cuerda al motor (`Gestor.tick`) y refresca la tabla.
"""
import os

from PySide6.QtCore import QModelIndex, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QColor, QDesktopServices, QIcon, QKeySequence, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QDoubleSpinBox, QFileDialog, QHBoxLayout,
                               QInputDialog, QLabel, QMainWindow, QMenu, QMessageBox, QProgressBar, QPushButton,
                               QSpinBox, QSplitter, QStackedWidget, QSystemTrayIcon, QTableView, QToolButton,
                               QVBoxLayout, QWidget)

from tdl import filtros, formato, videos, vista_previa
from tdl.config import APP_NOMBRE, APP_VERSION, CARPETA_ASSETS, ESTUDIO, ICONO, Ajustes
from tdl.motor import BAJANDO, COLA, ERROR, ESPERA, LISTA, PAUSADA, PRIORIDADES, Gestor
from ui import columnas, tema
from ui.bordes import Bordes
from ui.columnas import Columnas
from ui.dialogo_actualizar import DialogoActualizar, Vigia, reiniciar_app
from ui.dialogos import DialogoAcerca, DialogoAjustes, DialogoPlugins, html_novedades, pestania_novedades
from ui.elegir import DialogoEtiquetas, DialogoFormato, DialogoPares
from ui.favicones import Favicones
from ui.panel_detalles import PanelDetalles
from ui.panel_filtros import PanelFiltros
from ui.pestania_grabber import PestaniaGrabber
from ui.ribbon import Grupo, Ribbon, combo
from ui.tabla_descargas import (COL_DETALLES, COL_ESTADO, COL_ETIQUETAS, COL_NOMBRE, COL_PAQUETE, COL_PROGRESO,
                                COL_RESTANTE, COL_TAMANIO, COL_TIPO, COL_VELOCIDAD, DelegadoEtiquetas, DelegadoProgreso,
                                DelegadoTipo, ModeloDescargas)

MS_RELOJ = 500
LIMITES_KBS = (0, 100, 250, 500, 1024, 2048, 5120, 10240)
ANCHOS_DE_FABRICA = {COL_TIPO: 92, COL_DETALLES: 230, COL_TAMANIO: 80, COL_PROGRESO: 130, COL_VELOCIDAD: 90,
                     COL_RESTANTE: 76, COL_ESTADO: 200, COL_ETIQUETAS: 130, COL_PAQUETE: 110}
ALTO_FILA = 24
PANELES = {"filtros": True, "detalles": True, "ancho_filtros": 165, "alto_detalles": 180, "alto_reproductor": 440}


class Ventana(QMainWindow):
    def __init__(self, ajustes: Ajustes):
        super().__init__()
        self.ajustes = ajustes
        columnas.usar(ajustes)          # antes de armar cualquier tabla
        self.gestor = Gestor(ajustes)
        self.gestor.al_terminar = self._termino
        self._cerrada = False
        self._ignorar_portapapeles = False
        self._aviso_version = False
        self._terminadas_pendientes: list = []
        self._mudanza = None            # la que está en curso
        self._en_tick = False
        self._ampliado = False          # el panel de abajo está grande porque hay algo en el reproductor
        self._paneles = {**PANELES, **ajustes.paneles}
        self.setWindowTitle(f"{APP_NOMBRE} {APP_VERSION}")
        self.setWindowIcon(QIcon(ICONO))
        self.resize(1180, 700)          # el tamaño al sacarla de maximizada
        if ajustes.ventana_maximizada:
            self.setWindowState(Qt.WindowMaximized)     # con esto alcanza para que show() la abra así
        self.setAcceptDrops(True)

        central = QWidget()
        lay = QVBoxLayout(central)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.favicones = Favicones(self)
        self.grabber = PestaniaGrabber(ajustes, self.favicones)
        self.grabber.pedido.connect(self._agregar_enlaces)
        self.grabber.cantidad_cambio.connect(self._rotular_grabber)
        self.contenido = QStackedWidget()
        self.novedades = pestania_novedades()
        for w in (self._lista_descargas(), self.grabber, self.novedades):
            self.contenido.addWidget(w)
        self.ribbon = self._armar_ribbon()
        lay.addWidget(self.ribbon)
        lay.addWidget(self.contenido, 1)
        lay.addWidget(self._barra_mudanza())
        lay.addWidget(self._barra_estado())
        self.setCentralWidget(central)
        self.bordes = Bordes(central, QColor(tema.COLOR_PESTANIA["descargas"]))
        self.ribbon.currentChanged.connect(self._cambio_pestania)
        self.tabla.selectionModel().selectionChanged.connect(lambda *_: self._habilitar())
        self.tabla.selectionModel().currentChanged.connect(lambda *_: self._detallar())
        self.modelo.modelReset.connect(self._habilitar)
        self.modelo.rowsRemoved.connect(self._habilitar)
        self.grabber.arbol.itemSelectionChanged.connect(self._habilitar)

        self.bandeja = QSystemTrayIcon(QIcon(ICONO), self)
        self.bandeja.setToolTip(APP_NOMBRE)
        self.bandeja.activated.connect(lambda motivo: self.mostrar() if motivo in (
            QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick) else None)
        self.menu_bandeja = QMenu(self)
        self.menu_bandeja.aboutToShow.connect(self._armar_menu_bandeja)
        self._armar_menu_bandeja()
        self.bandeja.setContextMenu(self.menu_bandeja)
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.bandeja.show()

        QApplication.clipboard().dataChanged.connect(self._portapapeles)

        self.vigia = Vigia(ajustes, self)
        self.vigia.cambio.connect(self._estado_actualizacion)

        QApplication.styleHints().colorSchemeChanged.connect(self._cambio_windows)

        self.reloj = QTimer(self)
        self.reloj.timeout.connect(self._tick)
        self.reloj.start(MS_RELOJ)
        self._tick()
        self._preparar()

    def _preparar(self):
        for c in self.campos_video:
            c.setEnabled(self.ajustes.video_modo == "video")
        self._cambio_pestania()

    # ─── Armado ───────────────────────────────────────────────────────────────

    def _armar_ribbon(self) -> Ribbon:
        a, g = self.ajustes, self.gestor
        r = Ribbon()
        marca = QLabel()
        marca.setPixmap(QPixmap(os.path.join(CARPETA_ASSETS, "icono.png")).scaled(
            26, 26, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        marca.setContentsMargins(6, 0, 4, 0)
        marca.setFixedHeight(32)
        marca.setToolTip(f"{APP_NOMBRE} {APP_VERSION} · {ESTUDIO}")
        r.setCornerWidget(marca, Qt.TopLeftCorner)
        self.boton_actualizar = QPushButton(f"Actualizar {APP_NOMBRE}")
        self.boton_actualizar.setProperty("variant", "purple")
        self.boton_actualizar.clicked.connect(self._abrir_actualizar)
        self.boton_actualizar.hide()
        r.setCornerWidget(self.boton_actualizar, Qt.TopRightCorner)
        color = tema.COLOR_TIPO

        # ── Descargas
        links = Grupo("Links")
        links.boton("Agregar", "agregar", self._ir_al_grabber, tema.VERDE, "Agregar links")
        links.boton("Pegar", "pegar", self._pegar, ayuda="Agregar los links que haya en el portapapeles")
        control = Grupo("Control")
        self._con_seleccion = [
            control.boton("Iniciar", "iniciar", lambda: self._sobre_seleccion(g.iniciar), tema.VERDE),
            control.boton("Pausar", "pausar", lambda: self._sobre_seleccion(g.pausar), tema.AMBAR),
            control.boton("De cero", "reintentar", self._de_cero,
                          ayuda="Empezar de cero las elegidas")]
        cola = Grupo("Cola")
        cola.boton("Iniciar todo", "iniciar_todo", g.iniciar_todo, tema.VERDE)
        cola.boton("Pausar todo", "pausar_todo", g.pausar_todo, tema.AMBAR)
        lista = Grupo("Lista")
        self._con_seleccion.append(lista.boton("Quitar", "quitar", lambda: self._quitar(False), tema.ROJO,
                                               "Quitar de la lista (los archivos quedan)"))
        lista.boton("Limpiar", "limpiar", g.quitar_terminadas, ayuda="Quitar las terminadas de la lista")
        lista.boton("Carpeta", "carpeta", lambda: self._abrir(a.carpeta_descargas), ayuda="Abrir la carpeta de descargas")
        ver = Grupo("Paneles")
        self._botones_panel = {}
        for clave, texto, icono in (("filtros", "Filtros", "todo"), ("detalles", "Detalles", "info")):
            b = ver.boton(texto, icono, color=tema.CIAN, ayuda=f"Mostrar u ocultar el panel de {clave}")
            b.setCheckable(True)
            b.setChecked(self._paneles[clave])
            b.clicked.connect(lambda ver_, c=clave: self._ver_panel(c, ver_))
            self._botones_panel[clave] = b
        r.pestania("descargas", "Descargas", links, control, cola, lista, ver)

        # ── LinkGrabber
        gr = self.grabber
        entrada = Grupo("Links")
        entrada.boton("Buscar", "buscar", gr.buscar_en_texto, tema.VIOLETA, "Buscar links en el texto pegado")
        entrada.boton("Pegar", "pegar", self._pegar)
        self.boton_vigia = entrada.boton("Vigilar", "portapapeles", self._vigilar, marcable=True,
                                         ayuda="Si copiás un link en cualquier programa, aparece acá solo")
        self._mostrar_vigia()
        bajar = Grupo("Bajar los marcados")
        bajar.boton("Empezar", "iniciar", lambda: gr.mandar(True), tema.VERDE, "Agregar y empezar")
        bajar.boton("En pausa", "pausar", lambda: gr.mandar(False), tema.AMBAR, "Agregar sin empezar")
        elegir = Grupo("Elegir")
        self.boton_formato_grabber = elegir.boton("Formato", "formato", gr.elegir_formato, color["video"],
                                                  "Resolución y códecs del video elegido")
        self.boton_archivos = elegir.boton("Archivos", "torrent", gr.elegir_archivos, color["torrent"],
                                           "Qué archivos bajar del torrent elegido")
        orden = Grupo("Lista")
        orden.boton("Marcar", "marcar", lambda: gr.marcar_todo(True), ayuda="Marcar todos")
        orden.boton("Caídos", "caidos", gr.quitar_caidos, tema.ROJO, "Quitar los links caídos")
        orden.boton("Vaciar", "vaciar", gr.vaciar)
        r.pestania("grabber", "LinkGrabber", entrada, bajar, elegir, orden)

        # ── Organizar: lo que se le puede cambiar a cada descarga
        prioridad = Grupo("Prioridad")
        self._con_elegidas = [
            prioridad.boton(PRIORIDADES[n], icono, lambda n=n: self._cambiar(prioridad=n), c, ayuda)
            for n, icono, c, ayuda in ((2, "alta", tema.VERDE, "Sale primero de la cola"),
                                       (1, "normal", tema.TEXTO2, "En el orden de la lista"),
                                       (0, "baja", tema.AMBAR, "Espera a que no quede otra"))]
        marcha = Grupo("Cómo baja")
        self.boton_limite = marcha.boton("Límite", "limite", ayuda="Un tope de velocidad solo para las elegidas")
        self.boton_limite.setPopupMode(QToolButton.InstantPopup)
        self.menu_limite = QMenu(self.boton_limite)
        self.menu_limite.aboutToShow.connect(lambda: self._llenar_limites(self.menu_limite))
        self.boton_limite.setMenu(self.menu_limite)
        self.boton_secuencial = marcha.boton("En orden", "secuencial", self._secuencial, tema.TURQUESA,
                                             "De principio a fin, con una sola conexión: sirve para ir viéndolo")
        self.boton_secuencial.setCheckable(True)
        etiquetas = Grupo("Etiquetas")
        self._con_elegidas += [self.boton_limite,
                               etiquetas.boton("Etiquetar", "etiqueta", self._etiquetar, tema.TURQUESA)]
        archivos = Grupo("Mover a otra carpeta")
        self._con_elegidas.append(archivos.boton("Elegidas", "carpeta", self._mover_elegidas, tema.CIAN,
                                                 "Mover las elegidas a la carpeta que quieras"))
        archivos.boton("Todas", "iniciar_todo", self._mover_todas, tema.CIAN,
                       "Mover todas las descargas a la carpeta que quieras")
        previa = Grupo("Ver")
        self.boton_previa = previa.boton("Vista previa", "ver", self._vista_previa, color["video"],
                                         "Ver o escuchar lo que ya bajó")
        r.pestania("organizar", "Organizar", prioridad, marcha, etiquetas, archivos, previa)

        # ── Video: las preferencias para los próximos videos
        def poner(campo):
            return lambda valor: self._preferencia(campo, valor)
        que = Grupo("Qué bajar")
        for modo, texto, icono in (("video", "Video", "video"), ("audio", "Solo audio", "audio")):
            b = que.boton(texto, icono, color=color["video"])
            b.setCheckable(True)
            b.setAutoExclusive(True)
            b.setChecked(a.video_modo == modo)
            b.clicked.connect(lambda _=False, m=modo: self._preferencia("video_modo", m))
        calidad = Grupo("Calidad y códecs")
        convertir = QCheckBox("Convertir si falta el códec")
        convertir.setToolTip("Si el sitio no tiene ese códec, baja la mejor versión y la convierte con ffmpeg (tarda más)")
        convertir.setChecked(a.video_convertir)
        convertir.toggled.connect(poner("video_convertir"))
        self.campos_video = [combo(videos.ALTURAS, a.video_altura, poner("video_altura")),
                             combo(videos.CONTENEDORES, a.video_contenedor, poner("video_contenedor")),
                             combo(videos.CODECS_VIDEO, a.video_codec, poner("video_codec"))]
        calidad.campos([("Resolución", self.campos_video[0]), ("Contenedor", self.campos_video[1])],
                       [("Video", self.campos_video[2]),
                        ("Audio", combo(videos.CODECS_AUDIO, a.audio_codec, poner("audio_codec")))],
                       [("", convertir)])
        self.campos_video.append(convertir)
        uno = Grupo("Este video")
        self.boton_formato = uno.boton("Formato", "formato", self._elegir_formato, color["video"],
                                       "Elegir entre las pistas que tiene el video seleccionado")
        sitios = Grupo("Sitios con cuenta o edad")
        self.combo_cookies = combo(videos.NAVEGADORES, a.cookies_navegador, self._cookies, 150)
        sitios.campos([("Cookies de", self.combo_cookies)])
        r.pestania("video", "Video", que, calidad, uno, sitios)

        # ── Torrents
        def numero(campo, tope, sufijo, cero="", minimo=0):
            n = QSpinBox()
            n.setRange(minimo, tope)
            n.setSuffix(sufijo)
            if cero:
                n.setSpecialValueText(cero)
            n.setValue(getattr(a, campo))
            n.setMinimumWidth(110)
            n.setKeyboardTracking(False)
            n.valueChanged.connect(poner(campo))
            return n
        nuevo = Grupo("Agregar")
        nuevo.boton("Abrir .torrent", "carpeta", self._abrir_torrent, color["torrent"])
        nuevo.boton("Pegar magnet", "pegar", self._pegar, color["torrent"])
        siembra = Grupo("Compartir")
        self._con_torrent = [
            siembra.boton("Sembrar", "subir", lambda: self._sembrar(True), color["torrent"],
                          "Seguir compartiendo los torrents terminados elegidos"),
            siembra.boton("Cortar", "frenar", lambda: self._sembrar(False), tema.ROJO, "Dejar de compartir")]
        self.boton_pares = siembra.boton("Pares", "todo", self._ver_pares, color["torrent"],
                                         "Con quién está conectado el torrent elegido")
        ratio = QDoubleSpinBox()
        ratio.setRange(0, 100)
        ratio.setSingleStep(0.5)
        ratio.setSpecialValueText("No sembrar")
        ratio.setValue(a.torrent_ratio)
        ratio.setMinimumWidth(110)
        ratio.setKeyboardTracking(False)
        ratio.setToolTip("Cuánto compartir al terminar: 1 es devolver lo mismo que se bajó")
        ratio.valueChanged.connect(poner("torrent_ratio"))
        limites = Grupo("Límites")
        limites.campos([("Subida", numero("torrent_subida_kbs", 1_000_000, " KB/s", "Sin límite")),
                        ("Hasta ratio", ratio)],
                       [("Hasta", numero("torrent_siembra_min", 100_000, " min", "Sin límite")),
                        ("Sin actividad", numero("torrent_inactivo_min", 100_000, " min", "Sin límite"))],
                       [("A la vez", numero("torrents_simultaneos", 50, "", minimo=1))])
        r.pestania("torrents", "Torrents", nuevo, siembra, limites)

        # ── Conexión
        velocidad = Grupo("Velocidad")
        velocidad.campos([("Límite", numero("limite_kbs", 10_000_000, " KB/s", "Sin límite")),
                          ("Descargas a la vez", numero("simultaneas", 20, "", minimo=1))],
                         [("Conexiones por archivo", numero("segmentos", 16, "", minimo=1))])
        servidores = Grupo("Servidores")
        servidores.boton("Plugins", "plugin", lambda: DialogoPlugins(self).exec(), tema.AZUL)
        r.pestania("conexion", "Conexión", velocidad, servidores)

        # ── Programa
        programa = Grupo("Programa")
        programa.boton("Ajustes", "ajustes", self._ajustes)
        programa.boton("Buscar versión", "actualizar", self._buscar_version, tema.VIOLETA, "Buscar una versión nueva")
        programa.boton("Acerca de", "info", lambda: DialogoAcerca(self).exec(), tema.CIAN)
        apariencia = Grupo("Apariencia")
        apariencia.campos([("Tema", combo(tema.MODOS, a.tema, self._elegir_tema, 120))])
        r.pestania("programa", "Programa", programa, apariencia)
        return r

    def _lista_descargas(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        self.modelo = ModeloDescargas(self.gestor, self.favicones, self)
        self.tabla = QTableView()
        self.tabla.setObjectName("listaPrincipal")
        self.tabla.setModel(self.modelo)
        self.tabla.setItemDelegateForColumn(COL_TIPO, DelegadoTipo(self.tabla))
        self.tabla.setItemDelegateForColumn(COL_ETIQUETAS, DelegadoEtiquetas(self.tabla))
        self.tabla.setItemDelegateForColumn(COL_PROGRESO, DelegadoProgreso(self.tabla))
        self.tabla.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tabla.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tabla.setAlternatingRowColors(True)
        self.tabla.setShowGrid(False)
        self.tabla.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.tabla.verticalHeader().hide()
        self.tabla.verticalHeader().setMinimumSectionSize(ALTO_FILA)
        self.tabla.verticalHeader().setDefaultSectionSize(ALTO_FILA)
        self.tabla.setWordWrap(False)
        self.tabla.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tabla.customContextMenuRequested.connect(self._menu)
        self.tabla.doubleClicked.connect(self._doble_clic)
        self.tabla.horizontalHeader().setHighlightSections(False)
        self.columnas = Columnas(self.tabla, "descargas", ANCHOS_DE_FABRICA, COL_NOMBRE,
                                 rigidas=(COL_TIPO, COL_TAMANIO, COL_VELOCIDAD, COL_RESTANTE), ocultables=True)

        borrar = QAction(self.tabla)
        borrar.setShortcut(QKeySequence.Delete)
        borrar.triggered.connect(lambda: self._quitar(False))
        self.tabla.addAction(borrar)

        self.vacio = QLabel("Todavía no hay descargas.\nCopiá un link o arrastralo acá, o usá «Agregar».")
        self._texto_vacio = self.vacio.text()
        self.vacio.setAlignment(Qt.AlignCenter)
        self.vacio.setObjectName("vacio")
        self.vacio.setContextMenuPolicy(Qt.CustomContextMenu)
        self.vacio.customContextMenuRequested.connect(
            lambda p: self._menu_vacio(self.vacio.mapToGlobal(p)))

        centro = QWidget()
        lc = QVBoxLayout(centro)
        lc.setContentsMargins(0, 0, 0, 0)
        lc.addWidget(self.tabla, 1)
        lc.addWidget(self.vacio, 1)

        self.detalle = PanelDetalles(self.ajustes)
        self.detalle.setMinimumHeight(110)
        self.detalle.pidio_vista.connect(self._vista_previa)
        self.detalle.vista_cambio.connect(self._agrandar_detalle)
        self.divisor_vertical = QSplitter(Qt.Vertical)
        self.divisor_vertical.addWidget(centro)
        self.divisor_vertical.addWidget(self.detalle)
        self.filtros = PanelFiltros()
        self.filtros.cambio.connect(self._filtrar)
        self.divisor = QSplitter(Qt.Horizontal)
        self.divisor.addWidget(self.filtros)
        self.divisor.addWidget(self.divisor_vertical)
        for d, fijo, elastico in ((self.divisor, 0, 1), (self.divisor_vertical, 1, 0)):
            d.setStretchFactor(fijo, 0)
            d.setStretchFactor(elastico, 1)
            d.setChildrenCollapsible(False)
            d.setHandleWidth(1)      # Qt igual deja agarrarlo unos píxeles a cada lado
        self.divisor.setSizes([self._paneles["ancho_filtros"], 2000])
        alto = self._paneles["alto_detalles"]
        self.divisor_vertical.setSizes([max(300, 800 - alto), alto])
        self.filtros.setVisible(self._paneles["filtros"])
        self.detalle.setVisible(self._paneles["detalles"])
        self.divisor.splitterMoved.connect(lambda *_: self._anotar_paneles())
        self.divisor_vertical.splitterMoved.connect(lambda *_: self._anotar_paneles())
        lay.addWidget(self.divisor)
        return w

    def _ver_panel(self, clave: str, ver: bool):
        panel = self.filtros if clave == "filtros" else self.detalle
        if not ver:
            self._anotar_paneles()
            if clave == "detalles":
                self.detalle.soltar_vista()     # escondido no puede quedar sonando
        panel.setVisible(ver)
        self._paneles[clave] = ver
        if ver:
            alto = self._paneles["alto_detalles"]
            if clave == "detalles":
                self.divisor_vertical.setSizes([max(100, self.divisor_vertical.height() - alto), alto])
            else:
                ancho = self._paneles["ancho_filtros"]
                self.divisor.setSizes([ancho, max(100, self.divisor.width() - ancho)])
            self._detallar()
        elif clave == "filtros":
            self.filtros.limpiar()      # escondido, no puede quedar un filtro puesto sin que se vea
        self._guardar_vista()

    def _anotar_paneles(self):
        if self.filtros.isVisible() and self.filtros.width() > 0:
            self._paneles["ancho_filtros"] = self.filtros.width()
        if self.detalle.isVisible() and self.detalle.height() > 0:
            self._paneles["alto_reproductor" if self._ampliado else "alto_detalles"] = self.detalle.height()

    def _agrandar_detalle(self, grande: bool):
        """Con el reproductor el panel usa su propio alto; al soltar vuelve al de los datos."""
        if grande == self._ampliado or not self.detalle.isVisible():
            return
        self._anotar_paneles()
        self._ampliado = grande
        total = sum(self.divisor_vertical.sizes())
        dejar = 220 if grande else 120          # con el video, la lista no puede quedar en tres renglones
        alto = min(self._paneles["alto_reproductor" if grande else "alto_detalles"], max(110, total - dejar))
        self.divisor_vertical.setSizes([total - alto, alto])

    def _guardar_vista(self):
        """Columnas, paneles y si estaba maximizada: para abrir igual la próxima vez."""
        if self.windowState() & Qt.WindowMaximized:
            self.ajustes.ventana_maximizada = True
        elif self.isVisible() and not self.isMinimized():
            self.ajustes.ventana_maximizada = False
        self._anotar_paneles()
        self.ajustes.paneles = dict(self._paneles)
        self.columnas.guardar()
        self.grabber.columnas.guardar()
        try:
            self.ajustes.guardar()
        except OSError:
            pass

    def _barra_mudanza(self) -> QWidget:
        self.barra_mudanza = QWidget()
        self.barra_mudanza.setObjectName("barraEstado")
        fila = QHBoxLayout(self.barra_mudanza)
        fila.setContentsMargins(8, 3, 8, 3)
        fila.setSpacing(12)
        self.texto_mudanza = QLabel()
        self.texto_mudanza.setTextFormat(Qt.PlainText)
        self.avance_mudanza = QProgressBar()
        self.avance_mudanza.setFixedWidth(320)
        self.cancelar_mudanza = cancelar = QPushButton("Cancelar")
        cancelar.setToolTip("La que se está copiando vuelve a donde estaba; las que faltan no se mueven")
        cancelar.clicked.connect(lambda: self._mudanza and self._mudanza.cancelar())
        fila.addWidget(self.texto_mudanza, 1)
        fila.addWidget(self.avance_mudanza)
        fila.addWidget(cancelar)
        self.barra_mudanza.hide()
        return self.barra_mudanza

    def _botones_mudanza(self, ver: bool):
        self.avance_mudanza.setVisible(ver)
        self.cancelar_mudanza.setVisible(ver)

    def _barra_estado(self) -> QWidget:
        barra = QWidget()
        barra.setObjectName("barraEstado")
        fila = QHBoxLayout(barra)
        fila.setContentsMargins(10, 4, 10, 4)
        self.estado_izq = QLabel("")
        self.estado_der = QLabel("")
        fila.addWidget(self.estado_izq)
        fila.addStretch()
        fila.addWidget(self.estado_der)
        return barra

    # ─── Reloj ────────────────────────────────────────────────────────────────

    def _tick(self):
        self.gestor.tick()
        self._en_tick = True
        self.filtros.actualizar(self.gestor.descargas)
        self._en_tick = False
        self.modelo.refrescar()
        hay = self.modelo.rowCount() > 0
        self.vacio.setText("Ninguna descarga coincide con el filtro." if self.gestor.descargas else self._texto_vacio)
        self.tabla.setVisible(hay)
        self.vacio.setVisible(not hay)
        # Sin ninguna descarga no hay detalles que mostrar: ese lugar es para la lista
        self.detalle.setVisible(self._paneles["detalles"] and bool(self.gestor.descargas))
        viendo = self.detalle.viendo()
        if viendo is not None and (viendo not in self.gestor.descargas or viendo.moviendo):
            self.detalle.soltar_vista()
        self._detallar()
        self._seguir_mudanza()
        cuenta = {e: 0 for e in (BAJANDO, COLA, ESPERA, PAUSADA, LISTA, ERROR)}
        for d in self.gestor.descargas:
            if d.estado in cuenta:
                cuenta[d.estado] += 1
        vel = self.gestor.velocidad_total()
        subida = sum((d.opciones.get("vivo") or {}).get("subida", 0) for d in self.gestor.descargas
                     if d.estado == BAJANDO or d.opciones.get("sembrar"))
        sube = f"   ↑ {formato.velocidad(subida)}" if subida > 1 else ""
        self.estado_izq.setText(
            f"↓ {formato.velocidad(vel)}{sube}   ·   {cuenta[BAJANDO]} bajando · {cuenta[COLA]} en cola · "
            + (f"{cuenta[ESPERA]} esperando · " if cuenta[ESPERA] else "") +
                        f"{cuenta[PAUSADA]} en pausa · {cuenta[LISTA]} terminadas" + (f" · {cuenta[ERROR]} con error"
                                                                         if cuenta[ERROR] else ""))
        limite = f"{self.ajustes.limite_kbs} KB/s" if self.ajustes.limite_kbs else "sin límite"
        self.estado_der.setText(f"Límite: {limite}   ·   {self.ajustes.carpeta_descargas}")
        self.bandeja.setToolTip(f"{APP_NOMBRE}\n↓ {formato.velocidad(vel)}{sube} · {cuenta[BAJANDO]} bajando"
                                if vel > 1 else APP_NOMBRE)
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
        self._soltar_si(elegidas)
        ocupadas = sum(not self.gestor.quitar(d, borrar_archivos) for d in elegidas)
        self._tick()
        if ocupadas:
            QMessageBox.information(self, "Se está moviendo",
                                    "Esperá a que termine de moverse (o cancelá) para quitarla.")

    def _menu(self, punto):
        donde = self.tabla.viewport().mapToGlobal(punto)
        elegidas = self._seleccionadas()
        if not self.tabla.indexAt(punto).isValid() or not elegidas:
            self._menu_vacio(donde)
            return
        self._armar_menu(elegidas).exec(donde)

    def _menu_vacio(self, donde):
        if self.gestor.descargas:
            self._armar_menu([]).exec(donde)

    def _armar_menu(self, elegidas: list) -> QMenu:
        """El de clic derecho; sin elegidas, el de la zona vacía de la lista."""
        m = QMenu(self)
        if not elegidas:
            m.addAction(f"Mover todas a la carpeta… ({len(self.gestor.descargas)})", self._mover_todas)
            m.addSeparator()
            m.addAction("Seleccionar todo", self.tabla.selectAll).setEnabled(self.modelo.rowCount() > 0)
            m.addAction("Iniciar todo", self.gestor.iniciar_todo)
            m.addAction("Pausar todo", self.gestor.pausar_todo)
            return m
        m.addAction("Iniciar", lambda: self._sobre_seleccion(self.gestor.iniciar))
        m.addAction("Pausar", lambda: self._sobre_seleccion(self.gestor.pausar))
        prioridad = m.addMenu("Prioridad")
        for n, texto in PRIORIDADES.items():
            a = prioridad.addAction(texto, lambda n=n: self._cambiar(prioridad=n))
            a.setCheckable(True)
            a.setChecked(all(x.prioridad == n for x in elegidas))
        limite = m.addMenu("Límite de velocidad")
        self._llenar_limites(limite)
        m.addAction("Etiquetas…", self._etiquetar)
        if len(elegidas) == 1 and not elegidas[0].moviendo and vista_previa.se_puede(elegidas[0]):
            m.addAction("Vista previa", self._vista_previa)
        m.addSeparator()
        m.addAction("Mover a la carpeta…" if len(elegidas) == 1 else
                    f"Mover a la carpeta… ({len(elegidas)})", self._mover_elegidas)
        m.addAction("Empezar de cero", self._de_cero)
        m.addSeparator()
        d = elegidas[0]
        if len(elegidas) == 1 and d.tipo == "video":
            m.addAction("Elegir formato…", self._elegir_formato)
        if d.tipo == "torrent" and d.estado == LISTA:
            prender = not d.opciones.get("sembrar")
            m.addAction("Sembrar" if prender else "Dejar de sembrar", lambda: self._sembrar(prender))
        if d.estado == LISTA:
            m.addAction("Abrir archivo", lambda: self._abrir(d.extraida_en if d.extraida_en and not
                                                              os.path.exists(d.ruta) else d.ruta))
        m.addAction("Abrir carpeta", lambda: self._abrir(d.extraida_en or d.carpeta))
        m.addAction("Copiar link", lambda: self._copiar("\n".join(x.url for x in elegidas)))
        m.addSeparator()
        m.addAction("Quitar de la lista", lambda: self._quitar(False))
        m.addAction("Quitar y borrar archivos…", lambda: self._quitar(True))
        return m

    # ─── Mover ────────────────────────────────────────────────────────────────

    def _mover_elegidas(self):
        self._pedir_carpeta(self._seleccionadas())

    def _mover_todas(self):
        self._pedir_carpeta(list(self.gestor.descargas))

    def _pedir_carpeta(self, descargas: list):
        if not descargas:
            return
        if self._mudanza:
            QMessageBox.information(self, "Mover", "Ya se están moviendo descargas: esperá a que terminen.")
            return
        titulo = "Mover 1 descarga a…" if len(descargas) == 1 else f"Mover {len(descargas)} descargas a…"
        destino = QFileDialog.getExistingDirectory(self, titulo, descargas[0].carpeta)
        if destino:
            self.mover_a(descargas, os.path.normpath(destino))

    def _soltar_si(self, descargas: list):
        """Antes de tocar los archivos de alguna, que el reproductor no los tenga abiertos."""
        if self.detalle.viendo() in descargas:
            self.detalle.soltar_vista()

    def _de_cero(self):
        self._soltar_si(self._seleccionadas())
        self._sobre_seleccion(self.gestor.reintentar)

    def mover_a(self, descargas: list, destino: str):
        self._soltar_si(descargas)
        self._mudanza = self.gestor.mover(descargas, destino)
        if self._mudanza:
            self._botones_mudanza(True)
            self.barra_mudanza.show()
            self._tick()

    def _seguir_mudanza(self):
        m = self._mudanza
        if m is None:
            return
        if not m.lista.is_set():
            cual = f"{m.indice} de {m.cantidad}: {m.actual}" if m.indice else "Preparando…"
            self.texto_mudanza.setText(self.texto_mudanza.fontMetrics().elidedText(
                f"Moviendo {cual}", Qt.ElideMiddle, max(200, self.width() - 520)))
            sin_dato = m.fraccion_actual < 0 and m.cantidad == 1
            self.avance_mudanza.setRange(0, 0 if sin_dato else 1000)
            if not sin_dato:
                self.avance_mudanza.setValue(int(m.fraccion * 1000))
            return
        self._mudanza = None
        self._informar_mudanza(m)

    def _informar_mudanza(self, m):
        """Cuáles no se movieron y por qué. Si salió todo bien, no molesta con un cartel."""
        self.barra_mudanza.hide()
        if not m.fallas and not m.avisos:
            # Sin cartel: queda un momento en la barra
            self.texto_mudanza.setText(f"✔ {len(m.movidas)} movida{'s' if len(m.movidas) != 1 else ''} a {m.destino}")
            self._botones_mudanza(False)
            self.barra_mudanza.show()
            QTimer.singleShot(6000, lambda: self._mudanza is None and self.barra_mudanza.hide())
            return
        lineas = [f"• {n}: {por_que}" for n, por_que in m.fallas]
        avisos = [f"• {n}: {texto}" for n, texto in m.avisos]
        caja = QMessageBox(QMessageBox.Warning if m.fallas else QMessageBox.Information, "Mover", "", parent=self)
        caja.setTextFormat(Qt.PlainText)
        caja.setText(f"Se movieron {len(m.movidas)} de {m.cantidad} a:\n{m.destino}")
        partes = []
        if lineas:
            partes.append(f"No se movieron ({len(lineas)}):\n" + "\n".join(lineas[:12]))
        if avisos:
            partes.append("Para tener en cuenta:\n" + "\n".join(avisos[:12]))
        caja.setInformativeText("\n\n".join(partes))
        if len(lineas) > 12 or len(avisos) > 12:
            caja.setDetailedText("\n".join(lineas + avisos))
        caja.setAttribute(Qt.WA_DeleteOnClose)
        caja.open()                 # sin trabar el reloj
        self.aviso_mudanza = caja

    def _detallar(self):
        """La descarga actual (o la primera elegida) en el panel de abajo."""
        elegidas = self._seleccionadas()
        viendo = self.detalle.viendo()
        if not elegidas and viendo is not None and not filtros.cumple(viendo, self.modelo.estado, self.modelo.filtro,
                                                                      self.modelo.etiqueta):
            return          # la sacó el filtro (terminó, por ejemplo): se sigue viendo
        actual = self.modelo.descarga(self.tabla.currentIndex().row())
        self.detalle.mostrar_descarga(actual if actual in elegidas else (elegidas[0] if elegidas else None))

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
        self.ribbon.ir_a("grabber")
        self.grabber.texto.setFocus()

    def _pegar(self):
        texto = QApplication.clipboard().text() or ""
        n = self.grabber.agregar_texto(texto)
        self._ir_al_grabber()
        if not n:
            self.grabber.resumen.setText("No hay links nuevos en el portapapeles")

    def _abrir_torrent(self):
        rutas, _ = QFileDialog.getOpenFileNames(self, "Abrir torrents", "", "Torrents (*.torrent)")
        if rutas:
            self.grabber.agregar_links([os.path.normpath(r) for r in rutas])
            self._ir_al_grabber()

    def _agregar_enlaces(self, enlaces, paquete: str, empezar: bool):
        for e in enlaces:
            opciones = {}
            if e.tipo == "video":
                opciones = e.extra.get("opciones") or videos.opciones_de(self.ajustes)
            elif e.tipo == "torrent":
                opciones = {k: e.extra[k] for k in ("torrent", "excluidos") if e.extra.get(k)}
            self.gestor.agregar(e.url, nombre=e.nombre, tipo=e.tipo, paquete=paquete or e.paquete, tamanio=e.tamanio,
                                iniciar=empezar, plugin=e.plugin, opciones=opciones)
        self.ribbon.ir_a("descargas")
        self._tick()

    def _filtrar(self, estado: str, tipo: str, etiqueta: str):
        self.modelo.estado, self.modelo.filtro, self.modelo.etiqueta = estado, tipo, etiqueta
        if not self._en_tick:           # el panel puede cambiar el filtro solo, desde el reloj
            self._tick()

    def _habilitar(self):
        """Prende solo los botones que sirven para lo que está seleccionado."""
        elegidas = self._seleccionadas()
        for b in self._con_seleccion:
            b.setEnabled(bool(elegidas))
        for b in self._con_elegidas:
            b.setEnabled(bool(elegidas))
        ordenables = [d for d in elegidas if d.tipo != "video" and d.estado != LISTA]
        self.boton_secuencial.setEnabled(bool(ordenables))
        self.boton_secuencial.setChecked(bool(ordenables) and all(d.secuencial for d in ordenables))
        self.boton_previa.setEnabled(len(elegidas) == 1 and vista_previa.se_puede(elegidas[0]))
        for b in self._con_torrent:
            b.setEnabled(any(d.tipo == "torrent" and d.estado == LISTA for d in elegidas))
        self.boton_pares.setEnabled(len(elegidas) == 1 and elegidas[0].tipo == "torrent")
        link = self.grabber.elegido()
        en_grabber = self.contenido.currentWidget() is self.grabber
        self.boton_formato_grabber.setEnabled(bool(link and link.tipo == "video" and link.estado == "ok"))
        self.boton_archivos.setEnabled(bool(link and link.extra.get("archivos")))
        self.boton_formato.setEnabled(self.boton_formato_grabber.isEnabled() if en_grabber else
                                      len(elegidas) == 1 and elegidas[0].tipo == "video")
        self._detallar()

    def _elegir_formato(self):
        if self.contenido.currentWidget() is self.grabber:
            self.grabber.elegir_formato()
            return
        elegidas = self._seleccionadas()
        if len(elegidas) != 1 or elegidas[0].tipo != "video":
            return
        d = elegidas[0]
        dialogo = DialogoFormato(d.url, d.nombre or d.url, d.opciones or videos.opciones_de(self.ajustes), None,
                                 self.ajustes, self)
        if not dialogo.exec():
            return
        if d.estado == LISTA:       # el que ya está no se toca: se baja otro al lado
            self.gestor.agregar(d.url, nombre=d.nombre, tipo="video", paquete=d.paquete, opciones=dialogo.opciones)
        else:
            self.gestor.pausar(d)
            d.opciones = dialogo.opciones
            self.gestor.reintentar(d)
        self._tick()

    def _sembrar(self, prender: bool):
        for d in self._seleccionadas():
            if d.tipo == "torrent" and d.estado == LISTA:
                (self.gestor.iniciar if prender else self.gestor.pausar)(d)
        self._tick()

    def _cambiar(self, **campos):
        for d in self._seleccionadas():
            self.gestor.cambiar(d, **campos)
        self._tick()

    def _secuencial(self):
        prender = self.boton_secuencial.isChecked()
        for d in self._seleccionadas():
            if d.tipo != "video" and d.estado != LISTA:
                self.gestor.cambiar(d, secuencial=prender)
        self._tick()

    def _llenar_limites(self, menu: QMenu):
        elegidas = self._seleccionadas()
        actuales = {d.limite_kbs for d in elegidas}
        menu.clear()
        for kbs in LIMITES_KBS:
            a = menu.addAction(formato.velocidad(kbs * 1024) if kbs else "Sin límite propio",
                               lambda k=kbs: self._cambiar(limite_kbs=k))
            a.setCheckable(True)
            a.setChecked(actuales == {kbs})
        menu.addSeparator()
        menu.addAction("Otro…", self._otro_limite)

    def _otro_limite(self):
        elegidas = self._seleccionadas()
        if elegidas:
            kbs, ok = QInputDialog.getInt(self, "Límite propio", "KB/s para las elegidas (0 = sin límite):",
                                          elegidas[0].limite_kbs, 0, 10_000_000, 50)
            if ok:
                self._cambiar(limite_kbs=kbs)

    def _etiquetar(self):
        elegidas = self._seleccionadas()
        if not elegidas:
            return
        dialogo = DialogoEtiquetas(elegidas, filtros.etiquetas_en_uso(self.gestor.descargas), self)
        if dialogo.exec():
            for d in elegidas:
                self.gestor.cambiar(d, etiquetas=dialogo.para(d))
            self._tick()

    def _vista_previa(self):
        """En el reproductor del panel de abajo."""
        elegidas = self._seleccionadas()
        d = elegidas[0] if len(elegidas) == 1 else self.detalle.descarga if not elegidas else None
        if d is None or d.moviendo or not vista_previa.se_puede(d):
            return
        if not self.detalle.isVisible():
            self._botones_panel["detalles"].setChecked(True)
            self._ver_panel("detalles", True)
        self.contenido.setCurrentIndex(0)
        self.detalle.abrir_vista(d)

    def _ver_pares(self):
        elegidas = self._seleccionadas()
        if len(elegidas) == 1 and elegidas[0].tipo == "torrent":
            DialogoPares(elegidas[0], self).exec()

    def _preferencia(self, campo: str, valor):
        setattr(self.ajustes, campo, valor)
        self.ajustes.guardar()
        self.gestor.aplicar_ajustes()
        self.grabber.refrescar_formatos()
        for c in self.campos_video:
            c.setEnabled(self.ajustes.video_modo == "video")

    def _cookies(self, valor: str):
        if valor == "archivo" and not os.path.isfile(self.ajustes.cookies_archivo):
            ruta, _ = QFileDialog.getOpenFileName(self, "Archivo de cookies", "", "cookies.txt (*.txt)")
            if not ruta:
                self.combo_cookies.setCurrentIndex(max(0, self.combo_cookies.findData(self.ajustes.cookies_navegador)))
                return
            self.ajustes.cookies_archivo = os.path.normpath(ruta)
        self._preferencia("cookies_navegador", valor)

    def _vigilar(self, prender: bool):
        self.ajustes.vigilar_portapapeles = prender
        self.ajustes.guardar()

    def _mostrar_vigia(self):
        self.boton_vigia.blockSignals(True)
        self.boton_vigia.setChecked(self.ajustes.vigilar_portapapeles)
        self.boton_vigia.blockSignals(False)

    def _buscar_version(self):
        self._aviso_version = True
        self.vigia.buscar(forzar=True)

    def _cambio_pestania(self, _indice: int = 0):
        clave = self.ribbon.clave()
        # Video sirve igual para la lista y para el LinkGrabber: deja lo que se estaba viendo
        pagina = {"descargas": 0, "organizar": 0, "torrents": 0, "conexion": 0, "grabber": 1, "programa": 2}.get(clave)
        if pagina is None and self.contenido.currentIndex() == 2:
            pagina = 0
        if pagina is not None:
            self.contenido.setCurrentIndex(pagina)
        self.bordes.a_color(tema.COLOR_PESTANIA[clave])
        self._habilitar()

    def _rotular_grabber(self, n: int):
        self.ribbon.setTabText(1, f"LinkGrabber ({n})" if n else "LinkGrabber")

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
        if not DialogoAjustes(self.ajustes, self).exec():
            return
        self.gestor.aplicar_ajustes()
        # Los mismos ajustes están en la ribbon: se vuelve a armar para que coincidan
        QTimer.singleShot(0, self._rehacer_ribbon)

    # ─── Tema ─────────────────────────────────────────────────────────────────

    def _elegir_tema(self, modo: str):
        self._preferencia("tema", modo)
        QTimer.singleShot(0, self._poner_tema)      # el desplegable que avisa se rehace con la ribbon

    def _cambio_windows(self, *_):
        if self.ajustes.tema == "sistema" and not self._cerrada:
            QTimer.singleShot(0, self._poner_tema)

    def _poner_tema(self):
        antes = tema.OSCURO
        tema.aplicar(QApplication.instance(), self.ajustes.tema)
        if tema.OSCURO == antes:
            return
        self.favicones.olvidar()
        self._rehacer_ribbon()
        self.filtros.retemar(self.gestor.descargas)
        self.grabber.retemar()
        self.novedades.setHtml(html_novedades())
        if self.detalle.reproductor is not None:
            self.detalle.reproductor.retemar()
        self.tabla.viewport().update()

    def _rehacer_ribbon(self):
        vieja, clave = self.ribbon, self.ribbon.clave()
        self.ribbon = self._armar_ribbon()
        self.centralWidget().layout().replaceWidget(vieja, self.ribbon)
        vieja.hide()
        vieja.deleteLater()
        self.ribbon.ir_a(clave)
        self.ribbon.currentChanged.connect(self._cambio_pestania)
        self._rotular_grabber(self.grabber.arbol.topLevelItemCount())
        self._estado_actualizacion(self.vigia.estado)
        self._preparar()

    # ─── Arrastrar y soltar ───────────────────────────────────────────────────

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() or e.mimeData().hasText():
            e.acceptProposedAction()

    def dropEvent(self, e):
        datos = e.mimeData()
        texto = "\n".join(u.toString() for u in datos.urls() if not u.isLocalFile()) if datos.hasUrls() else ""
        texto += "\n" + (datos.text() or "")
        torrents = [os.path.normpath(u.toLocalFile()) for u in datos.urls()
                    if u.isLocalFile() and u.toLocalFile().lower().endswith(".torrent")]
        if self.grabber.agregar_texto(texto) + self.grabber.agregar_links(torrents):
            self._ir_al_grabber()

    # ─── Actualizaciones ──────────────────────────────────────────────────────

    def _estado_actualizacion(self, estado):
        if self._aviso_version:
            self._aviso_version = False
            if estado.error:
                QMessageBox.warning(self, "Versión", f"No se pudo comprobar: {estado.error}")
            elif not (estado.hay_nueva or estado.falta_reiniciar):
                QMessageBox.information(self, "Versión", f"Tenés la última versión: {APP_VERSION}.")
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
        self._guardar_vista()
        self.detalle.soltar_vista(final=True)
        self.grabber.cerrar()
        self.favicones.cerrar()
        self.gestor.cerrar()
        self.bandeja.hide()

    def closeEvent(self, e):
        if self._cerrada or not (self.ajustes.cerrar_a_bandeja and self.bandeja.isVisible()):
            self.cerrar_de_verdad()
            e.accept()
            QApplication.quit()
            return
        e.ignore()
        self._guardar_vista()
        if self.detalle.reproductor is not None:
            self.detalle.reproductor.salir_pantalla()
            self.detalle.reproductor.pausar()
        self.hide()
        if not self.ajustes.aviso_bandeja:
            self.ajustes.aviso_bandeja = True
            self.ajustes.guardar()
            self.bandeja.showMessage(APP_NOMBRE, "Sigo bajando acá, en la bandeja. Para cerrarme del todo: clic derecho, "
                                     "Salir. Se cambia en Ajustes.", QIcon(ICONO), 6000)

    # ─── Bandeja del sistema ──────────────────────────────────────────────────

    def mostrar(self):
        self.setWindowState(self.windowState() & ~Qt.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()

    def salir(self):
        self.cerrar_de_verdad()
        QApplication.quit()

    def _armar_menu_bandeja(self):
        m = self.menu_bandeja
        m.clear()
        m.addAction("Abrir Tiniebla Downloader", self.mostrar)
        m.addAction("Pegar links", lambda: (self.mostrar(), self._pegar()))
        m.addSeparator()
        m.addAction("Iniciar todo", self.gestor.iniciar_todo)
        m.addAction("Pausar todo", self.gestor.pausar_todo)
        limite = m.addMenu("Límite general")
        for kbs in LIMITES_KBS:
            a = limite.addAction(formato.velocidad(kbs * 1024) if kbs else "Sin límite",
                                 lambda k=kbs: self._limite_general(k))
            a.setCheckable(True)
            a.setChecked(self.ajustes.limite_kbs == kbs)
        m.addSeparator()
        m.addAction("Salir", self.salir)

    def _limite_general(self, kbs: int):
        self._preferencia("limite_kbs", kbs)
        self._rehacer_ribbon()
