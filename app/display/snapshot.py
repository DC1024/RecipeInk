"""Durable publication. All resolved data is owned by the batch."""
from typing import Annotated, Literal

from pydantic import Field, model_validator

from app.domain.catalog import Slot
from app.domain.display import DeviceProfile, Manifest, Page, PageOptions, Selection
from app.domain.recipe import Contract, Name, Positive, Recipe, RecipeVersion, Ref


class SnapshotItem(Selection):
    doc: Recipe
    resolved_components: tuple[RecipeVersion, ...] = ()


class SnapshotPlan(Contract):
    schema_version: Literal[1]
    profile: DeviceProfile
    language: Literal["zh-CN", "en-US"]
    renderer_version: Name
    template_version: Name
    font_revision: Name
    slots: tuple[Slot, ...]
    options: PageOptions
    pages: Annotated[tuple[Page, ...], Field(min_length=1)]
    manifest: Manifest | None = None


class Snapshot(Contract):
    batch: Ref
    target_id: Ref
    target_revision: Positive
    plan: SnapshotPlan
    items: Annotated[tuple[SnapshotItem, ...], Field(min_length=1)]

    @model_validator(mode="after")
    def consistent(self):
        plan = self.plan
        count = len(plan.pages)
        if plan.options.primary_position > len(self.items):
            raise ValueError("primary selection outside snapshot")
        if plan.options.start_page > count:
            raise ValueError("invalid initial page")
        for i, page in enumerate(plan.pages, 1):
            if i != page.page or any(pos > len(self.items) for pos in page.item_positions):
                raise ValueError("invalid page or selection position")
            if page.summary and not plan.options.acknowledge_summary:
                raise ValueError("unconfirmed summary")
        if plan.options.selected_page and count != 1:
            raise ValueError("selected page must be repacked as a single frame")
        profile = plan.profile
        if any((p.width, p.height) != profile.reading_size for p in plan.pages):
            raise ValueError("page must use reading dimensions")
        if profile.next_action is None:
            raise ValueError("target has no usable delivery method")
        if count > 1 and (
            (profile.transport in ("file", "tool") and profile.local_pages < count)
            or (profile.transport == "browser" and profile.input == "none")
        ):
            raise ValueError("select a single reachable page for this target")
        if profile.transport == "pull":
            if not plan.manifest:
                raise ValueError("pull target requires a manifest")
            if count > 1 and not (profile.can_flip_offline(count) or (
                    profile.input in ("touch", "pointer") and profile.interactive_controls)):
                raise ValueError("target cannot reach all pages")
        if plan.manifest:
            m = plan.manifest
            if (m.batch, m.page_count, m.start_page) != (self.batch, count, plan.options.start_page):
                raise ValueError("manifest mismatch")
            for frame, page in zip(m.frames, plan.pages):
                output = ((profile.native_width, profile.native_height)
                          if profile.rotation_by == "server" else profile.reading_size)
                if (frame.width, frame.height) != output:
                    raise ValueError("frame must use output dimensions")
                if (frame.kind, frame.item_positions, frame.summary) != (
                        page.kind, page.item_positions, page.summary):
                    raise ValueError("page contents mismatch")
                if frame.controls and not (profile.interactive_controls
                                            and profile.input in ("touch", "pointer")):
                    raise ValueError("unsupported controls")
        return self
