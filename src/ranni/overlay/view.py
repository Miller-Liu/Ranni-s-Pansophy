"""
WHAT the overlay shows, as a list of elements. HOW they are drawn is up to the window (Qt or Tk).

Every element has an id that stays the same from one frame to the next ("selected", "tile-2", "summary"...). That is
what lets the Qt window animate: an id that shows up fades in, one that goes away fades out, and one that moves
glides to its new place. The functions at the bottom turn what Ranni found into elements.

Positions and sizes are in screen pixels (the same pixels as the captured frames).
"""

from __future__ import annotations

from dataclasses import dataclass

from ranni.relics.builds import Score
from ranni.scan import Scene, score_text, summary
from ranni.screen import Box
from ranni.screen.regions import FractionBox, ScreenLayout

# Colors, picked to sit well next to the game's menus: dark plates, muted gold, soft red.
GOLD = "#e3c27a"  # good scores, the selected relic
TEXT = "#efe6d2"  # plain text (warm off-white)
MUTED = "#9a958a"  # zero points, small print
RED = "#e0675c"  # negative points, ruled out
BLUE = "#6fb7ff"  # debugging: OCR line boxes, the frame box in `ranni test`
GREEN = "#8fd18a"  # `ranni test`: the relic area, "detected"
YELLOW = "#f0d264"  # `ranni test`: the effects area


@dataclass(frozen=True)
class Chip:
    """A short text, usually on a small dark plate."""

    id: str
    x: int  # where the chip is pinned, see anchor
    y: int
    text: str
    size: int  # text height in pixels
    color: str
    anchor: str = "nw"  # which point of the chip sits at (x, y): nw, n, ne, w, center, e, sw, s, se
    note: str = ""  # an optional second line in smaller, muted text
    note_size: float = 0.58  # the note's text height, as a part of size
    plate: bool = True  # draw the dark plate behind it
    border: bool = False  # a thin gold border around the plate
    quiet: bool = False  # text changes swap instantly (for text that changes every frame, like timings)


@dataclass(frozen=True)
class Outline:
    """A rectangle's border."""

    id: str
    box: Box
    color: str
    width: int = 2
    glow: bool = False  # a soft glow around it (the selected relic)
    dashed: bool = False


@dataclass(frozen=True)
class Line:
    """One line of a Card. Long text wraps onto more lines within the card's width."""

    text: str
    size: int  # text height in pixels
    color: str
    bold: bool = False
    marker: str = ""  # a short text in front (a number, a bullet), drawn at indent; the text starts hang after it,
    indent: int = 0  # so wrapped rows line up under the text, not under the marker. In pixels.
    hang: int = 0
    aside: str = ""  # a short text at the right end of the line (like a score)
    aside_color: str = TEXT
    gap: int = 0  # extra space above the line, in pixels
    group: int = -1  # lines with the same group (>= 0) are shown or left out together, see Card.max_height


@dataclass(frozen=True)
class Card:
    """A dark plate of a fixed width holding lines of text, which wrap to fit."""

    id: str
    x: int  # the top-left corner
    y: int
    width: int
    lines: tuple[Line, ...]
    max_height: int = 0  # 0: no limit. Otherwise, if the lines don't fit, whole groups are left out, starting with
    focus: int = 0  # the ones farthest from this group, and a muted "n more" line says how many are hidden


Element = Chip | Outline | Card


def visible_groups(heights: dict[int, float], focus: int, room: float) -> set[int]:
    """
    Which groups of a Card fit in this much room (heights: each group's height), keeping the focus group and the ones
    closest to it. Both overlay windows use this, each with its own text measurements.
    """
    order = sorted(heights)
    if not order or sum(heights.values()) <= room:
        return set(order)
    lo = hi = order.index(focus) if focus in heights else 0
    used = heights[order[lo]]
    grew = True
    while grew:  # grow outwards one group at a time, the next one first, then the one before; a side stops at the
        grew = False  # first group that doesn't fit, so what's shown is one unbroken stretch
        if hi + 1 < len(order) and used + heights[order[hi + 1]] <= room:
            hi += 1
            used += heights[order[hi]]
            grew = True
        if lo > 0 and used + heights[order[lo - 1]] <= room:
            lo -= 1
            used += heights[order[lo]]
            grew = True
    return set(order[lo:hi + 1])


def live_view(scene: Scene, status: str, show_text_boxes: bool = False) -> list[Element]:
    """Everything `ranni run` shows for one frame of the Small Jar popup."""
    s = scene.size[1] / 1080  # sizes below are for 1080p
    elements: list[Element] = []

    for i, (x, y, w, h) in enumerate(scene.tiles):
        selected = i == scene.selected
        label = score_text(scene.score) if selected and scene.score is not None else scene.tile_labels.get(i)
        if selected:
            elements.append(Outline("selected", (x, y, w, h), GOLD, max(2, round(2 * s)), glow=True))
        if label is not None:  # hanging on the tile's bottom edge, like a medal, so it doesn't cover the art
            elements.append(Chip(f"tile-{i}", x + w // 2, y + h, label, round(20 * s), _label_color(label),
                                 anchor="center", border=selected))
    selected_place = _selected_place(scene)
    for i, ((x, y, w, h), place) in enumerate(zip(scene.tiles, scene.places)):  # the tile's number in the relic list
        elements.append(Chip(f"place-{i}", x + w // 2, y - round(5 * s), str(place + 1), round(13 * s),
                             GOLD if place == selected_place else MUTED, anchor="s", plate=False, quiet=True))
    card = memory_card(scene)
    if card is not None:
        elements.append(card)
    if scene.auto is not None and scene.frame is not None:  # auto mode: what it's doing, centred above the popup
        state, text = scene.auto
        x, y, w, _ = scene.frame
        color = GREEN if state == "done" else RED if state == "stopped" else GOLD
        elements.append(Chip("auto", x + w // 2, y - round(12 * s), text, round(16 * s), color, anchor="s",
                             border=True, quiet=True))

    if show_text_boxes:
        for i, line in enumerate(scene.lines):
            if line.box is not None:
                elements.append(Outline(f"line-{i}", line.box, BLUE, 1))

    if scene.score is not None:
        for i, effect in enumerate(scene.effects):
            if effect.box is None:
                continue
            x, y, w, h = effect.box
            points = scene.score.points_of(i)
            text = "ruled out" if points is None else f"{points:+g}" if points else "0"
            elements.append(Chip(f"effect-{i}", x + w + round(14 * s), y + h // 2, text, round(16 * s),
                                 _points_color(points), anchor="w"))
        anchor = scene.panel or (scene.effects[0].box if scene.effects else None)
        if anchor is not None:  # above the effects area's right end: the relic's name is on the left
            x, y, w, _ = anchor
            text, note, color = _summary(scene.score)
            elements.append(Chip("summary", x + w, y - round(10 * s), text, round(24 * s), color, anchor="se",
                                 note=note, border=True))

    elements.append(status_chip(scene.size, status))
    return elements


def memory_card(scene: Scene) -> Card | None:
    """
    The relic list: every relic Ranni has seen in the row, left to right, numbered like the tiles. A read relic shows
    its name, score and effects (one bullet each); the others say "not read yet". It sits in the space left of the
    popup, from the popup's top down to its bottom; if it's too long for that, the relics around the selected one stay.
    """
    if not scene.memory or scene.frame is None:
        return None
    s = scene.size[1] / 1080
    fx, fy, _, fh = scene.frame
    margin, gap = round(24 * s), round(20 * s)
    width = fx - margin - gap
    if width < 160 * s:  # no room left of the popup (a very narrow screen)
        return None
    selected = _selected_place(scene)
    name_size, effect_size = round(15 * s), round(13 * s)
    column = round(26 * s)  # the numbers' column; effects start where the names do

    read = sum(1 for name, _, effects in scene.memory if name or effects)
    head = f"Relics  ·  {read} of {len(scene.memory)} read"
    if scene.tiles and not scene.places:
        head += "  ·  lost track"
    lines = [Line(head, round(13 * s), RED if scene.tiles and not scene.places else MUTED)]
    for place, (name, label, effects) in enumerate(scene.memory):
        here = place == selected
        top = round(10 * s)
        if not (name or effects):
            lines.append(Line("not read yet", name_size, GOLD if here else MUTED, marker=str(place + 1), hang=column,
                              gap=top, group=place))
            continue
        lines.append(Line(name or "unnamed relic", name_size, GOLD if here else TEXT, bold=True, marker=str(place + 1),
                          hang=column, aside=label, aside_color=_label_color(label) if label else MUTED, gap=top,
                          group=place))
        for effect in effects:
            lines.append(Line(effect, effect_size, TEXT if here else MUTED, marker="•", indent=column,
                              hang=round(12 * s), gap=round(3 * s), group=place))
    return Card("memory", margin, fy, width, tuple(lines), max_height=fh, focus=selected if selected is not None else 0)


def _selected_place(scene: Scene) -> int | None:
    """Where the selected tile is in the remembered row (0 = the leftmost relic seen)."""
    if scene.selected is None or scene.selected >= len(scene.places):
        return None
    return scene.places[scene.selected]


def status_chip(size: tuple[int, int], text: str) -> Chip:
    """The small line in the bottom-left corner (what Ranni is doing, timings)."""
    s = size[1] / 1080
    return Chip("status", round(16 * s), size[1] - round(16 * s), text, round(12 * s), MUTED, anchor="sw", quiet=True)


def detection_view(size: tuple[int, int], title: str, boxes: list[tuple[str, Box, str]], ms: float) -> list[Element]:
    """`ranni test` while a screen is detected: a banner, and every box of its layout with its name."""
    s = size[1] / 1080
    elements: list[Element] = [
        Chip("banner", size[0] // 2, round(40 * s), f"{title} detected", round(24 * s), GREEN, anchor="n",
             note=f"check {ms:.1f} ms   ·   Ctrl+Alt+End: quit", border=True, quiet=True),
    ]
    for name, (x, y, w, h), color in boxes:
        elements.append(Outline(f"box-{name}", (x, y, w, h), color, max(2, round(2 * s))))
        elements.append(Chip(f"tag-{name}", x, y - round(4 * s), name, round(12 * s), color, anchor="sw"))
    return elements


def layout_outlines(size: tuple[int, int], layout: ScreenLayout) -> list[Element]:
    """Debug, while the screen is detected: the layout's boxes, dashed, with their names."""
    s = size[1] / 1080
    elements: list[Element] = []
    for name, box, color in (("frame", layout.frame, BLUE), ("relics", layout.relics, GREEN),
                             ("effects", layout.effects, YELLOW)):
        x, y, w, h = _pixels(box, size)
        elements.append(Outline(f"layout-{name}", (x, y, w, h), color, 1, dashed=True))
        elements.append(Chip(f"layout-tag-{name}", x, y - round(3 * s), name, round(11 * s), color, anchor="sw",
                             plate=False))
    return elements


def debug_view(scene: Scene, layout: ScreenLayout) -> list[Element]:
    """
    Debug (`ranni run --debug`, drawn on top of live_view): how Ranni got to its answer. The layout boxes, every relic
    found and its glow, every line OCR read (green: part of an effect, red: matched nothing) with its number, and a
    panel in the top-right corner listing each line: what OCR read, the effect it was matched to, and its points.
    """
    s = scene.size[1] / 1080
    elements = layout_outlines(scene.size, layout)
    for i, box in enumerate(scene.tiles):
        elements.append(Outline(f"dbg-tile-{i}", box, MUTED, 1))
    for i, ((x, y, w, h), glow) in enumerate(zip(scene.tiles, scene.glow)):  # how find_selected decides
        elements.append(Chip(f"dbg-glow-{i}", x + w // 2, y + h + round(18 * s), f"glow {glow:.0f}", round(11 * s),
                             GOLD if i == scene.selected else MUTED, anchor="n"))

    rows = debug_rows(scene)
    for i, (line, (_, _, color)) in enumerate(zip(scene.lines, rows)):
        if line.box is None:
            continue
        x, y, w, h = line.box
        elements.append(Outline(f"dbg-line-{i}", (x, y, w, h), color, 1))
        elements.append(Chip(f"dbg-num-{i}", x - round(4 * s), y + h // 2, str(i + 1), round(11 * s), color,
                             anchor="e"))

    right, top = scene.size[0] - round(16 * s), round(16 * s)
    elements.append(Chip("dbg-head", right, top, debug_header(scene), round(14 * s), TEXT, anchor="ne", border=True))
    for i, (read, result, color) in enumerate(rows):
        elements.append(Chip(f"dbg-row-{i}", right, top + round((36 + 44 * i) * s), f"{i + 1}   {read}",
                             round(14 * s), color, anchor="ne", note=result, note_size=0.85))
    return elements


def memory_header(scene: Scene) -> str:
    read = sum(1 for name, _, effects in scene.memory if name or effects)
    lost = "   ·   lost track (the visible relics don't line up)" if scene.tiles and not scene.places else ""
    return f"Memory: {len(scene.memory)} relics seen, {read} read{lost}"


def debug_header(scene: Scene) -> str:
    if not scene.lines:
        return "Effects not read yet (waiting for the panel to settle)"
    deep = scene.deep if scene.deep is not None else any(e.match.kind != "normal" for e in scene.effects)
    result = summary(scene.score) if scene.score is not None else "not scored"
    return (f"OCR: {len(scene.lines)} lines -> {len(scene.effects)} effects   ·   "
            f"{'deep' if deep else 'normal'} relic   ·   {result}")


def debug_rows(scene: Scene) -> list[tuple[str, str, str]]:
    """One row per OCR line: what OCR read, what became of it (effect, kind, points), and a color for it."""
    owner = {line: k for k, effect in enumerate(scene.effects) for line in effect.lines}
    rows: list[tuple[str, str, str]] = []
    for i, line in enumerate(scene.lines):
        if i < len(scene.bullets):  # live mode: "•" marks a line with an effect's icon in front (an effect starts)
            line = type(line)(("•  " if scene.bullets[i] else "    ") + line.text, line.y, line.box)
        k = owner.get(i)
        if k is None:
            if i == 0 and scene.deep is not None:  # live mode: the first line is the relic's name
                kind = "deep relic: effects from deep_effects.json" if scene.deep else "normal relic: effects from effects.json"
                rows.append((line.text, f"the relic's name -> {kind}", TEXT))
            else:
                rows.append((line.text, "matched no effect", RED))
            continue
        effect = scene.effects[k]
        if effect.lines[0] != i:
            rows.append((line.text, f"the rest of line {effect.lines[0] + 1} (a wrapped effect)", GREEN))
            continue
        if scene.score is None:
            points = "not scored"
        else:
            value = scene.score.points_of(k)
            points = "ruled out" if value is None else f"{value:+g}" if value else "0"
        rows.append((line.text, f"-> {effect.match.official_text}   [{effect.match.kind}]   {points}", GREEN))
    return rows


def debug_report(scene: Scene) -> str:
    """The same as the debug panel, for the console."""
    lines = [f"--- {debug_header(scene)}"]
    for i, (read, result, _) in enumerate(debug_rows(scene)):
        lines.append(f"  {i + 1:>2}  {read!r}\n        {result}")
    selected = _selected_place(scene)
    lines.append(f"  {memory_header(scene)}")
    for place, (name, label, _) in enumerate(scene.memory):
        mark = "->" if place == selected else "  "
        lines.append(f"   {mark} {place + 1:>2}  {name or '(not read yet)'}" + (f"   {label}" if label else ""))
    return "\n".join(lines)


def _pixels(box: FractionBox, size: tuple[int, int]) -> Box:
    """A layout box (fractions of the screen) in pixels of a screen this size, like regions.to_pixels."""
    width, height = size
    x, y, w, h = box
    return round(x * width), round(y * height), max(1, round(w * width)), max(1, round(h * height))


def _summary(score: Score) -> tuple[str, str, str]:
    """The summary card's text, small note and color."""
    if score.total is None:
        return "Ruled out", ("by every build" if score.ruled_out_by else "no builds loaded"), RED
    note = score.build or ""
    if score.ruled_out_by:
        note += "   ·   ruled out for " + ", ".join(score.ruled_out_by)
    return f"Score  {score.total:g}", note, _points_color(score.total)


def _points_color(points: float | None) -> str:
    if points is None or points < 0:
        return RED
    return GOLD if points > 0 else MUTED


def _label_color(label: str) -> str:
    """A tile's label is a score_text: a number, or X when ruled out."""
    try:
        return _points_color(float(label))
    except ValueError:
        return RED
