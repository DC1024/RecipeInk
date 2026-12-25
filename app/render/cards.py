"""Font-measured reading pages. Layout is finished before a single canvas is allocated."""
import io
import re
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from app.api.models import BrowserPage
from app.display.content import Card, Row
from app.domain.display import HitBox, Page
from app.render.geometry import native_point
from app.render.ink import artwork, raster, thumbnail
from app.domain.recipe import InkPhoto, Issue
from app.errors import Problem

FONT_DIR = Path(__file__).resolve().parents[1] / "resources/fonts"
NUMBER = re.compile(r"[+×≈]?\d+(?:[.:/]\d+)*(?:[ ]?(?:ml|mL|kg|g|oz|pcs|bar|°C|L|s|克|毫升|千克|升|块|个|次|片|份|滴|勺|颗|枝|枚|tsp|tbsp|servings?|count))?")
WORD = re.compile(r"[A-Za-z]+(?:[-'][A-Za-z]+)*")
MAX_PAGES = 100


@lru_cache(6)
def font(px, bold=False):
    family = "Bold" if bold else "Regular"
    return ImageFont.truetype(str(FONT_DIR / f"NotoSansCJK-{family}.ttc"), px, index=2)


@lru_cache(2048)
def width(value, px, bold=False):
    face = font(px, bold)
    box = face.getbbox(value, anchor="lt")
    return max(box[2], face.getlength(value)) - min(box[0], 0)


class Overflow(Exception):
    pass


def wrap(text, px, maximum, bold=False):
    """Keep number/unit tokens whole, splitting only long alphabetic words."""
    lines = []
    for paragraph in text.splitlines():
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        if len(paragraph) < 100 and width(paragraph, px, bold) <= maximum:
            lines.append(paragraph)
            continue
        pos, line = 0, ""
        while pos < len(paragraph):
            match = NUMBER.match(paragraph, pos) or WORD.match(paragraph, pos)
            token = match[0] if match else paragraph[pos]
            if len(token) > 1 and (len(token) > 150 or width(token, px, bold) > maximum):
                if NUMBER.fullmatch(token):
                    raise Overflow
                token = token[0]
            pos += len(token)
            if width(line + token, px, bold) > maximum:
                if not line or width(token, px, bold) > maximum:
                    raise Overflow
                lines.append(line.rstrip())
                line = ""
            line = (line + token).lstrip()
        if line:
            lines.append(line)
    return lines


@dataclass(frozen=True)
class Mark:
    x: int
    y: int
    px: int
    value: str
    bold: bool = False
    leader_end: int = 0


@dataclass
class Panel:
    card: Card
    marks: list[Mark]
    visible: list[Row]
    omitted: tuple[Row, ...] = ()
    ink: tuple[str | InkPhoto, int, int, int] | None = None


@dataclass
class Sheet:
    kind: str
    layout: str
    panels: list[Panel]
    rules: list[tuple[int, int, int, int]]


@dataclass
class Rendered:
    page: Page
    browser: BrowserPage
    png: bytes
    device_png: bytes = b""
    interactive_preview: bytes = b""
    controls: tuple[HitBox, ...] = ()


def rotated(png, profile):
    """A clockwise physical mount needs a counterclockwise pixel rotation."""
    angle = profile.mount_clockwise
    if profile.rotation_by == "device" or not angle:
        return png
    with Image.open(io.BytesIO(png)) as src:
        turned = src.transpose({90: Image.Transpose.ROTATE_90, 180: Image.Transpose.ROTATE_180,
                                270: Image.Transpose.ROTATE_270}[angle])
        stream = io.BytesIO()
        turned.save(stream, "PNG")
        return stream.getvalue()


def row_marks(row, x, y, px, available, dense=False):
    pitch = (px * (12 if dense else 13) + 9) // 10
    marks = []
    for line in wrap(row.text, px, available):
        marks.append(Mark(x, y, px, line))
        y += pitch
    return marks, y + (1 if dense else max(2, px // 4))


def packed_rows(rows, px, available):
    """Share a line between short entries without splitting a measured amount."""
    pending = None
    for row in rows:
        if pending:
            if row.kind in ("ingredient", "parameter") and pending.kind == row.kind:
                text = pending.text + "  ·  " + row.text
                if "\n" not in text and len(text) <= 120 and width(text, px) <= available:
                    pending = Row(row.kind, text, pending.path)
                    continue
            yield pending
        pending = row
    if pending:
        yield pending


class Layout:
    def __init__(self, content, profile):
        self.content, self.profile = content, profile
        self.options = content.options
        self.together = self.options.layout in ("together", "minimal")
        self.t = content.t
        self.w, self.h = profile.reading_size
        top, right, bottom, left = profile.safe_margin_px
        side = min(self.w, self.h)
        self.minimum = max(profile.reading_font_px or 0, 22 if side >= 460 else 16 if side >= 280 else 13)
        self.pad = max(4, min(24, side // 25))
        self.bar = max(12, min(24, self.minimum - 2))
        self.x, self.y = left + self.pad, top + self.pad
        self.right, self.bottom = self.w - right - self.pad, self.h - bottom - self.pad
        self.top = self.y + self.bar + self.pad + 4
        self.available = self.right - self.x
        self.touch = profile.next_action == "touch_refresh"
        self.footer = max(22, self.bar * 2)
        if self.touch:
            self.bottom -= self.footer + self.pad
        self.height = self.bottom - self.top
        if self.minimum > 128 or self.available < 68 or self.height < self.minimum * 2:
            raise Overflow
        self.full = (self.x, self.top, self.available, self.height)
        self.sheets = []
        self.context = ""
        self.overviews = {}

    def heading(self, kind):
        t = self.t
        drinks = len({item.recipe_id for item in self.content.items})
        cups = sum(i.servings for i in self.content.items)
        count = t(f"{drinks} 种  {cups} 杯", f"{drinks} drinks  {cups} cups")
        measure = t("合计", "Total") if self.content.total else t("每杯", "Each")
        if kind == "prep":
            return t("备料合计", "Preparation") + "   /   " + count
        return (t("制作总览", "Overview") if kind == "overview" else t("制作详情", "Recipe")) + (
            "   /   " + count if kind == "overview" else "") + "   /   " + measure

    def sizes(self, single):
        start = min(40 if single else 28, int(self.minimum * (1.55 if single else 1.25)))
        return sorted({max(self.minimum, start), self.minimum, max(self.minimum, (start+self.minimum)//2)}, reverse=True)

    def head(self, card, rect, px):
        x, y, w, h = rect
        title_px = min(round(px * 1.28), px + 9)
        marks = []
        for line in wrap(card.title, title_px, w, True):
            marks.append(Mark(x, y, title_px, line, True))
            y += round(1.24 * title_px)
        y += max(3, px // 3)
        if y > rect[1] + h:
            raise Overflow
        return marks, y

    def panel(self, card, rect, px, dense=False):
        x, y, w, h = rect
        marks, cursor = self.head(card, rect, px)
        rows = packed_rows(card.rows, px, w) if dense and w > h else card.rows
        for row in rows:
            extra, cursor = row_marks(row, x, cursor, px, w, dense)
            if cursor - (1 if dense else max(2, px // 4)) > y + h:
                raise Overflow
            marks.extend(extra)
        return Panel(card, marks, list(card.rows))

    def recipe_columns(self, panel, choice, bounds, free):
        """Short recipes get a measured amount column and a full-width final step."""
        rows, marks = panel.visible, panel.marks
        if (len(rows) < 2 or len(rows) + 1 != len(marks) or free <= 0
                or rows[-1].kind != "step" or any(not r.amount for r in rows[:-1])):
            return False
        x, y, w, h = self.full
        shift = min(free - 1, h // 4)
        step = replace(marks[-1], y=marks[-1].y + shift)
        side = min(480, step.y - y - self.pad, w * 9 // 20)
        end = x + w - side - self.pad
        if side < 112 or max(right for right, _, _ in bounds[:-1]) > end:
            return False
        group = [replace(marks[0], y=y + shift // 5)]
        for i, row in enumerate(rows[:-1], 1):
            mark = marks[i]
            label = mark.value.removesuffix("  " + row.amount)
            start = end - int(width(row.amount, mark.px) + 1)
            if label == mark.value or start - x < width(label, mark.px) + mark.px:
                return False
            top = mark.y + shift * (i + 1) // (len(rows) + 1)
            group.append(replace(mark, y=top, value=label, leader_end=start))
            group.append(replace(mark, x=start, y=top, value=row.amount))
        panel.marks = group + [step]
        panel.ink = (choice, end + self.pad, y, side)
        return True

    def illustrate(self, panel, rect, multiple=False):
        """Only decorate a complete panel after its type and line breaks are settled."""
        if (not self.options.show_illustrations or not panel.card.position or panel.omitted
                or (multiple and self.options.layout == "minimal")):
            return
        choice = artwork(self.content.items[panel.card.position - 1].doc)
        if choice is None:
            return
        x, y, w, h = rect
        gap = max(6, self.pad // 2)
        # Measure true ink bounds, including punctuation and overhanging glyphs.
        bounds = []
        for mark in panel.marks:
            box = font(mark.px, mark.bold).getbbox(mark.value, anchor="lt")
            bounds.append((mark.x + box[2] - min(0, box[0]), mark.y, mark.y + box[3]))
        free = y + h - max(bottom for _, _, bottom in bounds) - gap
        if multiple and self.w >= self.h and w < h:
            side = min(108, w // 2, h // 4, free)
            if side >= 60:
                panel.ink = (choice, x + (w - side) // 2, y + h - side, side)
            return
        if not multiple and self.h > self.w:
            side = min(w * 3 // 4, h * 2 // 5, free, 480)
            if side >= 92:
                panel.ink = (choice, x + (w - side) // 2, y, side)
                panel.marks = [replace(m, y=m.y + side + gap) for m in panel.marks]
            return
        if not multiple and self.recipe_columns(panel, choice, bounds, free):
            return
        # A long step across the bottom can coexist with an illustration above it.
        maximum = min(132, w // 2, h * 2 // 3) if multiple else min(480, w * 9 // 20, h)
        minimum = 60 if multiple else 100
        for side in range(maximum, minimum - 1, -6):
            start = y
            spans = []
            for right, top, bottom in bounds:
                if right + gap <= x + w - side:
                    continue
                if top - gap - start >= side:
                    spans.append((start, top - gap))
                start = max(start, bottom + gap)
            if y + h - start >= side:
                spans.append((start, y + h))
            if spans:
                top, bottom = max(spans, key=lambda span: span[1] - span[0])
                edge = max((r + gap for r, a, b in bounds if b > top and a < bottom), default=x)
                left = (edge + 3 * (x + w - side)) // 4
                panel.ink = (choice, left, (top + bottom - side) // 2, side)
                return

    def rectangles(self, n, style, dense=False):
        x, y, w, h = self.full
        gap = max(4, self.pad // 2) if dense else max(8, self.pad)
        columns = 2 if n == 4 else (n if self.w >= self.h else 1)
        rows = (n + columns - 1) // columns
        if style == "primary" and n == 3 and self.w >= self.h:
            mid_x, mid_y = x + w // 2, y + h // 2
            return ([(x, y, w // 2 - gap, h), (mid_x + gap, y, w // 2 - gap, h // 2 - gap),
                     (mid_x + gap, mid_y + gap, w // 2 - gap, h // 2 - gap)],
                    [(mid_x, y, mid_x, y+h), (mid_x, mid_y, x+w, mid_y)])
        if style == "rows":
            rows, columns = n, 1
        cw, ch = (w - 2*gap*(columns-1)) // columns, (h - 2*gap*(rows-1)) // rows
        rects = [(x + (i % columns)*(cw+2*gap), y + (i//columns)*(ch+2*gap), cw, ch) for i in range(n)]
        rules = [(rx-gap, y, rx-gap, y+h) for rx, _, _, _ in rects[1:columns]]
        rules += [(x, ry-gap, x+w, ry-gap) for _, ry, _, _ in rects[columns::columns]]
        return rects, rules

    def overview_panel(self, card, rect, px, dense, allow_brief):
        if not self.together:
            return self.panel(card, rect, px)

        def variant(brief):
            key = card.position, brief
            if key not in self.overviews:
                self.overviews[key] = self.content.overview(card, brief=brief)
            return self.overviews[key]

        if self.options.layout != "minimal":
            complete, _ = variant(False)
            try:
                return self.panel(complete, rect, px, dense)
            except Overflow:
                if not allow_brief:
                    raise
        short, omitted = variant(True)
        panel = self.panel(short, rect, px, dense)
        panel.omitted = omitted
        return panel

    def multi(self, cards):
        count = len(cards)
        styles = {2: ["double"], 3: ["primary", "columns", "rows"], 4: ["grid"]}[count]
        sizes = self.sizes(False)
        trials = [(px, False, False) for px in sizes]
        if self.together:
            if count == 3:
                styles = ["columns", "primary", "rows"] if self.w >= self.h else ["rows"]
            # Compress whitespace before reducing the type. An explicit minimum is binding.
            floor = max(self.profile.reading_font_px or 0, min(self.minimum, 18))
            compact = sorted({*sizes, floor, (self.minimum + floor) // 2}, reverse=True)
            trials = [(px, dense, False) for px in compact for dense in (False, True)
                      if dense or px >= self.minimum]
            if self.options.layout == "together" and self.options.acknowledge_summary:
                trials.extend((px, True, True) for px in compact)
        for px, dense, brief in trials:
            for style in styles:
                group = list(cards)
                if style == "primary":
                    idx = next((j for j, c in enumerate(group) if c.position == self.options.primary_position), 0)
                    group.insert(0, group.pop(idx))
                rects, rules = self.rectangles(count, style, dense)
                try:
                    panels = [self.overview_panel(c, r, px, dense, brief) for c, r in zip(group, rects)]
                    for panel, rect in zip(panels, rects):
                        self.illustrate(panel, rect, multiple=True)
                    return Sheet("overview", style if style in ("double", "primary", "grid") else "grid", panels, rules)
                except Overflow:
                    continue
        return None

    def columns(self, card, px, kind):
        split = next((i for i, row in enumerate(card.rows) if row.kind in ("instruction", "step")), None)
        if not split or self.w < self.h:
            raise Overflow
        marks, base = self.head(card, self.full, px)
        gap = self.pad
        for fraction in (.42, .5, .58):
            cut = self.x + round(self.available * fraction)
            group = marks.copy()
            try:
                for rows, x, w in ((card.rows[:split], self.x, cut-self.x-gap),
                                   (card.rows[split:], cut+gap, self.right-cut-gap)):
                    cursor = base
                    for row in rows:
                        extra, cursor = row_marks(row, x, cursor, px, w)
                        if cursor > self.bottom:
                            raise Overflow
                        group.extend(extra)
                return Sheet(kind, "double", [Panel(card, group, list(card.rows))],
                             [(cut, base, cut, self.bottom)])
            except Overflow:
                continue
        raise Overflow

    def single(self, card, kind):
        self.context = card.title
        if self.options.layout == "minimal" and kind == "overview":
            for px in self.sizes(True):
                try:
                    panel = self.overview_panel(card, self.full, px, True, True)
                    self.sheets.append(Sheet(kind, "single", [panel], []))
                    return
                except Overflow:
                    pass
            # If even the disclosure cannot fit, keep the full paginated original.
        timed = card.position and any(s.start_s is not None or s.water_add_g is not None
                                      or s.water_total_g is not None
                                      for s in self.content.items[card.position-1].doc.steps)
        style = "timeline" if timed or self.options.layout == "timeline" else "single"
        for px in self.sizes(True):
            panel = None
            try:
                panel = self.panel(card, self.full, px)
                if self.options.layout != "double":
                    self.illustrate(panel, self.full)
                    if panel.ink:
                        self.sheets.append(Sheet(kind, style, [panel], []))
                        return
            except Overflow:
                pass
            if (not timed and self.options.layout in ("auto", "double", "primary", "grid")
                    and (len(card.rows) > 5 or self.options.layout == "double")):
                try:
                    self.sheets.append(self.columns(card, px, kind))
                    return
                except Overflow:
                    pass
            if panel:
                self.sheets.append(Sheet(kind, style, [panel], []))
                return
        self.paginate(card, kind, style)

    def paginate(self, card, kind, style):
        px = self.minimum
        marks, base = self.head(card, self.full, px)
        pitch = (px * 13 + 9) // 10
        if base + pitch > self.bottom:
            raise Overflow
        if (self.options.acknowledge_summary and kind != "prep" and not self.together
                and self.options.layout != "full"):
            # A summary can only omit complete records and must disclose the loss on the image.
            for length in range(min(len(card.rows) - 1, (self.bottom-base)//pitch), 0, -1):
                omitted = card.rows[length:]
                foods = sum(r.kind == "ingredient" for r in omitted)
                steps = sum(r.kind == "step" for r in omitted)
                other = len(omitted) - foods - steps
                counts = [(foods, self.t("原料", "ingredients")), (steps, self.t("步骤", "steps")),
                          (other, self.t("其他", "other"))]
                disclosure = self.t("摘要 · 另有 ", "Summary · More ") + " / ".join(
                    f"{v} {k}" for v, k in counts if v)
                rows = card.rows[:length] + (Row("summary", disclosure, "/summary"),)
                try:
                    panel = self.panel(Card(card.position, card.title, rows), self.full, px)
                    panel.omitted = omitted
                    self.sheets.append(Sheet(kind, style, [panel], []))
                    self.content.warn(card.title + self.t(" · 摘要省略 ", " · Omitted ") + str(len(omitted)))
                    return
                except Overflow:
                    continue
        self.content.warn(card.title + self.t(" · 单页放不下，已分页", " · Split across pages"))
        current = Panel(card, marks.copy(), [])
        cursor = base

        def flush():
            if len(self.sheets) >= MAX_PAGES:
                raise Problem(422, "plan_too_large")
            self.sheets.append(Sheet(kind, style, [current], []))

        for row in card.rows:
            self.context = card.title + " · " + row.text[:80]
            lines = wrap(row.text, px, self.available)
            if cursor + pitch * len(lines) > self.bottom and base + pitch * len(lines) <= self.bottom:
                flush()
                current = Panel(card, marks.copy(), [])
                cursor = base
            start = 0
            for i, line in enumerate(lines):
                if cursor + pitch > self.bottom:
                    if i > start:
                        current.visible.append(Row(row.kind, " ".join(lines[start:i]), row.path))
                    flush()
                    current = Panel(card, marks.copy(), [])
                    start, cursor = i, base
                current.marks.append(Mark(self.x, cursor, px, line))
                cursor += pitch
            if lines:
                current.visible.append(row if not start else Row(row.kind, " ".join(lines[start:]), row.path))
            cursor += max(2, px // 4)
        flush()

    def plan(self):
        cards = self.content.cards
        for kind in self.options.pages:
            if kind == "prep":
                rows = tuple(Row("ingredient", value, f"/prep/{i}") for i, value in enumerate(self.content.prep))
                self.single(Card(0, self.t("备料清单", "Prep list"), rows), kind)
            elif kind == "details":
                for card in cards:
                    self.single(card, kind)
            else:
                limit = {"single": 1, "full": 1, "timeline": 1, "double": 2, "primary": 3}.get(self.options.layout, 4)
                left = list(cards)
                if self.options.layout == "primary":
                    left.insert(0, left.pop(self.options.primary_position - 1))
                while left:
                    k = min(limit, len(left))
                    while k > 1:
                        result = self.multi(left[:k])
                        if result:
                            self.sheets.append(result)
                            break
                        k -= 1
                    if k == 1:
                        self.single(left[0], kind)
                    del left[:k]
                overview = [s for s in self.sheets if s.kind == kind]
                for sheet in overview:
                    for panel in sheet.panels:
                        if panel.omitted:
                            self.content.warn(panel.card.title + self.t(" · 摘要省略 ", " · Omitted ") +
                                              str(len(panel.omitted)))
                if len(overview) > 1 and len(cards) > 1 and self.options.layout != "full":
                    if self.together:
                        self.content.warn(self.t(
                            f"总览已拆为 {len(overview)} 页。每页最多 4 款，内容放不下时会分页。请逐页核对。",
                            f"Overview split into {len(overview)} pages. Up to four drinks fit per page, space permitting."))
                    else:
                        self.content.warn(self.t("总览已拆页，请检查各杯内容。", "Overview split. Check every drink."))
            if len(self.sheets) > MAX_PAGES:
                raise Problem(422, "plan_too_large")
        return self.sheets

    def controls(self, draw, count):
        if not self.touch:
            return ()
        buttons = []
        wide = self.available >= self.bar * 13
        if count > 1:
            buttons.append(("prev", self.t("上一页", "Prev") if wide else "<"))
            if wide and "overview" in self.options.pages:
                buttons.append(("overview", self.t("总览", "Overview")))
            buttons.append(("next", self.t("下一页", "Next") if wide else ">"))
        buttons.append(("refresh", self.t("刷新", "Refresh") if wide or count == 1 else self.t("刷新", "R")))
        y, h = self.bottom + self.pad, self.footer
        controls = []
        for i, (action, label) in enumerate(buttons):
            x = self.x + self.available*i // len(buttons)
            end = self.x + self.available*(i+1) // len(buttons)
            px = self.bar
            while px >= 11 and width(label, px, True) > end-x-6:
                px -= 1
            if px < 11:
                raise Overflow
            draw.rectangle((x, y, end-1, y+h-1), outline=0, width=max(1, self.bar//10))
            draw.text(((x+end)//2, y+h//2), label, font=font(px, True), anchor="mm", fill=0)
            a, b = (x, y), (end-1, y+h-1)
            if self.profile.rotation_by == "server":
                a, b = native_point(self.profile, *a), native_point(self.profile, *b)
            controls.append(HitBox(action=action, left=min(a[0], b[0]), top=min(a[1], b[1]),
                                   width=abs(a[0]-b[0])+1, height=abs(a[1]-b[1])+1))
        return tuple(controls)


    def render(self, sheet, number, count):
        self.context = " / ".join(panel.card.title for panel in sheet.panels)
        img = Image.new("L", (self.w, self.h), 255)
        draw = ImageDraw.Draw(img)

        def put(mark):
            face = font(mark.px, mark.bold)
            box = face.getbbox(mark.value, anchor="lt")
            dx = mark.x - min(0, box[0])
            if dx+box[2] > self.right or mark.y+box[3] > self.bottom:
                raise Overflow
            draw.text((dx, mark.y), mark.value, font=face, fill=0, anchor="lt")
            if mark.leader_end:
                gap = max(3, mark.px // 4)
                for x in range(dx + box[2] + gap, mark.leader_end - gap, gap):
                    draw.circle((x, mark.y + mark.px // 2), max(1, mark.px // 22), fill=0)

        header = self.heading(sheet.kind)
        counter = f"{number}/{count}"
        right = self.right - int(width(counter, self.bar, True) + 1)
        compact = self.t("备料合计", "Prep") if sheet.kind == "prep" else (
            self.t("合计", "Total") if self.content.total else self.t("每杯", "Each"))
        label = header if width(header, self.bar, True) <= right-self.x-6 else compact
        if width(label, self.bar, True) > right-self.x-4:
            raise Overflow
        put(Mark(self.x, self.y, self.bar, label, True))
        put(Mark(right, self.y, self.bar, counter, True))
        draw.line((self.x, self.top-self.pad//2-3, self.right, self.top-self.pad//2-3),
                  fill=0, width=max(1, self.bar//8))
        for rule in sheet.rules:
            draw.line(rule, fill=0, width=1)
        sections, paths, omitted, positions = [], [], [], []
        illustrations = []
        for panel in sheet.panels:
            if panel.ink:
                choice, left, top, side = panel.ink
                picture = raster(choice, side)
                img.paste(picture, (left, top))
                illustrations.append(thumbnail(picture))
            else:
                illustrations.append(None)
            for mark in panel.marks:
                put(mark)
            sections.append((panel.card.title, *(r.text for r in panel.visible)))
            if panel.card.position:
                positions.append(panel.card.position)
            paths.extend(row.path for row in panel.visible)
            omitted.extend(Issue(code="omitted", path=row.path, message_key="display."+row.kind)
                           for row in panel.omitted)
        if not positions:
            positions = list(range(1, len(self.content.items)+1))
        page = Page(page=number, kind=sheet.kind, item_positions=positions, width=self.w, height=self.h,
                    layout=sheet.layout, summary=bool(omitted), omitted=omitted, content_paths=paths)
        browser = BrowserPage(page=number, kind=sheet.kind, positions=positions, title=header,
                              together=self.together and len(sections) > 1,
                              illustrations=illustrations if any(illustrations) else (),
                              sections=sections, lines=tuple(line for group in sections for line in group))
        buffer = io.BytesIO()
        img.point([0]*128+[255]*128, "1").save(buffer, "PNG")
        # Standalone downloads carry no pretend buttons. The active device frame is
        # frozen separately in final orientation with its corresponding hit boxes.
        bare = buffer.getvalue()
        if self.profile.transport != "pull":
            return Rendered(page, browser, bare)
        controls = self.controls(draw, count)
        preview = b""
        if controls:
            buffer = io.BytesIO()
            img.point([0]*128+[255]*128, "1").save(buffer, "PNG")
            preview = buffer.getvalue()
        return Rendered(page, browser, bare, rotated(preview or bare, self.profile), preview, controls)



def calibration(profile):
    """Check the mount, protected edges, text size, contrast and decimal legibility."""
    w, h = profile.reading_size
    top, right, bottom, left = profile.safe_margin_px
    x, y, r, b = left + 3, top + 3, w-right-4, h-bottom-4
    area = min(r-x, b-y)
    px = max(profile.reading_font_px or 0, 22 if area >= 440 else 16 if area >= 260 else 13)
    if area < 94 or px > 128:
        raise Problem(422, "cannot_fit")
    image = Image.new("L", (w, h), 255)
    draw = ImageDraw.Draw(image)
    draw.rectangle((x, y, r, b), outline=0, width=2)
    cx, cy = (x+r)//2, (y+b)//2
    size = max(12, min(30, area//10))
    for i, (xx, yy) in enumerate(((x, y), (r-size*2, y), (r-size*2, b-size*2), (x, b-size*2)), 1):
        draw.rectangle((xx, yy, xx+size*2, yy+size*2), fill=0)
        draw.text((xx+size, yy+size), str(i), fill=255, anchor="mm", font=font(size, True))
    up = "UP" if profile.output_lang == "en-US" else "上"
    draw.text((cx, y+size), f"↑ {up}", fill=0, anchor="mm", font=font(size, True))
    samples = [f"{px} px", "35.5 ml"]
    if b-y > 8*size+4*px and width(f"{w} × {h}", px) < r-x-10:
        samples.insert(0, f"{w} × {h}")
    if max(width(s, px) for s in samples) >= r-x-8 or len(samples)*px*1.4+4*size > b-y:
        raise Problem(422, "cannot_fit")
    for i, value in enumerate(samples):
        draw.text((cx, cy+round((i-(len(samples)-1)/2)*px*1.4)), value,
                  fill=0, anchor="mm", font=font(px))
    for i in range(4):
        xx = cx+(i-2)*size
        draw.rectangle((xx, b-2*size+3, xx+size, b-4), fill=255*(i%2), outline=0)
    stream = io.BytesIO()
    image.point([0]*128+[255]*128, "1").save(stream, "PNG")
    return rotated(stream.getvalue(), profile)

