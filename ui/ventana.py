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
                               QHeaderView, QInputDialog, QLabel, QMainWindow, QMenu, QMessageBox, QPushButton, QSpinBox,
                               QStackedWidget, QSystemTrayIcon, QTableView, QToolButton, QVBoxLayout, QWidget)

from tdl import formato, videos, vista_previa
from tdl.config import APP_NOMBRE, APP_VERSION, CARPETA_ASSETS, ESTUDIO, ICONO, Ajustes
from tdl.motor import BAJANDO, COLA, ERROR, ESPERA, LISTA, PAUSADA, PRIORIDADES, Gestor
from ui import tema
from ui.bordes import Bordes
from ui.dialogo_actualizar import DialogoActualizar, Vigia, reiniciar_app
from ui.dialogos import DialogoAcerca, DialogoAjustes, DialogoPlugins, pestania_novedades
from ui.elegir import DialogoEtiquetas, DialogoFormato, DialogoPares
from ui.favicones import Favicones
from ui.pestania_grabber import PestaniaGrabber
from ui.ribbon import Grupo, Ribbon, combo
from ui.tabla_descargas import (COL_ETIQUETAS, COL_NOMBRE, COL_PROGRESO, COL_TIPO, COLUMNAS, DelegadoEtiquetas, DelegadoProgreso, DelegadoTipo,
                                ModeloDescargas)

MS_RELOJ = 500
LIMITES_KBS = (0, 100, 250, 500, 1024, 2048, 5120, 10240)


class Ventana(QMainWindow):
    def __init__(self, ajustes: Ajustes):
        super().__init__()
        self.ajustes = ajustes
        self.gestor = Gestor(ajustes)
        self.gestor.al_terminar = self._termino
        self._cerrada = False
        self._ignorar_portapapeles = False
        self._aviso_version = False
        self._terminadas_pendientes: list = []
        self.setWindowTitle(f"{APP_NOMBRE} {APP_VERSION}")
        self.setWindowIcon(QIcon(ICONO))
        self.resize(1180, 700)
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
        for w in (self._lista_descargas(), self.grabber, pestania_novedades()):
            self.contenido.addWidget(w)
        self.ribbon = self._armar_ribbon()
        lay.addWidget(self.ribbon)
        lay.addWidget(self.contenido, 1)
        lay.addWidget(self._barra_estado())
        self.setCentralWidget(central)
        self.bordes = Bordes(central, QColor(tema.COLOR_PESTANIA["descargas"]))
        self.ribbon.currentChanged.connect(self._cambio_pestania)
        self.tabla.selectionModel().selectionChanged.connect(lambda *_: self._habilitar())
        self.modelo.modelReset.connect(self._habilitar)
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
        marca.setContentsMargins(10, 0, 8, 0)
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
            control.boton("De cero", "reintentar", lambda: self._sobre_seleccion(g.reintentar),
                          ayuda="Empezar de cero las elegidas")]
        cola = Grupo("Cola")
        cola.boton("Iniciar todo", "iniciar_todo", g.iniciar_todo, tema.VERDE)
        cola.boton("Pausar todo", "pausar_todo", g.pausar_todo, tema.AMBAR)
        lista = Grupo("Lista")
        self._con_seleccion.append(lista.boton("Quitar", "quitar", lambda: self._quitar(False), tema.ROJO,
                                               "Quitar de la lista (los archivos quedan)"))
        lista.boton("Limpiar", "limpiar", g.quitar_terminadas, ayuda="Quitar las terminadas de la lista")
        lista.boton("Carpeta", "carpeta", lambda: self._abrir(a.carpeta_descargas), ayuda="Abrir la carpeta de descargas")
        ver = Grupo("Ver")
        self._filtros = {}
        for tipo, texto, icono, c in (("", "Todo", "todo", tema.TEXTO2), ("http", "Archivos", "archivo", color["http"]),
                                      ("video", "Videos", "video", color["video"]),
                                      ("torrent", "Torrents", "torrent", color["torrent"])):
            b = ver.boton(texto, icono, color=c)
            b.setCheckable(True)
            b.setChecked(tipo == "")
            b.setAutoExclusive(True)
            b.clicked.connect(lambda _=False, t=tipo: self._filtrar(t))
            self._filtros[tipo] = b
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
        self.boton_secuencial = marcha.boton("En orden", "secuencial", self._secuencial, "#14b8a6",
                                             "De principio a fin, con una sola conexión: sirve para ir viéndolo")
        self.boton_secuencial.setCheckable(True)
        etiquetas = Grupo("Etiquetas")
        self._con_elegidas += [self.boton_limite,
                               etiquetas.boton("Etiquetar", "etiqueta", self._etiquetar, "#14b8a6")]
        self.combo_etiqueta = combo({"": "Todas"}, "", self._filtrar_etiqueta, 130)
        etiquetas.campos([("Mostrar", self.combo_etiqueta)])
        previa = Grupo("Ver")
        self.boton_previa = previa.boton("Vista previa", "ver", self._vista_previa, color["video"],
                                         "Ver o escuchar lo que ya bajó")
        r.pestania("organizar", "Organizar", prioridad, marcha, etiquetas, previa)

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
        r.pestania("programa", "Programa", programa)
        return r

    def _lista_descargas(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(12, 12, 12, 12)
        self.modelo = ModeloDescargas(self.gestor, self.favicones, self)
        self.tabla = QTableView()
        self.tabla.setModel(self.modelo)
        self.tabla.setItemDelegateForColumn(COL_TIPO, DelegadoTipo(self.tabla))
        self.tabla.setItemDelegateForColumn(COL_ETIQUETAS, DelegadoEtiquetas(self.tabla))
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
        for col, ancho in zip([c for c in range(len(COLUMNAS)) if c != COL_NOMBRE],
                              (98, 270, 74, 110, 80, 66, 180, 110, 70)):
            cab.setSectionResizeMode(col, QHeaderView.Interactive)
            cab.resizeSection(col, ancho)

        borrar = QAction(self.tabla)
        borrar.setShortcut(QKeySequence.Delete)
        borrar.triggered.connect(lambda: self._quitar(False))
        self.tabla.addAction(borrar)

        self.vacio = QLabel("Todavía no hay descargas.\nCopiá un link o arrastralo acá, o usá «Agregar».")
        self._texto_vacio = self.vacio.text()
        self.vacio.setAlignment(Qt.AlignCenter)
        self.vacio.setStyleSheet(f"color:{tema.APAGADO2};font-size:12pt;background:transparent")

        lay.addWidget(self.tabla, 1)
        lay.addWidget(self.vacio, 1)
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
        self._refrescar_etiquetas()
        self.modelo.refrescar()
        hay = self.modelo.rowCount() > 0
        self.vacio.setText("Ninguna descarga coincide con el filtro." if self.gestor.descargas else self._texto_vacio)
        self.tabla.setVisible(hay)
        self.vacio.setVisible(not hay)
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
        prioridad = m.addMenu("Prioridad")
        for n, texto in PRIORIDADES.items():
            a = prioridad.addAction(texto, lambda n=n: self._cambiar(prioridad=n))
            a.setCheckable(True)
            a.setChecked(all(x.prioridad == n for x in elegidas))
        limite = m.addMenu("Límite de velocidad")
        self._llenar_limites(limite)
        m.addAction("Etiquetas…", self._etiquetar)
        if len(elegidas) == 1 and vista_previa.se_puede(elegidas[0]):
            m.addAction("Vista previa", self._vista_previa)
        m.addSeparator()
        m.addAction("Empezar de cero", lambda: self._sobre_seleccion(self.gestor.reintentar))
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

    def _filtrar(self, tipo: str):
        self.modelo.filtro = tipo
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

    def _todas_las_etiquetas(self) -> list[str]:
        return sorted({e for d in self.gestor.descargas for e in d.etiquetas}, key=str.lower)

    def _etiquetar(self):
        elegidas = self._seleccionadas()
        if not elegidas:
            return
        dialogo = DialogoEtiquetas(elegidas, self._todas_las_etiquetas(), self)
        if dialogo.exec():
            for d in elegidas:
                self.gestor.cambiar(d, etiquetas=dialogo.para(d))
            self._tick()

    def _filtrar_etiqueta(self, etiqueta: str):
        self.modelo.etiqueta = etiqueta or ""
        self._tick()

    def _refrescar_etiquetas(self):
        """El desplegable tiene las que están en uso; si la filtrada desaparece, vuelve a «Todas»."""
        c, hay = self.combo_etiqueta, ["", *self._todas_las_etiquetas()]
        if [c.itemData(i) for i in range(c.count())] == hay:
            return
        if self.modelo.etiqueta not in hay:
            self.modelo.etiqueta = ""
        c.blockSignals(True)
        c.clear()
        for e in hay:
            c.addItem(e or "Todas", e)
        c.setCurrentIndex(c.findData(self.modelo.etiqueta))
        c.blockSignals(False)

    def _vista_previa(self):
        elegidas = self._seleccionadas()
        if len(elegidas) == 1:
            from ui.vista_previa import DialogoVistaPrevia      # carga el reproductor solo si se usa
            DialogoVistaPrevia(elegidas[0], self).exec()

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

    def _rehacer_ribbon(self):
        vieja, clave = self.ribbon, self.ribbon.clave()
        self.ribbon = self._armar_ribbon()
        self.centralWidget().layout().replaceWidget(vieja, self.ribbon)
        vieja.hide()
        vieja.deleteLater()
        self.ribbon.ir_a(clave)
        self.ribbon.currentChanged.connect(self._cambio_pestania)
        self._rotular_grabber(self.grabber.arbol.topLevelItemCount())
        self._filtros[self.modelo.filtro].setChecked(True)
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
