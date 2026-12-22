# Tiniebla Downloader

Gestor de descargas de **Tiniebla Studio** (San Martín de los Andes, Argentina), inspirado en las ideas de
JDownloader 2 pero escrito de cero (no comparte código con él). Python + PySide6, con el estilo visual
«ulik interface» de MAGNETO.

## Qué hace (v0.1.0)

- **Descargas HTTP/HTTPS** en cola, con varias conexiones por archivo, pausa/reanudación (también tras cerrar
  el programa), reintentos y límite de velocidad total.
- **LinkGrabber**: pegás cualquier texto o copiás links (vigía del portapapeles) y los revisa: nombre, tamaño,
  si están caídos, si son video. También acepta arrastrar y soltar.
- **Videos** de YouTube y ~1800 sitios con yt-dlp (mejor calidad, 1080p, 720p o solo audio MP3; con ffmpeg).
- **Auto-extracción** de .zip, .tar(.gz/.bz2/.xz), .7z (py7zr) y .rar (necesita 7-Zip).
- **Se actualiza solo** estilo ERIK: busca cada 3 h en GitHub (`origin/main`), prepara la versión nueva sin
  cortar las descargas y muestra el botón «Actualizar Tiniebla Downloader» con progreso y novedades.
- Acerca de, pestaña Novedades (changelog) y aviso en la bandeja cuando termina una descarga.

## Usar

```
INSTALAR_DEPENDENCIAS.bat
INICIAR_TINIEBLA_DOWNLOADER.bat
```

Datos (ajustes y lista de descargas): `%APPDATA%\Tiniebla Downloader`. Pruebas: `python -m pytest tests`.

## Estructura

- `tdl/` — lógica sin interfaz: `motor.py` (gestor, segmentos, reanudación), `red.py`, `linkgrabber.py`,
  `videos.py`, `extractor.py`, `actualizador.py`, `config.py`, `changelog.py`.
- `ui/` — PySide6: `ventana.py`, `tema.py` + `bordes.py` (estilo MAGNETO), `pestania_grabber.py`,
  `tabla_descargas.py`, `dialogos.py`, `dialogo_actualizar.py`.

## Roadmap

- [ ] Subir a GitHub (el actualizador lo necesita para encontrar versiones nuevas).
- [ ] Instalador Setup.exe con NSIS, con la marca Tiniebla Studio.
- [ ] Extensión de navegador / "Enviar a Tiniebla Downloader".
- [ ] Buscar links dentro de páginas web (crawler simple) y contraseñas para archivos comprimidos.
- [ ] Programador horario (bajar solo de noche) y reconexión.
