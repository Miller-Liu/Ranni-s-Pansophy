"""image -> boxes around every relic icon tile.

Relic tiles are squares with a thin straight border. No settings needed: sizes are
relative to the image height, so it works on any screen and resolution.

How it works (on a copy shrunk to WORK_HEIGHT):
1. Edges, then keep only straight horizontal / vertical runs (tile borders; relic art isn't straight).
2. For each tile size, score every position by how much of a square's border is covered
   by those lines, minus how much the lines run on past its corners (a box straddling two
   neighbouring tiles has borders running past its corners; a real tile's stop).
3. Keep the best non-overlapping squares that have no line through their middle (rejects
   blocks of several tiles) and have artwork inside (rejects empty frames).
"""

from __future__ import annotations

import cv2
import numpy as np

from ranni.screen import Box
from ranni.screen.regions import FractionBox, to_pixels

WORK_HEIGHT = 540  # detection runs at this height, whatever the screenshot size
MIN_SIZE, MAX_SIZE = 0.06, 0.30  # tile size as a fraction of image height
# Inside a relic area (find_relics_in) only relic-sized squares are tried, on a copy shrunk as if the whole screen were
# AREA_WORK_HEIGHT tall: searching a small part of the screen at that size is what makes it fast (a few ms).
AREA_WORK_HEIGHT = 360
AREA_MIN_SIZE, AREA_MAX_SIZE = 0.08, 0.20  # tile size as a fraction of the SCREEN height (Small Jar's are ~0.12)
SIZE_STEP = 1.04  # try sizes 4% apart
MIN_SCORE = 0.45  # border coverage minus overshoot, 0..1
MAX_INNER_LINE = 0.4  # reject if a straight line crosses this much of the middle
MIN_ART = 0.04  # fraction of edge pixels needed inside a tile


def find_relics_in(image: np.ndarray, box: FractionBox) -> list[Box]:
    """
    The relic tiles inside a box of the screen (a relic area from layout.json), in the image's pixels.
    The box can be loose: tile sizes are relative to the screen, not to the box.
    """
    x0, y0, w, h = to_pixels(box, image)
    part = image[y0:y0 + h, x0:x0 + w]
    if part.size == 0:
        return []
    screen_h = image.shape[0]
    if AREA_MIN_SIZE * screen_h > h:  # the box is smaller than a relic
        return []
    found = find_relics(part, max(8, round(h * AREA_WORK_HEIGHT / screen_h)),
                        AREA_MIN_SIZE * screen_h / h, min(1.0, AREA_MAX_SIZE * screen_h / h))
    return [(x + x0, y + y0, bw, bh) for x, y, bw, bh in found]


def even_out(tiles: list[Box]) -> list[Box]:
    """
    The tiles of one row of relics are all the same size and in line, but each is found a few pixels off (and now
    and then noticeably smaller). Give every tile the row's typical size and height, around its own middle, so the
    same relic always gets the same box wherever it shows (tracking compares what's inside).
    """
    if len(tiles) < 2:
        return tiles
    size = int(np.median([max(w, h) for _, _, w, h in tiles]))
    middle_y = int(np.median([y + h / 2 for _, y, _, h in tiles]))
    return [(round(x + w / 2 - size / 2), round(middle_y - size / 2), size, size) for x, _, w, _ in tiles]


def find_relics(image: np.ndarray, work_height: int = WORK_HEIGHT,
                min_size: float = MIN_SIZE, max_size: float = MAX_SIZE) -> list[Box]:
    """
    Boxes (x, y, w, h) in the image's pixels, top-to-bottom then left-to-right.
    The search runs on a copy work_height pixels tall and tries tile sizes from min_size to max_size of that height.
    """
    f = work_height / image.shape[0]
    small = cv2.resize(image, None, fx=f, fy=f, interpolation=cv2.INTER_AREA)
    edges = cv2.Canny(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), 20, 60)
    h, w = edges.shape
    horizontal, vertical = _straight_lines(edges, min_length=max(3, int(0.5 * min_size * h)))

    sums = _RunningSums(horizontal, vertical, pad=int(0.1 * max_size * h) + 2)

    candidates = []
    size = int(min_size * h)
    while size <= max_size * h:
        ys, xs, scores = _square_scores(sums, size, h - size, w - size)
        candidates += zip(scores.tolist(), xs.tolist(), ys.tolist(), [size] * len(xs))
        size = max(size + 1, int(size * SIZE_STEP))

    kept: list[tuple[int, int, int]] = []
    for _, x, y, s in sorted(candidates, reverse=True):
        if any(_overlaps((x, y, s), k) for k in kept):
            continue
        if _line_through_middle(horizontal, vertical, x, y, s) or not _has_art(edges, x, y, s):
            continue
        kept.append((x, y, s))

    boxes = [(round(x / f), round(y / f), round(s / f), round(s / f)) for x, y, s in kept]
    boxes.sort(key=lambda b: (b[1] // max(1, b[3] // 2), b[0]))
    return boxes


def _straight_lines(edges: np.ndarray, min_length: int) -> tuple[np.ndarray, np.ndarray]:
    """Float masks (0/1) of horizontal and vertical edge runs at least min_length pixels long (half the smallest tile)."""
    length = min_length
    thicken = np.ones((3, 3), np.uint8)
    horizontal = cv2.morphologyEx(edges, cv2.MORPH_OPEN, np.ones((1, length), np.uint8))
    vertical = cv2.morphologyEx(edges, cv2.MORPH_OPEN, np.ones((length, 1), np.uint8))
    return (cv2.dilate(horizontal, thicken).astype(np.float32) / 255,
            cv2.dilate(vertical, thicken).astype(np.float32) / 255)


class _RunningSums:
    """Line coverage of any horizontal/vertical run in O(1): running sums over zero-padded masks."""

    def __init__(self, horizontal: np.ndarray, vertical: np.ndarray, pad: int):
        self.pad = pad
        self.h = np.pad(np.pad(horizontal, pad).cumsum(axis=1, dtype=np.float32), ((0, 0), (1, 0)))
        self.v = np.pad(np.pad(vertical, pad).cumsum(axis=0, dtype=np.float32), ((1, 0), (0, 0)))

    def h_run(self, dy: int, dx: int, length: int, n: int, m: int) -> np.ndarray:
        """[y, x] = fraction of [x+dx, x+dx+length) on row y+dy covered by horizontal lines."""
        r, c = self.pad + dy, self.pad + dx
        return (self.h[r : r + n, c + length : c + length + m] - self.h[r : r + n, c : c + m]) / length

    def v_run(self, dy: int, dx: int, length: int, n: int, m: int) -> np.ndarray:
        """[y, x] = fraction of [y+dy, y+dy+length) on column x+dx covered by vertical lines."""
        r, c = self.pad + dy, self.pad + dx
        return (self.v[r + length : r + length + n, c : c + m] - self.v[r : r + n, c : c + m]) / length


def _square_scores(sums: _RunningSums, s: int, n: int, m: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Top-left corners (ys, xs) of squares of side s scoring >= MIN_SCORE, and their scores.

    score = border coverage - lines running on past the corners. Overshoot can only lower the
    score, so it's computed only where coverage alone passes.
    """
    H, V = sums.h_run, sums.v_run
    coverage = (H(0, 0, s, n, m) + H(s, 0, s, n, m) + V(0, 0, s, n, m) + V(0, s, s, n, m)) / 4
    ys, xs = np.nonzero(coverage >= MIN_SCORE)
    e = max(2, int(0.1 * s))  # how far past each corner to look for lines running on
    p = sums.pad

    def h_at(dy: int, dx: int) -> np.ndarray:
        r, c = ys + p + dy, xs + p + dx
        return (sums.h[r, c + e] - sums.h[r, c]) / e

    def v_at(dy: int, dx: int) -> np.ndarray:
        r, c = ys + p + dy, xs + p + dx
        return (sums.v[r + e, c] - sums.v[r, c]) / e

    overshoot = (h_at(0, -e) + h_at(0, s) + h_at(s, -e) + h_at(s, s)
                 + v_at(-e, 0) + v_at(s, 0) + v_at(-e, s) + v_at(s, s)) / 8
    scores = coverage[ys, xs] - overshoot
    ok = scores >= MIN_SCORE
    return ys[ok], xs[ok], scores[ok]


def _overlaps(a: tuple[int, int, int], b: tuple[int, int, int]) -> bool:
    (ax, ay, a_s), (bx, by, b_s) = a, b
    return abs(ax + a_s / 2 - bx - b_s / 2) < b_s / 2 and abs(ay + a_s / 2 - by - b_s / 2) < b_s / 2


def _line_through_middle(horizontal: np.ndarray, vertical: np.ndarray, x: int, y: int, s: int) -> bool:
    lo, hi, q1, q3 = int(0.1 * s), int(0.9 * s), s // 4, 3 * s // 4
    rows = horizontal[y + lo : y + hi, x + q1 : x + q3].mean(axis=1).max()
    cols = vertical[y + q1 : y + q3, x + lo : x + hi].mean(axis=0).max()
    return bool(max(rows, cols) > MAX_INNER_LINE)


def _has_art(edges: np.ndarray, x: int, y: int, s: int) -> bool:
    m = s // 5
    return bool((edges[y + m : y + s - m, x + m : x + s - m] > 0).mean() >= MIN_ART)


def find_selected(image: np.ndarray, boxes: list[Box]) -> int | None:
    """Index of the selected tile (the one with a glowing border), or None if none stands out.

    The selected tile's border band is much brighter than every other tile's (~2x on the samples).
    """
    if not boxes:
        return None
    brightness = border_brightness(image, boxes)
    order = sorted(range(len(boxes)), key=lambda i: brightness[i], reverse=True)
    best = order[0]
    runner_up = brightness[order[1]] if len(order) > 1 else 0.0
    if brightness[best] >= 40 and brightness[best] >= 1.6 * runner_up:
        return best
    return None


def border_brightness(image: np.ndarray, boxes: list[Box]) -> list[float]:
    """How bright each tile's border band is (0-255): the selected tile glows."""
    out: list[float] = []
    for x, y, w, h in boxes:
        t = max(2, w // 25)
        x0, y0 = max(0, x - t), max(0, y - t)
        region = cv2.cvtColor(image[y0:y + h + t, x0:x + w + t], cv2.COLOR_BGR2GRAY).astype(np.float32)
        inner = region[y + t - y0:y + h - t - y0, x + t - x0:x + w - t - x0]
        out.append(float((region.sum() - inner.sum()) / max(1, region.size - inner.size)))
    return out


# The ">" arrow right of the row shows there are more relics to scroll to. It's thin white strokes on the dark panel:
# in the strip just past the last tile (between ARROW_FROM and ARROW_TO of a tile's width), around the tiles' middle
# height, a few percent of the pixels are white (~3% on the samples), and none are without it.
ARROW_FROM, ARROW_TO = 0.05, 0.45
ARROW_WHITE = 150  # brightness (0-255) of the arrow's strokes...
ARROW_GREY = 60  # ...which are white or light grey: saturation below this
ARROW_PIXELS = 0.005  # part of the strip that must be white


def more_to_the_right(image: np.ndarray, tiles: list[Box]) -> bool:
    """Whether the row's ">" arrow shows past its last tile (there are more relics to the right)."""
    if not tiles:
        return False
    x, y, w, h = max(tiles, key=lambda t: t[0])
    x0, x1 = x + w + round(ARROW_FROM * w), min(image.shape[1], x + w + round(ARROW_TO * w))
    strip = image[y + h // 4:y + 3 * h // 4, x0:x1]
    if strip.size == 0:
        return False
    hsv = cv2.cvtColor(strip, cv2.COLOR_BGR2HSV)
    white = (hsv[:, :, 2] > ARROW_WHITE) & (hsv[:, :, 1] < ARROW_GREY)
    return float(white.mean()) > ARROW_PIXELS
