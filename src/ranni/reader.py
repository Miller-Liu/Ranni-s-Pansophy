"""
The live pipeline for one screen (for now Small Jar Bazaar), run on every frame while `ranni run` is on:

    cheap check -> find the relics in the relic area -> read the effects area (only when it changed) -> score
    -> remember the score on the selected relic -> recall scores for the other relics

Doing as little as possible on each frame:
  - If the cheap check fails, nothing else runs (~0.2 ms).
  - OCR (the slow part) only runs when the effects area changed and then stayed the same for one more frame: the same
    relic as last time reuses the last result, and a panel that is still animating isn't read half-drawn.
  - OCR reads only the effects area, enlarged a little so the text is a comfortable size for it.

Scores are remembered per relic (screen/tracking.py) and forgotten once the popup has been closed for a moment, since
the next popup is a new batch of relics.
"""

from __future__ import annotations

import time

import cv2
import numpy as np

from ranni.relics.builds import Scorer
from ranni.relics.manager import EffectManager
from ranni.scan import Scene, find_effects, score_text
from ranni.screen.check import FrameCheck
from ranni.screen.ocr import OcrEngine, OcrLine, read_text
from ranni.screen.regions import ScreenLayout, to_pixels
from ranni.screen.tiles import find_relics_in, find_selected
from ranni.screen.tracking import TileMemory

OCR_SCREEN_HEIGHT = 1620  # OCR reads the effects area enlarged as if the screen were this tall (1.5x at 1080p)
PANEL_THUMB = (48, 16)  # size of the effects area's thumbnail, used to tell whether it changed
PANEL_SAME = 2.5  # mean brightness difference (0-255) under which two thumbnails count as the same panel
FORGET_AFTER = 1.0  # seconds the popup must be gone before its scores are forgotten


class LiveReader:
    def __init__(self, layout: ScreenLayout, engine: OcrEngine | None, manager: EffectManager, scorer: Scorer | None):
        self.layout = layout
        self.check = FrameCheck(layout.frame)
        self.engine = engine
        self.manager = manager
        self.scorer = scorer
        self.memory = TileMemory()
        self.previous: np.ndarray | None = None  # the effects area's thumbnail on the last frame
        self.read: tuple[np.ndarray, Scene] | None = None  # the thumbnail of the panel last read, and what was read
        self.gone_since: float | None = None  # when the popup was last seen closing

    def look(self, image: np.ndarray) -> Scene | None:
        """Everything the overlay needs for this frame, or None while the screen isn't showing."""
        timings: dict[str, float] = {}
        t = time.perf_counter()

        def lap(step: str) -> None:
            nonlocal t
            now = time.perf_counter()
            timings[step] = (now - t) * 1000
            t = now

        detected = self.check.look(image).detected
        lap("check")
        if not detected:
            self._gone()
            return None
        self.gone_since = None

        tiles = find_relics_in(image, self.layout.relics)
        selected = find_selected(image, tiles)
        lap("relics")

        panel = self._panel_thumbnail(image)
        fresh, step = False, "reuse"
        if self.read is not None and _same(panel, self.read[0]):
            last = self.read[1]  # the same panel as last read: reuse it
        elif self.previous is not None and _same(panel, self.previous):
            last = self._read_panel(image)  # changed, and now settled: read it
            self.read = (panel, last)
            fresh, step = True, "read"
        else:
            last, step = None, "settle"  # still changing: wait for it to settle
        self.previous = panel
        lap(step)

        thumbs = self.memory.thumbnails(image, tiles)
        if fresh and last is not None and last.score is not None and selected is not None:
            self.memory.remember(thumbs, selected, score_text(last.score))
        labels = self.memory.recall(thumbs)
        lap("track")

        timings["total"] = sum(timings.values())
        h, w = image.shape[:2]
        effects, score, lines = (last.effects, last.score, last.lines) if last else ([], None, [])
        return Scene((w, h), tiles, selected, None, effects, score, labels, lines, timings,
                     panel=to_pixels(self.layout.effects, image))

    def _gone(self) -> None:
        now = time.monotonic()
        if self.gone_since is None:
            self.gone_since = now
        elif now - self.gone_since >= FORGET_AFTER:
            self.memory.forget()
            self.previous = self.read = None

    def _panel_thumbnail(self, image: np.ndarray) -> np.ndarray:
        x, y, w, h = to_pixels(self.layout.effects, image)
        gray = cv2.cvtColor(image[y:y + h, x:x + w], cv2.COLOR_BGR2GRAY)
        return cv2.resize(gray, PANEL_THUMB, interpolation=cv2.INTER_AREA).astype(np.float32)

    def _read_panel(self, image: np.ndarray) -> Scene:
        """OCR the effects area and score what it says. Only effects, score and lines of the result are used."""
        h, w = image.shape[:2]
        lines: list[OcrLine] = []
        if self.engine is not None:
            x0, y0, bw, bh = to_pixels(self.layout.effects, image)
            f = max(1.0, OCR_SCREEN_HEIGHT / h)
            part = image[y0:y0 + bh, x0:x0 + bw]
            if f > 1.0:
                part = cv2.resize(part, None, fx=f, fy=f, interpolation=cv2.INTER_CUBIC)
            lines = read_text(part, self.engine)
            for line in lines:  # back to screen pixels
                line.y = line.y / f + y0
                if line.box is not None:
                    x, y, lw, lh = line.box
                    line.box = (round(x / f) + x0, round(y / f) + y0, round(lw / f), round(lh / f))
        effects = find_effects(lines, self.manager)
        score = self.scorer.score([e.match for e in effects]) if self.scorer and effects else None
        return Scene((w, h), [], effects=effects, score=score, lines=lines)


def _same(a: np.ndarray, b: np.ndarray) -> bool:
    return a.shape == b.shape and float(np.abs(a - b).mean()) <= PANEL_SAME
