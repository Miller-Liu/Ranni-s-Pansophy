"""
The cheap check that runs before OCR: is the Small Jar popup showing, and which relic is selected?

It looks only inside the relic box from layout.json, for squares about as tall as the box. If at least two are there,
the popup is open; otherwise Ranni skips OCR and everything after it. It takes a few milliseconds (the full-screen
search for tiles took ~450 ms).
"""

from __future__ import annotations

import time
from dataclasses import dataclass

import numpy as np

from ranni.screen import Box
from ranni.screen.regions import ScreenLayout, to_pixels
from ranni.screen.tiles import find_relics_in, find_selected

MIN_TILES = 2  # one square alone could be anything; a row of them is the popup


@dataclass
class CheckResult:
    tiles: list[Box]  # the relic squares found in the relic box, left to right, in screen pixels
    selected: int | None  # which of them is highlighted, if one clearly is
    ms: float  # how long the check took

    @property
    def detected(self) -> bool:
        return len(self.tiles) >= MIN_TILES


class ScreenCheck:
    def __init__(self, layout: ScreenLayout):
        self.layout = layout

    def look(self, image: np.ndarray) -> CheckResult:
        start = time.perf_counter()
        tiles = find_relics_in(image, self.layout.relics)
        selected = self._selected(image, tiles) if len(tiles) >= MIN_TILES else None
        return CheckResult(tiles, selected, (time.perf_counter() - start) * 1000)

    def _selected(self, image: np.ndarray, tiles: list[Box]) -> int | None:
        """The highlighted tile, looking only at the relic strip (a little bigger, for the glow around the border)."""
        x, y, w, h = to_pixels(self.layout.relics, image)
        margin = h // 10
        x0, y0 = max(0, x - margin), max(0, y - margin)
        strip = image[y0:y + h + margin, x0:x + w + margin]
        return find_selected(strip, [(tx - x0, ty - y0, tw, th) for tx, ty, tw, th in tiles])
