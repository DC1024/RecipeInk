"""Bounded public lookup. Provider failures are isolated from other useful results."""
import asyncio
import re

from app.api import models as m
from app.errors import Problem
from . import community
from .drinks import GROUPS, house_candidate, key, matches
from .providers import warning

PUBLIC_CODES = {"remote_timeout": "public_timeout", "remote_limit": "public_limit"}


def rank(score, item):
    doc = item.doc
    # Score the original, before M6 can translate a title or convert a measure.
    chinese = bool(re.search("[一-鿿]", doc.name + "".join(s.text for s in doc.steps)))
    units = {r.unit for r in doc.ingredients if r.unit}
    metric = bool(units & {"g", "ml", "kg", "L"}) and not units & {"oz", "fl oz", "lb"}
    return (score, not chinese, not metric, not bool(doc.base_servings))


def distinct(scored):
    seen, result = set(), []
    for _, item in sorted(scored, key=lambda pair: rank(*pair)):
        doc = item.doc
        name = key(doc.name)
        signature = (min(GROUPS.get(name, {name})), doc.category, doc.ingredients, doc.components, doc.params, doc.custom_slots,
                     doc.steps, doc.base_servings)
        if signature in seen:
            continue
        seen.add(signature)
        result.append(item)
        if len(result) == 3:
            break
    return result


async def indexed(query, index, remote, catalog):
    found = await asyncio.to_thread(matches, query, index)
    scored, online = [], []
    for score, entry in found:
        if entry.doc:
            scored.append((score, house_candidate(entry, catalog)))
        elif query.allow_web and len(online) < 3:
            online.append((score, entry))

    async def fetch(score, entry):
        try:
            items = await community.lookup(entry, query, remote, catalog)
            return [(score, item) for item in items], None
        except (ValueError, KeyError, TypeError, Problem) as error:
            code = PUBLIC_CODES.get(getattr(error, "code", None), "public_unavailable")
            return [], warning(code).model_copy(update={"path": entry.provider})

    notices = []
    for rows, issue in await asyncio.gather(*(fetch(*pair) for pair in online)):
        scored.extend(rows)
        if issue and issue not in notices:
            notices.append(issue)
    return m.SearchResult(candidates=distinct(scored), warnings=notices)
