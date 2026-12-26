"""Offline, opt-in transformations. The unmodified recipe is always the preview input."""
import json
import re
from fractions import Fraction
from importlib.resources import files

from app.api.models import Localized, LocalizeOptions
from app.domain.quantities import decimal, normalize, parse
from app.domain.offline import word_key
from app.domain.recipe import Comparison, Issue, Recipe, present

WORDS = json.loads(files("app.resources").joinpath("zh-drinks.json").read_bytes())
FOOD = WORDS["liquids"] | WORDS["ingredients"]
LIQUIDS = set(WORDS["liquids"]) | set(WORDS["liquids"].values())
TERMS = FOOD | WORDS["terms"] | WORDS["phrases"]
OUNCE = {"bar": Fraction(30), "us": Fraction("29.5735295625"),
         "imperial": Fraction("28.4130625")}
FLUID = {"floz": None, "fluidounce": None, "fluidounces": None, "液盎司": None,
         "usfloz": "us", "flozus": "us", "usfluidounce": "us", "usfluidounces": "us",
         "ukfloz": "imperial", "impfloz": "imperial", "imperialfloz": "imperial",
         "flozuk": "imperial", "imperialfluidounce": "imperial", "imperialfluidounces": "imperial"}
WEIGHT_OZ = ("ozwt", "wtoz", "ozav", "重量盎司")
METRIC = {
    **{k: ("ml", 1000) for k in ("l", "liter", "liters", "litre", "litres", "升")},
    "dl": ("ml", 100), "cl": ("ml", 10), "厘升": ("ml", 10),
    **{k: ("ml", 1) for k in ("ml", "毫升", "milliliters", "millilitres")},
    "kg": ("g", 1000), "千克": ("g", 1000), "g": ("g", 1), "克": ("g", 1),
    "grams": ("g", 1), "gram": ("g", 1),
    **{k: ("g", Fraction("453.59237")) for k in ("lb", "lbs", "pound", "pounds")},
    **{k: ("g", Fraction("28.349523125")) for k in WEIGHT_OZ},
    "°c": ("°C", 1), "℃": ("°C", 1),
}
SPOONS = {k: "茶匙" for k in ("tsp", "tsps", "teaspoon", "teaspoons", "茶匙")}
SPOONS.update({k: "汤匙" for k in ("tbsp", "tbs", "tbsps", "tablespoon", "tablespoons", "汤匙")})
VAGUE = {"dash": "dash", "dashes": "dashes", "splash": "少许", "a splash": "少许",
         "pinch": "一撮", "a pinch": "一撮", "to taste": "按口味", "as needed": "适量"}
TEXT_PARAMS = {"glass", "grind", "grinder", "dripper", "filter_paper", "roast", "tea_type",
               "milk_type", "base", "juice", "herbs", "ice_when", "toppings", "pour_method"}


def key(text):
    return " ".join(text.casefold().split())


def translated(value, words):
    if not isinstance(value, str):
        return value
    return words.get(key(value).removesuffix("."), value)


def convert(values, unit, liquid, options, warn):
    """Conversion decisions depend on the *original* material, never translated substrings."""
    u = re.sub(r"[\s.]", "", unit.casefold())
    places = 6
    if not u or u in SPOONS:
        target = SPOONS[u] if u and options.translate else unit
    elif u in ("oz", "ounce", "ounces", "盎司") or u in FLUID:
        if not options.metric or options.ounce == "keep":
            return None
        if u not in FLUID and not liquid:
            warn("ambiguous_ounce")
            return None
        factor = OUNCE[FLUID.get(u) or options.ounce]
        values = [n * factor for n in values]
        target, places = "ml", 1
    elif u in ("°f", "℉", "fahrenheit", "f") and options.metric:
        values = [(n - 32) * 5 / 9 for n in values]
        target, places = "°C", 1
    elif u in METRIC and options.metric:
        if u in WEIGHT_OZ and options.ounce == "keep":
            return None
        target, factor = METRIC[u]
        values = [n * factor for n in values]
        if isinstance(factor, Fraction):
            places = 2
    else:
        if u not in METRIC and u not in ("°f", "℉", "fahrenheit", "f"):
            warn("review_measure")
        return None
    if len(values) == 2:
        warn("range_measure")
    numbers = [decimal(x, places) for x in values]
    if places == 6:
        # Avoid changing exact thirds into truncated decimals when scaling portions.
        numbers = [str(x) if s is None or Fraction(s) != x else s for x, s in zip(values, numbers)]
    if None in numbers or (len(values) == 2 and values[0] != values[1] and numbers[0] == numbers[1]):
        warn("review_measure")
        return None
    return "–".join(numbers), target


def measure(row, field, liquid, options, warn):
    value, unit = row[field], row["unit"]
    if not present(value) or isinstance(value, bool):
        return
    parsed = parse(value, unit)
    if not parsed:
        if options.translate and not unit:
            row[field] = translated(value, VAGUE)
        if unit or re.search(r"[/⁄0-9]", str(value)):
            warn("review_measure")
        return
    numbers, raw = parsed
    if numbers[0] < 0 and raw.casefold() not in {"°f", "℉", "fahrenheit", "f", "°c", "℃"}:
        warn("review_measure")
        return
    if unit in {"片", "枝", "块", "个", "颗", "枚", "包", "罐", "粒", "小段", "小块", "杯", "勺", "吧勺", "小匙", "大勺"}:
        if len(numbers) == 2:
            warn("range_measure")
        return
    if not options.metric and not (options.translate and raw.casefold().rstrip(".") in SPOONS):
        return
    # Preserve precision and spelling for existing decimal measurements, including zero.
    if len(numbers) == 1 and "/" not in normalize(value):
        if not raw or (unit and unit in ("ml", "g", "°C", "茶匙", "汤匙")):
            return
    result = convert(numbers, raw, liquid, options, warn)
    if result is None:
        return
    number, target = result
    if str(value) != number:
        row[field] = number
    if target:
        row["unit"] = target
    if len(numbers) == 2 and row.get("scale_mode") in ("linear", "prep_only"):
        row["scale_mode"] = "manual"
    return len(numbers) == 1 and raw and not unit


def line(row, *fields):
    return " ".join(str(row[k]) for k in fields if present(row[k]))


def localize(doc: Recipe, options: LocalizeOptions, glossary=None) -> Localized:
    if not (options.translate or options.metric):
        return Localized(doc=doc)
    data = doc.model_dump(mode="json")
    changes, warnings = [], []
    links = {}
    custom = {t.identity(): t for t in glossary.terms if t.enabled} if glossary else {}

    def lookup(scope, value):
        return custom.get((scope, word_key(value))) if isinstance(value, str) else None

    history = {}
    for entry in doc.original_lines:
        history.setdefault(entry.path, []).append(entry)

    def prior(scope, path, value):
        if not isinstance(value, str):
            return value
        current = value
        for entry in reversed(history.get(path, [])):
            if scope == "ingredient":
                if entry.adopted_name and current == entry.adopted_name and entry.original_name:
                    current = entry.original_name
                    continue
                # M6–M8 stored rendered lines only. Recognize an unambiguous built-in
                # pair with an amount boundary. Never parse an amount out of a label.
                if (entry.after == current or entry.after.startswith(current + " ")):
                    matches = [src for src, target in FOOD.items() if target == current and
                               (word_key(entry.before) == src or
                                re.match(re.escape(src) + r" [0-9¼½¾⅓⅔]", word_key(entry.before)))]
                    if len(matches) == 1:
                        current = matches[0]
                break
            if entry.after != current or not (0 < len(entry.before) <= 200):
                break
            current = entry.before
        return current

    def translate(scope, value, words, path=None):
        rule = lookup(scope, value)
        if not rule and path:
            rule = lookup(scope, prior(scope, path, value))
        return rule.target if rule else translated(value, words)

    def record(path, old, new, **names):
        if old != new:
            changes.append(Comparison(path=path, before=old, after=new, **names))

    def report(path):
        def warn(code):
            warnings.append(Issue(code=code, path=path, message_key="localize." + code))
        return warn

    if options.translate and (lookup("drink", doc.name) or doc.category == "coffee"
                              or key(doc.name).removesuffix(".") != "americano"):
        data["name"] = translate("drink", doc.name, WORDS["drinks"], "name")
        if doc.name != data["name"]:
            record("name", doc.name, data["name"])
            if not present(doc.name_en):
                data["name_en"] = doc.name
    for group in ("ingredients", "components"):
        for i, row in enumerate(data[group]):
            path = f"{group}/{i}"
            old = line(row, "name", "amount", "unit", "prep")
            name = key(row["name"]).removesuffix(".")
            original = prior("ingredient", path, row["name"])
            rule = lookup("ingredient", row["name"]) or lookup("ingredient", original)
            liquid = name in LIQUIDS
            if rule and rule.measure != "auto":
                liquid = rule.measure == "liquid"
            if options.translate:
                row["name"] = rule.target if rule else translated(row["name"], FOOD)
                row["prep"] = translate("term", row["prep"], TERMS)
            if row["param_key"]:
                links[row["param_key"]] = liquid
            elif (options.translate and name in ("lime", "lemon", "青柠", "柠檬")
                  and not row["unit"] and not row["prep"]
                  and (match := re.fullmatch(r"juice of ([1-9][0-9]?)", str(row["amount"]).strip(), re.I))):
                row.update(amount=match[1], unit="个", prep="榨汁")
            else:
                split = measure(row, "amount", liquid, options, report(path))
                if (split and row["scale_mode"] == "manual" and doc.source
                        and doc.source.origin == "public_api"):
                    row["scale_mode"] = "linear"
            record(path, old, line(row, "name", "amount", "unit", "prep"),
                   original_name=original, adopted_name=row["name"])

    def params(rows, prefix):
        for i, row in enumerate(rows):
            path = f"{prefix}/{i}/{row['key']}"
            old = line(row, "value", "unit")
            k = row["key"]
            if k in TEXT_PARAMS and options.translate:
                row["value"] = translate("term", row["value"], TERMS, path)
            if k in {"temperature_c", "water_c", "milk_ml", "yield_ml", "water_g", "tea_g",
                     "dose_g", "shot_g", "ice_g"} or k in links:
                measure(row, "value", links.get(k, k.endswith("_ml")), options, report(path))
            record(path, old, line(row, "value", "unit"))

    params(data["params"], "params")
    for i, row in enumerate(data["steps"]):
        params(row["params"], f"steps/{i}/params")
        if options.translate:
            for field in ("title", "text"):
                old = row[field]
                row[field] = translate("phrase", old, WORDS["terms"] | WORDS["phrases"], f"steps/{i}/{field}")
                record(f"steps/{i}/{field}", old, row[field])
    for i, row in enumerate(data["custom_slots"]):
        if row["unit"]:
            path = f"custom_slots/{i}"
            old = line(row, "value", "unit")
            measure(row, "value", False, options, report(path))
            record(path, old, line(row, "value", "unit"))

    if changes:
        data["original_lines"] = [*doc.original_lines, *changes]
        doc = Recipe.model_validate(data)
    return Localized(doc=doc, changes=changes, warnings=warnings)
