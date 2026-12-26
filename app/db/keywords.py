"""Small, per-application cache of searchable fields from public recipe documents."""
import json
from functools import lru_cache
from hashlib import sha256
from threading import Lock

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

        self.large = {}
        self.lock = Lock()

    def clear(self):
        self.cached.cache_clear()
        with self.lock:
            self.large.clear()

    def searchable(self, raw):
        # Large libraries cache only compact public text by document content.
        # Bound the number of entries and bytes even with many edits.
        if len(raw) > 4096:
            return extract(raw)
        digest = sha256(raw).digest()
        with self.lock:
            found = self.large.get(digest)
        if found is not None:
            return found
        value = extract(raw)
        if len(value) <= 768:
            with self.lock:
                if len(self.large) >= 12000:
                    self.large.clear()
                self.large[digest] = value
        return value

    def register(self, connection, query, large=False):
        needle = query.strip().encode("utf-8").lower()

        def matches(raw):
            if large:
                return needle in self.searchable(raw)
            return needle in (self.cached(raw) if len(raw) <= 2048 else extract(raw))

        connection.create_function("keyword_match", 1, matches, deterministic=True)
