"""Vorschaubilder für die Kachelansicht und Galerie.

Pillow ist optional: Ist es nicht installiert, zeigt das Frontend Symbole statt
Vorschaubildern. Erzeugte Bilder werden im versteckten Cache-Ordner abgelegt.
"""

from __future__ import annotations

import hashlib
import shutil
import subprocess
import threading
from pathlib import Path

try:
    from PIL import Image, ImageOps

    Image.MAX_IMAGE_PIXELS = 80_000_000  # Schutz vor „Dekompressionsbomben“
    AVAILABLE = True
except ImportError:  # pragma: no cover - abhängig von der Installation
    AVAILABLE = False

THUMB_EXTENSIONS = {"jpg", "jpeg", "png", "gif", "webp", "bmp"}
VIDEO_EXTENSIONS = {"mp4", "mov", "m4v", "webm", "mkv", "avi"}
# Video-Vorschaubilder brauchen ffmpeg – ist es nicht installiert, gibt es nur Bild-Thumbs.
VIDEO_AVAILABLE = AVAILABLE and shutil.which("ffmpeg") is not None


def set_video_thumbnails(mode: str, low_resource: bool) -> None:
    """„auto“ deaktiviert Video-Vorschaubilder auf ressourcenschwachen Geräten (z. B. Pi 3B),
    weil ffmpeg dort ein Video spürbar ausbremst. „1“/„0“ erzwingt an/aus."""
    global VIDEO_AVAILABLE
    if mode == "1":
        enabled = True
    elif mode == "0":
        enabled = False
    else:
        enabled = not low_resource
    VIDEO_AVAILABLE = AVAILABLE and shutil.which("ffmpeg") is not None and enabled
THUMB_SIZE = 320
# Der Pi 3B hat 4 Kerne und 1 GB RAM: höchstens zwei Bilder gleichzeitig verkleinern.
_semaphore = threading.BoundedSemaphore(2)


class ThumbnailError(Exception):
    pass


def supports(path: Path) -> bool:
    if not AVAILABLE:
        return False
    ext = path.suffix.lower().lstrip(".")
    return ext in THUMB_EXTENSIONS or (ext in VIDEO_EXTENSIONS and VIDEO_AVAILABLE)


def _video_thumbnail(source: Path, tmp: Path) -> None:
    """Einzelbild aus einem Video – 1 Sekunde nach Start, auf 320 px skaliert."""
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error",
            "-ss", "1", "-i", str(source),
            "-frames:v", "1", "-vf", f"scale={THUMB_SIZE}:-2",
            "-f", "image2", "-y", str(tmp),
        ],
        timeout=20,
        check=True,
        capture_output=True,
    )


def thumbnail(source: Path, cache_dir: Path) -> Path:
    ext = source.suffix.lower().lstrip(".")
    if ext in THUMB_EXTENSIONS and AVAILABLE:
        pass
    elif ext in VIDEO_EXTENSIONS and VIDEO_AVAILABLE:
        pass
    else:
        raise ThumbnailError("Für diese Datei gibt es kein Vorschaubild")
    st = source.stat()
    key = hashlib.sha1(f"{source}|{st.st_mtime_ns}|{st.st_size}".encode()).hexdigest()
    target = cache_dir / key[:2] / f"{key}.jpg"
    if target.exists():
        return target

    with _semaphore:
        if target.exists():
            return target
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".tmp")
        try:
            if ext in VIDEO_EXTENSIONS:
                _video_thumbnail(source, tmp)
            else:
                with Image.open(source) as img:
                    img.draft("RGB", (THUMB_SIZE * 2, THUMB_SIZE * 2))  # beschleunigt JPEGs stark
                    img = ImageOps.exif_transpose(img)
                    img.thumbnail((THUMB_SIZE, THUMB_SIZE))
                    if img.mode in ("RGBA", "LA", "P"):
                        img = img.convert("RGBA")
                        background = Image.new("RGB", img.size, (44, 44, 46))
                        background.paste(img, mask=img.split()[-1])
                        img = background
                    elif img.mode != "RGB":
                        img = img.convert("RGB")
                    img.save(tmp, "JPEG", quality=75, optimize=True)
            tmp.replace(target)
        except (subprocess.TimeoutExpired, subprocess.CalledProcessError, OSError, ValueError, Image.DecompressionBombError) as exc:
            tmp.unlink(missing_ok=True)
            raise ThumbnailError("Vorschaubild konnte nicht erzeugt werden") from exc
    return target
