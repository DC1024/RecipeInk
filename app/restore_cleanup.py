"""Admin-reviewed reclamation of sealed restore copies on a local POSIX volume.

Only a verified, unmodified, expired SQLite scratch file is eligible. There is
no recursive deletion, filename input from HTTP, or backup deletion here.
"""
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import hmac
import os
from pathlib import Path
import re
import secrets
import stat
import time

from app.db.backup import DATABASE, MAX_DB
from app.errors import Problem

try:
    import fcntl
except ImportError:  # Outside POSIX keep ordinary restores, never reclaim orphaned files.
    fcntl = None

TASK = re.compile(r"\.restore-[0-9a-f]{32}")
MARK = ".recipeink-owned-v1"
KEY = "restore-ownership.key"
REVIEW_TTL = 300
RD = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
DIR = RD | getattr(os, "O_DIRECTORY", 0)
NEW = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)


def supported():
    return fcntl is not None and hasattr(os, "O_NOFOLLOW") and os.unlink in os.supports_dir_fd


def exclusive(fd):
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)


def identity(st):
    return st.st_dev, st.st_ino


def signature(st):
    return (*identity(st), st.st_size, st.st_mtime_ns, st.st_ctime_ns)


def regular(st):
    return stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and st.st_uid == os.geteuid()


def read_fixed(directory, name, length):
    info = os.stat(name, dir_fd=directory, follow_symlinks=False)
    if not regular(info) or info.st_size != length or stat.S_IMODE(info.st_mode) != 0o600:
        raise ValueError("Unrecognized record")
    with os.fdopen(os.open(name, RD, dir_fd=directory), "rb") as stream:
        if signature(os.fstat(stream.fileno())) != signature(info):
            raise ValueError("Changed record")
        data = stream.read(length + 1)
        if len(data) != length:
            raise ValueError("Invalid record")
        return data


def create(directory, name, data):
    with os.fdopen(os.open(name, NEW, 0o600, dir_fd=directory), "wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def key(root, initialize=False):
    # Separate from model credentials and from the exported database.
    path = Path(os.environ.get("RECIPEINK_VAULT_DIR") or root / "secrets")
    if initialize:
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(path, DIR)
    try:
        if initialize:
            try:
                create(fd, KEY, secrets.token_bytes(32))
            except FileExistsError:
                pass
        return read_fixed(fd, KEY, 32)
    finally:
        os.close(fd)


def receipt(secret, task, directory, info, expires, digest):
    body = repr(("recipeink-restore-v1", task, identity(directory), signature(info), expires, digest))
    return expires.to_bytes(8, "big") + hmac.digest(secret, body.encode(), "sha256")


class Task:
    """Hold an exclusive directory lease from upload through discard or commit."""

    def __init__(self, root):
        self.root = root
        self.task = ".restore-" + secrets.token_hex(16)
        self.name = str(root / self.task)
        self.fd = None
        self.owned = {}
        self.closed = False
        os.mkdir(self.name, 0o700)
        if supported():
            self.fd = os.open(self.name, DIR)
            try:
                exclusive(self.fd)
            except BaseException:
                os.close(self.fd)
                raise

    def new(self, name):
        if self.closed or name not in ("input.zip", DATABASE, MARK) or name in self.owned:
            raise ValueError("Unexpected scratch file")
        if self.fd is None:
            fd = os.open(Path(self.name) / name, NEW, 0o600)
        else:
            fd = os.open(name, NEW, 0o600, dir_fd=self.fd)
        self.owned[name] = fd  # Pin each inode for the active task, including failed uploads.
        return os.fdopen(os.dup(fd), "wb")

    def remove(self, name):
        fd = self.owned[name]
        if self.fd is None:
            path = Path(self.name) / name
            info = path.lstat()
        else:
            info = os.stat(name, dir_fd=self.fd, follow_symlinks=False)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not os.path.samestat(info, os.fstat(fd)):
            raise OSError("Replaced scratch file")
        if self.fd is None:
            path.unlink()
        else:
            os.unlink(name, dir_fd=self.fd)
        os.close(self.owned.pop(name))

    def seal(self, checksum, expires_at):
        if self.fd is None:
            return
        try:
            info = os.fstat(self.owned[DATABASE])
            token = receipt(key(self.root, True), self.task, os.fstat(self.fd), info,
                            int(expires_at.timestamp()) + 1, checksum)
            with self.new(MARK) as record:
                record.write(token)
                record.flush()
                os.fsync(record.fileno())
        except (OSError, ValueError):
            # An unavailable vault must not block recovery. Unsigned copies stay excluded.
            return

    def cleanup(self):
        # Normal lifecycle of this active task. Do not touch any unowned file or rollback ZIP.
        if self.closed:
            return
        self.closed = True
        try:
            if self.fd is not None and not os.path.samestat(os.lstat(self.name), os.fstat(self.fd)):
                return
            for name in tuple(self.owned):
                self.remove(name)
            os.rmdir(self.name)
        except OSError:
            # Housekeeping errors must not turn a committed restore into a reported failure.
            pass
        finally:
            for file in self.owned.values():
                os.close(file)
            if self.fd is not None:
                os.close(self.fd)


@dataclass(frozen=True)
class Copy:
    name: str
    folder: tuple
    db: tuple
    marker: tuple
    token: bytes


@contextmanager
def locked(rootfd, name):
    if not TASK.fullmatch(name):
        raise ValueError("Unexpected task")
    fd = os.open(name, DIR, dir_fd=rootfd)
    try:
        info = os.fstat(fd)
        if (info.st_uid != os.geteuid() or info.st_dev != os.fstat(rootfd).st_dev
                or stat.S_IMODE(info.st_mode) != 0o700):
            raise ValueError("Untrusted workspace")
        exclusive(fd)
        yield fd
    finally:
        os.close(fd)


def inspect(rootfd, name, fd, secret):
    if not secret or set(os.listdir(fd)) != {DATABASE, MARK}:
        return None
    folder = os.fstat(fd)
    info = os.stat(DATABASE, dir_fd=fd, follow_symlinks=False)
    marker = os.stat(MARK, dir_fd=fd, follow_symlinks=False)
    if (not regular(info) or info.st_dev != folder.st_dev or marker.st_dev != folder.st_dev
            or not 0 < info.st_size <= MAX_DB):
        return None
    token = read_fixed(fd, MARK, 40)
    expires = int.from_bytes(token[:8], "big")
    if expires > time.time():
        return None
    with os.fdopen(os.open(DATABASE, RD, dir_fd=fd), "rb") as stream:
        if signature(os.fstat(stream.fileno())) != signature(info):
            return None
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    expected = receipt(secret, name, folder, info, expires, digest)
    if not hmac.compare_digest(expected, token):
        return None
    result = Copy(name, identity(folder), signature(info), signature(marker), token)
    return result if unchanged(rootfd, fd, result) else None


def unchanged(rootfd, fd, item):
    return (identity(os.stat(item.name, dir_fd=rootfd, follow_symlinks=False)) == item.folder
            and set(os.listdir(fd)) == {DATABASE, MARK}
            and signature(os.stat(MARK, dir_fd=fd, follow_symlinks=False)) == item.marker
            and signature(os.stat(DATABASE, dir_fd=fd, follow_symlinks=False)) == item.db)


class Reviews:
    """One short-lived preview per single-worker installation. Call under the maintenance lock."""

    def __init__(self, root):
        self.root = root
        self.pending = None

    def preview(self, actor):
        self.pending = None
        rootfd = os.open(self.root, DIR)
        try:
            try:
                secret = key(self.root)
            except (OSError, ValueError):
                secret = None
            items = []
            skipped = backups = 0
            for name in os.listdir(rootfd):
                if name.startswith("before-restore-") and name.endswith(".zip"):
                    backups += 1
                if not name.startswith(".restore-"):
                    continue
                try:
                    with locked(rootfd, name) as fd:
                        item = inspect(rootfd, name, fd, secret)
                except (ValueError, OSError):
                    item = None
                if item is None:
                    skipped += 1
                else:
                    items.append(item)
            token = secrets.token_urlsafe(24)
            if items:
                self.pending = actor, token, time.monotonic()+REVIEW_TTL, items
            return dict(preview_id=token, tasks=len(items), bytes=sum(i.db[2] for i in items),
                        skipped=skipped, backups=backups, ttl=REVIEW_TTL)
        finally:
            os.close(rootfd)

    def apply(self, actor, token):
        if not self.pending or self.pending[:2] != (actor, token):
            raise Problem(410, "cleanup_expired")
        _, _, expires, items = self.pending
        self.pending = None
        if time.monotonic() >= expires:
            raise Problem(410, "cleanup_expired")
        secret = key(self.root)
        rootfd = os.open(self.root, DIR)
        removed = released = skipped = errors = 0
        try:
            for item in items:
                try:
                    with locked(rootfd, item.name) as fd:
                        if inspect(rootfd, item.name, fd, secret) != item or not unchanged(rootfd, fd, item):
                            skipped += 1
                            continue
                        os.unlink(DATABASE, dir_fd=fd)
                        removed += 1
                        released += item.db[2]
                        os.unlink(MARK, dir_fd=fd)
                        if identity(os.stat(item.name, dir_fd=rootfd, follow_symlinks=False)) == item.folder:
                            os.rmdir(item.name, dir_fd=rootfd)
                except (ValueError, FileNotFoundError, BlockingIOError, NotADirectoryError):
                    skipped += 1
                except OSError:
                    errors += 1
        finally:
            os.close(rootfd)
        return dict(removed=removed, bytes=released, skipped=skipped, errors=errors)
