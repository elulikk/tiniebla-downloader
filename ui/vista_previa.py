"""
Tiniebla Downloader - Reproductor integrado
===========================================
Videos, audios e imágenes dentro de la ventana (solapa «Reproductor» del panel de abajo), aunque la descarga siga
en marcha. Qué archivo se abre lo decide tdl/vista_previa.py. Este módulo carga QtMultimedia: se importa recién
con la primera vista previa.

Arranca siempre silenciado. Espacio pausa, M silencia, F o doble clic pasan a pantalla completa y Esc sale.
`soltar` deja libre el archivo y borra la copia temporal: hay que llamarlo antes de moverlo, quitarlo o cerrar.
"""
import os
import threading
import time

from PySide6.QtCore import QEvent, QObject, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QCursor, QPixmap
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (QApplication, QHBoxLayout, QLabel, QPushButton, QSlider, QStackedWidget, QStyle,
                               QVBoxLayout, QWidget)

from tdl import formato, vista_previa
from tdl.motor import LISTA
from ui import iconos, tema

MS_ESCONDER_CONTROLES = 2500
_NO_ALCANZA = ("Con lo que bajó hasta ahora no alcanza para verlo. Algunos archivos guardan el índice al final: "
               "probá más adelante.")


class _Puente(QObject):
    listo = Signal(int, str, bool, str)      # pedido, ruta, si es copia, error


class _Barra(QSlider):
    """Un clic salta ahí mismo, no de a pasos."""

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and self.maximum() > 0:
            v = QStyle.sliderValueFromPosition(self.minimum(), self.maximum(), int(e.position().x()), self.width())
            self.setValue(v)
            self.sliderMoved.emit(v)
        super().mousePressEvent(e)


class _Imagen(QLabel):
    """Una foto que se ajusta al espacio, o un mensaje."""

    def __init__(self):
        super().__init__()
        self.foto = QPixmap()
        self.setAlignment(Qt.AlignCenter)
        self.setWordWrap(True)
        self.setMinimumSize(80, 60)
        self.setStyleSheet("color:#9aa4b2;font-size:12pt;background:#000000")

    def texto(self, texto: str) -> None:
        self.foto = QPixmap()
        self.setText(texto)

    def mostrar(self, foto: QPixmap) -> None:
        self.foto = foto
        self._ajustar()

    def _ajustar(self):
        if not self.foto.isNull():
            self.setPixmap(self.foto.scaled(self.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def sizeHint(self):
        return QSize(320, 180)          # que una foto grande no agrande la ventana

    def minimumSizeHint(self):
        return QSize(80, 60)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._ajustar()


class Reproductor(QWidget):
    suelto = Signal()               # ya no hay nada abierto
    pantalla_cambio = Signal(bool)

    def __init__(self, ajustes, parent=None):
        super().__init__(parent)
        self.ajustes = ajustes
        self.d = None
        self.en_pantalla_completa = False
        self._copia = ""
        self._pedido = 0
        self._cancelar = threading.Event()
        self._hilo: threading.Thread | None = None
        self._mostrando = False             # hay algo a la vista
        self._volver_a, self._en_pausa = 0, False
        self._hogar = None
        self._mouse = None
        self.setObjectName("reproductor")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFocusPolicy(Qt.StrongFocus)

        self.video = QVideoWidget()
        self.imagen = _Imagen()
        self.pila = QStackedWidget()
        self.pila.addWidget(self.imagen)
        self.pila.addWidget(self.video)
        self.pila.setMinimumHeight(60)
        self.aviso = QLabel()
        self.aviso.setWordWrap(True)
        self.aviso.setStyleSheet(f"color:{tema.AMBAR};padding:2px 8px")
        self.aviso.hide()

        self.sonido = QAudioOutput(self)
        self.sonido.setVolume(ajustes.volumen_reproductor / 100)
        self.sonido.setMuted(True)                  # siempre, en cada apertura de la app
        self.reproductor = QMediaPlayer(self)
        self.reproductor.setAudioOutput(self.sonido)
        self.reproductor.setVideoOutput(self.video)

        self.boton = self._boton("Reproducir", "iniciar", self.alternar, "Reproducir o pausar (Espacio)")
        self.barra = _Barra(Qt.Horizontal)
        self.barra.setRange(0, 0)
        self.barra.sliderMoved.connect(self.reproductor.setPosition)
        self.tiempo = QLabel("0s / 0s")
        self.boton_mudo = self._boton("", "mudo", self.alternar_mudo, "Silenciar o activar el sonido (M)")
        self.boton_mudo.setMinimumWidth(116)
        self.volumen = _Barra(Qt.Horizontal)
        self.volumen.setRange(0, 100)
        self.volumen.setValue(ajustes.volumen_reproductor)
        self.volumen.setFixedWidth(110)
        self.volumen.setToolTip("Volumen")
        self.volumen.valueChanged.connect(self._poner_volumen)
        self.recargar = self._boton("Cargar lo nuevo", "reintentar", self.cargar,
                                    "Vuelve a abrir el archivo con lo que bajó desde entonces, sin perder el lugar")
        self.boton_pantalla = self._boton("Pantalla completa", "completa", self.alternar_pantalla,
                                          "Pantalla completa (F o doble clic); Esc para salir")
        for w in (self.barra, self.volumen):
            w.setFocusPolicy(Qt.NoFocus)

        self.controles = QWidget()
        self.controles.setObjectName("controlesReproductor")
        self.controles.setAttribute(Qt.WA_StyledBackground, True)
        fila = QHBoxLayout(self.controles)
        fila.setContentsMargins(8, 4, 8, 4)
        fila.setSpacing(8)
        for w, peso in ((self.boton, 0), (self.barra, 1), (self.tiempo, 0), (self.boton_mudo, 0), (self.volumen, 0),
                        (self.recargar, 0), (self.boton_pantalla, 0)):
            fila.addWidget(w, peso)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.pila, 1)
        lay.addWidget(self.aviso)
        lay.addWidget(self.controles)

        self._puente = _Puente()
        self._puente.listo.connect(self._abrir)
        self.reproductor.errorOccurred.connect(self._fallo)
        self.reproductor.positionChanged.connect(self._posicion)
        self.reproductor.durationChanged.connect(lambda ms: self.barra.setRange(0, ms))
        self.reproductor.mediaStatusChanged.connect(self._cargado)
        self.reproductor.playbackStateChanged.connect(self._estado)
        self._reloj_mouse = QTimer(self)
        self._reloj_mouse.timeout.connect(self._mirar_mouse)
        self._reloj_controles = QTimer(self)
        self._reloj_controles.setSingleShot(True)
        self._reloj_controles.timeout.connect(self._esconder_controles)
        self._pintar_mudo()
        self._habilitar(False)
        # El video es una ventana nativa aparte: sus clics y teclas solo se ven desde la aplicación
        QApplication.instance().installEventFilter(self)

    def _boton(self, texto: str, icono: str, accion, ayuda: str) -> QPushButton:
        b = QPushButton(texto)
        b.setIcon(iconos.icono(icono, tema.TEXTO2))
        b.setToolTip(ayuda)
        b.setFocusPolicy(Qt.NoFocus)       # las teclas son del reproductor, no del último botón tocado
        b.setStyleSheet("padding:3px 10px")
        b.clicked.connect(lambda _=False: accion())
        return b

    def _habilitar(self, medios: bool) -> None:
        for w in (self.boton, self.barra):
            w.setEnabled(medios)

    # ─── Abrir y soltar ───────────────────────────────────────────────────────

    def abrir(self, d) -> None:
        if d is not self.d:
            self.soltar()
            self.d = d
            self.imagen.texto("Preparando…")
            self.pila.setCurrentWidget(self.imagen)
        self.cargar()

    def cargar(self) -> None:
        """Prepara el archivo en otro hilo. Lo que se está viendo sigue hasta que llegue lo nuevo."""
        d = self.d
        if d is None:
            return
        self._cortar_preparacion()
        self.aviso.hide()
        self.recargar.setEnabled(False)
        self.recargar.setVisible(d.estado != LISTA)
        puente, pedido, cancelar = self._puente, self._pedido, self._cancelar

        def preparar():
            try:
                ruta, copia = vista_previa.preparar(d, cancelar)
                error = ""
            except (RuntimeError, OSError) as e:
                ruta, copia, error = "", False, str(e)
            if cancelar.is_set():
                if copia:
                    _borrar(ruta, esperar=True)
                return
            try:
                puente.listo.emit(pedido, ruta, copia, error)
            except RuntimeError:
                pass        # se cerró el programa
        self._hilo = threading.Thread(target=preparar, daemon=True, name="tdl-vista")
        self._hilo.start()

    def _cortar_preparacion(self) -> None:
        self._cancelar.set()
        if self._hilo:
            self._hilo.join(5)      # mientras copia tiene abierto el parcial, y eso frena a la descarga
        self._cancelar = threading.Event()
        self._pedido += 1

    def _abrir(self, pedido: int, ruta: str, copia: bool, error: str) -> None:
        if pedido != self._pedido or self.d is None:      # llegó tarde
            if copia:
                _borrar(ruta)
            return
        self.recargar.setEnabled(True)
        if error:
            self._mensaje(error)
            return
        if vista_previa.extension(ruta) in vista_previa.IMAGENES:
            foto = QPixmap(ruta)        # se lee entera: el archivo queda libre
            if copia:
                _borrar(ruta)
            if foto.isNull():
                self._mensaje("Todavía no alcanza para ver la imagen.")
                return
            self.imagen.mostrar(foto)
            self.pila.setCurrentWidget(self.imagen)
            self._mostrando = True
            self._habilitar(False)
            return
        self._volver_a = self.reproductor.position()
        self._en_pausa = self.reproductor.playbackState() == QMediaPlayer.PausedState
        vieja, self._copia = self._copia, ruta if copia else ""
        self.reproductor.setSource(QUrl.fromLocalFile(ruta))
        if vieja:
            _borrar(vieja)
        if not self._mostrando:
            self.pila.setCurrentWidget(self.video)
        self._habilitar(True)
        self.reproductor.play()

    def soltar(self, final: bool = False) -> None:
        """Deja libre el archivo y borra la copia. `final`: el programa se cierra, no hay un «después»."""
        habia = self.d is not None
        self.salir_pantalla()
        self._cortar_preparacion()
        self.d, self._mostrando, self._volver_a, self._en_pausa = None, False, 0, False
        self.reproductor.stop()
        self.reproductor.setSource(QUrl())
        copia, self._copia = self._copia, ""
        if copia:
            _borrar(copia, esperar=final)
        self.imagen.texto("")
        self.aviso.hide()
        self.barra.setRange(0, 0)
        self.tiempo.setText("0s / 0s")
        self._habilitar(False)
        if habia:
            self.suelto.emit()

    def actualizar(self) -> None:
        """Desde el reloj de la ventana."""
        if self.d is not None:
            self.recargar.setVisible(self.d.estado != LISTA)

    def _cargado(self, estado):
        if estado != QMediaPlayer.LoadedMedia or self.d is None:
            return
        self._mostrando = True
        if self.reproductor.hasVideo():
            self.pila.setCurrentWidget(self.video)
        else:
            self.imagen.texto(f"♪  {self.d.nombre}")
            self.pila.setCurrentWidget(self.imagen)
        if self._volver_a:
            self.reproductor.setPosition(self._volver_a)
        if self._en_pausa:
            self.reproductor.pause()

    def _fallo(self, *_):
        if self.d is not None and self.reproductor.position() == 0:    # si ya se veía, llegó al final de lo bajado
            self._mostrando = False
            self._mensaje(_NO_ALCANZA)

    def _mensaje(self, texto: str) -> None:
        if self._mostrando:             # no se tapa lo que ya se ve
            self.aviso.setText(texto)
            self.aviso.show()
        else:
            self.imagen.texto(texto)
            self.pila.setCurrentWidget(self.imagen)
            self._habilitar(False)

    # ─── Controles ────────────────────────────────────────────────────────────

    def alternar(self) -> None:
        if self.reproductor.playbackState() == QMediaPlayer.PlayingState:
            self.reproductor.pause()
        elif not self.reproductor.source().isEmpty():
            self.reproductor.play()

    def pausar(self) -> None:
        if self.reproductor.playbackState() == QMediaPlayer.PlayingState:
            self.reproductor.pause()
        self._en_pausa = True

    def _estado(self, estado):
        andando = estado == QMediaPlayer.PlayingState
        self.boton.setText("Pausar" if andando else "Reproducir")
        self.boton.setIcon(iconos.icono("pausar" if andando else "iniciar", tema.TEXTO2))

    def _posicion(self, ms: int):
        if not self.barra.isSliderDown():
            self.barra.setValue(ms)
        self.tiempo.setText(f"{formato.tiempo(ms / 1000) or '0s'} / "
                            f"{formato.tiempo(self.reproductor.duration() / 1000) or '0s'}")

    def alternar_mudo(self) -> None:
        self.sonido.setMuted(not self.sonido.isMuted())
        self._pintar_mudo()

    def _poner_volumen(self, valor: int):
        self.sonido.setVolume(valor / 100)
        self.sonido.setMuted(False)         # mover el volumen es pedir sonido
        self.ajustes.volumen_reproductor = valor
        self._pintar_mudo()

    def _pintar_mudo(self):
        mudo = self.sonido.isMuted()
        self.boton_mudo.setText("Silenciado" if mudo else "Con sonido")
        self.boton_mudo.setIcon(iconos.icono("mudo" if mudo else "sonido", tema.AMBAR if mudo else tema.VERDE))
        self.boton_mudo.setStyleSheet(
            "padding:3px 10px;" + (f"color:{tema.AMBAR};border-color:{tema.AMBAR};font-weight:bold" if mudo else ""))

    def _estilo_pantalla(self) -> None:
        self.setStyleSheet("QWidget#reproductor { background: #000000; }"
                           f"QWidget#controlesReproductor {{ background: {tema.FONDO}; }}")

    def retemar(self) -> None:
        andando = self.reproductor.playbackState() == QMediaPlayer.PlayingState
        for b, icono in ((self.boton, "pausar" if andando else "iniciar"), (self.recargar, "reintentar"),
                         (self.boton_pantalla, "ventana" if self.en_pantalla_completa else "completa")):
            b.setIcon(iconos.icono(icono, tema.TEXTO2))
        self.aviso.setStyleSheet(f"color:{tema.AMBAR};padding:2px 8px")
        self._pintar_mudo()
        if self.en_pantalla_completa:
            self._estilo_pantalla()

    # ─── Pantalla completa ────────────────────────────────────────────────────

    def alternar_pantalla(self) -> None:
        if self.en_pantalla_completa:
            self.salir_pantalla()
        else:
            self.entrar_pantalla()

    def entrar_pantalla(self) -> None:
        if self.en_pantalla_completa or self.d is None or self.parentWidget() is None:
            return
        self._hogar = self.parentWidget()
        pantalla = self._hogar.window().screen()      # el monitor donde está la ventana
        self._hogar.layout().removeWidget(self)
        self.en_pantalla_completa = True
        self.setParent(None)
        self.setWindowFlags(Qt.Window)
        self.setWindowTitle(f"Reproductor · {self.d.nombre}")
        self._estilo_pantalla()
        self.setScreen(pantalla)
        self.setGeometry(pantalla.geometry())
        self.showFullScreen()
        self.activateWindow()
        self.setFocus()
        self.boton_pantalla.setText("Salir")
        self.boton_pantalla.setIcon(iconos.icono("ventana", tema.TEXTO2))
        self._mouse = QCursor.pos()
        self._reloj_mouse.start(150)
        self._mostrar_controles()
        self.pantalla_cambio.emit(True)

    def salir_pantalla(self) -> None:
        """Vuelve a su lugar. La ventana principal no se tocó: sigue maximizada o no, como estaba."""
        if not self.en_pantalla_completa:
            return
        self.en_pantalla_completa = False
        self._reloj_mouse.stop()
        self._reloj_controles.stop()
        self._mostrar_cursor()
        self.controles.show()
        self.hide()
        self.setStyleSheet("")
        self.setWindowFlags(Qt.Widget)
        self.setParent(self._hogar)
        self._hogar.layout().addWidget(self)
        self.show()
        self.boton_pantalla.setText("Pantalla completa")
        self.boton_pantalla.setIcon(iconos.icono("completa", tema.TEXTO2))
        self._hogar.window().activateWindow()
        self.setFocus()
        self.pantalla_cambio.emit(False)

    def _mirar_mouse(self):
        ahora = QCursor.pos()
        if ahora != self._mouse:
            self._mouse = ahora
            self._mostrar_controles()

    def _mostrar_controles(self):
        self._mostrar_cursor()
        self.controles.show()
        self._reloj_controles.start(MS_ESCONDER_CONTROLES)

    def _esconder_controles(self):
        if not self.en_pantalla_completa:
            return
        if self.controles.underMouse() or self.barra.isSliderDown():
            self._reloj_controles.start(MS_ESCONDER_CONTROLES)
            return
        self.controles.hide()
        QApplication.setOverrideCursor(Qt.BlankCursor)

    @staticmethod
    def _mostrar_cursor():
        while QApplication.overrideCursor() is not None:
            QApplication.restoreOverrideCursor()

    # ─── Teclado y mouse ──────────────────────────────────────────────────────

    def _tecla(self, tecla: int) -> bool:
        acciones = {Qt.Key_Space: self.alternar, Qt.Key_M: self.alternar_mudo, Qt.Key_F: self.alternar_pantalla}
        if self.en_pantalla_completa:
            acciones[Qt.Key_Escape] = self.salir_pantalla
        if tecla not in acciones:
            return False
        acciones[tecla]()
        return True

    def keyPressEvent(self, e):
        if not self._tecla(e.key()):
            super().keyPressEvent(e)

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.LeftButton and self.pila.geometry().contains(e.position().toPoint()):
            self.alternar_pantalla()

    def eventFilter(self, origen, evento):
        tipo = evento.type()
        if tipo not in (QEvent.KeyPress, QEvent.MouseButtonPress, QEvent.MouseButtonDblClick) \
                or origen.metaObject().className() != "QVideoWindow":
            return False
        if tipo == QEvent.KeyPress:
            return self._tecla(evento.key())
        if evento.button() != Qt.LeftButton:
            return False
        self.setFocus()
        if tipo == QEvent.MouseButtonDblClick:
            self.alternar_pantalla()
            return True
        return False

    def closeEvent(self, e):
        if self.en_pantalla_completa:       # Alt+F4 en pantalla completa: solo sale de ella
            e.ignore()
            self.salir_pantalla()
        else:
            super().closeEvent(e)


def _borrar(ruta: str, esperar: bool = False, intentos: int = 10) -> None:
    """El reproductor puede tardar un instante en soltar la copia."""
    try:
        os.remove(ruta)
    except FileNotFoundError:
        pass
    except OSError:
        if intentos:
            if esperar:
                time.sleep(0.1)
                _borrar(ruta, True, intentos - 1)
            else:
                QTimer.singleShot(500, lambda: _borrar(ruta, False, intentos - 1))
