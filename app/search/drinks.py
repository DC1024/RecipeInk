"""Search the bundled Chinese recipes and the fixed directory of public drink resources."""
from dataclasses import dataclass, replace
from threading import Lock
from importlib.resources import files
import json
from pathlib import PurePosixPath
import re
from unicodedata import combining, normalize
from urllib.parse import quote

from app.domain.offline import Pack, word_key
from app.offline import pack_source
from app.domain.recipe import Ingredient, Param, Recipe, Source, Step
from .providers import ALIASES, candidate, now, parameter_units, validate_values

PROJECTS = {
    "howtodrink": ("MoYuM/HowToDrink", "drink/"),
    "howtocook": ("Anduin2017/HowToCook", "dishes/drink/"),
    "twobrew": ("2brew/2brew.github.io", "public/"),
}
NAMES = {
    "v_60": ("V60", "手冲", "手冲咖啡", "滤杯", "pour over", "三段式", "粕谷哲", "Tetsu Kasuya"),
    "aeropress": ("爱乐压", "AeroPress", "爱乐压咖啡"),
    "moka": ("摩卡壶", "Moka pot", "摩卡壶咖啡"),
}
SYNONYMS = {
    "尼格罗尼": "内格罗尼", "代基里": "黛绮丽", "浓缩咖啡马天尼": "咖啡马天尼",
    "古典鸡尾酒": "古典", "黑俄罗斯": "黑色俄罗斯", "莫吉托": "Mojito莫吉托",
    "大都会": "柯梦波丹", "印度奶茶": "masala chai", "奶茶": "milk tea",
    "长岛冰茶": "long island", "红茶": "black tea", "乌龙茶": "oolong tea",
    "莫西多": "莫吉托", "mojito cocktail": "莫吉托", "gnt": "金汤力", "琴汤尼": "金汤力",
    "金托尼": "金汤力", "澳式白咖啡": "澳白", "馥芮白": "澳白", "fw": "澳白",
    "iced americano coffee": "冰美式", "ice latte": "冰拿铁", "手沖": "V60 手冲",
    "冰拿鐵": "冰拿铁", "綠茶": "绿茶", "烏龍茶": "乌龙茶", "珍奶": "珍珠奶茶",
    "boba": "珍珠奶茶", "bubble tea": "珍珠奶茶", "柠茶": "柠檬茶",
    "菠萝咖啡特调": "pineapple coffee", "柠檬水": "lemonade",
}
CATEGORIES_ZH = {"coffee": "咖啡", "tea": "茶饮", "cocktail": "鸡尾酒", "other": "其他饮品"}


def key(text):
    latin = normalize("NFKD", text).casefold()
    return re.sub(r"[\s·’'&+_-]", "", "".join(c for c in latin if not combining(c)))


def aliases():
    groups = {}
    for a, b in (*ALIASES.items(), *SYNONYMS.items()):
        group = groups.get(key(a), set()) | groups.get(key(b), set()) | {key(a), key(b)}
        for name in group:
            groups[name] = group
    return groups


GROUPS = aliases()


def read(name):
    return json.loads(files("app.resources").joinpath(name).read_bytes())


@dataclass(frozen=True)
class Entry:
    provider: str
    category: str
    title: str
    path: str
    terms: tuple[str, ...]
    doc: Recipe | None = None
    materials: tuple[str, ...] = ()

    def url(self, raw=False):
        project, prefix = PROJECTS[self.provider]
        path = quote(prefix + self.path)
        if raw:
            return f"https://raw.githubusercontent.com/{project}/master/{path}"
        return f"https://github.com/{project}/blob/master/{path}"


def house_doc(category, row, catalog):
    params = dict(row.get("params", {}))
    methods = [tag for tag in row["tags"] if tag in {"stir", "build", "muddle", "shake", "pour_over", "steep", "blend"}]
    if len(methods) == 1:
        params["method"] = methods[0]
    contents = []
    for name, amount, unit in row["ingredients"]:
        link = None
        if category == "coffee" and name.endswith("咖啡粉") and unit == "g":
            link = "dose_g"
        elif name == "水" and unit == "g":
            link = "water_g"
        if link:
            params[link] = amount
            contents.append(Ingredient(name=name, param_key=link))
        else:
            contents.append(Ingredient(name=name, amount=amount, unit=unit))
    steps = [Step(seq=i, text=text) for i, text in enumerate(row["steps"], 1)]
    doc = Recipe(schema_version=1, name=row["name"], name_en=row["name_en"], category=category,
                 lang="zh-CN", tags=row["tags"], base_servings=1, ingredients=contents,
                 params=[Param(key=k, value=v) for k, v in params.items()], steps=steps,
                 source=Source(origin="builtin", provider="house"))
    validate_values(doc, catalog)
    return parameter_units(doc, catalog)


def entries(catalog):
    for category, rows in read("house-drinks.json").items():
        for row in rows:
            doc = house_doc(category, row, catalog)
            yield Entry("house", category, doc.name, "", (doc.name, doc.name_en, *row["aliases"]), doc)
    for project, groups in read("drink-index.json").items():
        provider = project.lower()
        for category, paths in groups.items():
            for path in paths:
                title = PurePosixPath(path).stem
                yield Entry(provider, category, title, path, (title,))
    for stem, terms in NAMES.items():
        yield Entry("twobrew", "coffee", terms[0], stem + ".json", terms)


class LocalIndex:
    """One bounded snapshot per installation. Cache keys include the actual stored content."""

    def __init__(self):
        self.lock = Lock()
        self.clear()

    def clear(self):
        with self.lock:
            self.snapshot = self.cached = None

    def read(self, db, query, index, glossary):
        if query.provider not in ("auto", "pack", "house"):
            return index
        packs = ()
        if query.provider != "house":
            packs = tuple(raw for (raw,) in db.execute("""SELECT body FROM offline_packs WHERE enabled=1
                          AND (? IS NULL OR pack_id=?) ORDER BY rowid""", (query.pack_id, query.pack_id)))
        if not packs and not glossary.terms:
            return () if query.provider == "pack" else index
        snapshot = (query.provider, glossary, packs)
        with self.lock:
            if snapshot == self.snapshot:
                return self.cached
            result = local_index(packs, query, index, glossary)
            if sum(len(raw.encode()) for raw in packs) <= 1024 * 1024:
                self.snapshot, self.cached = snapshot, result
            return result


def local_index(packs, query, index, glossary):
    """Expand only local names. Never use user dictionaries to form remote queries."""
    if query.provider not in ("auto", "pack", "house"):
        return index
    synonyms = {}
    for rule in glossary.terms:
        if rule.enabled and rule.scope in ("ingredient", "drink"):
            synonyms.setdefault(rule.identity(), []).append(rule.target)
            synonyms.setdefault((rule.scope, word_key(rule.target)), []).append(rule.source)

    def expand(entry):
        if not entry.doc or not synonyms:
            return entry
        names = tuple(alias for term in entry.terms
                      for alias in synonyms.get(("drink", word_key(term)), ()))
        materials = tuple(alias for row in (*entry.doc.ingredients, *entry.doc.components)
                          for alias in synonyms.get(("ingredient", word_key(row.name)), ()))
        return replace(entry, terms=entry.terms + names, materials=materials)

    result = []
    if query.provider != "house":
        for raw in packs:
            pack = Pack.model_validate_json(raw)
            source = pack_source(pack)
            for item in pack.recipes:
                doc = item.doc.model_copy(update={"source": source})
                terms = (doc.name, doc.name_en or "", *item.aliases)
                result.append(expand(Entry("pack", doc.category or "other", doc.name, "", terms, doc)))
    if query.provider != "pack":
        result.extend(expand(entry) for entry in index)
    return result


def near(a, b):
    """Allow one typo in a longer local Latin title, including a transposition."""
    if not (5 <= len(a) <= 64 and a.isascii() and a.isalpha()) or abs(len(a) - len(b)) > 1:
        return False
    if len(a) > len(b):
        a, b = b, a
    i = next((i for i in range(len(a)) if a[i] != b[i]), len(a))
    if len(a) != len(b):
        return a[i:] == b[i+1:]
    return a[i+1:] == b[i+1:] or (a[i:i+2] == b[i:i+2][::-1] and a[i+2:] == b[i+2:])


def relevance(query, entry, text=None):
    if query.category and query.category != entry.category:
        return None
    if (query.method and entry.doc and query.method not in entry.doc.tags and
            not any(p.key == "method" and p.value == query.method for p in entry.doc.params)):
        return None
    if text is None:
        text = key(query.query)
    if not text:
        return None
    terms = [key(t) for t in entry.terms]
    if text == terms[0]:
        return 0
    if text in terms or GROUPS.get(text, set()).intersection(terms):
        return 1
    if text in (entry.category, CATEGORIES_ZH[entry.category]):
        return 3
    if any(text in term for term in terms):
        return 2
    if entry.doc and (any(text in key(i.name) for i in (*entry.doc.ingredients, *entry.doc.components))
                      or any(text in key(term) for term in entry.materials)):
        return 4
    if entry.doc and any(near(text, term) for term in terms):
        return 5
    return None


def matches(query, index):
    found = []
    text = key(query.query)
    for entry in index:
        if query.provider not in ("auto", entry.provider):
            continue
        score = relevance(query, entry, text)
        if score is not None:
            found.append((score, entry))
    if any(score < 5 and (item.doc or query.allow_web) for score, item in found):
        found = [pair for pair in found if pair[0] < 5]
    return sorted(found, key=lambda item: item[0])


def house_candidate(entry, catalog):
    source = entry.doc.source.model_copy(update={"queried_at": now()})
    return candidate(entry.doc.model_copy(update={"source": source}), source.pack_name or "RecipeInk", catalog)
