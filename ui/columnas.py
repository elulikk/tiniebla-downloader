"""
Tiniebla Downloader - Columnas de las listas
============================================
Todas se agrandan y achican con el mouse. De fábrica, la del nombre se queda con el espacio que sobra; y
mientras las columnas llenen justo el ancho, lo siguen llenando al cambiar el tamaño de la ventana. Anchos y
columnas escondidas se guardan en `Ajustes.columnas`. Clic derecho en el encabezado: esconder, mostrar y
volver a lo de fábrica.
"""
from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtWidgets import QHeaderView, QMenu

ANCHO_MINIMO = 40
NOMBRE_MINIMO = 250
MS_GUARDAR = 600


class Columnas(QObject):
    def __init__(self, vista, cabecera: QHeaderView, ajustes, clave: str, fabrica: dict[int, int], nombre: int,
                 rigidas: tuple = ()):
        """`fabrica` = {columna: ancho} de todas menos la del nombre; las `rigidas` no se achican solas."""
        super().__init__(vista)
        self.vista, self.cab, self.ajustes, self.clave = vista, cabecera, ajustes, clave
        self.fabrica, self.nombre, self.rigidas = fabrica, nombre, rigidas
        self.de_fabrica = True      # nadie tocó los anchos: se reparten solos
        self.llenas = True          # suman justo el ancho visible
        self._acomodando = False
        self._reloj = QTimer(self)
        self._reloj.setSingleShot(True)
        self._reloj.timeout.connect(self.guardar)

        cabecera.setStretchLastSection(False)
        cabecera.setMinimumSectionSize(ANCHO_MINIMO)
        cabecera.setSectionResizeMode(QHeaderView.Interactive)
        cabecera.setContextMenuPolicy(Qt.CustomContextMenu)
        cabecera.customContextMenuRequested.connect(self._menu)
        self._poner_fabrica()
        self._recuperar()
        cabecera.sectionResized.connect(self._cambio_un_ancho)
        vista.viewport().installEventFilter(self)

    # ─── Anchos ───────────────────────────────────────────────────────────────

    def _visibles(self):
        return [c for c in range(self.cab.count()) if not self.cab.isSectionHidden(c)]

    def _total(self) -> int:
        return sum(self.cab.sectionSize(c) for c in self._visibles())

    def _ancho(self) -> int:
        return self.vista.viewport().width()

    def _poner(self, columna: int, ancho: int) -> None:
        self._acomodando = True
        self.cab.resizeSection(columna, ancho)
        self._acomodando = False

    def _poner_fabrica(self) -> None:
        for c in range(self.cab.count()):
            if c != self.nombre:
                self._poner(c, self.fabrica.get(c, 100))
        self._poner(self.nombre, NOMBRE_MINIMO)

    def acomodar(self) -> None:
        """Que el nombre absorba lo que sobra o falta. Si está de fábrica y no entra, se achican un poco todas."""
        ancho = self._ancho()
        if ancho < 100 or not (self.de_fabrica or self.llenas):
            return
        if self.de_fabrica:
            otras = [c for c in self._visibles() if c != self.nombre]
            elasticas = [c for c in otras if c not in self.rigidas]
            fijo = sum(self.fabrica.get(c, 100) for c in otras if c in self.rigidas)
            pedido = sum(self.fabrica.get(c, 100) for c in elasticas)
            factor = min(1.0, max(0.55, (ancho - NOMBRE_MINIMO - fijo) / max(pedido, 1)))
            for c in otras:
                factor_c = 1.0 if c in self.rigidas else factor
                self._poner(c, max(ANCHO_MINIMO, int(self.fabrica.get(c, 100) * factor_c)))
        resto = self._total() - self.cab.sectionSize(self.nombre)
        self._poner(self.nombre, max(NOMBRE_MINIMO if self.de_fabrica else 120, ancho - resto))

    def eventFilter(self, origen, evento):
        if evento.type() == QEvent.Resize:
            self.acomodar()
        return False

    def _cambio_un_ancho(self, *_):
        if self._acomodando or not self.vista.isVisible():
            return
        self.de_fabrica = False
        self.llenas = abs(self._total() - self._ancho()) <= 2
        self._reloj.start(MS_GUARDAR)

    def mostrar_columna(self, columna: int, ver: bool) -> None:
        if columna == self.nombre:
            return
        self._acomodando = True
        self.cab.setSectionHidden(columna, not ver)
        if ver and self.cab.sectionSize(columna) < ANCHO_MINIMO:
            self.cab.resizeSection(columna, self.fabrica.get(columna, 100))
        self._acomodando = False
        self.acomodar()
        self.guardar()

    def restaurar(self) -> None:
        self._acomodando = True
        for c in range(self.cab.count()):
            self.cab.setSectionHidden(c, False)
        self._acomodando = False
        self._poner_fabrica()
        self.de_fabrica = self.llenas = True
        self.acomodar()
        self.guardar()

    def _menu(self, punto):
        m = QMenu(self.vista)
        for c in range(self.cab.count()):
            titulo = self.cab.model().headerData(c, Qt.Horizontal)
            a = m.addAction(str(titulo))
            a.setCheckable(True)
            a.setChecked(not self.cab.isSectionHidden(c))
            a.setEnabled(c != self.nombre)
            a.toggled.connect(lambda ver, c=c: self.mostrar_columna(c, ver))
        m.addSeparator()
        m.addAction("Anchos de fábrica", self.restaurar)
        m.exec(self.cab.mapToGlobal(punto))

    # ─── Guardar y recuperar ──────────────────────────────────────────────────

    def estado(self) -> dict:
        # Una columna escondida informa ancho 0: se guarda el de fábrica para cuando vuelva
        return {"anchos": [self.cab.sectionSize(c) or self.fabrica.get(c, 100) for c in range(self.cab.count())],
                "ocultas": [c for c in range(self.cab.count()) if self.cab.isSectionHidden(c)],
                "de_fabrica": self.de_fabrica, "llenas": self.llenas}

    def guardar(self) -> None:
        self._reloj.stop()
        nuevo = self.estado()
        if self.ajustes.columnas.get(self.clave) == nuevo:
            return
        self.ajustes.columnas = {**self.ajustes.columnas, self.clave: nuevo}
        try:
            self.ajustes.guardar()
        except OSError:
            pass

    def _recuperar(self) -> None:
        """Un estado de otra versión (otra cantidad de columnas) o roto se ignora."""
        e = self.ajustes.columnas.get(self.clave) if isinstance(self.ajustes.columnas, dict) else None
        try:
            anchos = [int(a) for a in e["anchos"]]
            ocultas = {int(c) for c in e["ocultas"]}
            if len(anchos) != self.cab.count():
                return
        except (TypeError, KeyError, ValueError):
            return
        self._acomodando = True
        for c, ancho in enumerate(anchos):
            if not e.get("de_fabrica"):
                self.cab.resizeSection(c, max(ANCHO_MINIMO, min(ancho, 3000)))
            self.cab.setSectionHidden(c, c in ocultas and c != self.nombre)
        self._acomodando = False
        self.de_fabrica = bool(e.get("de_fabrica"))
        self.llenas = bool(e.get("llenas"))
