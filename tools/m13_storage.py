"""Report storage candidates in a stopped COPY only. Never open, print or delete file contents."""
import argparse
import json
import os
import re
from pathlib import Path


def inventory(root: Path):
    db = root / "recipeink.db"
    if root.is_symlink() or not root.is_dir() or db.is_symlink() or not db.is_file():
        raise ValueError("Expected the data directory of a stopped RecipeInk copy")
    groups = {key: dict(count=0, bytes=0) for key in ("database", "restore", "export", "snapshot", "safety")}

    def add(kind, item):
        groups[kind]["count"] += 1
        groups[kind]["bytes"] += item.stat(follow_symlinks=False).st_size

    with os.scandir(root) as entries:
        for entry in entries:
            if entry.is_file(follow_symlinks=False):
                if entry.name in {"recipeink.db", "recipeink.db-wal", "recipeink.db-shm"}:
                    add("database", entry)
                elif entry.name.startswith("before-restore-") and entry.name.endswith(".zip"):
                    add("safety", entry)
                continue
            match = re.fullmatch(r"\.(restore|export|snapshot)-[a-z0-9_]+", entry.name)
            if not match or not entry.is_dir(follow_symlinks=False):
                continue
            with os.scandir(entry.path) as files:
                for item in files:
                    if item.is_file(follow_symlinks=False):
                        add(match[1], item)
    return groups


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cold_copy", type=Path)
    print(json.dumps(inventory(parser.parse_args().cold_copy), indent=2))
