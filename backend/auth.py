"""Anmeldung mit einem gemeinsamen Familien-Passwort und Schutz vor fremden Webseiten.

* Sitzungen laufen über ein signiertes, HttpOnly-Cookie (SameSite=Lax).
* Jede ändernde Anfrage braucht den Header ``X-Familienserver: 1``. Fremde Webseiten
  können diesen Header ohne CORS-Freigabe nicht setzen – damit ist CSRF ausgeschlossen.
* Zu viele Fehlversuche von einer Adresse sperren die Anmeldung vorübergehend.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import time
from collections import defaultdict, deque

from flask import current_app, request, session

CSRF_HEADER = "X-Familienserver"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
PUBLIC_ENDPOINTS = {"api.health", "api.session_info", "api.login", "api.logout", "share.file"}

MAX_FAILURES = 10
FAILURE_WINDOW = 15 * 60

# Format: pbkdf2_sha256$<iterationen>$<salt_hex>$<hash_hex> – nur stdlib, kein Zusatzpaket.
PBKDF2_ITERATIONS = 600_000


def hash_password(password: str) -> str:
    """Passwort als PBKDF2-Hash – so liegt das Passwort nicht im Klartext in der .env."""
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt}${digest.hex()}"


class LoginLimiter:
    def __init__(self) -> None:
        self._failures: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _prune(self, key: str, now: float) -> deque[float]:
        attempts = self._failures[key]
        while attempts and now - attempts[0] > FAILURE_WINDOW:
            attempts.popleft()
        return attempts

    def blocked(self, key: str) -> bool:
        with self._lock:
            return len(self._prune(key, time.time())) >= MAX_FAILURES

    def fail(self, key: str) -> None:
        with self._lock:
            now = time.time()
            self._prune(key, now).append(now)

    def reset(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)


def _material() -> str:
    """Klartext-Passwort (alte Installationen) oder Hash – dient als Sitzungs-Fingerprint."""
    settings = current_app.extensions["familienserver"].settings
    return settings.password_hash or settings.password


def _fingerprint() -> str:
    """Ändert sich das Passwort, werden alle bestehenden Sitzungen ungültig."""
    key = current_app.config["SECRET_KEY"].encode()
    return hmac.new(key, _material().encode(), hashlib.sha256).hexdigest()


def is_authenticated() -> bool:
    token = session.get("auth")
    return isinstance(token, str) and hmac.compare_digest(token, _fingerprint())


def check_password(candidate: str) -> bool:
    settings = current_app.extensions["familienserver"].settings
    if settings.password_hash:
        try:
            algo, iterations, salt, expected = settings.password_hash.split("$")
            if algo != "pbkdf2_sha256":
                return False
            digest = hashlib.pbkdf2_hmac(
                "sha256", candidate.encode(), bytes.fromhex(salt), int(iterations)
            )
            return hmac.compare_digest(digest.hex(), expected)
        except (ValueError, TypeError):
            return False
    return hmac.compare_digest(candidate.encode(), settings.password.encode())


def log_in() -> None:
    session.clear()
    session.permanent = True
    session["auth"] = _fingerprint()
    session["login_at"] = int(time.time())


def log_out() -> None:
    session.clear()


def csrf_ok() -> bool:
    return request.method in SAFE_METHODS or request.headers.get(CSRF_HEADER) == "1"


def needs_login() -> bool:
    return request.endpoint not in PUBLIC_ENDPOINTS and not is_authenticated()
