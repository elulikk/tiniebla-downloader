"""
Tiniebla Downloader - Novedades (changelog)
===========================================
Lo que cambió en cada versión. Lo muestra la pestaña «Novedades» y el diálogo de actualizar.
La versión más nueva va primero y tiene que coincidir con APP_VERSION (tdl/config.py):
al sumar una versión, se agrega arriba y se sube APP_VERSION.

Cada cambio es (tipo, texto). Tipos: «nuevo», «mejora», «arreglo».
El actualizador lee este archivo sin ejecutarlo: usar solo textos literales en Version(...).
"""
from dataclasses import dataclass, field

TIPOS = {"nuevo": "Nuevo", "mejora": "Mejora", "arreglo": "Arreglo"}


@dataclass(frozen=True)
class Version:
    numero: str
    fecha: str
    titulo: str
    resumen: str
    cambios: tuple = field(default_factory=tuple)


VERSIONES: tuple[Version, ...] = (
    Version(
        numero="0.4.1",
        fecha="22 de diciembre de 2026",
        titulo="Día y noche",
        resumen="Tema claro, y una ventana sin espacio de más.",
        cambios=(
            ("nuevo", "Tema claro, oscuro o según Windows, en la pestaña «Programa». De fábrica sigue al de Windows."),
            ("mejora", "Los paneles van pegados, sin huecos ni marcos entre ellos."),
            ("mejora", "Botones de la ribbon y filtros más grandes, más fáciles de tocar."),
            ("mejora", "Sin descargas en la lista, el panel de detalles no ocupa lugar."),
        ),
    ),
    Version(
        numero="0.4.0",
        fecha="22 de diciembre de 2026",
        titulo="Con instalador",
        resumen="Setup para Windows con todo adentro, ventana nueva, reproductor integrado y mover descargas de carpeta.",
        cambios=(
            ("nuevo", "Instalador para Windows: trae todo lo que necesita y no pide ser administrador."),
            ("nuevo", "La copia instalada se actualiza sola, sin Git. Si algo falla, vuelve a la versión anterior."),
            ("nuevo", "Clic derecho, «Mover a la carpeta…»: una descarga, varias o todas, terminadas o a medio bajar."),
            ("nuevo", "Reproductor dentro de la ventana, con volumen y pantalla completa. Arranca silenciado."),
            ("nuevo", "Panel de filtros por estado, tipo y etiqueta, y panel con los datos de la descarga elegida."),
            ("mejora", "La ventana abre maximizada, con la ribbon más baja y la lista más compacta."),
            ("mejora", "Las columnas de todas las tablas se pueden ajustar y recuerdan su ancho."),
        ),
    ),
    Version(
        numero="0.3.0",
        fecha="22 de diciembre de 2026",
        titulo="A tu orden",
        resumen="Prioridades, etiquetas, vista previa y la app sigue bajando desde la bandeja del sistema.",
        cambios=(
            ("nuevo", "Pestaña «Organizar»: prioridad alta, normal o baja, y límite de velocidad propio por descarga."),
            ("nuevo", "Bajar en orden, de principio a fin, en archivos y torrents."),
            ("nuevo", "Vista previa de videos, audios e imágenes, también a medio bajar."),
            ("nuevo", "Etiquetas con color, y filtro por etiqueta."),
            ("nuevo", "Cada descarga muestra el ícono de su web, pedido solo al propio sitio."),
            ("nuevo", "Al cerrar la ventana sigue en la bandeja, con menú para pausar, limitar la velocidad y salir. "
                      "También puede abrirse directo ahí (en Ajustes)."),
        ),
    ),
    Version(
        numero="0.2.0",
        fecha="21 de diciembre de 2026",
        titulo="Códecs, torrents y ribbon",
        resumen="Elegís cómo se baja cada video, entran los torrents y la ventana estrena ribbon.",
        cambios=(
            ("nuevo", "Videos: resolución, códec de video, códec de audio y contenedor a elección, para todos o "
                      "eligiendo entre las pistas reales de cada uno."),
            ("nuevo", "Si el sitio no tiene el códec que querés, puede convertirlo con ffmpeg."),
            ("nuevo", "Cookies del navegador o de un archivo, para sitios que piden cuenta o verificar la edad."),
            ("nuevo", "Torrents y magnet en la misma lista: elegir archivos, semillas, pares, subida, ratio y siembra."),
            ("nuevo", "La siembra se corta sola por ratio, por tiempo o por falta de actividad, y se ve con quién está "
                      "conectado cada torrent."),
            ("nuevo", "Interfaz tipo ribbon, con color y etiqueta para archivos, videos y torrents, y filtro por tipo."),
            ("nuevo", "Google Drive, Dropbox, MediaFire, MEGA, pixeldrain, GitHub, archive.org, SourceForge, FTP e "
                      "índices de carpetas; y podés sumar tus propios plugins."),
            ("mejora", "Aguanta servidores difíciles: links que vencen, esperas, límites de conexiones, cortes y "
                       "archivos que cambian a mitad de la descarga."),
            ("mejora", "Encuentra videos incrustados en páginas comunes, y baja HLS y DASH sueltos."),
        ),
    ),
    Version(
        numero="0.1.0",
        fecha="20 de diciembre de 2026",
        titulo="Primera versión",
        resumen="Nace Tiniebla Downloader: descargas segmentadas, LinkGrabber, videos y auto-extracción.",
        cambios=(
            ("nuevo", "Descargas HTTP/HTTPS en cola, con varias conexiones por archivo, pausa y reanudación "
                      "(también después de cerrar el programa)."),
            ("nuevo", "Límite de velocidad total y cantidad de descargas simultáneas ajustables."),
            ("nuevo", "LinkGrabber: pegá cualquier texto o copiá links y los encuentra solo, con nombre y tamaño."),
            ("nuevo", "Videos de YouTube y cientos de sitios más (con yt-dlp), en la calidad que elijas o solo audio."),
            ("nuevo", "Auto-extracción de .zip, .tar, .7z y .rar al terminar la descarga."),
            ("nuevo", "Se actualiza solo: busca versiones nuevas cada 3 horas y avisa con el botón "
                      "«Actualizar Tiniebla Downloader»."),
        ),
    ),
)
