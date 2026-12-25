"""Initial database revision shared by M0 fixtures and the M1 migrator."""
import json
import sqlite3
from pathlib import Path

from app.domain.catalog import builtin_catalog


def initialize_empty(db: sqlite3.Connection) -> None:
    """Apply the reference DDL and dictionary atomically. Refuse an existing database."""
    if db.in_transaction or db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone():
        raise ValueError("expected an empty database and no open transaction")
    if db.execute("PRAGMA user_version").fetchone()[0]:
        raise ValueError("unexpected schema revision")
    db.execute("PRAGMA foreign_keys=ON")
    if not db.execute("PRAGMA foreign_keys").fetchone()[0]:
        raise RuntimeError("foreign keys unavailable")
    catalog = builtin_catalog()
    ddl = Path(__file__).with_name("migrations").joinpath("001_initial.sql").read_text()
    try:
        db.executescript("BEGIN IMMEDIATE;\n" + ddl)
        db.executemany("INSERT INTO slot_defs VALUES(?,?,1)",
                       ((s.key, s.model_dump_json()) for s in catalog.slots))
        db.executemany("INSERT INTO tags VALUES(?,?,1)",
                       ((s.key, s.model_dump_json()) for s in catalog.tags))
        pairs = ((json.dumps(sorted(rule.all_of)), key)
                 for rule in catalog.rules for key in rule.suggest)
        db.executemany("INSERT INTO tag_slots VALUES(?,?,?,1)",
                       ((tags, key, i) for i, (tags, key) in enumerate(pairs, 1)))
        db.commit()
    except BaseException:
        db.rollback()
        raise


def connect(path: Path) -> sqlite3.Connection:
    db = sqlite3.connect(path, timeout=3, isolation_level=None, check_same_thread=False)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db


def migrate(path: Path) -> None:
    """Open only a fresh or recognized RecipeInk database. Back up existing revisions 1–5."""
    from contextlib import closing
    from uuid import uuid4

    with closing(connect(path)) as db:
        rev = db.execute("PRAGMA user_version").fetchone()[0]
        fresh = rev == 0
        if fresh:
            initialize_empty(db)
            rev = 1
        if rev not in (1, 2, 3, 4, 5, 6):
            raise RuntimeError("Unsupported database revision")
        recorded = [row[0] for row in db.execute("SELECT revision FROM schema_migrations ORDER BY revision")]
        if recorded != list(range(1, rev + 1)):
            raise RuntimeError("Inconsistent migration record")
        if rev < 6:
            if not fresh:
                with closing(sqlite3.connect(path.with_suffix(f".v{rev}-{uuid4().hex}.db"))) as backup:
                    db.backup(backup)
            scripts = ("002_confirmations.sql", "003_display.sql", "004_capture.sql", "005_pull.sql",
                       "006_offline.sql")[rev - 1:]
            ddl = "\n".join(Path(__file__).with_name("migrations").joinpath(f).read_text()
                            for f in scripts)
            db.executescript("BEGIN IMMEDIATE;\n" + ddl + "\nCOMMIT;")
        if db.execute("PRAGMA foreign_key_check").fetchone():
            raise RuntimeError("Inconsistent database references")
        db.execute("PRAGMA journal_mode=WAL")
