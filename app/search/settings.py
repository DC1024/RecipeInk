"""Single administrator-defined endpoint. The data store contains no plaintext token."""
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from cryptography.fernet import Fernet, InvalidToken

from app.api.models import ModelConfig, ModelRead, ModelWrite
from app.errors import Problem


def endpoint(value):
    try:
        parsed = urlsplit(value)
        url = httpx.URL(value)
        if (not parsed.hostname or not url.host or parsed.port == 0 or parsed.username is not None
                or any(c in value for c in ("?", "#", "\\", "{", "}"))
                or any(ord(c) < 33 or ord(c) == 127 for c in value)
                or "%" in parsed.netloc or not url.is_absolute_url):
            raise ValueError
        normalized = str(url).rstrip("/")
        if len(normalized) > 2048:
            raise ValueError
        return normalized
    except (ValueError, httpx.InvalidURL, UnicodeError):
        raise Problem(422, "invalid_endpoint", "base_url") from None


def stored(db):
    raw, encrypted = db.execute("SELECT llm_config,llm_secret_ciphertext FROM settings").fetchone()
    return (ModelConfig.model_validate_json(raw) if raw else None), encrypted


class ModelSettings:
    def __init__(self, directory: Path):
        self.path = Path(os.environ.get("RECIPEINK_VAULT_DIR") or directory / "secrets") / "model.fernet"

    def cocktail_key(self):
        """Optional deployment secret. Never part of SQLite or data exports."""
        try:
            with self.path.with_name("cocktaildb.key").open("rb") as file:
                value = file.read(260)
            if len(value) < 260 and re.fullmatch(rb"[a-zA-Z0-9_-]{1,256}", value.strip()):
                return value.strip().decode("ascii")
        except OSError:
            pass
        return None

    def cipher(self, create=False):
        try:
            if create and not self.path.exists():
                self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                fd = os.open(self.path, os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o600)
                with os.fdopen(fd, "wb") as stream:
                    stream.write(Fernet.generate_key())
                    stream.flush()
                    os.fsync(stream.fileno())
            return Fernet(self.path.read_bytes())
        except (OSError, ValueError):
            raise Problem(503, "key_unavailable") from None

    def decrypt(self, config, encrypted):
        if not encrypted:
            return None
        try:
            # Bind the credential to its exact saved Base URL, including any path.
            origin, token = self.cipher().decrypt(encrypted).decode().split("\n", 1)
            if origin != config.base_url:
                raise InvalidToken
            return token
        except (InvalidToken, ValueError):
            raise Problem(503, "key_unavailable") from None

    def public(self, db):
        config, encrypted = stored(db)
        try:
            key = self.decrypt(config, encrypted)
        except Problem:
            return ModelRead(config=config, key_unavailable=True)
        suffix = (key[-4:] if len(key) > 8 else "••••") if key else None
        return ModelRead(config=config, key_suffix=suffix)

    def configure(self, db, body: ModelWrite):
        url = endpoint(body.base_url)
        old, encrypted = stored(db)
        if not old or old.base_url != url or body.clear_key:
            encrypted = None
        config = ModelConfig(**body.model_dump(exclude={"api_key", "clear_key", "base_url", "model"}),
                             base_url=url, model=body.model.strip() if body.model else None)
        if body.api_key is not None:
            key = body.api_key.get_secret_value().strip()
            if (not key or len(key) > 4096 or not key.isascii() or not key.isprintable()
                    or " " in key or key in url or key == config.model):
                raise Problem(422, "invalid_key")
            encrypted = self.cipher(create=True).encrypt((url + "\n" + key).encode())
        db.execute("UPDATE settings SET llm_config=?,llm_secret_ciphertext=?",
                   (config.model_dump_json(), encrypted))

