"""Plattformerkennung und davon abhängige Voreinstellungen."""

import platform as py_platform

import backend.platform_info as pi
from backend.config import Settings


def _patch_detect(monkeypatch, machine, model, ram_gb):
    monkeypatch.setattr(py_platform, "machine", lambda: machine)
    monkeypatch.setattr(pi, "_device_model", lambda: model)
    monkeypatch.setattr(pi, "_ram_gb", lambda: ram_gb)
    pi.detect.cache_clear()


def test_detect_raspberry_pi(monkeypatch):
    _patch_detect(monkeypatch, "armv7l", "Raspberry Pi 3 Model B Rev 1.2", 1.0)
    d = pi.detect()
    assert d["kind"] == "raspberry-pi"
    assert d["model"].startswith("Raspberry Pi 3")
    assert d["low_resource"] is True
    assert d["label"] == "Raspberry Pi"


def test_detect_x86_notebook(monkeypatch):
    _patch_detect(monkeypatch, "x86_64", None, 8.0)
    d = pi.detect()
    assert d["kind"] == "x86"
    assert d["low_resource"] is False


def test_detect_arm32_low_ram(monkeypatch):
    _patch_detect(monkeypatch, "armv7l", None, 1.0)
    assert pi.detect()["kind"] == "arm"
    assert pi.detect()["low_resource"] is True


def test_detect_aarch64(monkeypatch):
    _patch_detect(monkeypatch, "aarch64", None, 4.0)
    d = pi.detect()
    assert d["kind"] == "aarch64"
    assert d["low_resource"] is False


def test_settings_defaults_low_resource(monkeypatch):
    _patch_detect(monkeypatch, "armv7l", "Raspberry Pi 3 Model B Rev 1.2", 1.0)
    monkeypatch.delenv("FAMILIENSERVER_WORKERS", raising=False)
    monkeypatch.delenv("FAMILIENSERVER_THREADS", raising=False)
    monkeypatch.delenv("FAMILIENSERVER_CHUNK_MB", raising=False)
    monkeypatch.delenv("FAMILIENSERVER_VIDEO_THUMBNAILS", raising=False)
    import backend.config as cfg

    monkeypatch.setattr(cfg, "detect", pi.detect)
    s = Settings.from_env({"password": "x"})
    assert s.workers == 1 and s.threads == 8
    assert s.chunk_size_mb == 4
    assert s.platform["kind"] == "raspberry-pi"


def test_settings_defaults_x86(monkeypatch):
    _patch_detect(monkeypatch, "x86_64", None, 16.0)
    import backend.config as cfg

    monkeypatch.setattr(cfg, "detect", pi.detect)
    s = Settings.from_env({"password": "x"})
    assert s.workers == 2 and s.threads == 4
    assert s.chunk_size_mb == 8
    assert s.platform["kind"] == "x86"


def test_settings_env_override(monkeypatch):
    _patch_detect(monkeypatch, "x86_64", None, 16.0)
    monkeypatch.setenv("FAMILIENSERVER_WORKERS", "4")
    monkeypatch.setenv("FAMILIENSERVER_VIDEO_THUMBNAILS", "1")
    monkeypatch.setenv("FAMILIENSERVER_CHUNK_MB", "16")
    import backend.config as cfg

    monkeypatch.setattr(cfg, "detect", pi.detect)
    s = Settings.from_env({"password": "x"})
    assert s.workers == 4 and s.video_thumbnails == "1" and s.chunk_size_mb == 16


def test_system_info_contains_platform(client):
    info = client.get("/api/system").json
    assert "platform" in info
    assert info["platform"]["kind"] in {"x86", "raspberry-pi", "arm", "aarch64", "macos", "other"}
    assert isinstance(info["platform"]["low_resource"], bool)


def test_video_thumbnails_mode(monkeypatch):
    import backend.thumbnails as th

    monkeypatch.setattr(th, "AVAILABLE", True)
    monkeypatch.setattr(th.shutil, "which", lambda name: "/usr/bin/ffmpeg")
    try:
        th.set_video_thumbnails("auto", True)  # Pi 3B → aus
        assert th.VIDEO_AVAILABLE is False
        th.set_video_thumbnails("auto", False)  # x86 → an
        assert th.VIDEO_AVAILABLE is True
        th.set_video_thumbnails("0", False)
        assert th.VIDEO_AVAILABLE is False
        th.set_video_thumbnails("1", True)  # erzwingen
        assert th.VIDEO_AVAILABLE is True
    finally:
        th.set_video_thumbnails("auto", False)


def test_session_uses_configured_chunk_size(client):
    from .helpers import H

    settings = client.application.extensions["familienserver"].settings
    s = client.post("/api/upload/session", json={"dir": "", "name": "c.bin", "size": 1000}, headers=H).json
    assert s["chunk_size"] == settings.chunk_size_mb * 1024 * 1024
    assert s["chunks"] == 1
