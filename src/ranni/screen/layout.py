"""Where OCR lines sit on screen: for effects that wrap onto a second line."""

from __future__ import annotations

import cv2
import numpy as np

from ranni.screen.ocr import OcrLine
from ranni.screen import Box

BULLET_WIDTH = 1.5  # the strip checked for an effect's icon, left of a line's text, as a part of the line's height
BULLET_CONTRAST = 10.0  # brightness spread (0-255) above which that strip has an icon; blank panel is ~0.3, icons 30+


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


def join_rows(lines: list[OcrLine]) -> list[OcrLine]:
    """
    OCR sometimes splits one row of text into pieces side by side, e.g. "[Raider]" apart from "Duration of Ultimate
    Art extended" (a bracket or a wide space can do it). Pieces on the same row (centers less than half a line apart
    vertically) are joined left to right into one line. Returns the lines top to bottom.
    """
    rows: list[list[OcrLine]] = []
    for line in sorted(lines, key=lambda line: line.y):
        row = rows[-1] if rows else None
        if row is not None and line.box is not None and row[0].box is not None \
                and abs(line.y - row[0].y) < min(line.box[3], row[0].box[3]) / 2:
            row.append(line)
        else:
            rows.append([line])
    out: list[OcrLine] = []
    for row in rows:
        if len(row) == 1:
            out.append(row[0])
            continue
        row.sort(key=lambda line: line.box[0] if line.box else 0)
        box = None
        for line in row:
            box = union(box, line.box)
        out.append(OcrLine(" ".join(line.text for line in row), sum(line.y for line in row) / len(row), box))
    return out


def has_bullet(image: np.ndarray, box: Box) -> bool:
    """
    Whether a line of text has an effect's icon just left of it. Every effect starts with one; the second line of an
    effect that wraps doesn't, so this tells where each effect starts.
    """
    x, y, _, h = box
    strip = image[max(0, y):y + h, max(0, x - round(BULLET_WIDTH * h)):max(0, x - 2)]
    if strip.size == 0:
        return False
    return float(cv2.cvtColor(strip, cv2.COLOR_BGR2GRAY).std()) > BULLET_CONTRAST


def union(a: Box | None, b: Box | None) -> Box | None:
    """The box around both."""
    if a is None or b is None:
        return a or b
    x, y = min(a[0], b[0]), min(a[1], b[1])
    return (x, y, max(a[0] + a[2], b[0] + b[2]) - x, max(a[1] + a[3], b[1] + b[3]) - y)
