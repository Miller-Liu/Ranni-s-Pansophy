"""
Getting the effects area ready for OCR: keep the white text, drop everything else.

The game writes effects in white (or near white) on a dark panel. Each effect starts with a small coloured icon, and
the relic's picture is nearby. Windows OCR reads the plain grey image, but can lump a word next to an icon into the
icon and skip it (like "[Raider]"). So OCR gets a cleaner image instead:
  1. How white each pixel is: the smallest of its blue, green and red. White text is high in all three; anything
     coloured (icons, the relic's art, gold or red trim) is low in at least one, so it fades out.
  2. That is stretched so the dark panel is plain white paper and the text solid black: dark text on a light
     background, what OCR reads best.
  3. The icons that are left (their light frames) are blanked: after thickening the ink a little, an icon is a
     square blob about a line tall that is either first on its row, or lined up in a column with another such square
     (the icons of a relic's effects sit one under another). Words are wider than tall, and a short square word
     ("Up") has other words to its left and no square right above or below it.
"""

from __future__ import annotations

import cv2
import numpy as np

INK_LOW, INK_HIGH = 60, 170  # whiteness (0-255) at which a pixel starts to be ink, and at which it is fully ink
ICON_MIN, ICON_MAX = 0.020, 0.036  # an icon's size as a part of the screen height (~26-32 px at 1080p)
BIG = 0.05  # blobs taller than this (as a part of the screen height) are pictures, not text or icons


def white_text(image: np.ndarray, screen_height: int) -> np.ndarray:
    """A BGR part of the screen -> grey image with its white text in black on white, and the icons removed."""
    whiteness = image.min(axis=2).astype(np.float32)
    ink = np.clip((whiteness - INK_LOW) / (INK_HIGH - INK_LOW), 0, 1)
    for x, y, w, h in _icons(ink, screen_height):
        pad = max(2, h // 4)  # a little around it: the frame's faint edges
        ink[max(0, y - pad):y + h + pad, max(0, x - pad):x + w + pad] = 0
    return (255 - 255 * ink).astype(np.uint8)


def _icons(ink: np.ndarray, screen_height: int) -> list[tuple[int, int, int, int]]:
    """Boxes of the effects' icons: square blobs about a line tall, first on their row."""
    blobs = cv2.dilate((ink > 0.2).astype(np.uint8), np.ones((3, 3), np.uint8), iterations=2)
    _, _, stats, _ = cv2.connectedComponentsWithStats(blobs, connectivity=8)
    boxes = [(int(x), int(y), int(w), int(h)) for x, y, w, h, _ in stats[1:] if h <= BIG * screen_height]
    lo, hi = ICON_MIN * screen_height, ICON_MAX * screen_height
    squares = [b for b in boxes if lo <= b[2] <= hi and lo <= b[3] <= hi and 0.8 <= b[2] / b[3] <= 1.25]
    icons = []
    for x, y, w, h in squares:
        first = not any(b[0] + b[2] <= x and b[1] < y + h and y < b[1] + b[3] for b in boxes)  # nothing left, same row
        column = any(abs(b[0] - x) <= 0.2 * w and b[1] != y for b in squares)  # another square right above or below
        if first or column:
            icons.append((x, y, w, h))
    return icons
