"""Portable, data-only dictionaries and recipe packs. Never embed server identifiers."""
from typing import Annotated, Literal
from unicodedata import normalize

from pydantic import Field, StrictBool, field_validator, model_validator

from .recipe import Contract, Index, InkPhoto, Key, Name, Positive, Recipe, RecipeRef, Ref, Text, present


def word_key(text):
    return " ".join(normalize("NFKC", text).casefold().split()).removesuffix(".")


class Term(Contract):
    scope: Literal["drink", "ingredient", "term", "phrase"]
    source: Name
    target: Name
    enabled: StrictBool = True
    measure: Literal["auto", "liquid", "keep"] = "auto"

    @field_validator("source", "target")
    @classmethod
    def clean(cls, value):
        if not word_key(value):
            raise ValueError("blank mapping")
        return value.strip()

    @model_validator(mode="after")
    def material(self):
        if self.scope != "ingredient" and self.measure != "auto":
            raise ValueError("only ingredients can override ambiguous ounces")
        return self

    def identity(self):
        return self.scope, word_key(self.source)


class Glossary(Contract):
    schema_version: Literal[1]
    terms: Annotated[tuple[Term, ...], Field(max_length=500)]

    @model_validator(mode="after")
    def unique(self):
        if len({t.identity() for t in self.terms}) != len(self.terms):
            raise ValueError("duplicate dictionary key")
        return self


class DictionaryState(Contract):
    revision: Index
    glossary: Glossary


class MergePreview(DictionaryState):
    replaced: tuple[Term, ...]


class PackItem(Contract):
    doc: Recipe
    aliases: Annotated[tuple[Name, ...], Field(max_length=20)] = ()

    @model_validator(mode="after")
    def standalone(self):
        doc = self.doc
        if (doc.source or doc.original_lines or isinstance(doc.illustration, InkPhoto)
                or any(c.recipe_id is not None for c in doc.components)
                or not (doc.ingredients or doc.components or any(present(s.text) for s in doc.steps))):
            raise ValueError("expected a standalone recipe")
        return self


class PackInfo(Contract):
    pack_id: Key
    name: Name
    version: Annotated[Positive, Field(le=2147483647)]
    description: Text = ""


class Pack(PackInfo):
    format: Literal["RecipeInk.pack"]
    schema_version: Literal[1]
    recipes: Annotated[tuple[PackItem, ...], Field(min_length=1, max_length=100)]

    @model_validator(mode="after")
    def unique(self):
        if len({item.doc for item in self.recipes}) != len(self.recipes):
            raise ValueError("duplicate recipe")
        return self


class BuildPack(PackInfo):
    items: Annotated[tuple[RecipeRef, ...], Field(min_length=1, max_length=100)]


class PackPreview(PackInfo):
    titles: tuple[Name, ...]
    previous_version: Positive | None = None
    expected_revision: Ref | None = None


class PackSummary(PackInfo):
    enabled: StrictBool
    revision: Ref
    count: Positive
    titles: tuple[Name, ...]


class PackList(Contract):
    items: tuple[PackSummary, ...]


class Install(Contract):
    pack: Pack
    expected_revision: Ref | None = None


class Remove(Contract):
    expected_revision: Ref


class Toggle(Remove):
    enabled: StrictBool
