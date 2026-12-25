"""Admin-only, bounded imports. All mutations use the caller's SQLite transaction."""
from uuid import uuid4

from pydantic import ValidationError

from app.domain import offline as o
from app.domain.catalog import builtin_catalog
from app.domain.recipe import InkPhoto, Key, Source
from app.errors import Problem
from app.search.providers import validate_values

MAX_BYTES = 512 * 1024
MAX_PACKS = 20
MAX_RECIPES = 500


def dictionary(db):
    revision, raw = db.execute("SELECT revision,body FROM custom_dictionary").fetchone()
    return o.DictionaryState(revision=revision, glossary=o.Glossary.model_validate_json(raw))


def pack_source(pack):
    return Source(origin="pack", provider="pack", pack_id=pack.pack_id,
                  pack_name=pack.name, pack_version=pack.version)


def validate_pack(pack):
    raw = pack.model_dump_json(exclude_defaults=True)
    if len(raw.encode()) > MAX_BYTES:
        raise Problem(422, "too_large")
    catalog = builtin_catalog()
    for i, item in enumerate(pack.recipes):
        # Leave room for the timestamp when capturing into the library.
        doc = item.doc.model_copy(update={"source": pack_source(pack)})
        if len(doc.model_dump_json(exclude_defaults=True).encode()) > 511_900:
            raise Problem(422, "too_large", f"recipes/{i}")
        try:
            validate_values(item.doc, catalog)
        except (TypeError, ValueError):
            raise Problem(422, "pack_recipe", f"recipes/{i}") from None
    return raw


def summary(pack, revision, enabled):
    return o.PackSummary(pack_id=pack.pack_id, name=pack.name, version=pack.version,
                         description=pack.description, count=len(pack.recipes),
                         revision=revision, enabled=bool(enabled),
                         titles=[item.doc.name for item in pack.recipes])


def check_backup(db):
    dictionary(db)
    if db.execute("SELECT count(*) FROM custom_dictionary").fetchone()[0] != 1:
        raise ValueError
    total = 0
    for n, (key, revision, enabled, raw) in enumerate(db.execute("SELECT * FROM offline_packs"), 1):
        if n > MAX_PACKS or len(raw.encode()) > MAX_BYTES:
            raise ValueError
        pack = o.Pack.model_validate_json(raw)
        validate_pack(pack)
        total += summary(pack, revision, enabled).count
        if total > MAX_RECIPES or key != pack.pack_id:
            raise ValueError


def preview(db, pack):
    row = db.execute("SELECT revision,json_extract(body,'$.version') FROM offline_packs WHERE pack_id=?",
                     (pack.pack_id,)).fetchone()
    if row and row[1] >= pack.version:
        raise Problem(409, "pack_version")
    count, total = db.execute("""SELECT count(*),coalesce(sum(json_array_length(body,'$.recipes')),0)
                              FROM offline_packs WHERE pack_id<>?""", (pack.pack_id,)).fetchone()
    if count >= MAX_PACKS or total + len(pack.recipes) > MAX_RECIPES:
        raise Problem(422, "pack_capacity")
    return o.PackPreview(pack_id=pack.pack_id, name=pack.name, version=pack.version,
                         description=pack.description, titles=[item.doc.name for item in pack.recipes],
                         expected_revision=row[0] if row else None, previous_version=row[1] if row else None)


def install(bind, DB):
    @bind("readDictionary")
    def read_dictionary(lib: DB):
        return dictionary(lib.db)

    @bind("setDictionary")
    def save(lib: DB, body: o.DictionaryState):
        result = lib.db.execute("""UPDATE custom_dictionary SET revision=revision+1,body=?
                               WHERE revision=?""", (body.glossary.model_dump_json(), body.revision))
        if not result.rowcount:
            raise Problem(409, "offline_stale")
        return dictionary(lib.db)

    @bind("mergeDictionary")
    def merge(lib: DB, body: o.Glossary):
        current = dictionary(lib.db)
        terms = {item.identity(): item for item in current.glossary.terms}
        replaced = []
        for item in body.terms:
            key = item.identity()
            if key in terms and terms[key] != item:
                replaced.append(terms[key])
            terms[key] = item
        if len(terms) > 500:
            raise Problem(422, "dictionary_full")
        return o.MergePreview(revision=current.revision, replaced=replaced,
                              glossary=o.Glossary(schema_version=1, terms=tuple(terms.values())))

    @bind("listPacks")
    def list_packs(lib: DB):
        rows = lib.db.execute("SELECT body,revision,enabled FROM offline_packs ORDER BY rowid")
        return o.PackList(items=[summary(o.Pack.model_validate_json(raw), rev, enabled)
                                  for raw, rev, enabled in rows])

    @bind("buildPack")
    def build(lib: DB, body: o.BuildPack):
        recipes = []
        size = 0
        for ref in body.items:
            head = lib.current(ref.recipe_id)
            if head.version != ref.version:
                raise Problem(409, "offline_stale")
            doc = head.doc
            public = doc.model_copy(update={
                "source": None, "original_lines": (),
                "illustration": None if isinstance(doc.illustration, InkPhoto) else doc.illustration,
                "components": tuple(c.model_copy(update={"recipe_id": None}) for c in doc.components),
            })
            size += len(public.model_dump_json(exclude_defaults=True).encode())
            if size > MAX_BYTES:
                raise Problem(422, "too_large")
            recipes.append(dict(doc=public))
        try:
            pack = o.Pack(format="RecipeInk.pack", schema_version=1, recipes=recipes,
                          **body.model_dump(exclude={"items"}))
        except ValidationError:
            raise Problem(422, "pack_recipe") from None
        validate_pack(pack)
        return pack

    @bind("previewPack")
    def inspect(lib: DB, body: o.Pack):
        validate_pack(body)
        return preview(lib.db, body)

    @bind("installPack")
    def add(lib: DB, body: o.Install):
        pack = body.pack
        raw = validate_pack(pack)
        if body.expected_revision != preview(lib.db, pack).expected_revision:
            raise Problem(409, "offline_stale")
        # An upgrade preserves the existing enabled flag.
        lib.db.execute("""INSERT INTO offline_packs VALUES(?,?,1,?) ON CONFLICT(pack_id)
                       DO UPDATE SET revision=excluded.revision,body=excluded.body""",
                       (pack.pack_id, uuid4().hex, raw))

    @bind("getPack")
    def export(lib: DB, pack_id: Key):
        return o.Pack.model_validate_json(lib.scalar("SELECT body FROM offline_packs WHERE pack_id=?", pack_id))

    @bind("togglePack")
    def toggle(lib: DB, pack_id: Key, body: o.Toggle):
        if not lib.db.execute("""UPDATE offline_packs SET revision=?,enabled=?
                              WHERE pack_id=? AND revision=?""",
                              (uuid4().hex, body.enabled, pack_id, body.expected_revision)).rowcount:
            raise Problem(409, "offline_stale")

    @bind("removePack")
    def remove(lib: DB, pack_id: Key, body: o.Remove):
        if not lib.db.execute("DELETE FROM offline_packs WHERE pack_id=? AND revision=?",
                              (pack_id, body.expected_revision)).rowcount:
            raise Problem(409, "offline_stale")
