"""Dateien: hochladen, umbenennen, verschieben, herunterladen, Vorschaubilder, Suche."""

import io
import zipfile

import pytest

from .helpers import H, upload


def test_upload_into_subfolder_and_folder_upload(client, data):
    client.post("/api/mkdir", json={"parent": "", "name": "Urlaub"}, headers=H)
    assert upload(client, "strand.jpg", directory="Urlaub").status_code == 201
    assert upload(client, "Ordner/Unter/datei.txt", directory="Urlaub").status_code == 201
    assert (data / "Urlaub" / "strand.jpg").exists()
    assert (data / "Urlaub" / "Ordner" / "Unter" / "datei.txt").exists()


def test_upload_never_overwrites(client, data):
    upload(client, "foto.jpg", b"eins")
    r = upload(client, "foto.jpg", b"zwei")
    assert r.json == {"path": "foto (1).jpg", "name": "foto (1).jpg", "renamed": True, "duplicate": False}
    assert (data / "foto.jpg").read_bytes() == b"eins"


def test_upload_duplicate_is_detected_by_hash(client, data):
    import hashlib

    content = b"gleicher inhalt"
    digest = hashlib.sha256(content).hexdigest()
    r1 = upload(client, "original.txt", content, hash_hex=digest)
    assert r1.status_code == 201 and r1.json["duplicate"] is False
    r2 = upload(client, "kopie.txt", content, hash_hex=digest)
    assert r2.status_code == 200 and r2.json["duplicate"] is True
    assert r2.json["path"] == "original.txt"
    assert not (data / "kopie.txt").exists()


def test_copy_file_and_folder(client, data):
    (data / "Docs").mkdir()
    (data / "Docs" / "a.txt").write_text("x")
    (data / "b.txt").write_text("y")
    r = client.post("/api/copy", json={"path": "b.txt", "destination": "Docs"}, headers=H)
    assert r.json["path"] == "Docs/b.txt"
    assert (data / "b.txt").exists()  # Original bleibt
    # Kopie in denselben Ordner bekommt automatisch einen neuen Namen
    r2 = client.post("/api/copy", json={"path": "b.txt", "destination": ""}, headers=H)
    assert r2.json["path"] == "b (1).txt"
    r3 = client.post("/api/copy", json={"path": "Docs", "destination": ""}, headers=H)
    assert r3.json["path"] == "Docs (1)"
    assert (data / "Docs (1)" / "a.txt").exists()


def test_unzip_extracts_and_blocks_zip_slip(client, data, tmp_path):
    import zipfile

    good = tmp_path / "gut.zip"
    with zipfile.ZipFile(good, "w") as zf:
        zf.writestr("Ordner/datei.txt", "hallo")
        zf.writestr("wurzel.txt", "oben")
    (data / "gut.zip").write_bytes(good.read_bytes())
    r = client.post("/api/unzip", json={"path": "gut.zip", "destination": ""}, headers=H)
    assert r.status_code == 200 and r.json["extracted"] == 2
    assert (data / "Ordner" / "datei.txt").read_text() == "hallo"

    evil = tmp_path / "boese.zip"
    with zipfile.ZipFile(evil, "w") as zf:
        zf.writestr("../evil.txt", "boese")
    (data / "boese.zip").write_bytes(evil.read_bytes())
    r2 = client.post("/api/unzip", json={"path": "boese.zip", "destination": ""}, headers=H)
    assert r2.status_code == 400
    assert not (data.parent / "evil.txt").exists()
    # Nur .zip geht
    (data / "archiv.rar").write_bytes(b"x")
    assert client.post("/api/unzip", json={"path": "archiv.rar", "destination": ""}, headers=H).status_code == 400


def test_write_text_keeps_old_version_in_trash(client, data):
    upload(client, "notiz.txt", b"alt")
    r = client.post("/api/write", json={"path": "notiz.txt", "content": "neu"}, headers=H)
    assert r.status_code == 200 and r.json["size"] == 3
    assert (data / "notiz.txt").read_bytes() == b"neu"
    trash = client.get("/api/trash").json["items"]
    assert [i["original_path"] for i in trash] == ["notiz.txt"]
    # Binärdatei geht nicht
    upload(client, "bild.jpg", b"\xff\xd8")
    assert client.post("/api/write", json={"path": "bild.jpg", "content": "x"}, headers=H).status_code == 400


def test_trash_reports_total_size(client, data):
    upload(client, "a.txt", b"1234")
    upload(client, "b.txt", b"12")
    client.post("/api/delete", json={"path": "a.txt"}, headers=H)
    client.post("/api/delete", json={"path": "b.txt"}, headers=H)
    res = client.get("/api/trash").json
    assert res["total_size"] == 6


def _chunked_upload(client, name, content, directory="", hash_hex=None, monkeypatch=None):
    """Hilfsfunktion: Datei in Chunks hochladen. monkeypatch setzt chunk_size_mb auf 1 (kleinste Stufe)."""
    if monkeypatch is not None:
        settings = client.application.extensions["familienserver"].settings
        monkeypatch.setattr(settings, "chunk_size_mb", 1)
    body = {"dir": directory, "name": name, "size": len(content)}
    if hash_hex:
        body["hash"] = hash_hex
    s = client.post("/api/upload/session", json=body, headers=H)
    assert s.status_code == 201, s.json
    session = s.json
    chunk_size = session["chunk_size"]
    for i in range(session["chunks"]):
        chunk = content[i * chunk_size : (i + 1) * chunk_size]
        r = client.post(
            f"/api/upload/chunk?session={session['session']}&index={i}",
            data=chunk,
            headers={**H, "Content-Type": "application/octet-stream"},
        )
        assert r.status_code == 200, r.json
    return session, client.post("/api/upload/complete", json={"session": session["session"]}, headers=H)


def test_chunked_upload_happy_path(client, data, monkeypatch):
    import hashlib

    content = bytes(range(256)) * 12000  # 3 MB → 3 Chunks à 1 MB
    digest = hashlib.sha256(content).hexdigest()
    _session, r = _chunked_upload(client, "big.bin", content, hash_hex=digest, monkeypatch=monkeypatch)
    assert r.status_code == 201 and r.json["duplicate"] is False
    assert (data / "big.bin").read_bytes() == content


def test_chunked_upload_errors(client, data):
    import hashlib

    content = b"y" * 3000
    digest = hashlib.sha256(content).hexdigest()
    # Session anlegen, aber nicht alle Chunks senden
    s = client.post("/api/upload/session", json={"dir": "", "name": "x.bin", "size": len(content), "hash": digest}, headers=H).json
    r = client.post("/api/upload/complete", json={"session": s["session"]}, headers=H)
    assert r.status_code == 400 and not (data / "x.bin").exists()
    # Falsche Prüfsumme (komplette Datei senden, aber Hash passt nicht)
    s2 = client.post("/api/upload/session", json={"dir": "", "name": "x.bin", "size": len(content), "hash": "0" * 64}, headers=H).json
    for i in range(s2["chunks"]):
        client.post(
            f"/api/upload/chunk?session={s2['session']}&index={i}",
            data=content[i * s2.get("chunk_size", 8 * 1024 * 1024) : (i + 1) * s2.get("chunk_size", 8 * 1024 * 1024)],
            headers={**H, "Content-Type": "application/octet-stream"},
        )
    r2 = client.post("/api/upload/complete", json={"session": s2["session"]}, headers=H)
    assert r2.status_code == 400 and "Prüfsumme" in r2.json["error"]
    assert not (data / "x.bin").exists()
    # Unbekannte Session / ungültiger Index
    assert client.post("/api/upload/complete", json={"session": "f" * 32}, headers=H).status_code == 404
    s3 = client.post("/api/upload/session", json={"dir": "", "name": "y.bin", "size": 10}, headers=H).json
    assert client.post(f"/api/upload/chunk?session={s3['session']}&index=5", data=b"x", headers={**H, "Content-Type": "application/octet-stream"}).status_code == 400
    # Abbruch entfernt die Session
    client.post(f"/api/upload/chunk?session={s3['session']}&index=0", data=b"x" * 10, headers={**H, "Content-Type": "application/octet-stream"})
    assert client.post("/api/upload/abort", json={"session": s3["session"]}, headers=H).status_code == 200
    assert client.post(f"/api/upload/chunk?session={s3['session']}&index=0", data=b"x", headers={**H, "Content-Type": "application/octet-stream"}).status_code == 404
    # Zu große Datei ablehnen (über MAX_CONTENT_LENGTH)
    big = 4096 * 1024 * 1024 + 1
    assert client.post("/api/upload/session", json={"dir": "", "name": "z.bin", "size": big}, headers=H).status_code == 400


def test_chunked_upload_duplicate(client, data, monkeypatch):
    import hashlib

    content = b"doppelt" * 200000  # 1,6 MB → 2 Chunks à 1 MB (Duplikat-Check greift)
    digest = hashlib.sha256(content).hexdigest()
    _s1, r1 = _chunked_upload(client, "erst.bin", content, hash_hex=digest, monkeypatch=monkeypatch)
    assert r1.status_code == 201
    _s2, r2 = _chunked_upload(client, "zweit.bin", content, hash_hex=digest, monkeypatch=monkeypatch)
    assert r2.status_code == 200 and r2.json["duplicate"] is True
    assert r2.json["path"] == "erst.bin"
    assert not (data / "zweit.bin").exists()


def test_search_year_filters_by_modification_date(client, data):
    import os
    import time

    (data / "alt.pdf").write_bytes(b"x")
    (data / "neu.pdf").write_bytes(b"x")
    old = time.mktime((2020, 6, 1, 12, 0, 0, 0, 0, -1))
    os.utime(data / "alt.pdf", (old, old))
    r = client.post("/api/search", json={"query": "PDFs von 2020"}, headers=H).json
    assert [i["name"] for i in r["results"]] == ["alt.pdf"]
    r2 = client.post("/api/search", json={"query": "alle PDFs"}, headers=H).json
    assert {i["name"] for i in r2["results"]} == {"alt.pdf", "neu.pdf"}


def test_umlauts_are_kept(client, data):
    r = upload(client, "Größe März.pdf")
    assert r.json["path"] == "Größe März.pdf"


def test_rename_move_and_conflicts(client, data):
    (data / "A").mkdir()
    (data / "B").mkdir()
    (data / "a.txt").write_text("x")
    assert client.post("/api/rename", json={"path": "a.txt", "name": "b.txt"}, headers=H).status_code == 200
    assert client.post("/api/move", json={"path": "b.txt", "destination": "A"}, headers=H).json["path"] == "A/b.txt"
    # zurück ins Hauptverzeichnis
    assert client.post("/api/move", json={"path": "A/b.txt", "destination": ""}, headers=H).status_code == 200
    # Ordner nicht in sich selbst
    assert client.post("/api/move", json={"path": "A", "destination": "A"}, headers=H).status_code == 400
    (data / "A" / "Sub").mkdir()
    assert client.post("/api/move", json={"path": "A", "destination": "A/Sub"}, headers=H).status_code == 400
    # Konflikt
    (data / "B" / "b.txt").write_text("y")
    assert client.post("/api/move", json={"path": "b.txt", "destination": "B"}, headers=H).status_code == 409


def test_listing_and_download(client, data):
    upload(client, "b.txt")
    client.post("/api/mkdir", json={"name": "Zeta"}, headers=H)
    items = client.get("/api/files").json["items"]
    assert [i["name"] for i in items] == ["Zeta", "b.txt"]
    assert items[1]["extension"] == "txt"
    r = client.get("/api/download", query_string={"path": "b.txt"})
    assert r.data == b"inhalt"


def test_zip_download_streams_folder(client, data):
    (data / "Urlaub" / "Tag 1").mkdir(parents=True)
    (data / "Urlaub" / "Tag 1" / "a.jpg").write_bytes(b"a" * 1000)
    (data / "Urlaub" / "notiz.txt").write_text("hallo")
    (data / "Urlaub" / ".versteckt").write_text("nein")
    r = client.get("/api/zip", query_string={"path": "Urlaub"})
    assert r.status_code == 200
    assert "Urlaub.zip" in r.headers["Content-Disposition"]
    with zipfile.ZipFile(io.BytesIO(r.data)) as zf:
        names = set(zf.namelist())
        assert {"Urlaub/", "Urlaub/Tag 1/", "Urlaub/Tag 1/a.jpg", "Urlaub/notiz.txt"} <= names
        assert "Urlaub/.versteckt" not in names
        assert zf.read("Urlaub/notiz.txt") == b"hallo"


def test_thumbnail(client, data):
    pil = pytest.importorskip("PIL.Image")
    pil.new("RGB", (1200, 800), (200, 30, 30)).save(data / "gross.jpg")
    r = client.get("/api/thumbnail", query_string={"path": "gross.jpg"})
    assert r.status_code == 200 and r.mimetype == "image/jpeg"
    assert max(pil.open(io.BytesIO(r.data)).size) == 320
    assert client.get("/api/thumbnail", query_string={"path": "gross.jpg"}).status_code == 200  # aus dem Cache
    upload(client, "text.txt")
    assert client.get("/api/thumbnail", query_string={"path": "text.txt"}).status_code == 404


def test_search(client, data):
    (data / "Urlaub 2024").mkdir()
    (data / "Urlaub 2024" / "strand.jpg").write_bytes(b"x")
    (data / "Urlaub 2024" / "hotel.pdf").write_bytes(b"x")
    (data / "rechnung-märz.pdf").write_bytes(b"x")

    def names(q):
        return {r["name"] for r in client.post("/api/search", json={"query": q}, headers=H).json["results"]}

    assert names("Suche nach Urlaub") == {"Urlaub 2024", "strand.jpg", "hotel.pdf"}
    assert names("Zeige mir alle PDFs") == {"hotel.pdf", "rechnung-märz.pdf"}
    assert names("Bilder vom Urlaub") == {"strand.jpg"}
    assert names("März") == {"rechnung-märz.pdf"}
