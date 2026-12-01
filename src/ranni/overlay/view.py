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
from ranni.scan import Scene, score_text
from ranni.screen import Box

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


Element = Chip | Outline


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

    if show_text_boxes:
        for i, line in enumerate(scene.lines):
            if line.box is not None:
                elements.append(Outline(f"line-{i}", line.box, BLUE, 1))

    if scene.score is not None:
        for i, effect in enumerate(scene.effects):
            if effect.box is None:
                continue
            x, y, w, h = effect.box
            points = scene.score.points.get(effect.match.official_text)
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
