"""Einstellungen aus Umgebungsvariablen bzw. der Datei ``.env`` im Projektordner."""

from __future__ import annotations

import logging
import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from .platform_info import detect

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATA_DIR = REPO_ROOT / "data"
# Bis Version 1 lagen die Uploads im damaligen Frontend-Ordner „familienserver/“
LEGACY_UPLOAD_DIR = REPO_ROOT / "familienserver" / "public" / "uploads"
DEFAULT_FRONTEND_DIR = REPO_ROOT / "frontend" / "out"
DEFAULT_LOG_DIR = REPO_ROOT / "logs"

log = logging.getLogger("familienserver")


def _int(name: str, default: int) -> int:
    value = os.environ.get(name, "").strip()
    if not value:
        return default
    try:
        return int(value)
    except ValueError:
        raise SystemExit(f"Ungültiger Wert für {name}: {value!r} (Zahl erwartet)")


def _bool(name: str, default: bool = False) -> bool:
    value = os.environ.get(name, "").strip().lower()
    if not value:
        return default
    return value in ("1", "true", "yes", "ja", "on")


def _tri(name: str, default: str = "auto") -> str:
    """auto/1/0 – z. B. für Video-Vorschaubilder."""
    value = os.environ.get(name, "").strip().lower()
    if value in ("1", "true", "yes", "ja", "on"):
        return "1"
    if value in ("0", "false", "no", "nein", "off"):
        return "0"
    return default


@dataclass
class Settings:
    data_dir: Path = DEFAULT_DATA_DIR
    password: str = ""
    password_hash: str = ""
    secret_key: str = ""
    max_upload_mb: int = 4096
    trash_days: int = 30
    frontend_dir: Path = DEFAULT_FRONTEND_DIR
    secure_cookies: bool = False
    trust_proxy: int = 0
    log_dir: Path | None = DEFAULT_LOG_DIR  # None = nur Konsole
    # Plattformabhängige Voreinstellungen (werden in from_env anhand der erkannten
    # Plattform vorbelegt, lassen sich aber per .env überschreiben):
    workers: int = 2
    threads: int = 4
    video_thumbnails: str = "auto"  # "auto" | "1" | "0"
    chunk_size_mb: int = 8
    platform: dict = field(default_factory=dict)

    @classmethod
    def from_env(cls, overrides: dict | None = None) -> "Settings":
        plat = detect()
        low = plat["low_resource"]
        settings = cls(
            data_dir=Path(os.environ.get("FAMILIENSERVER_DATA_DIR") or DEFAULT_DATA_DIR).expanduser(),
            password=os.environ.get("FAMILIENSERVER_PASSWORD", ""),
            password_hash=os.environ.get("FAMILIENSERVER_PASSWORD_HASH", ""),
            secret_key=os.environ.get("FAMILIENSERVER_SECRET_KEY", ""),
            max_upload_mb=_int("FAMILIENSERVER_MAX_UPLOAD_MB", 4096),
            trash_days=_int("FAMILIENSERVER_TRASH_DAYS", 30),
            frontend_dir=Path(os.environ.get("FAMILIENSERVER_FRONTEND_DIR") or DEFAULT_FRONTEND_DIR).expanduser(),
            secure_cookies=_bool("FAMILIENSERVER_SECURE_COOKIES"),
            trust_proxy=_int("FAMILIENSERVER_TRUST_PROXY", 0),
            log_dir=Path(os.environ.get("FAMILIENSERVER_LOG_DIR") or DEFAULT_LOG_DIR).expanduser(),
            # Pi 3B (1 GB RAM): 1 Worker × 8 Threads. x86/Notebook: 2 Worker × 4 Threads.
            workers=_int("FAMILIENSERVER_WORKERS", 1 if low else 2),
            threads=_int("FAMILIENSERVER_THREADS", 8 if low else 4),
            video_thumbnails=_tri("FAMILIENSERVER_VIDEO_THUMBNAILS", "auto"),
            # Auf SD-Karten des Pi kleinere Chunks, auf x86 größere.
            chunk_size_mb=_int("FAMILIENSERVER_CHUNK_MB", 4 if low else 8),
            platform=plat,
        )
        for key, value in (overrides or {}).items():
            setattr(settings, key, value)
        # Plausibilitätsgrenzen
        settings.workers = max(1, min(8, settings.workers))
        settings.threads = max(1, min(32, settings.threads))
        settings.chunk_size_mb = max(1, min(64, settings.chunk_size_mb))
        if settings.video_thumbnails not in ("auto", "1", "0"):
            settings.video_thumbnails = "auto"
        return settings


def migrate_legacy_uploads(data_dir: Path) -> None:
    """Frühere Versionen speicherten Dateien in ``familienserver/public/uploads`` – also
    im Frontend-Ordner und damit im Git-Repository. Beim ersten Start werden sie in den
    Datenordner verschoben (nur wenn dieser noch leer ist)."""
    if not LEGACY_UPLOAD_DIR.is_dir() or data_dir.resolve() != DEFAULT_DATA_DIR.resolve():
        return
    legacy_items = [p for p in LEGACY_UPLOAD_DIR.iterdir() if not p.name.startswith(".")]
    if not legacy_items:
        return
    if data_dir.exists() and any(not p.name.startswith(".") for p in data_dir.iterdir()):
        log.warning(
            "Im alten Upload-Ordner %s liegen noch Dateien, der neue Datenordner %s ist aber nicht leer. "
            "Bitte die Dateien von Hand verschieben.",
            LEGACY_UPLOAD_DIR,
            data_dir,
        )
        return
    data_dir.mkdir(parents=True, exist_ok=True)
    for item in legacy_items:
        shutil.move(str(item), str(data_dir / item.name))
    shutil.rmtree(LEGACY_UPLOAD_DIR, ignore_errors=True)  # nur noch versteckte Reste wie .DS_Store
    log.warning("%d Elemente aus %s nach %s verschoben.", len(legacy_items), LEGACY_UPLOAD_DIR, data_dir)
