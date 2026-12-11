"""Öffentliche Freigaben: ``/s/<token>`` liefert eine Datei bzw. einen Ordner als ZIP
ohne Anmeldung aus. Links werden über ``/api/share`` erstellt und verwaltet und laufen
nach einer einstellbaren Frist ab. Nur GET – ändernde Anfragen sind hier nicht möglich."""

from __future__ import annotations

import mimetypes
import time

from flask import Blueprint, Response, current_app, jsonify, request, send_file

from .api import INLINE_TYPES, TEXT_EXTENSIONS, content_disposition
from .storage import normalize
from .zipstream import stream_zip

bp = Blueprint("share", __name__, url_prefix="/s")


def _storage():
    return current_app.extensions["familienserver"].storage


@bp.get("/<token>")
def file(token: str):
    storage = _storage()
    shares = storage.load_shares()
    entry = shares.get(token)
    if entry is None:
        return jsonify({"error": "Freigabe nicht gefunden oder gelöscht"}), 404
    expires = entry.get("expires", 0)
    if expires and time.time() > expires:
        del shares[token]
        storage.save_shares(shares)
        return jsonify({"error": "Diese Freigabe ist abgelaufen"}), 410
    path = storage.resolve(entry.get("path", ""), allow_root=True)
    if path.is_dir():
        base = normalize(path.name) if path != storage.root else "Familienserver"
        entries = [(path, base + "/")]
        for child in storage.walk(path):
            entries.append((child, f"{base}/{normalize(child.relative_to(path).as_posix())}"))
        return Response(
            stream_zip(entries),
            mimetype="application/zip",
            headers={
                "Content-Disposition": content_disposition(base + ".zip"),
                "Cache-Control": "no-store",
            },
            direct_passthrough=True,
        )
    ext = path.suffix.lower().lstrip(".")
    mimetype = "text/plain; charset=utf-8" if ext in TEXT_EXTENSIONS else mimetypes.guess_type(path.name)[0]
    mimetype = mimetype or "application/octet-stream"
    inline = request.args.get("inline") == "1" and mimetype.split(";")[0] in INLINE_TYPES
    response = send_file(
        path,
        mimetype=mimetype,
        as_attachment=not inline,
        download_name=normalize(path.name),
        conditional=True,
        max_age=0,
    )
    if mimetype != "application/pdf":
        response.headers["Content-Security-Policy"] = "sandbox; default-src 'none'; img-src 'self'; media-src 'self'"
    response.headers["Cache-Control"] = "private, no-cache"
    return response
