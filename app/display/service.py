"""Render outside SQLite. Publish only the exact reviewed batch under a writer lock."""
import hashlib
import io
import json
import secrets
import threading
import zipfile
from collections import OrderedDict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from app.api import models as m
from app.display.content import Content
from app.display import pull
from app.display.snapshot import Snapshot, SnapshotItem, SnapshotPlan
from app.domain.catalog import Slot
from app.domain.display import DeviceProfile, PageOptions, PlanRequest, Preview, Publication
from app.domain.recipe import Issue, Recipe, RecipeVersion
from app.errors import Problem
from app.render.cards import Layout, Overflow, Rendered, rotated


def target(lib, tid):
    row = lib.db.execute("SELECT name,revision,profile FROM devices WHERE id=?", (tid,)).fetchone()
    if not row:
        raise Problem(404, "not_found")
    return m.SavedTarget(id=tid, name=row[0], revision=row[1], profile=DeviceProfile.model_validate_json(row[2]))


def current(lib, tid):
    return lib.db.execute("""SELECT b.*,m.seconds FROM display_state s JOIN display_batches b USING(batch)
        LEFT JOIN screen_mode m USING(batch) WHERE s.target_id=?""", (tid,)).fetchone()


@dataclass
class Inputs:
    plan: PlanRequest
    device: m.SavedTarget
    slots: tuple
    aliases: dict
    items: tuple
    raw: list
    fingerprint: bytes

    @property
    def options(self):
        return PageOptions(**self.plan.model_dump(include=set(PageOptions.model_fields)))

    @property
    def language(self):
        return self.device.profile.output_lang or self.plan.language


def resolve(lib, plan):
    device = target(lib, plan.target_id)
    active = current(lib, plan.target_id)
    hashed = hashlib.sha256()

    def record(*values):
        hashed.update(json.dumps(values, ensure_ascii=False).encode())

    record(plan.model_dump(), device.revision, active["batch"] if active else None)
    items, raw = [], []
    size = count = 0

    def load(rid, version=None):
        nonlocal size, count
        head = lib.current_version(rid)
        version = version or head
        data = lib.scalar("SELECT doc FROM recipe_versions WHERE recipe_id=? AND version=?", rid, version)
        size += len(data.encode())
        count += 1
        if size > 2_000_000 or count > 400:
            raise Problem(422, "plan_too_large")
        record(rid, head, version, data)
        return data, RecipeVersion(recipe_id=rid, version=version, doc=Recipe.model_validate_json(data))

    def expand(doc, seen, stack):
        for part in doc.components:
            rid = part.recipe_id
            if not rid:
                continue
            if rid in stack:
                raise Problem(422, "component_cycle")
            if len(stack) >= 12:
                raise Problem(422, "plan_too_large")
            if rid not in seen:
                _, child = load(rid)
                seen[rid] = child
                expand(child.doc, seen, stack | {rid})

    for choice in plan.items:
        data, version = load(choice.recipe_id, choice.version)
        seen = {}
        if plan.expand_components:
            expand(version.doc, seen, {choice.recipe_id})
        items.append(SnapshotItem(**choice.model_dump(), doc=version.doc,
                                  resolved_components=tuple(seen.values())))
        raw.append(data)
    slots = []
    for row in lib.db.execute("SELECT definition FROM slot_defs ORDER BY key"):
        record(row[0])
        slots.append(Slot.model_validate_json(row[0]))
    aliases = {}
    for row in lib.db.execute("SELECT * FROM ingredient_aliases ORDER BY alias,spec"):
        record(*row)
        aliases[row[0], row[1]] = row[2], row[3]
    return Inputs(plan, device, tuple(slots), aliases, tuple(items), raw, hashed.digest())


@dataclass
class Draft:
    actor: bytes
    fingerprint: bytes
    profile: DeviceProfile
    preview: Preview
    frames: tuple[Rendered, ...]
    size: int


class Previews:
    """Single worker. Short-lived, per-session drafts. Never evict published images."""
    budget = 20_000_000

    def __init__(self):
        self.drafts = OrderedDict()
        self.lock = threading.Lock()
        self.render_lock = threading.Lock()

    def usage(self):
        with self.lock:
            return sum(d.size for d in self.drafts.values())

    def clear(self):
        with self.lock:
            self.drafts.clear()

    def get(self, key, actor):
        with self.lock:
            draft = self.drafts.get(key)
            if not draft or draft.actor != actor or draft.preview.expires_at <= datetime.now(UTC):
                raise Problem(409, "preview_expired")
            self.drafts.move_to_end(key)
            return draft

    def generate(self, source, actor):
        with self.render_lock:
            draft = self._render(source, actor)
        if draft.size > self.budget:
            raise Problem(422, "plan_too_large")
        with self.lock:
            now = datetime.now(UTC)
            for key in list(self.drafts):
                if self.drafts[key].preview.expires_at <= now:
                    del self.drafts[key]
            self.drafts[draft.preview.preview_id] = draft
            while len(self.drafts) > 16 or sum(d.size for d in self.drafts.values()) > self.budget:
                self.drafts.popitem(last=False)
        return draft.preview

    def _render(self, source, actor):
        options = source.options
        profile = source.device.profile
        content = Content(options, source.items, source.slots, source.aliases, source.language)
        issues = []

        def block(code, zh, en):
            issues.append(Issue(code=code, message_key="display." + code))
            content.warn(content.t(zh, en))

        count = 0
        frames = ()
        layout = None
        try:
            layout = Layout(content, profile)
            sheets = layout.plan()
            count = len(sheets)
            if options.selected_page:
                if options.selected_page > count:
                    raise Problem(422, "invalid_page")
                sheets = [sheets[options.selected_page - 1]]
                if count > 1:
                    content.warn(content.t(f"仅保留原第 {options.selected_page}/{count} 页，其余内容请在手机查看。",
                                           f"Only page {options.selected_page}/{count}. Read the rest on your phone."))
            if len(sheets) * profile.native_width * profile.native_height > 80_000_000:
                raise Problem(422, "plan_too_large")
            frames = tuple(layout.render(sheet, i, len(sheets)) for i, sheet in enumerate(sheets, 1))
            if options.start_page > len(frames):
                block("invalid_page", "首屏超出范围，请重新选择。", "Select an existing start page.")
            if len(frames) > 1 and ((profile.transport == "file" and profile.local_pages < len(frames))
                                    or (profile.transport == "browser" and profile.input == "none")
                                    or (profile.transport == "pull" and profile.next_action != "touch_refresh"
                                        and not profile.can_flip_offline(len(frames)))):
                block("choose_page", "目标无法翻阅全部页面。请单选一页再保存，或下载组图，在手机查看全文。",
                      "This target cannot reach every page. Choose one to save, or download all pages.")
            if len(frames) > 1 and profile.next_action == "touch_refresh" and not profile.can_flip_offline(len(frames)):
                content.warn(content.t("当前目标只能在线翻页，请保持配置服务运行，或只保存一页。",
                                       "Keep the service running for page turns, or save just one page."))
        except Overflow:
            if layout and layout.context:
                content.warn(layout.context)
            block("cannot_fit", "可用空间不足以完整显示。请换大屏、减小边距或精简文字。",
                  "Cannot fit safely. Use a larger screen, smaller margins or shorter text.")
        preview = Preview(preview_id=secrets.token_urlsafe(24), pages=tuple(f.page for f in frames),
                          original_page_count=count, issues=issues, notices=content.notices,
                          prep=content.prep, can_save=not issues, expires_at=datetime.now(UTC)+timedelta(minutes=15))
        size = len(preview.model_dump_json().encode()) + sum(
            len(f.png) + len(f.interactive_preview) + len(f.device_png) + len(f.browser.model_dump_json().encode()) for f in frames)
        return Draft(actor, source.fingerprint, profile, preview, frames, size)


def publish(lib, body, draft):
    if not draft.preview.can_save:
        raise Problem(409, "unreachable")
    plan = PlanRequest(**body.model_dump(exclude={"preview_id"}))
    try:
        source = resolve(lib, plan)
    except Problem as error:
        raise Problem(409, "preview_stale") from error
    if source.fingerprint != draft.fingerprint:
        raise Problem(409, "preview_stale")
    batch = secrets.token_urlsafe(18)
    tid = plan.target_id
    profile = source.device.profile
    manifest = pull.make_manifest(batch, plan.start_page, profile, draft.frames)
    frozen = SnapshotPlan(manifest=manifest, schema_version=1, profile=profile, language=source.language,
                          renderer_version="m5.1", template_version="cards.2", font_revision="noto-cjk-sc.1",
                          slots=source.slots, options=source.options, pages=draft.preview.pages)
    snapshot = Snapshot(batch=batch, target_id=tid, target_revision=source.device.revision,
                        plan=frozen, items=source.items)
    db = lib.db
    db.execute("""INSERT INTO display_batches(batch,target_id,target_revision,item_count,start_page,plan)
                  VALUES(?,?,?,?,?,?)""", (batch, tid, snapshot.target_revision, len(snapshot.items),
                                         plan.start_page, frozen.model_dump_json()))
    for i, (item, raw) in enumerate(zip(snapshot.items, source.raw), 1):
        children = json.dumps([v.model_dump() for v in item.resolved_components], ensure_ascii=False)
        db.execute("INSERT INTO display_items VALUES(?,?,?,?,?,?,?)",
                   (batch, i, item.recipe_id, item.version, item.servings, children, raw))
    db.executemany("INSERT INTO display_pages VALUES(?,?,?,?)", (
        (batch, frame.page.page, frame.browser.model_dump_json(), frame.png) for frame in draft.frames))
    db.execute("""INSERT INTO display_state VALUES(?,?) ON CONFLICT(target_id) DO UPDATE SET batch=excluded.batch""",
               (tid, batch))
    db.execute("DELETE FROM display_batches WHERE target_id=? AND batch<>?", (tid, batch))
    pull.store(db, tid, manifest, draft.frames)
    return Publication(batch=batch, next_action=profile.next_action)


def export(body, images, profile):
    def output(png):
        return rotated(png, profile) if body.orientation == "device" else png

    if not images or (body.page and body.page > len(images)):
        raise Problem(422, "invalid_page")
    if body.output == "png":
        return output(images[body.page-1]), "image/png", f"recipeink-{body.page:03}.png"
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for i, image in enumerate(images, 1):
            archive.writestr(f"recipeink-{i:03}.png", output(image))
    return buffer.getvalue(), "application/zip", "recipeink.zip"

