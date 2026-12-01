"""Remember which tile showed which score, so scores stay on tiles as you move around.

When a relic is selected and scored, Ranni remembers that tile by
  - what it looks like (a tiny thumbnail of its artwork), and
  - what its neighbours look like (the tiles just before and after it, in reading order).

On later scans, a tile gets the remembered score if it looks the same AND at least one of
its neighbours matches too. Neighbours make it work for identical-looking relics: scrolling
keeps neighbours together, and selling a relic only disturbs the tiles right next to it.
If two memories with different scores fit the same tile, it shows nothing rather than guess.

Memory lasts for this session only.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np

from ranni.screen import Box

THUMB = 12  # thumbnail size (px)
MAX_DIFF = 10.0  # mean brightness difference (0-255) for two thumbnails to count as the same


@dataclass
class _Memory:
    thumb: np.ndarray
    before: np.ndarray | None
    after: np.ndarray | None
    label: str


class TileMemory:
    def __init__(self) -> None:
        self.memories: list[_Memory] = []

    def forget(self) -> None:
        """Drop everything (a new batch of relics: what was remembered no longer applies)."""
        self.memories = []

    def thumbnails(self, image: np.ndarray, tiles: list[Box]) -> list[np.ndarray]:
        """A small brightness-normalized picture of the middle of each tile (skips the border glow)."""
        out = []
        for x, y, w, h in tiles:
            m = w // 4
            inner = cv2.cvtColor(image[y + m : y + h - m, x + m : x + w - m], cv2.COLOR_BGR2GRAY)
            t = cv2.resize(inner, (THUMB, THUMB), interpolation=cv2.INTER_AREA).astype(np.float32)
            out.append(t - t.mean())
        return out

    def remember(self, thumbs: list[np.ndarray], index: int, label: str) -> None:
        new = _Memory(thumbs[index], _at(thumbs, index - 1), _at(thumbs, index + 1), label)
        # Same tile seen again (same look, same neighbours): update instead of adding.
        self.memories = [m for m in self.memories
                         if not (_same(m.thumb, new.thumb) and _same(m.before, new.before) and _same(m.after, new.after))]
        self.memories.append(new)

    def recall(self, thumbs: list[np.ndarray]) -> dict[int, str]:
        """tile index -> remembered label, for tiles that confidently match a memory."""
        labels = {}
        for i, thumb in enumerate(thumbs):
            before, after = _at(thumbs, i - 1), _at(thumbs, i + 1)
            fits = [(_same(m.before, before) + _same(m.after, after), m.label)
                    for m in self.memories if _same(m.thumb, thumb)]
            fits = [(n, label) for n, label in fits if n >= 1]
            if not fits:
                continue
            best = max(n for n, _ in fits)
            candidates = {label for n, label in fits if n == best}
            if len(candidates) == 1:
                labels[i] = candidates.pop()
        return labels


def _at(items: list[np.ndarray], i: int) -> np.ndarray | None:
    return items[i] if 0 <= i < len(items) else None


def _same(a: np.ndarray | None, b: np.ndarray | None) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return float(np.abs(a - b).mean()) <= MAX_DIFF


# ---- Live mode: a memory of the whole row of relics ----

MIN_OVERLAP = 2  # visible tiles that must line up with the remembered row to know where we are (fewer if fewer show)
ART_BRIGHTNESS = 50  # pixels darker than this (0-255) are the tile's background, not the relic's art
HIST_BINS = [12, 4, 4]  # hue, saturation, brightness
ALIKE = 0.3  # fingerprints closer than this (0 to 2) are the same relic


def fingerprints(image: np.ndarray, tiles: list[Box]) -> list[np.ndarray]:
    """
    What each tile's relic looks like, in a way that survives the tile being found a few pixels off: how much of
    each colour its art has (a histogram of hue, saturation and brightness), not where. Relics differ mostly by
    colour (red, blue, green, yellow) and by how much art there is. Only the art counts: the tile's background is
    dark blue whether it's selected or not, and is left out.
    """
    out = []
    for x, y, w, h in tiles:
        m = w // 5  # inside the border and its glow
        hsv = cv2.cvtColor(image[y + m:y + h - m, x + m:x + w - m], cv2.COLOR_BGR2HSV)
        art = (hsv[:, :, 2] >= ART_BRIGHTNESS).astype(np.uint8)
        hist = cv2.calcHist([hsv], [0, 1, 2], art, HIST_BINS, [0, 180, 0, 256, 0, 256]).flatten()
        out.append(hist / max(1.0, float(hist.sum())))
    return out


def _alike(a: np.ndarray, b: np.ndarray) -> bool:
    """Whether two fingerprints are the same relic: how much of the colour differs, 0 (same) to 2 (nothing shared)."""
    return float(np.abs(a - b).sum()) <= ALIKE


@dataclass
class Relic:
    """One relic of the row, as remembered: what its icon looks like, and what was read from it (once it was)."""

    look: np.ndarray  # its fingerprint (see fingerprints)
    name: str = ""  # the relic's name, e.g. "Grand Luminous Scene"
    effects: list[str] = field(default_factory=list)  # its effects, as the game writes them
    label: str = ""  # its score as shown on its tile ("12", "X"); "" until it was read

    @property
    def read(self) -> bool:
        return bool(self.name or self.effects)


class RowMemory:
    """
    The row of relics in the Small Jar popup, left to right, as far as it has been seen, like a person keeps track:
    which relic is where, and what each one turned out to be.

    Each frame, place() lines the visible tiles up against the remembered row by their icons, in order: the visible
    icons must match a stretch of the row one after another, not just one by one, so two relics that look alike are
    told apart by their neighbours. Scrolling past the edge shifts the visible tiles by one; the rest still line up,
    and the new relic is added at that end. remember() then stores what was read on the remembered relic.
    Positions are places in this list: the leftmost relic seen so far is #0.
    """

    def __init__(self) -> None:
        self.relics: list[Relic] = []
        self.start = 0  # where the first visible tile was in the row on the last frame
        self.batch = 0  # counts the rows: goes up by one each time it starts over

    def forget(self) -> None:
        """A new batch of relics: drop everything."""
        self.relics, self.start = [], 0
        self.batch += 1

    def place(self, looks: list[np.ndarray]) -> list[int] | None:
        """
        Where each visible tile is in the remembered row, adding newly seen relics at either end. None if the visible
        tiles don't line up with the row (then nothing is changed).
        """
        k, n = len(looks), len(self.relics)
        if k == 0:
            return None
        if n == 0:
            self.relics = [Relic(t) for t in looks]
            self.start = 0
            return list(range(k))

        # Try every way the visible tiles could sit along the row (tile j at row place start + j), including hanging
        # off either end. A way counts only if every tile that overlaps the row looks like the relic there; the most
        # overlap wins, and on a tie the one closest to last frame's (it rarely jumps).
        best: tuple[tuple[int, int], int] | None = None
        for start in range(-(k - 1), n):
            pairs = [(j, start + j) for j in range(k) if 0 <= start + j < n]
            if len(pairs) < min(MIN_OVERLAP, k, n):
                continue
            if all(_alike(looks[j], self.relics[i].look) for j, i in pairs):
                rank = (len(pairs), -abs(start - self.start))
                if best is None or rank > best[0]:
                    best = (rank, start)
        if best is None:
            return None

        start = best[1]
        if start < 0:  # newly seen relics on the left
            self.relics = [Relic(looks[j]) for j in range(-start)] + self.relics
            start = 0
        for j in range(k):
            i = start + j
            if i >= len(self.relics):  # newly seen relics on the right
                self.relics.append(Relic(looks[j]))
            else:
                self.relics[i].look = looks[j]  # keep the latest look (lighting, small shifts)
        self.start = start
        return [start + j for j in range(k)]

    def remove(self, place: int) -> None:
        """The relic at this place is gone (sold): the ones to its right move one place left, like in the game."""
        if 0 <= place < len(self.relics):
            del self.relics[place]
            self.start = min(self.start, max(0, len(self.relics) - 1))

    def remember(self, place: int, name: str, effects: list[str], label: str) -> None:
        """What was read from the relic at this place in the row (a newer read replaces an older one)."""
        relic = self.relics[place]
        relic.name, relic.effects, relic.label = name, effects, label
