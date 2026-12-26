"""Recompute the reviewed snapshot in one SQLite transaction before saving any version."""
import hashlib
import re

from app.api import models as m
from app.domain.recipe import Recipe
from app.errors import Problem
from app.localization import localize
from app.offline import dictionary


def review(lib, body):
    state = dictionary(lib.db)
    digest = hashlib.sha256(b"localization-v1\0")
    digest.update(m.BatchLocalize(items=body.items, options=body.options).model_dump_json().encode())
    digest.update(state.model_dump_json().encode())
    digest.update(str(lib.retention()).encode())
    for ref in body.items:
        head = lib.current(ref.recipe_id)
        if head.version != ref.version:
            raise Problem(409, "version_conflict")
        digest.update(head.model_dump_json().encode())
    return state.glossary, digest.digest()


def selected(doc, result, choices):
    keep = set(choices)
    if len(keep) != len(choices) or any(i >= len(result.changes) for i in keep):
        raise Problem(422, "invalid")
    # Use only paths generated in this request, never those in imported comparisons.
    data = doc.model_dump(mode="json")
    proposed = result.doc.model_dump(mode="json")
    for i, change in enumerate(result.changes):
        if i not in keep:
            continue
        parts = change.path.split("/")
        if parts[0] == "params" or len(parts) > 3 and parts[2] == "params":
            parts.pop()  # trailing slot key is for display
        if parts == ["name"]:
            data["name_en"] = proposed["name_en"]
        dest, src = data, proposed
        for part in parts[:-1]:
            field = int(part) if part.isdigit() else part
            dest, src = dest[field], src[field]
        last = parts[-1]
        key = int(last) if last.isdigit() else last
        dest[key] = src[key]
        data["original_lines"].append(change.model_dump())
    return Recipe.model_validate(data)


def install(bind, DB):
    @bind("batchPreview")
    def preview(lib: DB, body: m.BatchLocalize):
        glossary, digest = review(lib, body)
        rows = []
        for ref in body.items:
            doc = lib.version(ref).doc
            result = localize(doc, body.options, glossary)
            names = (*result.doc.ingredients, *result.doc.components)
            pending = dict.fromkeys(x.name for x in names if re.search("[A-Za-z]{2}", x.name)
                                    and not re.search("[一-鿿]", x.name))
            rows.append(m.LocalizeRow(**ref.model_dump(), name=doc.name, changes=result.changes,
                                      warnings=result.warnings, untranslated=tuple(pending)))
        token, expiry = lib._ticket(digest)
        return m.BatchReview(keep=lib.retention(), rows=rows, preview_id=token, expires_at=expiry)

    @bind("batchApply")
    def apply(lib: DB, body: m.ApplyLocalize):
        glossary, digest = review(lib, body)
        if len(body.selected) != len(body.items) or not any(body.selected):
            raise Problem(422, "invalid")
        lib._ticket(digest, body.preview_id)
        for ref, choices in zip(body.items, body.selected, strict=True):
            if choices:
                doc = lib.version(ref).doc
                result = localize(doc, body.options, glossary)
                lib.append(ref.recipe_id, ref.version, doc=selected(doc, result, choices))
