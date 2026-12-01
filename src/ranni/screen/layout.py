"""Where OCR lines sit on screen: for effects that wrap onto a second line."""

from __future__ import annotations

from ranni.screen.ocr import OcrLine
from ranni.screen import Box


WRAP_GAP = 1.5  # the most space between two lines of one effect, as a part of the line's height. OCR's line boxes hug
# the letters, so the gap between the two lines of a wrapped effect is often about as tall as a line; separate effects
# (on the Small Jar screen) are ~2 lines apart.


def line_below(lines: list[OcrLine], i: int) -> int | None:
    """Index of the line directly below line i (a wrapped continuation), if any."""
    a = lines[i].box
    if a is None:
        return None
    best, best_gap = None, None
    for j, other in enumerate(lines):
        b = other.box
        if j == i or b is None:
            continue
        gap = b[1] - (a[1] + a[3])
        overlaps = b[0] < a[0] + a[2] and a[0] < b[0] + b[2]
        if overlaps and -a[3] / 2 < gap < WRAP_GAP * a[3] and (best_gap is None or gap < best_gap):
            best, best_gap = j, gap
    return best


def union(a: Box | None, b: Box | None) -> Box | None:
    """The box around both."""
    if a is None or b is None:
        return a or b
    x, y = min(a[0], b[0]), min(a[1], b[1])
    return (x, y, max(a[0] + a[2], b[0] + b[2]) - x, max(a[1] + a[3], b[1] + b[3]) - y)
