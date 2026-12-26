"""Canonical recipe documents. Missing facts are never synthesized here."""
from base64 import b64decode, b64encode
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, field_validator, model_validator


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)

    @field_validator("schema_version", "priority", "mount_clockwise", mode="before", check_fields=False)
    @classmethod
    def require_integer_literal(cls, value):
        if type(value) is not int:
            raise ValueError("integer literal required")
        return value


Key = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")]
Ref = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,128}$")]
Name = Annotated[str, Field(min_length=1, max_length=200, pattern=r"\S")]
Text = Annotated[str, Field(max_length=4096)]
Positive = Annotated[StrictInt, Field(ge=1, le=9223372036854775807)]
Index = Annotated[StrictInt, Field(ge=0, le=9223372036854775807)]
Scale = Literal["linear", "prep_only", "fixed", "manual"]
# Use decimal strings or integers for exact amounts. Keep ranges and phrases verbatim.
Amount = Annotated[str, Field(max_length=128)] | Index | None
Value = Text | StrictInt | StrictBool | None


class Param(Contract):
    key: Key
    value: Value = None
    unit: Name | None = None


class CustomSlot(Contract):
    label: Name
    value: Value = None
    unit: Text | None = None
    priority: Literal[1, 2, 3] = 3
    scale_mode: Scale = "manual"


class Ingredient(Contract):
    name: Name
    ingredient_key: Key | None = None
    spec: Text | None = None
    amount: Amount = None
    unit: Text | None = None
    role: Text | None = None
    prep: Text | None = None
    note: Text | None = None
    scale_mode: Scale = "linear"
    # Link to the same measured fact in params, not a second ingredient.
    param_key: Key | None = None


class Component(Ingredient):
    recipe_id: Positive | None = None
    detail: Text | None = None


class Step(Contract):
    seq: Positive
    title: Text | None = None
    text: Text = ""
    start_s: Index | None = None
    pour_duration_s: Index | None = None
    drip_finish_s: Index | None = None
    water_add_g: Amount = None
    water_total_g: Amount = None
    params: tuple[Param, ...] = ()


class Source(Contract):
    origin: Literal["manual", "llm", "public_api", "import", "builtin", "pack"]
    provider: Literal["howtodrink", "howtocook", "twobrew", "cocktaildb", "house", "pack"] | None = None
    pack_id: Key | None = None
    pack_name: Name | None = None
    pack_version: Positive | None = None
    mode: Literal["web", "knowledge"] | None = None
    model: Name | None = None
    queried_at: Text | None = None
    url: Text | None = None


class InkPhoto(Contract):
    """256 square, two 4-bit gray samples per byte, high nibble first."""
    gray4: Annotated[str, Field(min_length=43692, max_length=43692)]

    @field_validator("gray4")
    @classmethod
    def fixed_raster(cls, value):
        raw = b64decode(value, validate=True)
        if len(raw) != 256 * 256 // 2 or b64encode(raw).decode() != value:
            raise ValueError("invalid gray4 image")
        return value


class Comparison(Contract):
    original_name: Name | None = None
    adopted_name: Name | None = None
    path: Text
    before: Annotated[str, Field(max_length=10000)]
    after: Annotated[str, Field(max_length=10000)]


class Recipe(Contract):
    schema_version: Literal[1]
    name: Name
    name_en: Text | None = None
    lang: Name | None = None
    category: Key | None = None
    description: Text = ""
    tags: tuple[Key, ...] = ()
    base_servings: Positive | None = None
    params: tuple[Param, ...] = ()
    ingredients: tuple[Ingredient, ...] = ()
    steps: tuple[Step, ...] = ()
    components: tuple[Component, ...] = ()
    custom_slots: tuple[CustomSlot, ...] = ()
    notes: Text = ""
    source: Source | None = None
    original_lines: tuple[Comparison, ...] = ()
    # Missing on older documents. Null selects a local illustration automatically.
    illustration: Literal["none", "latte", "coffee", "tea", "cocktail", "tall", "rocks"] | InkPhoto | None = None

    @model_validator(mode="after")
    def unambiguous(self):
        for position, step in enumerate(self.steps, 1):
            if step.seq != position:
                raise ValueError("step.seq must be contiguous and one-based")
            for param in step.params:
                if param.key in Step.model_fields:
                    raise ValueError("use the dedicated step field")
        for group in [self.params, *(step.params for step in self.steps)]:
            if len({item.key for item in group}) != len(group):
                raise ValueError("duplicate parameter within one scope")
        refs = [item.param_key for item in (*self.ingredients, *self.components)
                if item.param_key is not None]
        if len(refs) != len(set(refs)) or set(refs) - {p.key for p in self.params}:
            raise ValueError("parameter links must resolve uniquely")
        if any(i.param_key and (present(i.amount) or present(i.unit))
               for i in (*self.ingredients, *self.components)):
            raise ValueError("a linked ingredient cannot repeat an amount or unit")
        return self


class RecipeRef(Contract):
    recipe_id: Positive
    version: Positive


class RecipeVersion(RecipeRef):
    doc: Recipe


class Issue(Contract):
    code: Key
    path: Text = ""
    message_key: Name


def present(value: object) -> bool:
    """False and 0 are real values. Never use truthiness for slot filtering."""
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, tuple, dict)):
        return bool(value)
    return value is not None
