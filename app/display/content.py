"""Convert frozen recipe versions to public display lines and exact preparation totals."""
from collections import OrderedDict
from dataclasses import dataclass
from fractions import Fraction

from app.domain.recipe import Ingredient, present
from app.domain.quantities import amount_number
from app.domain.rules import printable, water_rows
from app.errors import Problem


@dataclass(frozen=True)
class Row:
    kind: str
    text: str
    path: str
    amount: str = ""


@dataclass(frozen=True)
class Card:
    position: int
    title: str
    rows: tuple[Row, ...]


# Only explicit conversions within a dimension. Unrecognized units stay verbatim.
UNITS = {"ml": ("ml", 1), "mL": ("ml", 1), "毫升": ("ml", 1), "L": ("ml", 1000),
         "l": ("ml", 1000), "升": ("ml", 1000), "g": ("g", 1), "克": ("g", 1),
         "kg": ("g", 1000), "千克": ("g", 1000)}
PIECES = {"个", "块", "片", "颗", "枝", "枚", "count", "pcs"}
UNITS.update({key: (key, 1) for key in PIECES | {"oz", "茶匙", "汤匙", "tsp", "tbsp", "滴", "勺", "份", "serving", "servings"}})
SUPPLIES = {"ice_g": "ice", "ice_count": "ice", "dose_g": "grounds", "water_g": "water",
            "tea_g": "tea", "milk_ml": "milk", "shot_g": "espresso"}


def fmt(number):
    if number.denominator == 1:
        return str(number.numerator)
    # Use an approximation mark when more than three places are needed.
    rounded = round(number, 3)
    if rounded != number:
        if rounded == 0:
            return printable(number)
        return "≈" + printable(rounded)
    return printable(number)


def clock(n):
    return f"{n // 60}:{n % 60:02}"


def join(*parts):
    return " · ".join(str(x).strip() for x in parts if present(x))


class Content:
    def __init__(self, options, items, slots, aliases, language):
        self.options, self.items = options, items
        self.slots = {s.key: s for s in slots}
        self.aliases = aliases
        self.lang = "zh" if language == "zh-CN" else "en"
        self.total = options.quantity_view == "total"
        self.notices = []
        self.pending = []
        self.sums = OrderedDict()
        self.ice_missing = set()
        self.operations = 0
        self.cards = tuple(self.card(item, i) for i, item in enumerate(items, 1))
        self.prep = self.preparation()

    def t(self, zh, en):
        return zh if self.lang == "zh" else en

    def name(self, doc):
        return doc.name_en if self.lang == "en" and present(doc.name_en) else doc.name

    def label(self, key):
        slot = self.slots.get(key)
        return getattr(slot, self.lang) if slot else key

    def text(self, value, unit=None, key=None):
        if not present(value):
            return ""
        if isinstance(value, bool):
            return self.t("是", "Yes") if value else self.t("否", "No")
        slot = self.slots.get(key)
        if slot:
            for opt in slot.options:
                if opt.key == value:
                    return getattr(opt, self.lang)
        if unit == "count":
            unit = self.t("块" if key in ("ice_count", "ice") else "次", "count")
        return f"{value} {unit}".strip() if present(unit) else str(value).strip()

    def warn(self, text):
        if text not in self.notices:
            self.notices.append(text)

    def factor(self, doc, count):
        if not doc.base_servings:
            self.warn(self.name(doc) + self.t(" · 原方份数未填，保留原量，暂停换算。",
                                            " · Unknown yield. Original amounts shown."))
            return None
        return Fraction(count, doc.base_servings)

    def ingredients(self, doc):
        params = {p.key: p for p in doc.params}
        represented, links = {}, set()
        for kind, rows in (("ingredients", doc.ingredients), ("components", doc.components)):
            for j, obj in enumerate(rows):
                item = obj
                if obj.param_key:
                    p = params[obj.param_key]
                    links.add(p.key)
                    slot = self.slots.get(p.key)
                    item = obj.model_copy(update={"amount": p.value, "unit": p.unit or (slot and slot.unit),
                                                  "scale_mode": slot.scale_mode if slot else obj.scale_mode})
                alias = self.aliases.get((obj.name, obj.spec or ""))
                key = obj.ingredient_key or (alias[0] if alias else None)
                if obj.param_key in SUPPLIES:
                    key = key or SUPPLIES[obj.param_key]
                unit = item.unit or (alias[1] if alias and alias[0] == key else None)
                item = item.model_copy(update={"ingredient_key": key, "unit": unit})
                if key:
                    represented.setdefault(key, []).append(item)
                yield item, f"{kind}/{j}", kind
        for j, p in enumerate(doc.params):
            key = SUPPLIES.get(p.key)
            if not key or p.key in links or not present(p.value):
                continue
            slot = self.slots[p.key]
            unit = p.unit or slot.unit
            if key in represented:
                # An unlinked second declaration is never added to the original amount.
                existing = represented[key]
                if not any(amount_number(r.amount) == amount_number(p.value) and r.unit == unit for r in existing):
                    self.warn(join(self.name(doc), self.label(p.key), self.t(
                        "与原料用量重复或冲突，请核对。备料只计原料行。",
                        "Overlapping amounts. Check both fields. Only the ingredient row is counted.")))
                continue
            item = Ingredient(name=self.label(p.key), ingredient_key=key, unit=unit,
                              scale_mode=slot.scale_mode).model_copy(update={"amount": p.value})
            represented[key] = [item]
            yield item, f"params/{j}", "params"

    def scaled(self, item, factor, prep):
        number = amount_number(item.amount)
        if item.scale_mode == "fixed" or (item.scale_mode == "prep_only" and not prep):
            return None
        if number is None or factor is None or item.scale_mode == "manual" or item.unit not in UNITS:
            return None
        result = number * factor
        if item.unit in PIECES and result.denominator != 1:
            return None
        return result

    def collect(self, item, factor, position, path, name, references, ancestors):
        self.operations += 1
        if self.operations > 4000:
            raise Problem(422, "plan_too_large")
        rid = getattr(item, "recipe_id", None)
        if self.options.expand_components and rid:
            if rid in ancestors:
                raise Problem(422, "component_cycle")
            child = references[rid]
            amount = amount_number(item.amount)
            if (factor is not None and amount is not None and child.base_servings
                    and item.unit in ("份", "serving", "servings") and item.scale_mode in ("linear", "prep_only")):
                parts = list(self.ingredients(child))
                if parts:
                    for ingredient, suffix, _ in parts:
                        self.collect(ingredient, factor * amount / child.base_servings,
                                     position, path + "/" + suffix, self.name(child), references, ancestors | {rid})
                    return
            self.warn(item.name + self.t(" · 展开需指定组件份数和原方产出，按成品列出。",
                                         " · Needs servings and yield to expand. Listed as finished."))
        if item.scale_mode == "fixed":
            return
        if (item.ingredient_key == "ice" or (not item.ingredient_key and
                item.name.strip().casefold() in {"冰", "冰块", "ice", "ice cubes"})) and not present(item.amount):
            self.ice_missing.add(self.items[position-1].recipe_id)
            return
        descriptor = join(item.name, item.spec, item.prep)
        amount = self.scaled(item, factor, True)
        if amount is None:
            self.pending.append(join(name, descriptor, self.text(item.amount, item.unit)))
            return
        unit, mult = UNITS[item.unit]
        key = (item.ingredient_key or f"unmatched/{path}", item.spec, item.prep, unit)
        if key not in self.sums:
            self.sums[key] = [descriptor, Fraction(0)]
        self.sums[key][1] += amount * mult

    def preparation(self):
        lines = []
        for (key, _, _, unit), (name, amount) in self.sums.items():
            lines.append(f"{name}  {self.text(fmt(amount), unit, key if key == 'ice' else None)}")
        if self.ice_missing:
            count = len(self.ice_missing)
            note = self.t(f"另有 {count} 种饮品冰量未填", f"Ice missing for {count} drink(s)")
            self.warn(note)
            lines.append(note)
        for text in self.pending:
            lines.append(self.t("待核对  ", "Check  ") + text)
        if self.pending:
            self.warn(self.t("待核对项保留原文，未计入备料合计。", "Check items are not included in totals."))
        if not lines:
            lines.append(self.t("无可汇总的原料", "No ingredients to total"))
        return tuple(lines)

    def overview(self, card, *, brief=False):
        """Consolidate generated reminders. Only a consented summary drops user rows."""
        doc = self.items[card.position - 1].doc
        kept, omitted = [], []
        for row in card.rows:
            if row.kind == "instruction":
                # The title already says "original" and the phone retains the yield warning.
                if not doc.base_servings or (brief and row.path.endswith("/steps")):
                    continue
            if brief and row.kind in ("step", "note"):
                omitted.append(row)
            else:
                kept.append(row)
        if omitted:
            steps = sum(r.kind == "step" for r in omitted)
            notes = len(omitted) - steps
            labels = [self.t(f"{steps} 步骤", f"{steps} steps")] if steps else []
            if notes:
                labels.append(self.t(f"{notes} 备注", f"{notes} notes"))
            kept.append(Row("summary", self.t("摘要 · 另有 ", "Summary · More ") +
                            " / ".join(labels), f"/items/{card.position-1}/summary"))
        return Card(card.position, card.title, tuple(kept)), tuple(omitted)

    def card(self, selected, position):
        t = self.t
        doc = selected.doc
        name = self.name(doc)
        n = selected.servings
        factor = self.factor(doc, n)
        each = self.factor(doc, 1) if not self.total else factor
        refs = {v.recipe_id: v.doc for v in selected.resolved_components}
        rows = []
        prefix = f"/items/{position-1}/doc/"
        used = set()
        by_stage = False

        def add(kind, text, path, amount=""):
            if present(text):
                rows.append(Row(kind, text.strip(), prefix + path, amount))

        for obj, path, kind in self.ingredients(doc):
            self.collect(obj, factor, position, prefix + path, name, refs, {selected.recipe_id})
            if obj.param_key:
                used.add(obj.param_key)
            if kind == "params":
                continue
            amount = self.scaled(obj, each, False)
            by_stage |= obj.scale_mode == "prep_only"
            display = self.text(fmt(amount) if amount is not None else obj.amount, obj.unit, obj.param_key)
            if amount is None and each not in (None, 1) and obj.scale_mode in ("manual", "linear") and display:
                display += t("（原量待核）", " (check original)")
            title = join(obj.name, obj.spec, obj.prep)
            text = join(f"{title}  {display}".strip(), obj.note, getattr(obj, "detail", None))
            add("ingredient", text, path, display if display and text == f"{title}  {display}" else "")
        for j, p in enumerate(doc.params):
            if not present(p.value) or p.key in used:
                continue
            slot = self.slots.get(p.key)
            unit = p.unit or (slot.unit if slot else None)
            value = p.value
            if slot and slot.scale_mode == "linear" and each is not None:
                scaled = self.scaled(Ingredient(name=p.key, unit=unit).model_copy(update={"amount": value}), each, False)
                if scaled is not None:
                    value = fmt(scaled)
            if slot and slot.scale_mode == "prep_only":
                by_stage = True
            add("parameter", self.label(p.key) + "  " + self.text(value, unit, p.key), f"params/{j}")
        for j, p in enumerate(doc.custom_slots):
            if present(p.value):
                amount = self.scaled(Ingredient(name=p.label, unit=p.unit, scale_mode=p.scale_mode)
                                     .model_copy(update={"amount": p.value}), each, False)
                add("parameter", p.label + "  " + self.text(fmt(amount) if amount is not None else p.value,
                                                           p.unit), f"custom_slots/{j}")
        if factor is None:
            add("instruction", t("原方份数未填 · 以上为原量", "Unknown yield · original amounts"), "base_servings")
        if by_stage and factor is not None and factor != 1:
            add("instruction", t("分次制作 · 原方 × ", "Repeat base × ") + fmt(factor), "base_servings")
        if (self.total or doc.base_servings not in (None, 1)) and doc.steps:
            add("instruction", t("步骤按原方执行", "Follow original steps"), "steps")
        pours = water_rows(doc)
        for j, step in enumerate(doc.steps):
            fields = []
            if step.start_s is not None:
                fields.append(clock(step.start_s))
            fields.extend((step.title, step.text))
            if step.pour_duration_s is not None:
                fields.append(t("注水 ", "Pour ") + clock(step.pour_duration_s))
            pour = pours[j]
            if present(step.water_add_g) or pour.added:
                fields.append("+" + self.text(step.water_add_g if present(step.water_add_g) else pour.added, "g"))
            if present(step.water_total_g) or pour.total:
                fields.append(t("累计 ", "Total ") + self.text(
                    step.water_total_g if present(step.water_total_g) else pour.total, "g"))
            if step.drip_finish_s is not None:
                fields.append(t("滴滤结束 ", "Drip end ") + clock(step.drip_finish_s))
            if pour.conflict:
                fields.append(t("水量待核", "Check water"))
                self.warn(join(name, t("注水量不一致", "Water totals conflict")))
            fields.extend(self.label(p.key) + " " + self.text(p.value, p.unit, p.key)
                          for p in step.params if present(p.value))
            if join(*fields):
                add("step", f"{step.seq:02}  " + join(*fields), f"steps/{j}")
        add("note", doc.description, "description")
        add("note", doc.notes, "notes")
        title = f"{name}  ×{n}"
        if factor is None:
            title += t(" · 原量", " · Original")
        return Card(position, title, tuple(rows))

