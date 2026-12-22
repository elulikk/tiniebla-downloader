"""
Tiniebla Downloader - Botón «Actualizar Tiniebla Downloader»
============================================================
- `Vigia`: busca sola si hay versión nueva (al minuto de abrir y cada 3 horas) y emite `cambio(Estado)`;
  la ventana prende el botón verde cuando hay una.
- `DialogoActualizar`: qué trae la versión nueva, «Actualizar ahora», la barra con sus pasos y el reinicio.
  Si algo falla, el programa queda como estaba.
Lo de abajo está en tdl/actualizador.py.
"""
import threading
from html import escape

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QProgressBar, QPushButton, QTextBrowser, QVBoxLayout

from tdl import actualizador, changelog
from tdl.actualizador import PASOS, TOPES, Actualizador, Cancelada, ErrorActualizacion, Estado
from tdl.config import APP_NOMBRE, APP_VERSION
from ui import tema

MS_PRIMERA_BUSQUEDA = 60 * 1000
MS_ENTRE_BUSQUEDAS = 3 * 60 * 60 * 1000


class Vigia(QObject):
    cambio = Signal(object)
    _encontrado = Signal(object)

    def __init__(self, ajustes, parent=None):
        super().__init__(parent)
        self.ajustes = ajustes
        self.estado = Estado()
        self._buscando = False
        self._encontrado.connect(self._llego)
        self._reloj = QTimer(self)
        self._reloj.timeout.connect(self.buscar)
        QTimer.singleShot(MS_PRIMERA_BUSQUEDA, self._primera)

    def _primera(self):
        self.buscar()
        self._reloj.start(MS_ENTRE_BUSQUEDAS)

    def buscar(self, forzar: bool = False):
        if self._buscando or not (forzar or self.ajustes.buscar_actualizaciones):
            return
        self._buscando = True
        threading.Thread(target=lambda: self._encontrado.emit(Actualizador().buscar()), daemon=True,
                         name="tdl-vigia").start()

    def _llego(self, estado: Estado):
        self._buscando = False
        self.estado = estado
        self.cambio.emit(estado)


class _Senales(QObject):
    paso = Signal(int, object, str)
    fin = Signal(object, str)        # versión instalada | None, error


class DialogoActualizar(QDialog):
    reiniciar = Signal()

    def __init__(self, estado: Estado, parent=None):
        super().__init__(parent)
        self.estado = estado
        self.setWindowTitle(f"Actualizar {APP_NOMBRE}")
        self.setMinimumSize(560, 460)
        self._act = Actualizador()
        self._act.commit = estado.commit
        self._senales = _Senales()
        self._senales.paso.connect(self._paso)
        self._senales.fin.connect(self._fin)

        titulo = QLabel(f"{APP_NOMBRE} {escape(estado.nueva or '')}")
        titulo.setFont(tema.fuente_titulo(15))
        sub = QLabel(f"Tenés la versión {APP_VERSION}. Mientras se prepara la nueva podés seguir bajando; "
                     "al final se reinicia y las descargas siguen donde estaban.")
        sub.setWordWrap(True)
        sub.setStyleSheet(f"color:{tema.APAGADO}")
        self.novedades = QTextBrowser()
        self.novedades.setHtml(self._html_novedades())
        self.barra = QProgressBar()
        self.barra.setRange(0, 1000)
        self.barra.setValue(0)
        self.barra.hide()
        self.texto_paso = QLabel("")
        self.texto_paso.setObjectName("rotulo")
        self.texto_paso.setWordWrap(True)
        self.boton = QPushButton("Actualizar ahora")
        self.boton.setProperty("variant", "purple")
        self.boton.clicked.connect(self._empezar)
        self.cancelar = QPushButton("Más tarde")
        self.cancelar.clicked.connect(self._cancelar)
        fila = QHBoxLayout()
        fila.addStretch()
        fila.addWidget(self.cancelar)
        fila.addWidget(self.boton)
        lay = QVBoxLayout(self)
        for w in (titulo, sub, self.novedades, self.barra, self.texto_paso):
            lay.addWidget(w)
        lay.addLayout(fila)
        if estado.falta_reiniciar and not estado.hay_nueva:
            self.boton.setText("Reiniciar ahora")

    def _html_novedades(self) -> str:
        if not self.estado.novedades:
            return f"<p style='color:{tema.APAGADO}'>La versión nueva ya está en la carpeta: falta reiniciar.</p>"
        partes = []
        for numero, titulo, resumen, cambios in self.estado.novedades:
            partes.append(f"<h3>{escape(titulo)} <span style='color:{tema.CIAN}'>v{escape(numero)}</span></h3>"
                          f"<p>{escape(resumen)}</p><ul>")
            for tipo, texto in cambios:
                partes.append(f"<li><b>{escape(changelog.TIPOS.get(tipo, tipo))}:</b> {escape(texto)}</li>")
            partes.append("</ul>")
        return "".join(partes)

    def _empezar(self):
        if self.estado.falta_reiniciar and not self.estado.hay_nueva:
            self.reiniciar.emit()
            return
        self.boton.setEnabled(False)
        self.cancelar.setText("Cancelar")
        self.barra.show()

        def trabajo():
            try:
                version = self._act.actualizar(lambda p, f, t: self._senales.paso.emit(p, f, t))
                self._senales.fin.emit(version, "")
            except Cancelada:
                self._senales.fin.emit(None, "Cancelada: quedó todo como estaba.")
            except ErrorActualizacion as e:
                self._senales.fin.emit(None, str(e))
        threading.Thread(target=trabajo, daemon=True, name="tdl-actualizar").start()

    def _paso(self, paso: int, fraccion, texto: str):
        base = TOPES[paso - 1] if paso else 0
        if fraccion is not None:
            self.barra.setValue(int(base + (TOPES[paso] - base) * fraccion))
        else:
            self.barra.setValue(max(self.barra.value(), base + 10))
        self.texto_paso.setText(f"{PASOS[paso]} · {texto}")

    def _fin(self, version, error: str):
        if version:
            self.barra.setValue(1000)
            self.texto_paso.setText(f"Listo: versión {version}. Reiniciando…")
            QTimer.singleShot(800, self.reiniciar.emit)
            return
        self.barra.hide()
        self.texto_paso.setText(error)
        self.texto_paso.setStyleSheet(f"color:{tema.ROJO}")
        self.boton.setEnabled(True)
        self.boton.setText("Probar de nuevo")
        self.cancelar.setText("Cerrar")

    def _cancelar(self):
        if not self.boton.isEnabled() and self.barra.isVisible():
            self._act.cancelar.set()
            self.texto_paso.setText("Cancelando…")
            return
        self.reject()


def reiniciar_app(app, ventana) -> None:
    actualizador.lanzar_reinicio()
    ventana.cerrar_de_verdad()
    app.quit()
