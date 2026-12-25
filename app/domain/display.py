"""Capability, composition and page contracts, independent from HTTP or SQLite."""
from typing import Annotated, Literal

from pydantic import AwareDatetime, Field, StrictBool, model_validator

from .recipe import Contract, Index, Issue, Name, Positive, RecipeRef, Ref

Angle = Literal[0, 90, 180, 270]
PageKind = Literal["overview", "prep", "details"]
Layout = Literal["auto", "together", "minimal", "full", "single", "double", "primary", "grid", "timeline"]
Dimension = Annotated[Positive, Field(le=8192)]


class DeviceProfile(Contract):
    native_width: Dimension
    native_height: Dimension
    ppi: Positive | None = None
    reading_font_px: Dimension | None = None
    mount_clockwise: Angle = 0
    rotation_by: Literal["device", "server"] = "server"
    safe_margin_px: tuple[Index, Index, Index, Index] = (0, 0, 0, 0)
    output_lang: Literal["zh-CN", "en-US"] | None = None
    formats: tuple[Literal["png_bw", "html"], ...] = ()
    transport: Literal["browser", "pull", "file", "tool", "none"]
    input: Literal["touch", "pointer", "short_long", "short", "none"] = "none"
    wake: Literal["manual", "autonomous", "external_import", "none"] = "none"
    interactive_controls: StrictBool = False
    verified_tool: StrictBool = False
    local_pages: Positive = 1
    atomic_batch: StrictBool = False
    retains_image: Literal["yes", "no", "unknown"] = "unknown"
    ack: Literal["none", "applied"] = "none"

    @model_validator(mode="after")
    def usable(self):
        w, h = self.reading_size
        top, right, bottom, left = self.safe_margin_px
        if w * h > 8_000_000 or left + right >= w or top + bottom >= h:
            raise ValueError("unsafe or empty canvas")
        if self.transport == "browser" and "html" not in self.formats:
            raise ValueError("browser requires html")
        if self.transport in ("file", "pull") and "png_bw" not in self.formats:
            raise ValueError("missing supported image format")
        return self

    @property
    def reading_size(self) -> tuple[int, int]:
        if self.mount_clockwise in (90, 270):
            return self.native_height, self.native_width
        return self.native_width, self.native_height

    @property
    def next_action(self) -> str | None:
        if self.transport == "browser":
            return "browser"
        if self.transport == "file":
            return "download"
        if self.transport == "tool" and self.verified_tool:
            return "tool"
        if self.transport == "pull":
            if self.input in ("touch", "pointer") and self.interactive_controls:
                return "touch_refresh"
            if self.input in ("short", "short_long"):
                return "press_refresh"
            if self.wake == "autonomous":
                return "wake"
        return None

    def can_flip_offline(self, pages: int) -> bool:
        return (self.transport == "pull" and self.atomic_batch
                and (self.input == "short_long" or (
                    self.input in ("touch", "pointer") and self.interactive_controls))
                and 1 < pages <= self.local_pages)


class Selection(RecipeRef):
    servings: Positive


class PageOptions(Contract):
    layout: Layout = "auto"
    primary_position: Positive = 1
    quantity_view: Literal["per_serving", "total"] = "per_serving"
    pages: Annotated[tuple[PageKind, ...], Field(min_length=1, max_length=3)] = ("overview",)
    start_page: Positive = 1
    selected_page: Positive | None = None
    show_illustrations: StrictBool = True
    expand_components: StrictBool = False
    acknowledge_summary: StrictBool = False

    @model_validator(mode="after")
    def unique_sections(self):
        if len(set(self.pages)) != len(self.pages):
            raise ValueError("duplicate sections")
        if self.layout == "minimal" and not self.acknowledge_summary:
            raise ValueError("minimal overview requires permission to omit steps and notes")
        if self.selected_page is not None and self.start_page != 1:
            raise ValueError("single-page output starts at 1")
        return self


class PlanRequest(PageOptions):
    target_id: Ref
    language: Literal["zh-CN", "en-US"] = "zh-CN"
    items: Annotated[tuple[Selection, ...], Field(min_length=1, max_length=100)]

    @model_validator(mode="before")
    @classmethod
    def default_overview(cls, data):
        # Explicit layouts, including saved auto layouts, always win.
        if isinstance(data, dict) and "layout" not in data:
            items = data.get("items")
            if isinstance(items, (tuple, list)) and len(items) > 1:
                ids = [i.get("recipe_id") if isinstance(i, dict) else getattr(i, "recipe_id", None)
                       for i in items]
                if any(rid != ids[0] for rid in ids[1:]):
                    return {**data, "layout": "together"}
        return data

    @model_validator(mode="after")
    def valid_primary(self):
        if self.primary_position > len(self.items):
            raise ValueError("primary selection outside chosen recipes")
        return self


class Confirm(PlanRequest):
    preview_id: Ref


class Page(Contract):
    page: Positive
    kind: PageKind
    item_positions: tuple[Positive, ...]
    width: Dimension
    height: Dimension
    layout: Layout = "auto"
    summary: StrictBool = False
    omitted: tuple[Issue, ...] = ()
    # JSON pointers into the snapshot when a section spans multiple pages.
    content_paths: tuple[Name, ...] = ()

    @model_validator(mode="after")
    def visible_omissions(self):
        if self.summary != bool(self.omitted):
            raise ValueError("a summary must list its omissions")
        return self


class Preview(Contract):
    preview_id: Ref
    pages: tuple[Page, ...]
    issues: tuple[Issue, ...]
    can_save: StrictBool
    expires_at: AwareDatetime
    original_page_count: Index = 0
    notices: tuple[str, ...] = ()
    prep: tuple[str, ...] = ()

    @model_validator(mode="after")
    def consistent(self):
        if self.can_save and not self.pages:
            raise ValueError("cannot save an empty preview")
        if not self.can_save and not self.issues:
            raise ValueError("blocked preview must explain why")
        return self


class Publication(Contract):
    batch: Ref
    next_action: Literal["touch_refresh", "press_refresh", "wake", "browser", "download", "tool"]


class NextFrame(Contract):
    batch: Ref
    start_page: Positive
    page_count: Positive
    image_url: Name
    manifest_url: Name

    @model_validator(mode="after")
    def valid_start(self):
        if self.start_page > self.page_count:
            raise ValueError("start page outside batch")
        if self.manifest_url != f"/api/device/manifest?batch={self.batch}":
            raise ValueError("invalid manifest URL")
        if self.image_url != f"/api/device/frame?batch={self.batch}&page={self.start_page}":
            raise ValueError("invalid image URL")
        return self


class HitBox(Contract):
    action: Literal["prev", "next", "overview", "refresh", "jump"]
    left: Index
    top: Index
    width: Positive
    height: Positive
    destination: Positive | None = None


class Frame(Page):
    url: Name
    format: Literal["png_bw"]
    size_bytes: Positive
    sha256: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
    controls: tuple[HitBox, ...] = ()


class Manifest(NextFrame):
    frames: tuple[Frame, ...]
    interaction: Literal["touch", "short_long", "short", "none"] = "none"
    offline_pages: StrictBool = False
    reading_rotation: Angle = 0

    @model_validator(mode="after")
    def valid_pages(self):
        if len(self.frames) != self.page_count:
            raise ValueError("incomplete batch")
        for i, frame in enumerate(self.frames, 1):
            if frame.url != f"/api/device/frame?batch={self.batch}&page={i}":
                raise ValueError("frame must use its own relative batch URL")
            if frame.page != i:
                raise ValueError("invalid page order")
            for box in frame.controls:
                if box.left + box.width > frame.width or box.top + box.height > frame.height:
                    raise ValueError("control outside output canvas")
                if (box.action == "jump") != (box.destination is not None):
                    raise ValueError("jump requires destination")
                if box.destination and box.destination > self.page_count:
                    raise ValueError("invalid jump destination")
        if self.frames[self.start_page-1].url != self.image_url:
            raise ValueError("initial frame mismatch")
        return self
