"""Plattformerkennung: x86-Notebook, Raspberry Pi oder andere ARM-Geräte.

Davon hängen ressourcenkritische Voreinstellungen ab (gunicorn-Worker, Chunk-Größe,
Video-Vorschaubilder, Thumbnail-Nebenläufigkeit). Erkannt wird über ``uname -m``,
``/proc/device-tree/model`` (Raspberry Pi) und den RAM-Ausbau (Pi 3B = 1 GB)."""

from __future__ import annotations

import platform
from functools import lru_cache
from pathlib import Path

KIND_LABEL = {
    "raspberry-pi": "Raspberry Pi",
    "arm": "ARM (32 Bit)",
    "aarch64": "ARM (64 Bit)",
    "x86": "x86/AMD64",
    "macos": "macOS",
    "other": "Andere Plattform",
}


def _device_model() -> str | None:
    """z. B. „Raspberry Pi 3 Model B Rev 1.2“ – nur auf Pi-ähnlichen Boards vorhanden."""
    try:
        model = Path("/proc/device-tree/model").read_text(encoding="ascii", errors="ignore")
        model = model.strip().rstrip("\x00")
        return model or None
    except OSError:
        return None


def _ram_gb() -> float:
    try:
        with open("/proc/meminfo", encoding="ascii") as f:
            for line in f:
                if line.startswith("MemTotal:"):
                    return int(line.split()[1]) * 1024 / 1e9
    except (OSError, ValueError, IndexError):
        pass
    return 8.0  # unbekannt → nicht als ressourcenschwach einstufen


@lru_cache(maxsize=1)
def detect() -> dict:
    """Liefert {"kind", "label", "machine", "model", "low_resource"}."""
    machine = platform.machine().lower()
    model = _device_model()
    if model and "raspberry pi" in model.lower():
        kind = "raspberry-pi"
    elif machine in ("armv6l", "armv7l", "armv8l"):
        kind = "arm"
    elif machine in ("aarch64", "arm64"):
        kind = "aarch64"
    elif machine in ("x86_64", "amd64", "i386", "i686", "x86"):
        kind = "x86"
    elif platform.system() == "Darwin":
        kind = "macos"
    else:
        kind = "other"
    # Pi (alle Modelle mit Device-Tree) und 32-Bit-ARM mit < 2 GB RAM gelten als
    # ressourcenschwach – darauf stellen sich die Voreinstellungen besonders ein.
    low_resource = kind in ("raspberry-pi", "arm") or _ram_gb() < 2.0
    return {
        "kind": kind,
        "label": KIND_LABEL.get(kind, kind),
        "machine": machine,
        "model": model,
        "low_resource": low_resource,
    }
