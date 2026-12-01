"""
Getting the effects area ready for OCR: the plain grey image, with each effect's icon covered up.

Each effect starts with a small icon, a few pixels before its text. OCR can lump the first word into the icon and
skip it (like "[Raider]"), so the icons are painted over with the panel's colour before OCR reads the area.
Nothing else is changed.

Finding the icons: how white each pixel is (the smallest of its blue, green and red) shows the text and the icons'
light frames; after thickening that a little, an icon is a square blob about a line tall that is either first on its
row, or lined up in a column with another such square (a relic's effects' icons sit one under another). Words are
wider than tall, and a short square word ("Up") has other words to its left and no square right above or below it.
"""

from __future__ import annotations

import cv2
import numpy as np

INK_LOW, INK_HIGH = 60, 170  # whiteness (0-255) at which a pixel starts to be ink, and at which it is fully ink
INK = 0.2  # ink above this counts when looking for icons
ICON_MIN, ICON_MAX = 0.020, 0.036  # an icon's size as a part of the screen height (~26-32 px at 1080p)
BIG = 0.05  # blobs taller than this (as a part of the screen height) are pictures, not text or icons
THICKEN = 2  # how many pixels the ink is thickened by on each side, to join an icon's pieces into one blob


def cover_icons(image: np.ndarray, screen_height: int) -> np.ndarray:
    """A BGR part of the screen -> its grey image, with the effects' icons painted over in the panel's colour."""
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    ink = _ink(image)
    icons = _icons(ink, screen_height)
    if icons:
        panel = int(np.median(gray))  # most of the area is the panel itself
        for x, y, w, h in icons:
            top, bottom = max(0, y - 3), y + h + 3  # a bit more for the frame's faint edges
            # Towards the text, go one column at a time while there's still frame, and stop at the first empty
            # column: that's the gap before the text, which starts only a few pixels after the icon.
            right = x + w
            while right < min(x + w + 6, ink.shape[1]) and ink[top:bottom, right].max() > INK:
                right += 1
            gray[top:bottom, max(0, x - 3):right] = panel
    return gray


def _ink(image: np.ndarray) -> np.ndarray:
    """How much each pixel looks like white ink, 0 to 1: its smallest colour channel, stretched."""
    whiteness = image.min(axis=2).astype(np.float32)
    return np.clip((whiteness - INK_LOW) / (INK_HIGH - INK_LOW), 0, 1)


def _icons(ink: np.ndarray, screen_height: int) -> list[tuple[int, int, int, int]]:
    """Boxes of the effects' icons (exactly the icon: the text starts just a few pixels to its right)."""
    blobs = cv2.dilate((ink > INK).astype(np.uint8), np.ones((3, 3), np.uint8), iterations=THICKEN)
    _, _, stats, _ = cv2.connectedComponentsWithStats(blobs, connectivity=8)
    boxes = [(int(x), int(y), int(w), int(h)) for x, y, w, h, _ in stats[1:] if h <= BIG * screen_height]
    lo, hi = ICON_MIN * screen_height, ICON_MAX * screen_height
    squares = [b for b in boxes if lo <= b[2] <= hi and lo <= b[3] <= hi and 0.8 <= b[2] / b[3] <= 1.25]
    icons = []
    for x, y, w, h in squares:
        first = not any(b[0] + b[2] <= x and b[1] < y + h and y < b[1] + b[3] for b in boxes)  # nothing left, same row
        column = any(abs(b[0] - x) <= 0.2 * w and b[1] != y for b in squares)  # another square right above or below
        if first or column:  # undo the thickening, so the box is the icon itself and stops before the text
            icons.append((x + THICKEN, y + THICKEN, w - 2 * THICKEN, h - 2 * THICKEN))
    if len(icons) < 2:
        return icons
    # A relic's icons are all the same size, in one column. A mostly dark icon is only partly found, so every icon
    # gets the largest one's size and the column's left edge (kept around its own middle, top to bottom).
    left = min(x for x, _, _, _ in icons)
    size = max(max(w, h) for _, _, w, h in icons)
    return [(left, y + h // 2 - size // 2, size, size) for _, y, _, h in icons]
