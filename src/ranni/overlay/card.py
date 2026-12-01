"""
Laying out a Card (overlay/view.py): wrapping its lines to the card's width, and leaving out whole groups when it's
too tall. Both overlay windows use this; each passes in how its own fonts measure text, then just draws the result.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from ranni.overlay.view import MUTED, Card, Line, visible_groups

Measure = Callable[[str, int, bool], float]  # (text, size, bold) -> its width in pixels
Metrics = Callable[[int, bool], tuple[float, float]]  # (size, bold) -> (ascent, line height) in pixels

LEADING = 1.1  # space between wrapped lines, as a part of the line height


@dataclass(frozen=True)
class PlacedText:
    """One piece of text to draw: its left end and baseline, from the card's top-left corner."""

    x: float
    y: float
    text: str
    size: int
    bold: bool
    color: str


@dataclass(frozen=True)
class CardLayout:
    width: float
    height: float
    texts: tuple[PlacedText, ...]


@dataclass(frozen=True)
class _Block:
    """One Line of the card, wrapped: its height and texts, from its own top."""

    group: int
    height: float
    texts: tuple[PlacedText, ...]


def padding(card: Card) -> float:
    return card.lines[0].size * 0.8 if card.lines else 8.0


def layout_card(card: Card, measure: Measure, metrics: Metrics) -> CardLayout:
    pad = padding(card)
    inner = card.width - 2 * pad
    blocks = [_block(line, inner, measure, metrics) for line in card.lines]

    heights: dict[int, float] = {}
    for block in blocks:
        if block.group >= 0:
            heights[block.group] = heights.get(block.group, 0.0) + block.height
    shown = set(heights)
    if card.max_height:
        fixed = sum(b.height for b in blocks if b.group < 0)
        room = card.max_height - 2 * pad - fixed
        if sum(heights.values()) > room:  # too tall: keep the groups around the focus, and say how many are hidden
            size = next((line.size for line in card.lines if line.group >= 0), card.lines[0].size)
            room -= 2 * metrics(size, False)[1] * LEADING
            shown = visible_groups(heights, card.focus, room)

    texts: list[PlacedText] = []
    y = pad
    hidden_before = sorted(g for g in heights if g not in shown and g < min(shown, default=0))
    hidden_after = sorted(g for g in heights if g not in shown and g not in hidden_before)
    note_size = min((line.size for line in card.lines), default=12)
    told_before = False
    for block in blocks:
        if block.group >= 0 and block.group not in shown:
            continue
        if block.group >= 0 and hidden_before and not told_before:
            y = _more(texts, f"{len(hidden_before)} more before", pad, y, note_size, metrics)
            told_before = True
        texts.extend(PlacedText(pad + t.x, y + t.y, t.text, t.size, t.bold, t.color) for t in block.texts)
        y += block.height
    if hidden_after:
        y = _more(texts, f"{len(hidden_after)} more after", pad, y, note_size, metrics)
    return CardLayout(card.width, y + pad, tuple(texts))


def _more(texts: list[PlacedText], text: str, x: float, y: float, size: int, metrics: Metrics) -> float:
    ascent, height = metrics(size, False)
    top = y + height * 0.3
    texts.append(PlacedText(x, top + ascent, f"…  {text}", size, False, MUTED))
    return top + height


def _block(line: Line, width: float, measure: Measure, metrics: Metrics) -> _Block:
    ascent, height = metrics(line.size, line.bold)
    aside = measure(line.aside, line.size, True) if line.aside else 0.0
    indent = line.indent + line.hang if line.marker else line.indent
    room = width - indent - (aside + line.size if aside else 0.0)  # leave the aside's place free on every row
    texts: list[PlacedText] = []
    if line.marker:
        texts.append(PlacedText(line.indent, line.gap + ascent, line.marker, line.size, line.bold, line.color))
    y = float(line.gap)
    for row in wrap(line.text, lambda t: measure(t, line.size, line.bold), room):
        texts.append(PlacedText(indent, y + ascent, row, line.size, line.bold, line.color))
        y += height * LEADING
    if line.aside:
        texts.append(PlacedText(width - aside, line.gap + ascent, line.aside, line.size, True, line.aside_color))
    return _Block(line.group, y, tuple(texts))


def wrap(text: str, width_of: Callable[[str], float], width: float) -> list[str]:
    """Split text into rows no wider than width, between words (a word too long for a row is cut)."""
    rows: list[str] = []
    row = ""
    for word in text.split():
        candidate = f"{row} {word}" if row else word
        if width_of(candidate) <= width or not row and width_of(word) <= width:
            row = candidate
            continue
        if row:
            rows.append(row)
        row = word
        while width_of(row) > width and len(row) > 1:  # a single word longer than the row: cut it
            cut = len(row) - 1
            while cut > 1 and width_of(row[:cut]) > width:
                cut -= 1
            rows.append(row[:cut])
            row = row[cut:]
    if row or not rows:
        rows.append(row)
    return rows
