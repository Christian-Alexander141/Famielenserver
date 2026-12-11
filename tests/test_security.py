"""Sicherheit: Anmeldung, CSRF-Schutz und Pfadprüfung."""

from .helpers import H, PASSWORD, upload


def test_requires_login(app):
    c = app.test_client()
    assert c.get("/api/files").status_code == 401
    assert c.get("/api/health").status_code == 200


def test_wrong_password_and_rate_limit(app):
    c = app.test_client()
    for _ in range(10):
        assert c.post("/api/login", json={"password": "falsch"}, headers=H).status_code == 401
    # Danach ist die Anmeldung gesperrt – auch mit richtigem Passwort
    assert c.post("/api/login", json={"password": PASSWORD}, headers=H).status_code == 429


def test_mutations_need_csrf_header(client):
    r = client.post("/api/mkdir", json={"name": "x"})
    assert r.status_code == 403


def test_upload_path_traversal_is_blocked(client, data, tmp_path):
    for evil in ["../../../evil.txt", "../evil.txt", "a/../../evil.txt", "/etc/evil.txt"]:
        r = upload(client, evil)
        if r.status_code == 201:
            # Ein führender Schrägstrich wird zu einem relativen Pfad – Datei bleibt im Datenordner
            assert (data / r.json["path"]).resolve().is_relative_to(data)
        else:
            assert r.status_code == 400
    assert not (tmp_path / "evil.txt").exists()
    assert not (data.parent / "evil.txt").exists()


def test_delete_root_via_dotdot_is_blocked(client, data):
    (data / "Bilder").mkdir()
    (data / "Bilder" / "foto.jpg").write_bytes(b"x")
    for path in ["Bilder/..", "..", ".", "", "/", "Bilder/../.."]:
        r = client.post("/api/delete", json={"path": path}, headers=H)
        assert r.status_code == 400, path
    assert (data / "Bilder" / "foto.jpg").exists()


def test_sibling_prefix_is_blocked(client, data):
    sibling = data.parent / (data.name + "_x")
    sibling.mkdir()
    (sibling / "geheim.txt").write_text("geheim")
    r = client.get("/api/download", query_string={"path": f"../{sibling.name}/geheim.txt"})
    assert r.status_code == 400


def test_symlink_outside_is_blocked(client, data, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "geheim.txt").write_text("geheim")
    (data / "link").symlink_to(outside)
    r = client.get("/api/download", query_string={"path": "link/geheim.txt"})
    assert r.status_code == 400


def test_internal_folder_is_not_reachable(client, data):
    assert client.get("/api/files", query_string={"path": ".familienserver"}).status_code == 400
    names = [i["name"] for i in client.get("/api/files").json["items"]]
    assert ".familienserver" not in names


def test_html_is_never_served_inline(client):
    upload(client, "seite.html", b"<script>alert(1)</script>")
    r = client.get("/api/download", query_string={"path": "seite.html", "inline": "1"})
    assert r.headers["Content-Disposition"].startswith("attachment")
    assert "sandbox" in r.headers["Content-Security-Policy"]


def test_m4v_is_served_inline(client):
    upload(client, "video.m4v", b"\x00\x00\x00\x18ftyp")
    r = client.get("/api/download", query_string={"path": "video.m4v", "inline": "1"})
    assert r.headers["Content-Disposition"].startswith("inline")


def test_password_hash_login(tmp_path):
    from backend import create_app
    from backend.auth import hash_password

    frontend = tmp_path / "out"
    frontend.mkdir()
    (frontend / "index.html").write_text("<title>t</title>")
    app = create_app({
        "data_dir": tmp_path / "data",
        "password": "",
        "password_hash": hash_password(PASSWORD),
        "secret_key": "test-secret",
        "frontend_dir": frontend,
        "log_dir": tmp_path / "logs",
    })
    c = app.test_client()
    assert c.post("/api/login", json={"password": "falsch"}, headers=H).status_code == 401
    assert c.post("/api/login", json={"password": PASSWORD}, headers=H).status_code == 200
    assert c.get("/api/files").status_code == 200


def test_share_link_public_access_and_expiry(client, data):
    upload(client, "geteilt.txt", b"freigegeben")
    # Ohne Anmeldung kein Erstellen
    anon = client.application.test_client()
    assert anon.post("/api/share", json={"path": "geteilt.txt"}, headers=H).status_code == 401
    r = client.post("/api/share", json={"path": "geteilt.txt", "days": 30}, headers=H)
    assert r.status_code == 201
    token = r.json["token"]
    # Öffentlicher Zugriff ohne Anmeldung
    r2 = anon.get(f"/s/{token}")
    assert r2.status_code == 200 and r2.data == b"freigegeben"
    # Unbekannter Token
    assert anon.get("/s/ungueltig").status_code == 404
    # Abgelaufen
    import time

    shares = client.get("/api/shares").json["items"]
    assert len(shares) == 1 and shares[0]["token"] == token
    storage = client.application.extensions["familienserver"].storage
    data_shares = storage.load_shares()
    data_shares[token]["expires"] = time.time() - 1
    storage.save_shares(data_shares)
    assert anon.get(f"/s/{token}").status_code == 410
    # Löschen einer aktiven Freigabe (authentifiziert)
    token2 = client.post("/api/share", json={"path": "geteilt.txt", "days": 7}, headers=H).json["token"]
    assert client.post("/api/share/delete", json={"token": token2}, headers=H).status_code == 200
    assert anon.get(f"/s/{token2}").status_code == 404


def test_share_of_folder_streams_zip(client, data):
    (data / "Fotos").mkdir()
    (data / "Fotos" / "a.jpg").write_bytes(b"a")
    token = client.post("/api/share", json={"path": "Fotos", "days": 0}, headers=H).json["token"]
    anon = client.application.test_client()
    r = anon.get(f"/s/{token}")
    assert r.status_code == 200 and "Fotos.zip" in r.headers["Content-Disposition"]
    import io
    import zipfile

    with zipfile.ZipFile(io.BytesIO(r.data)) as zf:
        assert "Fotos/a.jpg" in zf.namelist()
