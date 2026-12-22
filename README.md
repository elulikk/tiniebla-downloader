# Tiniebla Downloader

Gestor de descargas de **Tiniebla Studio** (San Martín de los Andes, Argentina), inspirado en las ideas de
JDownloader 2 pero escrito de cero (no comparte código con él). Python + PySide6, con el estilo visual
«ulik interface» de MAGNETO.

## Qué hace (v0.4.1)

- **Descargas HTTP/HTTPS** en cola, con varias conexiones por archivo, pausa/reanudación (también tras cerrar
  el programa), reintentos y límite de velocidad total.
- **LinkGrabber**: pegás cualquier texto o copiás links (vigía del portapapeles) y los revisa: nombre, tamaño,
  si están caídos, si son video. También acepta arrastrar y soltar.
- **Videos** de YouTube y ~1800 sitios más con yt-dlp: resolución, códec de video (AV1, VP9, H.265, H.264), códec de
  audio (Opus, AAC, MP3) y contenedor a elección, o la pista exacta. Convierte con ffmpeg si hace falta.
- **Torrents y magnet** con libtorrent, en la misma lista: elegir archivos, semillas, pares, ratio y siembra.
- **Servidores con plugin**: Google Drive, Dropbox, MediaFire, MEGA, pixeldrain, GitHub, archive.org, SourceForge, FTP/FTPS
  e índices de carpetas. Se pueden sumar propios ([guía](docs/plugins.md)).
- **Organizar**: prioridades, límite por descarga, bajar en orden, etiquetas y mover a otra carpeta.
- **Reproductor** integrado, para ver también lo que está a medio bajar.
- **Bandeja del sistema**: al cerrar la ventana sigue bajando; se sale con clic derecho.
- **Auto-extracción** de .zip, .tar(.gz/.bz2/.xz), .7z (py7zr) y .rar (necesita 7-Zip).
- **Se actualiza solo** estilo ERIK: busca cada 3 h en GitHub (rama `main`), prepara la versión nueva sin
  cortar las descargas y muestra el botón «Actualizar Tiniebla Downloader» con progreso y novedades.
- Acerca de, pestaña Novedades (changelog) y aviso en la bandeja cuando termina una descarga.

## Usar

Con el instalador: `TinieblaDownloader-Setup-<versión>.exe`, en
[Releases](https://github.com/elulikk/tiniebla-downloader/releases). Trae todo adentro. Se arma como explica
[instalador/README.md](instalador/README.md).

Desde el código (Python 3.11+):

```
INSTALAR_DEPENDENCIAS.bat
INICIAR_TINIEBLA_DOWNLOADER.bat
```

Datos (ajustes y lista de descargas): `%APPDATA%\Tiniebla Downloader`. Pruebas: `python -m pytest tests`.

## Estructura

- `tdl/` — lógica sin interfaz: `motor.py` (gestor, segmentos, reanudación), `red.py`, `linkgrabber.py`,
  `videos.py`, `torrents.py`, `extractor.py`, `actualizador.py`, `config.py`, `changelog.py`.
- `ui/` — PySide6: `ventana.py`, `ribbon.py`, `iconos.py`, `elegir.py`, `tema.py` + `bordes.py` (estilo MAGNETO), `pestania_grabber.py`,
  `tabla_descargas.py`, `dialogos.py`, `dialogo_actualizar.py`.

## Roadmap

Está en [ROADMAP.md](ROADMAP.md).
