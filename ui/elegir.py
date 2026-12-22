"""
Tiniebla Downloader - Elegir formato de un video, archivos de un torrent y ver sus pares
======================================================================================
"""
import threading

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QDialogButtonBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from tdl import formato, torrents, videos
from ui import tema
from ui.ribbon import combo


class _Puente(QObject):
    listo = Signal(object, str)


def _lista(columnas: list[str]) -> QTreeWidget:
    t = QTreeWidget()
    t.setHeaderLabels(columnas)
    t.setRootIsDecorated(False)
    t.setAlternatingRowColors(True)
    t.setSelectionMode(QAbstractItemView.SingleSelection)
    t.header().setSectionResizeMode(QHeaderView.ResizeToContents)
    return t


def _botones(dialogo: QDialog, texto: str) -> QDialogButtonBox:
    b = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    b.button(QDialogButtonBox.Ok).setText(texto)
    b.button(QDialogButtonBox.Ok).setProperty("variant", "success")
    b.button(QDialogButtonBox.Cancel).setText("Cancelar")
    b.accepted.connect(dialogo.accept)
    b.rejected.connect(dialogo.reject)
    return b


class DialogoFormato(QDialog):
    """Las pistas que de verdad tiene el video. Al aceptar, `opciones` queda lista para la descarga."""

    def __init__(self, url: str, titulo: str, opciones: dict, formatos: dict | None, ajustes, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Elegir formato")
        self.resize(900, 520)
        self.opciones = {**videos.OPCIONES, **opciones}
        self.opciones.pop("resultado", None)
        self._formatos = formatos
        nombre = QLabel(titulo)
        nombre.setWordWrap(True)
        nombre.setStyleSheet("font-weight:bold;font-size:11pt")
        self.aviso = QLabel("Leyendo los formatos del sitio…")
        self.aviso.setWordWrap(True)
        self.aviso.setStyleSheet(f"color:{tema.APAGADO}")
        self.video = _lista(["Resolución", "Códec", "FPS", "Color", "Bitrate", "Tamaño", "Audio"])
        self.audio = _lista(["Códec", "Bitrate", "Idioma", "Tamaño"])
        self.contenedor = combo(videos.CONTENEDORES, self.opciones["contenedor"], lambda _v: None)
        listas = QHBoxLayout()
        for texto, w, peso in (("Video", self.video, 3), ("Audio", self.audio, 2)):
            col = QVBoxLayout()
            col.addWidget(QLabel(texto))
            col.addWidget(w)
            listas.addLayout(col, peso)
        abajo = QHBoxLayout()
        abajo.addWidget(QLabel("Contenedor"))
        abajo.addWidget(self.contenedor)
        abajo.addStretch()
        self.botones = _botones(self, "Usar este formato")
        abajo.addWidget(self.botones)
        lay = QVBoxLayout(self)
        lay.addWidget(nombre)
        lay.addWidget(self.aviso)
        lay.addLayout(listas, 1)
        lay.addLayout(abajo)
        if formatos:
            self._llenar(formatos, "")
        else:
            self.botones.button(QDialogButtonBox.Ok).setEnabled(False)
            self._puente = puente = _Puente()
            puente.listo.connect(self._llenar)

            def leer():
                try:
                    r = (videos.leer(url, ajustes)[0]["formatos"], "")
                except Exception as e:
                    r = (None, videos.explicar(e))
                try:
                    puente.listo.emit(*r)
                except RuntimeError:
                    pass        # cerraron el diálogo antes
            threading.Thread(target=leer, daemon=True, name="tdl-formatos").start()

    def _llenar(self, formatos, error: str):
        if not formatos or not (formatos["video"] or formatos["audio"]):
            self.aviso.setText(error or "El sitio no informa sus formatos: se usan tus preferencias.")
            return
        self.botones.button(QDialogButtonBox.Ok).setEnabled(True)
        self.aviso.setText("Elegí una pista de video y una de audio. «Según mis preferencias» usa lo de la pestaña Video.")
        for w in (self.video, self.audio):
            w.addTopLevelItem(QTreeWidgetItem(["Según mis preferencias"]))
        for f in formatos["video"]:
            self._fila(self.video, f, "id_video", [
                f"{f['altura']}p" if f["altura"] else "?", videos.nombre_codec(f["codec"]) or "?", str(f["fps"] or ""),
                "HDR" if f["hdr"] else "", f"{f['kbps']} kbps" if f["kbps"] else "", formato.tamanio(f["tamanio"]),
                "Incluido" if f["con_audio"] else ""])
        for f in formatos["audio"]:
            self._fila(self.audio, f, "id_audio", [
                videos.nombre_codec(f["codec"]) or "?", f"{f['kbps']} kbps" if f["kbps"] else "", f["idioma"],
                formato.tamanio(f["tamanio"])])
        for w in (self.video, self.audio):
            if w.currentItem() is None:
                w.setCurrentItem(w.topLevelItem(0))

    def _fila(self, lista, f, clave, textos):
        item = QTreeWidgetItem(textos)
        item.setData(0, Qt.UserRole, f)
        lista.addTopLevelItem(item)
        if f["id"] == self.opciones[clave]:
            lista.setCurrentItem(item)

    def accept(self):
        v, a = (w.currentItem().data(0, Qt.UserRole) if w.currentItem() else None for w in (self.video, self.audio))
        o = self.opciones
        o.update(id_video=v["id"] if v else "", id_audio=a["id"] if a else "", contenedor=self.contenedor.currentData(),
                 video_con_audio=bool(v and v["con_audio"]), texto_exacto="")
        if v:
            o.update(modo="video", convertir=False)
            partes = [f"{v['altura']}p" + (str(v["fps"]) if v["fps"] > 30 else ""), videos.nombre_codec(v["codec"]),
                      videos.nombre_codec(a["codec"] if a else v["audio"])]
            o["texto_exacto"] = " · ".join(p for p in partes if p and p != "0p")
        elif a:
            o["texto_exacto"] = f"{videos.describir({**o, 'acodec': 'auto'})} · {videos.nombre_codec(a['codec'])}"
        super().accept()


class DialogoArchivos(QDialog):
    """Qué archivos de un torrent bajar. `excluidos` = índices de los que no."""

    def __init__(self, titulo: str, archivos: list, excluidos: list[int], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Archivos del torrent")
        self.resize(720, 460)
        self.excluidos = list(excluidos)
        self.lista = _lista(["Archivo", "Tamaño"])
        self.lista.header().setSectionResizeMode(0, QHeaderView.Stretch)
        for ruta, tamanio, indice in archivos:
            item = QTreeWidgetItem([ruta, formato.tamanio(tamanio)])
            item.setData(0, Qt.UserRole, (indice, tamanio))
            item.setCheckState(0, Qt.Unchecked if indice in excluidos else Qt.Checked)
            self.lista.addTopLevelItem(item)
        self.total = QLabel()
        self.lista.itemChanged.connect(self._sumar)
        botones = _botones(self, "Bajar los marcados")
        self._ok = botones.button(QDialogButtonBox.Ok)
        abajo = QHBoxLayout()
        abajo.addWidget(self.total)
        abajo.addStretch()
        abajo.addWidget(botones)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(titulo))
        lay.addWidget(self.lista, 1)
        lay.addLayout(abajo)
        self._sumar()

    def _sumar(self, *_):
        items = [self.lista.topLevelItem(i) for i in range(self.lista.topLevelItemCount())]
        si = [i.data(0, Qt.UserRole) for i in items if i.checkState(0) == Qt.Checked]
        self.excluidos = [i.data(0, Qt.UserRole)[0] for i in items if i.checkState(0) != Qt.Checked]
        self.tamanio = sum(t for _i, t in si)
        self.total.setText(f"{len(si)} de {len(items)} archivos · {formato.tamanio(self.tamanio)}")
        self._ok.setEnabled(bool(si))


class DialogoEtiquetas(QDialog):
    """Las etiquetas de una o varias descargas: marcar entre las que ya existen o escribir nuevas."""

    def __init__(self, descargas: list, existentes: list[str], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Etiquetas")
        self.resize(380, 380)
        self.lista = _lista(["Etiqueta"])
        self.lista.header().hide()
        self.lista.setSelectionMode(QAbstractItemView.NoSelection)
        for e in existentes:
            con = sum(e in d.etiquetas for d in descargas)
            self._sumar(e, Qt.Checked if con == len(descargas) else Qt.PartiallyChecked if con else Qt.Unchecked)
        self.nueva = QLineEdit()
        self.nueva.setPlaceholderText("Nuevas, separadas por comas")
        lay = QVBoxLayout(self)
        lay.addWidget(self.lista, 1)
        lay.addWidget(self.nueva)
        lay.addWidget(_botones(self, "Guardar"))
        self.nueva.setFocus()

    def _sumar(self, texto: str, estado):
        item = QTreeWidgetItem([texto])
        item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
        item.setCheckState(0, estado)
        self.lista.addTopLevelItem(item)

    def para(self, d) -> list[str]:
        """Cómo quedan las de `d` (las marcadas a medias no se tocan)."""
        items = [self.lista.topLevelItem(i) for i in range(self.lista.topLevelItemCount())]
        si = {i.text(0) for i in items if i.checkState(0) == Qt.Checked}
        no = {i.text(0) for i in items if i.checkState(0) == Qt.Unchecked}
        nuevas = {t.strip()[:30] for t in self.nueva.text().split(",") if t.strip()}
        return sorted((set(d.etiquetas) - no) | si | nuevas, key=str.lower)


class DialogoPares(QDialog):
    """Con quién está conectado un torrent, al día mientras está abierto."""

    def __init__(self, d, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Pares del torrent")
        self.resize(720, 420)
        self.d = d
        self.lista = _lista(["Dirección", "Programa", "Tiene", "Nos baja a", "Le subimos a"])
        self.resumen = QLabel()
        nombre = QLabel(d.nombre)
        nombre.setStyleSheet("font-weight:bold;font-size:11pt")
        botones = QDialogButtonBox(QDialogButtonBox.Close)
        botones.button(QDialogButtonBox.Close).setText("Cerrar")
        botones.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        for w in (nombre, self.lista, self.resumen, botones):
            lay.addWidget(w)
        self._reloj = QTimer(self)
        self._reloj.timeout.connect(self._refrescar)
        self._reloj.start(1000)
        self._refrescar()

    def _refrescar(self):
        pares = torrents.pares(self.d)
        arriba = self.lista.verticalScrollBar().value()
        self.lista.clear()
        for p in pares:
            self.lista.addTopLevelItem(QTreeWidgetItem([
                p["ip"], p["cliente"], f"{p['progreso'] * 100:.0f}%",
                formato.velocidad(p["bajada"]) if p["bajada"] else "", formato.velocidad(p["subida"]) if p["subida"] else ""]))
        self.lista.verticalScrollBar().setValue(arriba)
        self.resumen.setText(f"{len(pares)} conectados" if pares else "Sin conexiones en este momento")
