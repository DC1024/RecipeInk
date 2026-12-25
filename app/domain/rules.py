"""Small reference calculations for M0 fixtures. No rewriting of saved text."""
import re
from dataclasses import dataclass
from decimal import Decimal, localcontext
from fractions import Fraction

from .quantities import amount_number
from .recipe import Recipe, present


def measured(raw: object) -> Fraction | None:
    """Only explicit unsigned base-ten amounts are safe to combine."""
    s = str(raw).strip()
    if not re.fullmatch(r"[0-9]{1,128}(?:\.[0-9]{1,128})?", s):
        return None
    return Fraction(s)


def printable(n: Fraction | None) -> str | None:
    if n is None:
        return None
    # Round only for preview. Inputs and sums stay exact.
    with localcontext() as ctx:
        ctx.prec = max(28, len(str(n.numerator)) + len(str(n.denominator)) + 6)
        x = Decimal(n.numerator) / n.denominator
        return format(x, "f").rstrip("0").rstrip(".") if x % 1 else str(int(x))


@dataclass(frozen=True)
class Pour:
    seq: int
    added: str | None
    total: str | None
    conflict: bool


def water_rows(doc: Recipe) -> tuple[Pour, ...]:
    """Only feed pour stages to this rule. A gap stops inferred values downstream."""
    prev = Fraction(0)
    rows = []
    for step in doc.steps:
        add = measured(step.water_add_g)
        total = measured(step.water_total_g)
        ambiguous = ((present(step.water_add_g) and add is None) or
                     (present(step.water_total_g) and total is None))
        conflict = prev is not None and total is not None and (
            total < prev or (add is not None and prev + add != total))
        if prev is not None and not conflict and not ambiguous:
            if add is None and total is not None:
                add = total - prev
            if total is None and add is not None:
                total = prev + add
            prev = total
        else:
            prev = None
        rows.append(Pour(step.seq, printable(add), printable(total), conflict))
    return tuple(rows)


@dataclass(frozen=True)
class PrepRow:
    key: str
    spec: str
    prep: str
    unit: str
    total: str


@dataclass(frozen=True)
class Prep:
    rows: tuple[PrepRow, ...]
    review: tuple[str, ...]
    unknown_ice_drinks: int


UNITS = {"ml": ("ml", 1), "L": ("ml", 1000), "g": ("g", 1),
         "kg": ("g", 1000), "个": ("个", 1), "块": ("块", 1), "茶匙": ("茶匙", 1), "汤匙": ("汤匙", 1)}


def prep_list(items: list[tuple[Recipe, int]]) -> Prep:
    """Sum ingredients and finished components. Never scan free text for quantities."""
    totals = {}
    review = []
    ice_gaps = set()
    for i, (recipe, servings) in enumerate(items, 1):
        if type(servings) is not int or servings < 1:
            raise ValueError("invalid servings")
        amounts = {p.key: p for p in recipe.params}
        ingredients = [*recipe.ingredients, *recipe.components]
        for j, ingredient in enumerate(ingredients, 1):
            path = f"{i}/{j}"
            key = ingredient.ingredient_key
            value, unit = ingredient.amount, ingredient.unit
            if ingredient.param_key:
                param = amounts.get(ingredient.param_key)
                if param is not None:
                    value, unit = param.value, param.unit
            if key == "ice" and not present(value):
                ice_gaps.add(i)
            if ingredient.scale_mode == "fixed":
                continue
            number = amount_number(value)
            if (number is None or unit not in UNITS or not recipe.base_servings
                    or ingredient.scale_mode == "manual"):
                review.append(path)
                continue
            canonical, factor = UNITS[unit]
            quantity = number * factor * servings / recipe.base_servings
            if unit in ("块", "个") and quantity.denominator != 1:
                review.append(path)
                continue
            # Unmatched names remain separate even if their spelling is identical.
            identity = (key or f"unmatched/{path}", ingredient.spec or "",
                        ingredient.prep or "", canonical)
            totals[identity] = totals.get(identity, Fraction(0)) + quantity
    return Prep(tuple(PrepRow(*k, printable(v)) for k, v in totals.items()),
                tuple(review), len(ice_gaps))
