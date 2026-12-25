"""Read data only from the public resources indexed in drinks.py."""
import re

from app.domain.recipe import Ingredient, Param, Recipe, Source, Step
from .drinks import key
from .providers import actions, candidate, iced, now, parameter_units, validate_values
from .remote import strict_json

NUMBER = r"(?:\d{1,5}/\d{1,5}|\d{1,5}(?:\.\d{1,4})?)"
QTY = rf"({NUMBER}(?:\s*[-–~～至]\s*{NUMBER})?)"
UNIT = r"(毫升|公克|克|千克|升|ml|cc|kg|g|茶匙|汤匙|吧勺|小匙|大勺|勺|片|小块|小段|段|杯|块|枝|颗|个|包|罐|滴|粒|撮)"
FIRST = re.compile(rf"{QTY}\s*{UNIT}\s*(.+)", re.I)
LAST = re.compile(rf"(.+?)\s*{QTY}\s*{UNIT}\s*((?:[，,（(].*)?)", re.I)
UNITS = {"毫升": "ml", "cc": "ml", "克": "g", "公克": "g", "千克": "kg", "升": "L"}
MANUAL = re.compile(r"少许|适量|少量|几滴|根据口味|可选|备用|补满|顶部加|以上")


def chinese_item(line):
    # Match a complete row in one of the two documented ingredient orders.
    line = re.sub(r"^([^()（）]+)[(（]([\d.]+\s*(?:ml|cc|g))[)）]$", r"\1 \2", line, flags=re.I)
    first = FIRST.fullmatch(line)
    last = LAST.fullmatch(line) if not first else None
    if first:
        amount, unit, name = first.groups()
        note = None
    elif last:
        name, amount, unit, note = last.groups()
    else:
        return Ingredient(name=line, scale_mode="manual")
    unit = UNITS.get(unit.lower(), unit.lower())
    manual = (re.search(r"[-–~～至]", amount) or MANUAL.search(line)
              or unit not in ("ml", "g", "kg", "L", "茶匙", "汤匙", "片", "块", "枝", "颗", "个"))
    return Ingredient(name=name.strip(), amount=amount, unit=unit, note=note or None,
                      scale_mode="manual" if manual else "linear")


def clean(line):
    line = re.sub(r"!?\[([^\]]{0,200})\]\([^)]*\)", r"\1", line)
    line = re.sub(r"^\s*(?:[-*+]|\d+[.)])\s+", "", line)
    return line.replace("**", "").replace("`", "").strip()


def howto(entry, text):
    if not text.strip().startswith("# " + entry.title):
        raise ValueError
    parts = re.split(r"^##[ \t]+([^\n]+)\n", text.replace("\r\n", "\n"), flags=re.M)
    headings = [s.strip() for s in parts[1::2]]
    if len(set(headings)) != len(headings) or "必备原料和工具" not in headings:
        raise ValueError
    sections = dict(zip(headings, parts[2::2]))
    calculation = sections.get("计算", "")
    raw = calculation or sections["必备原料和工具"]
    lines = []
    optional = [clean(s) for s in sections["必备原料和工具"].splitlines() if "可选" in s]
    for line in raw.splitlines():
        if not re.match(r"^\s*[-*+]\s+", line):
            continue
        if len(line) > 500 or len(lines) >= 60:
            raise ValueError
        text = clean(line)
        if not text or "一杯分量" in text or text.endswith(("：", ":")):
            continue
        # Some community pages place several "N ml ..." rows on the same bullet.
        chunks = re.split(r"\s+(?=\d+(?:\.\d+)?\s*毫升\s*\D)", text) if FIRST.fullmatch(text) else [text]
        for chunk in chunks:
            item = chinese_item(chunk)
            if any(s.startswith(item.name) for s in optional):
                item = item.model_copy(update={"scale_mode": "manual", "note": item.note or "可选"})
            lines.append(item)
    instructions = sections.get("制作方法") or sections.get("操作") or ""
    if not lines or not instructions.strip():
        raise ValueError
    steps = []
    for section in (instructions, sections.get("装饰", "")):
        for line in section.splitlines():
            if line.strip().startswith(("!", "<", "```")):
                continue
            value = clean(line.removeprefix("### "))
            if value and value not in ("无", "无。", "无装饰"):
                steps.append(Step(seq=len(steps) + 1, text=value))
    if not steps or len(steps) > 50:
        raise ValueError
    tags = actions(instructions)
    if entry.category == "tea" and re.search("浸泡|泡茶|冲泡|浸润", instructions):
        tags.append("steep")
    if iced(lines, instructions):
        tags.append("iced")
    one = re.search(r"一杯分量|正好够\s*1\s*个?人", calculation)
    return Recipe(schema_version=1, category=entry.category, lang="zh-CN", name=entry.title,
                  base_servings=1 if one else None, tags=tags, ingredients=lines, steps=steps)


# Translate structured action codes. The upstream app explicitly labels water as ml.
ACTIONS = {"pour": "注水", "wait": "等待", "bloom": "闷蒸", "add": "加入咖啡粉",
           "press": "下压", "place": "放入活塞", "heat": "加热水", "brew": "萃取",
           "lid": "盖好滤盖", "invert": "翻转", "stir": "搅拌", "swirl": "轻晃",
           "filter": "放入滤纸"}
GRIND = ("意式研磨", "极细研磨", "细研磨", "中细研磨", "中等研磨", "中粗研磨", "粗研磨")
STYLES = {
    "v_60.json": {"boring": "基础三段式", "tetsu-kasuya": "粕谷哲"},
    "aeropress.json": {"standrard": "标准法", "inverted": "倒置法", "classic-espresso": "浓缩风格"},
    "moka.json": {"moka-pot": "经典"},
}


def positive(n):
    if type(n) is not int or n < 1 or n > 10000:
        raise ValueError
    return n


def coffee_doc(entry, row):
    params = row["ingridients"]  # field spelling in 2brew
    dose, water = positive(params["coffee"]), positive(params["water"])
    temp = positive(params["temp"])
    if temp > 100 or not isinstance(row["steps"], list) or not 1 <= len(row["steps"]) <= 36:
        raise ValueError
    steps, elapsed, total = [], 0, 0
    for step in row["steps"]:
        action, seconds = step["type"], positive(step["time"])
        title = ACTIONS[action]
        if action == "pour":
            ml = positive(step["amount"])
            total += ml
            title += f" {ml} ml"
        elif "amount" in step:
            raise ValueError
        steps.append(Step(seq=len(steps)+1, start_s=elapsed, text=f"{title} · {seconds} 秒"))
        elapsed += seconds
    if total != water or elapsed != positive(params["time"]):
        raise ValueError
    style = STYLES[entry.path][row["name"]]
    tags = ["pour_over"] if entry.path == "v_60.json" else ["steep"] if entry.path == "aeropress.json" else []
    fields = [Param(key="dose_g", value=dose), Param(key="water_c", value=temp),
              Param(key="duration_s", value=elapsed), Param(key="dripper", value=entry.title)]
    grind = params.get("grind")
    if type(grind) is int and 1 <= grind <= len(GRIND):
        fields.append(Param(key="grind", value=GRIND[grind - 1]))
    return Recipe(schema_version=1, category="coffee", lang="zh-CN", name=f"{entry.title} · {style}",
                  tags=tags, params=fields,
                  ingredients=[Ingredient(name="咖啡粉", param_key="dose_g"),
                               Ingredient(name="水", unit="ml", amount=water, scale_mode="prep_only")],
                  steps=steps)


def twobrew(entry, text, query):
    rows = strict_json(text)
    if not isinstance(rows, list) or len(rows) > 40:
        raise ValueError
    results = []
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("name"), str) or row["name"] not in STYLES[entry.path]:
            continue
        if key(query) in ("粕谷哲", "tetsukasuya") and row["name"] != "tetsu-kasuya":
            continue
        if key(query) == "三段式" and row["name"] != "boring":
            continue
        try:
            results.append(coffee_doc(entry, row))
        except (KeyError, TypeError, ValueError):
            continue
    if not results:
        raise ValueError
    return results


async def lookup(entry, query, remote, catalog):
    text = await remote.public_text(entry.url(raw=True))
    docs = twobrew(entry, text, query.query) if entry.provider == "twobrew" else [howto(entry, text)]
    source = Source(origin="public_api", provider=entry.provider, mode="web", queried_at=now(), url=entry.url())
    result = []
    for doc in docs:
        if query.method and query.method not in doc.tags:
            continue
        validate_values(doc, catalog)
        doc = parameter_units(doc, catalog).model_copy(update={"source": source})
        variant = {"howtodrink": "HowToDrink", "howtocook": "HowToCook", "twobrew": "2brew"}[entry.provider]
        result.append(candidate(doc, variant, catalog))
    return result
