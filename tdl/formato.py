"""Tamaños, velocidades y tiempos para mostrar."""


def tamanio(n: float) -> str:
    if not n:
        return "—"
    for unidad in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unidad == "TB":
            return f"{n:.0f} {unidad}" if unidad == "B" else f"{n:.1f} {unidad}"
        n /= 1024
    return ""


def velocidad(bps: float) -> str:
    return f"{tamanio(bps)}/s" if bps > 1 else "—"


def tiempo(segundos: float) -> str:
    if segundos is None or segundos < 0 or segundos > 99 * 3600:
        return "—"
    s = int(segundos)
    h, s = divmod(s, 3600)
    m, s = divmod(s, 60)
    return f"{h}h {m:02d}m" if h else (f"{m}m {s:02d}s" if m else f"{s}s")
