"""One local administrator. Never store a session cookie or password in plaintext."""
import hashlib
import hmac
import os
import secrets
import time
from time import monotonic
from collections import defaultdict, deque
from pathlib import Path
from threading import Lock

from .errors import Problem

COOKIE = "ri_session"
LIFETIME = 7 * 86400
ROUNDS = 600_000


def digest(value: str) -> bytes:
    return hashlib.sha256(value.encode()).digest()


def password_hash(password: str) -> str:
    if not 8 <= len(password) <= 256 or not password.strip():
        raise Problem(422, "weak_password", "password")
    salt = secrets.token_hex(16)
    result = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), ROUNDS)
    return "$".join(("pbkdf2_sha256", str(ROUNDS), salt, result.hex()))


def verify(password: str, credential: str | None):
    if not credential:
        raise Problem(401, "invalid_credentials")
    algo, rounds, salt, expected = credential.split("$")
    if algo != "pbkdf2_sha256" or len(password) > 256:
        raise Problem(401, "invalid_credentials")
    result = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(rounds))
    if not hmac.compare_digest(result.hex(), expected):
        raise Problem(401, "invalid_credentials")


def setup_digest(directory: Path, configured: bool) -> bytes | None:
    token_file = directory / "setup-token"
    if configured:
        token_file.unlink(missing_ok=True)
        return None
    token = os.environ.get("RECIPEINK_SETUP_TOKEN", "").strip()
    if not token:
        if not token_file.exists():
            fd = os.open(token_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as handle:
                handle.write(secrets.token_urlsafe(24) + "\n")
        token = token_file.read_text().strip()
    if len(token) < 16 or not token.isascii():
        raise RuntimeError("Setup token must be at least 16 ASCII characters")
    return digest(token)


class Attempts:
    def __init__(self):
        self.by_ip = defaultdict(deque)
        self.lock = Lock()

    def check(self, host: str):
        now = monotonic()
        with self.lock:
            for ip in list(self.by_ip):
                if self.by_ip[ip][-1] <= now - 60:
                    del self.by_ip[ip]
            entries = self.by_ip[host]
            if len(entries) >= 6:
                raise Problem(429, "rate_limit")
            entries.append(now)

    def reset(self, host):
        with self.lock:
            self.by_ip.pop(host, None)


def session_actor(db, request):
    token = request.cookies.get(COOKIE)
    if token:
        key = digest(token)
        if db.execute("SELECT 1 FROM sessions WHERE token_digest=? AND expires_at>?",
                      (key, int(time.time()))).fetchone():
            return key
    return None


def start_session(db, request, response):
    now = int(time.time())
    token = secrets.token_urlsafe(32)
    db.execute("DELETE FROM sessions WHERE expires_at<=?", (now,))
    db.execute("INSERT INTO sessions VALUES(?,?)", (digest(token), now + LIFETIME))
    response.set_cookie(COOKIE, token, max_age=LIFETIME, httponly=True,
                        secure=request.url.scheme == "https", samesite="strict")


class Limit:
    def __init__(self, quota=5, code="search_limit"):
        self.code = code
        self.quota = quota
        self.events = {}
        self.lock = Lock()

    def check(self, ip):
        with self.lock:
            now = monotonic()
            self.events = {host: q for host, q in self.events.items() if q[-1] > now - 60}
            queue = self.events.setdefault(ip, deque())
            while queue and queue[0] <= now - 60:
                queue.popleft()
            if len(queue) >= self.quota:
                raise Problem(429, self.code)
            queue.append(now)
