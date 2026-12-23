"""Versioned display metadata. No recipes or production user data in resources."""
from importlib.resources import files
from typing import Literal

from pydantic import model_validator

from .recipe import Contract, Key, Name, Recipe, Scale, present


class Label(Contract):
    zh: Name
    en: Name


class Choice(Label):
    key: Key


class Slot(Label):
    key: Key
    group: Key
    kind: Literal["text", "quantity", "choice", "bool"]
    unit: Name | None = None
    options: tuple[Choice, ...] = ()
    render_style: Key
    priority: Literal[1, 2, 3]
    scale_mode: Scale
    scope: Literal["document", "step", "both"] = "document"

    @model_validator(mode="after")
    def valid_options(self):
        if (self.kind == "choice") != bool(self.options):
            raise ValueError("only choices take a nonempty options list")
        if len({o.key for o in self.options}) != len(self.options):
            raise ValueError("duplicate option")
        return self


class Rule(Contract):
    all_of: tuple[Key, ...]
    suggest: tuple[Key, ...]


class Catalog(Contract):
    schema_version: Literal[1]
    slots: tuple[Slot, ...]
    tags: tuple[Choice, ...]
    rules: tuple[Rule, ...]

    @model_validator(mode="after")
    def check_links(self):
        slots = {s.key for s in self.slots}
        tags = {t.key for t in self.tags}
        if len(slots) != len(self.slots) or len(tags) != len(self.tags):
            raise ValueError("duplicate catalog entry")
        for rule in self.rules:
            if not rule.all_of or set(rule.all_of) - tags or set(rule.suggest) - slots:
                raise ValueError("invalid recommendation rule")
        return self

    def missing(self, recipe: Recipe) -> tuple[str, ...]:
        tags = set(recipe.tags)
        if recipe.category:
            tags.add(recipe.category)
        filled = {p.key for p in recipe.params if present(p.value)}
        for step in recipe.steps:
            filled.update(p.key for p in step.params if present(p.value))
        keys = (key for rule in self.rules if tags.issuperset(rule.all_of)
                for key in rule.suggest if key not in filled)
        return tuple(dict.fromkeys(keys))


def builtin_catalog() -> Catalog:
    return Catalog.model_validate_json(files("app.resources").joinpath("slots.v1.json").read_bytes())
