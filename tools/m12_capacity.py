"""Exercise the real pre-compaction SQLite backup limit using synthetic free pages."""
import tempfile
from contextlib import closing
from pathlib import Path

from app.db import backup, schema
from app.errors import Problem


def main():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for extra in (0, 1):
            path = root / f"{extra}.db"
            target = root / f"{extra}.zip"
            schema.migrate(path)
            with closing(schema.connect(path)) as db:
                db.execute("PRAGMA journal_mode=DELETE")
                page = db.execute("PRAGMA page_size").fetchone()[0]
                size = backup.MAX_DB + extra * page
                db.execute("BEGIN")
                db.execute("CREATE TABLE ballast(data BLOB)")
                # Fill overflow pages then free them, leaving a valid but uncompacted RecipeInk DB.
                free = db.execute("PRAGMA freelist_count").fetchone()[0]
                pages = (size - backup.size(db)) // page + free
                db.execute("INSERT INTO ballast VALUES(zeroblob(?))", (pages * (page - 4),))
                db.execute("DROP TABLE ballast")
                db.commit()
                assert backup.size(db) == size
            try:
                backup.make_archive(path, target)
            except Problem as exc:
                assert extra == 1 and exc.code == "backup_size" and not target.exists()
                print(size, "rejected before copy")
            else:
                assert extra == 0
                backup.unpack(target, root / "restored.db")
                print(size, "copied, compacted and unpacked", target.stat().st_size)


if __name__ == "__main__":
    main()
