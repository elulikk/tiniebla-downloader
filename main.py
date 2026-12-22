"""
Tiniebla Downloader — Tiniebla Studio
Abrir: pythonw main.py   (o el acceso directo del escritorio)
"""
import os
import sys

RAIZ = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, RAIZ)


def recuperar_actualizacion() -> None:
    """Si una actualización quedó a medias, vuelve a la versión anterior ANTES de cargar el resto del programa."""
    from tdl import reemplazo
    if reemplazo.recuperar(RAIZ) == reemplazo.DESHECHO:
        # Este proceso ya leyó archivos de la versión a medias: se empieza de nuevo
        import subprocess
        subprocess.Popen([sys.executable, os.path.join(RAIZ, "main.py"), *sys.argv[1:]], cwd=RAIZ)
        sys.exit(0)


def main() -> int:
    recuperar_actualizacion()
    from tdl import actualizador
    from tdl.config import sumar_herramientas
    sumar_herramientas()
    actualizador.esperar_a_la_anterior(sys.argv)
    if sys.platform == "win32":
        import ctypes
        # Para que Windows muestre nuestro ícono en la barra de tareas y no el de Python
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("TinieblaStudio.TinieblaDownloader")
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication

    from tdl.config import APP_NOMBRE, ESTUDIO, ICONO, Ajustes
    from ui import bordes, tema
    from ui.ventana import Ventana

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NOMBRE)
    app.setOrganizationName(ESTUDIO)
    app.setWindowIcon(QIcon(ICONO))
    app.setStyle("Fusion")
    app.setPalette(tema.paleta())
    app.setStyleSheet(tema.hoja_de_estilos())
    bordes.instalar(app)
    ventana = Ventana(Ajustes.cargar())
    app.setQuitOnLastWindowClosed(False)            # con la ventana escondida, sigue en la bandeja
    app.commitDataRequest.connect(lambda _s: ventana.cerrar_de_verdad())    # Windows se apaga
    if not (ventana.ajustes.abrir_en_bandeja and ventana.bandeja.isVisible()):
        ventana.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
