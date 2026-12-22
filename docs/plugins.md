# Cómo se escribe un plugin de servidor

Un plugin es una clase que hereda de `Plugin` (`tdl/plugins/base.py`), en un archivo de `tdl/plugins/` (incluidos)
o de `%APPDATA%\Tiniebla Downloader\plugins\` (propios de cada PC). Se cargan solos.

> Un plugin propio es código que corre con los permisos del programa: poné solo los que escribiste o leíste.

```python
from tdl.plugins.base import Directo, Enlace, LinkCaido, Plugin

class Ejemplo(Plugin):
    nombre, titulo = "ejemplo", "Ejemplo.com"
    patrones = (r"https?://(?:www\.)?ejemplo\.com/f/(\w+)",)

    def revisar(self, url, s):
        info = s.get(url + "/info.json", timeout=20)
        if info.status_code == 404:
            raise LinkCaido("El archivo ya no está")
        j = info.json()
        return [Enlace(url, j["nombre"], j["bytes"], estado="ok", plugin=self.nombre)]

    def resolver(self, url, s):
        return Directo(s.get(url + "/info.json", timeout=20).json()["directo"], max_conexiones=2)
```

## Reglas

- `Enlace.url` es el link público y estable, nunca el directo (vence). El directo sale de `resolver`.
- Archivo inexistente o privado: `LinkCaido`. Límite del servidor: `EsperarServidor(mensaje, segundos)`.
- No se resuelven CAPTCHAs ni se saltean esperas, pagos, contraseñas o DRM: se avisa y listo.
- Los nombres que vienen de afuera pasan por `red.nombre_seguro`.
- Todo pedido lleva `timeout`. Nada de red al importar el módulo.
- Se escribe de cero. JDownloader es GPLv3: se puede leer para entender cómo funciona, no copiar.

## Equivalencias con JDownloader

| JDownloader | Acá |
|---|---|
| `PluginForDecrypt.decryptIt` (página o carpeta → links) | `Plugin.revisar` |
| `PluginForHost.requestFileInformation` | `Plugin.revisar` |
| `PluginForHost.handleFree` | `Plugin.resolver` |
| `getMaxChunks` | `Directo.max_conexiones` |
| `LinkStatus.ERROR_FILE_NOT_FOUND` / `ERROR_IP_BLOCKED` | `LinkCaido` / `EsperarServidor` |
| `DirectHTTP`, `Ftp`, `GenericM3u8` | motor HTTP, plugin `ftp`, yt-dlp |
