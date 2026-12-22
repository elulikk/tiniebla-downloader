"""
Tiniebla Downloader - Ventana de vista previa
=============================================
Reproduce videos y audios, y muestra imágenes, aunque la descarga siga en marcha. Qué archivo se abre lo decide
tdl/vista_previa.py.
"""
import os
import threading

from PySide6.QtCore import QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QSlider, QStackedWidget, QVBoxLayout

from tdl import formato, vista_previa
from tdl.motor import LISTA
from ui import tema


class _Puente(QObject):
    listo = Signal(str, bool, str)      # ruta, si es copia, error


class DialogoVistaPrevia(QDialog):
    def __init__(self, d, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Vista previa · {d.nombre or d.url[:80]}")
        self.resize(860, 580)
        self.d = d
        self._copia = ""
        self._volver_a = 0
        self._cerrado = False
        self.video = QVideoWidget()
        self.imagen = QLabel("Preparando…")
        self.imagen.setAlignment(Qt.AlignCenter)
        self.imagen.setWordWrap(True)
        self.pila = QStackedWidget()
        self.pila.addWidget(self.imagen)
        self.pila.addWidget(self.video)
        self.sonido = QAudioOutput(self)
        self.sonido.setVolume(0.7)
        self.reproductor = QMediaPlayer(self)
        self.reproductor.setAudioOutput(self.sonido)
        self.reproductor.setVideoOutput(self.video)
        self.reproductor.errorOccurred.connect(self._fallo)
        self.reproductor.positionChanged.connect(self._posicion)
        self.reproductor.durationChanged.connect(lambda ms: self.barra.setRange(0, ms))
        self.reproductor.mediaStatusChanged.connect(self._cargado)
        self.reproductor.playbackStateChanged.connect(lambda e: self.boton.setText(
            "Pausar" if e == QMediaPlayer.PlayingState else "Reproducir"))

        self.boton = QPushButton("Reproducir")
        self.boton.clicked.connect(self._alternar)
        self.barra = QSlider(Qt.Horizontal)
        self.barra.sliderMoved.connect(self.reproductor.setPosition)
        self.tiempo = QLabel()
        volumen = QSlider(Qt.Horizontal)
        volumen.setRange(0, 100)
        volumen.setValue(70)
        volumen.setMaximumWidth(90)
        volumen.setToolTip("Volumen")
        volumen.valueChanged.connect(lambda v: self.sonido.setVolume(v / 100))
        self.recargar = QPushButton("Cargar lo nuevo")
        self.recargar.setToolTip("Vuelve a abrir el archivo con lo que bajó desde entonces")
        self.recargar.clicked.connect(self.cargar)
        self.recargar.setVisible(d.estado != LISTA)
        abajo = QHBoxLayout()
        for w, peso in ((self.boton, 0), (self.barra, 1), (self.tiempo, 0), (volumen, 0), (self.recargar, 0)):
            abajo.addWidget(w, peso)
        lay = QVBoxLayout(self)
        lay.addWidget(self.pila, 1)
        lay.addLayout(abajo)
        self._puente = _Puente()
        self._puente.listo.connect(self._abrir)
        self.cargar()

    def cargar(self):
        self._volver_a = self.reproductor.position()
        self._soltar()
        self.recargar.setEnabled(False)
        puente, d = self._puente, self.d

        def preparar():
            try:
                ruta, copia = vista_previa.preparar(d)
                puente.listo.emit(ruta, copia, "")
            except (RuntimeError, OSError) as e:
                puente.listo.emit("", False, str(e))
        threading.Thread(target=preparar, daemon=True, name="tdl-vista").start()

    def _abrir(self, ruta: str, copia: bool, error: str):
        self._copia = ruta if copia else ""
        if self._cerrado:
            self._soltar()
            return
        self.recargar.setEnabled(True)
        if error:
            self._mensaje(error)
        elif vista_previa.extension(ruta) in vista_previa.IMAGENES:
            foto = QPixmap(ruta)
            if foto.isNull():
                self._mensaje("Todavía no alcanza para ver la imagen.")
            else:
                self.imagen.setPixmap(foto.scaled(self.pila.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))
                self.pila.setCurrentWidget(self.imagen)
            self.boton.setEnabled(False)
        else:
            self.pila.setCurrentWidget(self.video)
            self.reproductor.setSource(QUrl.fromLocalFile(ruta))
            self.reproductor.play()

    def _cargado(self, estado):
        if estado != QMediaPlayer.LoadedMedia:
            return
        if not self.reproductor.hasVideo():
            self._mensaje(f"♪  {self.d.nombre}")
        if self._volver_a:
            self.reproductor.setPosition(self._volver_a)

    def _fallo(self, *_):
        if self.reproductor.position() == 0:        # si ya se veía, es que llegó al final de lo bajado
            self._mensaje("Con lo que bajó hasta ahora no alcanza para verlo. Algunos archivos guardan el índice al "
                          "final: probá más adelante.")

    def _mensaje(self, texto: str):
        self.imagen.setText(texto)
        self.imagen.setStyleSheet(f"color:{tema.APAGADO};font-size:12pt")
        self.pila.setCurrentWidget(self.imagen)

    def _posicion(self, ms: int):
        if not self.barra.isSliderDown():
            self.barra.setValue(ms)
        self.tiempo.setText(f"{formato.tiempo(ms / 1000)} / {formato.tiempo(self.reproductor.duration() / 1000)}")

    def _alternar(self):
        if self.reproductor.playbackState() == QMediaPlayer.PlayingState:
            self.reproductor.pause()
        else:
            self.reproductor.play()

    def _soltar(self):
        self.reproductor.stop()
        self.reproductor.setSource(QUrl())
        copia, self._copia = self._copia, ""
        if copia:
            # El reproductor suelta el archivo un instante después
            QTimer.singleShot(500, lambda: _borrar(copia))

    def done(self, r):
        self._cerrado = True
        self._soltar()
        super().done(r)


def _borrar(ruta: str, intentos: int = 10) -> None:
    try:
        os.remove(ruta)
    except FileNotFoundError:
        pass
    except OSError:
        if intentos:
            QTimer.singleShot(1000, lambda: _borrar(ruta, intentos - 1))
