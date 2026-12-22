"""
Tiniebla Downloader - Ajustes, Acerca de y Novedades
====================================================
"""
import os
from html import escape

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
                               QGroupBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSpinBox, QTextBrowser,
                               QVBoxLayout)

from tdl import changelog, extractor, plugins, videos
from tdl.config import (APP_NOMBRE, APP_VERSION, CARPETA_ASSETS, ESTUDIO, UBICACION, Ajustes)
from ui import tema


# ─── Novedades ────────────────────────────────────────────────────────────────

def html_novedades(versiones=changelog.VERSIONES) -> str:
    colores = {"nuevo": tema.VERDE, "mejora": tema.AZUL, "arreglo": tema.AMBAR}
    mono = tema.fuente_mono()
    partes = [f"<div style='font-family:Segoe UI;color:{tema.TEXTO}'>"]
    for v in versiones:
        partes.append(
            f"<h2 style='color:{tema.TEXTO};margin-bottom:0'>{escape(v.titulo)} "
            f"<span style='font-family:{mono};font-size:11pt;color:{tema.CIAN}'>v{escape(v.numero)}</span></h2>"
            f"<p style='color:{tema.APAGADO};font-family:{mono};font-size:9pt;margin-top:2px'>{escape(v.fecha)}</p>"
            f"<p>{escape(v.resumen)}</p><table cellspacing='0' cellpadding='3'>")
        for tipo, texto in v.cambios:
            partes.append(
                f"<tr><td valign='top' style='font-family:{mono};font-size:8.5pt;color:{colores.get(tipo, tema.APAGADO)};"
                f"padding-right:10px'>{escape(changelog.TIPOS.get(tipo, tipo)).upper()}</td>"
                f"<td>{escape(texto)}</td></tr>")
        partes.append(f"</table><hr style='border:0;border-top:1px solid {tema.BORDE}'>")
    partes.append("</div>")
    return "".join(partes)


def pestania_novedades() -> QTextBrowser:
    t = QTextBrowser()
    t.setOpenExternalLinks(True)
    t.setHtml(html_novedades())
    t.setStyleSheet("QTextBrowser { padding: 16px; border: none; }")
    return t


# ─── Acerca de ────────────────────────────────────────────────────────────────

class DialogoAcerca(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Acerca de {APP_NOMBRE}")
        self.setMinimumWidth(500)
        logo = QLabel()
        logo.setPixmap(QPixmap(os.path.join(CARPETA_ASSETS, "icono.png")).scaled(
            120, 120, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        logo.setAlignment(Qt.AlignCenter)
        nombre = QLabel(APP_NOMBRE)
        nombre.setFont(tema.fuente_titulo(17))
        nombre.setAlignment(Qt.AlignCenter)
        mono = tema.fuente_mono()
        version = QLabel(f"<span style='font-family:{mono};color:{tema.CIAN}'>versión {APP_VERSION}</span>")
        version.setAlignment(Qt.AlignCenter)
        texto = QLabel(
            f"<p style='text-align:center'>Gestor de descargas hecho por <b>{ESTUDIO}</b>.<br>"
            f"<span style='color:{tema.APAGADO}'>{UBICACION}</span></p>"
            f"<p style='color:{tema.APAGADO};font-size:9pt'>"
            "Créditos y licencias:<br>"
            "• Python y PySide6 / Qt (LGPL)<br>"
            "• requests (Apache 2.0) para las descargas HTTP<br>"
            "• yt-dlp (Unlicense) para los videos, y ffmpeg si está instalado<br>"
            "• libtorrent (BSD) para los torrents<br>"
            "• py7zr (LGPL) y 7-Zip para extraer .7z y .rar<br><br>"
            "Inspirado en las ideas de JDownloader 2 (AppWork GmbH). Tiniebla Downloader está escrito de cero "
            "y no comparte código con él.</p>")
        texto.setWordWrap(True)
        texto.setTextFormat(Qt.RichText)
        cerrar = QDialogButtonBox(QDialogButtonBox.Close)
        cerrar.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 24, 24, 16)
        for w in (logo, nombre, version, texto, cerrar):
            lay.addWidget(w)


# ─── Plugins ─────────────────────────────────────────────────────────────────

class DialogoPlugins(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Servidores y plugins")
        self.resize(560, 440)
        t = QTextBrowser()
        filas = "".join(f"<li><b>{escape(p.titulo or p.nombre)}</b></li>" for p in plugins.todos())
        errores = "".join(f"<li style='color:{tema.ROJO2}'>{escape(n)}: {escape(e)}</li>"
                          for n, e in plugins.errores.items())
        t.setHtml(f"<h3>Con plugin propio</h3><ul>{filas}</ul>"
                  + (f"<h3>No se pudieron cargar</h3><ul>{errores}</ul>" if errores else "")
                  + "<h3>Sin plugin</h3><p>Links directos HTTP y HTTPS, videos de los sitios que conoce yt-dlp, "
                  "HLS y DASH, torrents y magnet.</p>"
                  f"<h3>Agregar los tuyos</h3><p>Los .py van en <code>{escape(plugins.carpeta_propios())}</code> y se "
                  "cargan al abrir. Corren con los permisos del programa: poné solo los que conozcas.</p>")
        cerrar = QDialogButtonBox(QDialogButtonBox.Close)
        cerrar.button(QDialogButtonBox.Close).setText("Cerrar")
        cerrar.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(t)
        lay.addWidget(cerrar)


# ─── Ajustes ──────────────────────────────────────────────────────────────────

class DialogoAjustes(QDialog):
    def __init__(self, ajustes: Ajustes, parent=None):
        super().__init__(parent)
        self.ajustes = ajustes
        self.setWindowTitle("Ajustes")
        self.setMinimumWidth(560)

        self.carpeta = QLineEdit(ajustes.carpeta_descargas)
        elegir = QPushButton("Elegir…")
        elegir.clicked.connect(self._elegir_carpeta)
        fila_carpeta = QHBoxLayout()
        fila_carpeta.addWidget(self.carpeta)
        fila_carpeta.addWidget(elegir)

        self.simultaneas = QSpinBox()
        self.simultaneas.setRange(1, 10)
        self.simultaneas.setValue(ajustes.simultaneas)
        self.segmentos = QSpinBox()
        self.segmentos.setRange(1, 16)
        self.segmentos.setValue(ajustes.segmentos)
        self.segmentos.setToolTip("Conexiones por archivo. Más conexiones suele ser más rápido; algunos servidores "
                                  "limitan cuántas aceptan.")
        self.limite = QSpinBox()
        self.limite.setRange(0, 1_000_000)
        self.limite.setSingleStep(256)
        self.limite.setSuffix(" KB/s")
        self.limite.setSpecialValueText("Sin límite")
        self.limite.setValue(ajustes.limite_kbs)

        red = QGroupBox("Descargas")
        f1 = QFormLayout(red)
        f1.addRow("Carpeta:", fila_carpeta)
        f1.addRow("Descargas a la vez:", self.simultaneas)
        f1.addRow("Conexiones por archivo:", self.segmentos)
        f1.addRow("Límite de velocidad:", self.limite)

        self.cookies = QComboBox()
        for clave, texto in videos.NAVEGADORES.items():
            self.cookies.addItem(texto, clave)
        self.cookies.setCurrentIndex(max(0, self.cookies.findData(ajustes.cookies_navegador)))
        self.archivo_cookies = QLineEdit(ajustes.cookies_archivo)
        self.archivo_cookies.setPlaceholderText("Solo si elegiste «Archivo cookies.txt»")
        buscar = QPushButton("Elegir…")
        buscar.clicked.connect(self._elegir_cookies)
        fila_cookies = QHBoxLayout()
        fila_cookies.addWidget(self.archivo_cookies)
        fila_cookies.addWidget(buscar)
        nota = QLabel("Para videos que piden cuenta o verificar la edad. Se usan solo con el sitio del video. Chrome y "
                      "Edge suelen bloquear la lectura: Firefox anda mejor.")
        nota.setWordWrap(True)
        nota.setStyleSheet(f"color:{tema.APAGADO};font-size:9pt")
        video = QGroupBox("Videos")
        f2 = QFormLayout(video)
        f2.addRow("Cookies de:", self.cookies)
        f2.addRow("cookies.txt:", fila_cookies)
        f2.addRow(nota)

        self.extraer = QCheckBox("Extraer .zip / .7z / .rar / .tar al terminar")
        self.extraer.setChecked(ajustes.auto_extraer)
        self.borrar = QCheckBox("Borrar el archivo comprimido después de extraerlo")
        self.borrar.setChecked(ajustes.borrar_tras_extraer)
        self.portapapeles = QCheckBox("Vigilar el portapapeles (LinkGrabber)")
        self.portapapeles.setChecked(ajustes.vigilar_portapapeles)
        self.actualizaciones = QCheckBox("Buscar versiones nuevas sola (cada 3 horas)")
        self.actualizaciones.setChecked(ajustes.buscar_actualizaciones)
        self.a_bandeja = QCheckBox("Al cerrar la ventana, seguir bajando en la bandeja del sistema")
        self.a_bandeja.setChecked(ajustes.cerrar_a_bandeja)
        self.en_bandeja = QCheckBox("Abrir directo en la bandeja, sin mostrar la ventana")
        self.en_bandeja.setChecked(ajustes.abrir_en_bandeja)
        otros = QGroupBox("Varios")
        lo = QVBoxLayout(otros)
        for w in (self.extraer, self.borrar, self.portapapeles, self.a_bandeja, self.en_bandeja,
                  self.actualizaciones):
            lo.addWidget(w)
        if not extractor.ruta_7z():
            aviso = QLabel("Sin 7-Zip instalado no se pueden extraer los .rar (los .zip, .tar y .7z sí).")
            aviso.setStyleSheet(f"color:{tema.AMBAR};font-size:9pt")
            aviso.setWordWrap(True)
            lo.addWidget(aviso)

        botones = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        botones.button(QDialogButtonBox.Save).setText("Guardar")
        botones.button(QDialogButtonBox.Save).setProperty("variant", "success")
        botones.button(QDialogButtonBox.Cancel).setText("Cancelar")
        botones.accepted.connect(self._guardar)
        botones.rejected.connect(self.reject)

        lay = QVBoxLayout(self)
        for w in (red, video, otros, botones):
            lay.addWidget(w)

    def _elegir_carpeta(self):
        carpeta = QFileDialog.getExistingDirectory(self, "Carpeta de descargas", self.carpeta.text())
        if carpeta:
            self.carpeta.setText(os.path.normpath(carpeta))

    def _elegir_cookies(self):
        ruta, _ = QFileDialog.getOpenFileName(self, "Archivo de cookies", "", "cookies.txt (*.txt)")
        if ruta:
            self.archivo_cookies.setText(os.path.normpath(ruta))
            self.cookies.setCurrentIndex(self.cookies.findData("archivo"))

    def _guardar(self):
        a = self.ajustes
        a.carpeta_descargas = self.carpeta.text().strip() or a.carpeta_descargas
        a.simultaneas = self.simultaneas.value()
        a.segmentos = self.segmentos.value()
        a.limite_kbs = self.limite.value()
        a.cookies_navegador = self.cookies.currentData()
        a.cookies_archivo = self.archivo_cookies.text().strip()
        a.auto_extraer = self.extraer.isChecked()
        a.borrar_tras_extraer = self.borrar.isChecked()
        a.vigilar_portapapeles = self.portapapeles.isChecked()
        a.cerrar_a_bandeja = self.a_bandeja.isChecked()
        a.abrir_en_bandeja = self.en_bandeja.isChecked()
        a.buscar_actualizaciones = self.actualizaciones.isChecked()
        a.guardar()
        self.accept()
