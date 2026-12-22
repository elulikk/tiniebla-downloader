# Instalador de Windows

```
python instalador/armar.py
```

Deja `instalador/_salida/TinieblaDownloader-Setup-<versión>.exe`. Necesita Git y NSIS 3
(`winget install NSIS.NSIS`). El código sale de `git archive HEAD`: **lo que no está commiteado no entra**.

- `armar.py`: baja Python embebible, ffmpeg, quickjs-ng y las dependencias (versión y SHA-256 fijos, a
  `instalador/_cache/`), achica PySide6, revisa que no falte ninguna DLL y compila.
- `tiniebla.nsi`: instalador y desinstalador.
- `dibujos.py`: las imágenes del instalador, en las cuatro escalas de Windows.
- `requisitos-fijos.txt`: las dependencias con su hash. Si cambia `requirements.txt`:
  `python instalador/armar.py --fijar`.

Queda instalado en `%LOCALAPPDATA%\Programs\Tiniebla Downloader` (`app\`, `python\`, `herramientas\`,
`Desinstalar.exe`), sin administrador. Reinstalar encima reemplaza esas tres carpetas enteras y desinstalar las
borra enteras (con lo que hayan sumado las actualizaciones), además de `.actualizacion_app`.

Para probar sin tocar el escritorio ni el registro: `Setup.exe /PRUEBA=C:\carpeta` (con `/S`, callado), y el
desinstalador con el mismo `/PRUEBA=`.

El Setup no va firmado: Windows muestra el aviso de SmartScreen.
