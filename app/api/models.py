"""HTTP input and output contracts. These define data, never route handlers."""
from typing import Annotated, Generic, Literal, TypeVar

from pydantic import AwareDatetime, Field, SecretStr, StrictBool, field_validator, model_validator

from app.domain.catalog import Choice, Rule, Slot
from app.domain.display import DeviceProfile, PageOptions, PlanRequest, Preview
from app.domain.recipe import (
    Comparison, Contract, Index, Issue, Key, Name, Positive, Recipe, RecipeRef, Ref, Text,
)

T = TypeVar("T")


class Listing(Contract, Generic[T]):
    items: tuple[T, ...]
    total: Index
    offset: Index


class Error(Issue):
    retryable: StrictBool = False


class Health(Contract):
    ready: StrictBool


class Login(Contract):
    password: Annotated[SecretStr, Field(min_length=1, max_length=256)]


class PasswordChange(Contract):
    current: SecretStr
    new: Annotated[SecretStr, Field(min_length=1, max_length=256)]


class Identity(Contract):
    role: Literal["guest", "admin"]
    initialized: StrictBool


class RecipeSummary(RecipeRef):
    name: Name
    category: Key | None = None
    updated_at: AwareDatetime
    name_en: Text | None = None
    tags: tuple[Key, ...] = ()
    ingredient_count: Index = 0
    step_count: Index = 0


class Expected(Contract):
    expected_version: Positive


class Edit(Expected):
    doc: Recipe


class Preferences(Contract):
    favorite: StrictBool = False
    stars: Annotated[Positive, Field(le=5)] | None = None
    private_notes: Text = ""


class Copy(Contract):
    version: Positive
    name: Name


class HistoryEntry(RecipeRef):
    created_at: AwareDatetime
    restored_from: Positive | None = None


class HistoryLimit(Contract):
    keep: Positive


class SetHistoryLimit(HistoryLimit):
    preview_id: Ref | None = None


class Cleanup(HistoryLimit):
    scope: Literal["one", "all"]
    recipe_id: Positive | None = None
    purpose: Literal["once", "change_limit"] = "once"

    @model_validator(mode="after")
    def scope_check(self):
        if (self.scope == "one") != (self.recipe_id is not None):
            raise ValueError("single recipe cleanup requires exactly one id")
        if self.purpose == "change_limit" and self.scope != "all":
            raise ValueError("global setting requires global preview")
        return self


class CleanupImpact(Contract):
    preview_id: Ref
    recipes_affected: Index
    versions_removed: Index
    expires_at: AwareDatetime


class CleanupConfirm(Cleanup):
    preview_id: Ref
    purpose: Literal["once"] = "once"


class DeleteImpact(Contract):
    preview_id: Ref
    version_count: Positive
    collection_ids: tuple[Positive, ...]
    active_targets: tuple[Ref, ...]


class Alias(Contract):
    ingredient_key: Key
    alias: Name
    spec: Text = ""
    default_unit: Name | None = None


class TagMap(Contract):
    tags: tuple[Choice, ...]
    rules: tuple[Rule, ...]


class LocalizeOptions(Contract):
    translate: StrictBool = True
    metric: StrictBool = True
    ounce: Literal["bar", "us", "imperial", "keep"] = "bar"


class LocalizeRequest(Contract):
    doc: Recipe
    options: LocalizeOptions = LocalizeOptions()


class Localized(Contract):
    doc: Recipe
    changes: tuple[Comparison, ...] = ()
    warnings: tuple[Issue, ...] = ()


class BatchLocalize(Contract):
    items: Annotated[tuple[RecipeRef, ...], Field(min_length=1, max_length=12)]
    options: LocalizeOptions = LocalizeOptions()

    @model_validator(mode="after")
    def unique_recipes(self):
        if len({ref.recipe_id for ref in self.items}) != len(self.items):
            raise ValueError("duplicate recipe")
        return self


class LocalizeRow(RecipeRef):
    name: Name
    changes: tuple[Comparison, ...]
    warnings: tuple[Issue, ...]
    untranslated: tuple[Name, ...]


class BatchReview(Contract):
    preview_id: Ref
    expires_at: AwareDatetime
    keep: Positive
    rows: tuple[LocalizeRow, ...]


class ApplyLocalize(BatchLocalize):
    preview_id: Ref
    selected: Annotated[tuple[tuple[Index, ...], ...], Field(min_length=1, max_length=12)]


class Search(Contract):
    # Omission preserves M6 routing for existing API clients.
    provider: Literal["auto", "house", "pack", "howtodrink", "howtocook", "twobrew", "cocktaildb", "model"] | None = None
    pack_id: Key | None = None
    localization: LocalizeOptions | None = None
    query: Name
    category: Key | None = None
    description: Annotated[str, Field(max_length=800)] = ""
    method: Key | None = None
    allow_web: StrictBool = True


class Candidate(Contract):
    original_doc: Recipe | None = None
    candidate_id: Ref
    variant_label: Name
    doc: Recipe
    missing_keys: tuple[Key, ...]
    warnings: tuple[Issue, ...] = ()


class SearchResult(Contract):
    candidates: Annotated[tuple[Candidate, ...], Field(max_length=3)]
    warnings: tuple[Issue, ...] = ()


class Capture(Contract):
    request_id: Ref
    candidate_id: Ref
    doc: Recipe


class Share(Contract):
    schema_version: Literal[1]
    doc: Recipe
    definitions: tuple[Slot, ...] = ()


class CollectionItem(Contract):
    recipe_id: Positive
    servings: Positive
    seen_version: Positive


class Collection(Contract):
    name: Name
    items: Annotated[tuple[CollectionItem, ...], Field(min_length=1, max_length=100)]
    options: PageOptions

    @model_validator(mode="after")
    def valid_primary(self):
        if self.options.primary_position > len(self.items):
            raise ValueError("primary selection outside collection")
        return self


class SavedCollection(Collection):
    id: Positive
    revision: Positive


class EditCollection(Collection):
    expected_revision: Positive


class Export(Contract):
    preview_id: Ref
    output: Literal["png", "zip"]
    orientation: Literal["reading", "device"] = "reading"
    page: Positive | None = None

    @model_validator(mode="after")
    def selection(self):
        if (self.output == "png") != (self.page is not None):
            raise ValueError("select one page for PNG and the entire batch for ZIP")
        return self


class RandomRequest(Contract):
    language: Literal["zh-CN", "en-US"] = "zh-CN"
    target_id: Ref
    category: Key | None = None
    count: Annotated[Positive, Field(le=100)] = 1
    options: PageOptions


class RandomResult(Contract):
    plan: PlanRequest
    preview: Preview


class Mode(Contract):
    target_id: Ref
    batch: Ref
    auto_advance_seconds: Positive | None


class BrowserPage(Contract):
    page: Positive
    kind: Literal["overview", "prep", "details"]
    lines: tuple[str, ...]
    positions: tuple[Positive, ...] = ()
    sections: tuple[tuple[str, ...], ...] = ()
    title: str = ""
    together: StrictBool = False
    # Frozen one-bit PNG thumbnails, aligned with sections. Never a user-supplied URL.
    illustrations: Annotated[tuple[Annotated[str, Field(max_length=65536, pattern=r"^[A-Za-z0-9+/]+=*$")] | None, ...],
                             Field(max_length=4)] = ()


class Screen(Contract):
    language: Literal["zh-CN", "en-US"] = "zh-CN"
    interactive: StrictBool = True
    batch: Ref
    start_page: Positive
    pages: Annotated[tuple[BrowserPage, ...], Field(min_length=1)]
    auto_advance_seconds: Positive | None = None


class Target(Contract):
    name: Name
    profile: DeviceProfile


class SavedTarget(Target):
    id: Ref
    revision: Positive


class UpdateTarget(Target):
    expected_revision: Positive


Code = Annotated[str, Field(pattern=r"^[0-9]{6}$")]


class Pair(Contract):
    code: Code


class PairCode(Pair):
    expires_at: AwareDatetime


class Grant(Contract):
    token: Ref
    target_id: Ref


class Revoke(Contract):
    scope: Literal["screen", "device", "all"]


class ModelConfig(Contract):
    base_url: Annotated[str, Field(max_length=2048, pattern=r"^https?://[^\s]+$")]
    model: Name | None = None
    temperature: Annotated[float, Field(ge=0, le=2)] = 0.2
    timeout_s: Annotated[Positive, Field(le=120)] = 30
    max_tokens: Annotated[Positive, Field(le=16384)] = 2048
    web_enabled: StrictBool = False
    web_protocol: Literal["none", "qwen", "openai"] = "none"


class ModelWrite(ModelConfig):
    api_key: SecretStr | None = None
    clear_key: StrictBool = False

    @model_validator(mode="after")
    def one_key_action(self):
        if self.api_key is not None and self.clear_key:
            raise ValueError("cannot replace and clear the key together")
        return self


class ModelRead(Contract):
    config: ModelConfig | None
    key_unavailable: StrictBool = False
    key_suffix: Annotated[str, Field(max_length=4)] | None = None


class ModelTest(Contract):
    latency_ms: Index
    reachable: StrictBool
    supports_web: StrictBool | None = None


class Models(Contract):
    names: tuple[Name, ...]


class RestorePlan(Contract):
    terms: Index
    packs: Index
    current_terms: Index
    current_packs: Index
    versions: Index
    displays: Index
    current_recipes: Index
    current_versions: Index
    current_collections: Index
    current_targets: Index
    current_displays: Index
    preview_id: Ref
    recipes: Index
    collections: Index
    targets: Index
    expires_at: AwareDatetime
    warnings: tuple[Issue, ...] = ()


class Restore(Contract):
    preview_id: Ref
    confirm_replace: Literal[True]

    @field_validator("confirm_replace", mode="before")
    @classmethod
    def explicit_confirmation(cls, value):
        if value is not True:
            raise ValueError("explicit confirmation required")
        return value


class CleanupPlan(Contract):
    preview_id: Ref
    tasks: Index
    bytes: Index
    skipped: Index
    backups: Index
    ttl: Positive


class ConfirmCleanup(Contract):
    preview_id: Ref
    confirm_delete: Literal[True]

    @field_validator("confirm_delete", mode="before")
    @classmethod
    def explicit_confirmation(cls, value):
        if value is not True:
            raise ValueError("explicit confirmation required")
        return value


class CleanupResult(Contract):
    removed: Index
    bytes: Index
    skipped: Index
    errors: Index


class Usage(Contract):
    recipes: Index
    collections: Index
    old_versions: Index
    db_bytes: Index
    cache_bytes: Index


class ScreenGrant(Grant):
    url: str
    qr_png: str


class SavedDisplay(Contract):
    batch: Ref
    start_page: Positive
    page_count: Positive
    auto_advance_seconds: Positive | None = None
    created_at: str


class SavedExport(Contract):
    target_id: Ref
    batch: Ref
    output: Literal["png", "zip"]
    orientation: Literal["reading", "device"] = "reading"
    page: Positive | None = None

    @model_validator(mode="after")
    def validate_selection(self):
        if (self.output == "png") != (self.page is not None):
            raise ValueError("select a single PNG or all pages")
        return self
