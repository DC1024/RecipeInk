"""Small, per-application cache of searchable fields from public recipe documents."""
import json
from functools import lru_cache

FIELDS = frozenset(("name", "name_en", "description", "notes", "text", "title", "spec", "prep"))


def values(node):
    if isinstance(node, list):
        for child in node:
            yield from values(child)
    elif isinstance(node, dict):
        for key, child in node.items():
            if key in FIELDS and isinstance(child, str):
                yield child.encode("utf-8")
            elif isinstance(child, (dict, list)):
                yield from values(child)


def extract(raw):
    # 0xff cannot occur in UTF-8. A query cannot span two fields, even if it contains NUL.
    # bytes.lower() matches the built-in SQLite ASCII-only lower().
    return b"\xff".join(values(json.loads(raw))).lower()


class Keywords:
    capacity = 1536

    def __init__(self):
        # Both the original bytes and decoded search fields are bounded by the JSON length.
        # Use the entire public document as key, never a reusable id or version number.
        self.cached = lru_cache(maxsize=self.capacity)(extract)

    def register(self, connection, query):
        needle = query.strip().encode("utf-8").lower()

        def matches(raw):
            return needle in (self.cached(raw) if len(raw) <= 2048 else extract(raw))

        connection.create_function("keyword_match", 1, matches, deterministic=True)
