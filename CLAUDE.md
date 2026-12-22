# CLAUDE.md — Tiniebla Downloader

Gestor de descargas de Tiniebla Studio. Python 3.11+ · PySide6 · requests · yt-dlp.

## Mapa
- `tdl/`: lógica sin interfaz. `motor.py` (cola, segmentos, reanudar), `red.py` (sesión, sondeo, límite),
  `linkgrabber.py`, `videos.py` (yt-dlp y ffmpeg), `extractor.py`, `actualizador.py`, `reemplazo.py` (cambio seguro sin Git), `mover.py`, `config.py`, `changelog.py`.
- `tdl/plugins/`: un archivo por servidor. Contrato en `base.py`, guía en `docs/plugins.md`.
- `ui/`: PySide6 con el estilo de MAGNETO (`tema.py`, `bordes.py`, `ribbon.py`).
- `instalador/`: Setup de Windows (NSIS). Se arma con `python instalador/armar.py`.
- `tests/`: pytest. Las que salen a internet llevan `@pytest.mark.red` y se corren con `-m red`.

## Reglas
- Código, docs y textos en español rioplatense; nombres explícitos.
- `tdl/` nunca importa de `ui/`. Los hilos nunca tocan widgets: señales o el `tick`.
- Pruebas y capturas con `TDL_DATA_DIR` en una carpeta temporal, nunca con los datos reales.
- Cada versión: `APP_VERSION` y una entrada arriba en `changelog.py` (textos literales: el actualizador la lee con `ast`).
- `main` es lo que reciben las PC al actualizarse: se trabaja en ramas y se une cuando pasan las pruebas.
- El repo es público: nada de claves, rutas personales ni mails.
- JDownloader es GPLv3: leer para entender, no copiar.

## Probar
`PREPARAR_ENTORNO.bat` una vez; después `.venv\Scripts\python -m pytest` (y `-m red` para internet).
