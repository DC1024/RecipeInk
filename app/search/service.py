"""One-shot candidate provenance and durable, transactionally idempotent capture."""
import hashlib
import threading
from collections import OrderedDict
from time import monotonic

from app.auth import Limit
from app.api import models as m
from app.domain.catalog import builtin_catalog
from app.domain.recipe import RecipeRef
from app.errors import Problem
from .drinks import LocalIndex, PROJECTS, entries
from .multisource import PUBLIC_CODES, indexed
from .providers import CATEGORIES, METHODS, ChatModel, CocktailDB, classify, warning


class SearchService:
    def __init__(self, remote, settings):
        self.remote = remote
        self.settings = settings
        self.catalog = builtin_catalog()
        self.index = tuple(entries(self.catalog))
        self.local = LocalIndex()
        self.pending = OrderedDict()
        self.lock = threading.Lock()
        self.limit = Limit()
        self.offline_limit = Limit(60, "local_search_limit")
        self.connections = Limit(10, "probe_limit")

    def model(self, config, encrypted):
        if not config:
            raise Problem(422, "model_missing")
        return ChatModel(self.remote, config, self.settings.decrypt(config, encrypted))

    async def candidates(self, query, config, encrypted, index=None):
        if query.pack_id and query.provider != "pack":
            raise Problem(422, "invalid")
        if (query.category and query.category not in CATEGORIES
                or query.method and query.method not in METHODS):
            raise Problem(422, "invalid")
        web = query.allow_web and (not config or config.web_enabled)
        selected = query.provider
        query = query.model_copy(update={"allow_web": web})
        notices = []
        if not web and (selected in PROJECTS or selected == "cocktaildb"):
            return m.SearchResult(candidates=(), warnings=[warning("web_disabled")])
        if selected == "cocktaildb" and query.category not in (None, "cocktail"):
            return m.SearchResult(candidates=(), warnings=[warning("category_mismatch")])
        if selected in ("auto", "house", "pack") or selected in PROJECTS:
            result = await indexed(query, self.index if index is None else index, self.remote, self.catalog)
            if result.candidates:
                return result
            notices.extend(result.warnings)
            if selected != "auto" or not web:
                return m.SearchResult(candidates=(), warnings=notices or [warning("index_empty")])

        # The original lookup and model fallback also support pre-M7 API requests.
        category = "cocktail" if selected == "cocktaildb" else classify(query)
        query = query.model_copy(update={"category": category})
        if web and category == "cocktail" and selected != "model":
            key = self.settings.cocktail_key()
            if key:
                try:
                    result = await CocktailDB(self.remote, key).lookup(query, self.catalog)
                    if result.candidates:
                        return result.model_copy(update={"warnings": (*notices, *result.warnings)})
                    notices.append(warning("public_empty"))
                except Problem as exc:
                    code = PUBLIC_CODES.get(exc.code, "public_unavailable")
                    if selected == "cocktaildb" or not config and not selected:
                        raise Problem(exc.status, code) from None
                    notices.append(warning(code))
            else:
                notices.append(warning("cocktaildb_unconfigured"))

        if selected == "cocktaildb":
            return m.SearchResult(candidates=(), warnings=notices)
        if not config or not config.model:
            return m.SearchResult(candidates=(), warnings=[*notices, warning("model_missing")])
        result = await self.model(config, encrypted).lookup(query, self.catalog)
        return m.SearchResult(candidates=result.candidates, warnings=[*notices, *result.warnings])

    def remember(self, actor, result):
        # Only provenance, never a query, candidate body or API key.
        with self.lock:
            now = monotonic()
            for cid in list(self.pending):
                if self.pending[cid][1] <= now:
                    del self.pending[cid]
            for item in result.candidates:
                self.pending[item.candidate_id] = actor, now + 1800, item.doc.source
            while len(self.pending) > 256:
                self.pending.popitem(last=False)

    def verified_document(self, capture, actor_id):
        with self.lock:
            record = self.pending.get(capture.candidate_id)
            if not record or record[0] != actor_id or record[1] <= monotonic():
                raise Problem(410, "candidate_expired")
            return capture.doc.model_copy(update={"source": record[2]})

    def capture(self, lib, body):
        # The caller holds BEGIN IMMEDIATE. Concurrent retries see the committed receipt.
        payload = body.doc.model_dump_json(exclude={"source"}, exclude_defaults=True)
        fingerprint = hashlib.sha256(payload.encode()).digest()
        prior = lib.db.execute("""SELECT candidate_id,fingerprint,recipe_id FROM capture_receipts
            WHERE actor=? AND (request_id=? OR candidate_id=?)""",
                               (lib.actor, body.request_id, body.candidate_id)).fetchall()
        if prior:
            if len(prior) != 1 or (prior[0][0], prior[0][1]) != (body.candidate_id, fingerprint):
                raise Problem(409, "capture_conflict")
            rid = prior[0][2]
            if not lib.db.execute("SELECT 1 FROM recipes WHERE id=?", (rid,)).fetchone():
                raise Problem(410, "capture_removed")
            return RecipeRef(recipe_id=rid, version=1)
        doc = self.verified_document(body, lib.actor)
        result = lib.create(doc)
        lib.db.execute("INSERT INTO capture_receipts VALUES(?,?,?,?,?)",
                       (lib.actor, body.request_id, body.candidate_id, fingerprint, result.recipe_id))
        return result

