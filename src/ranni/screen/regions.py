"""
Where things are on a game screen, drawn by the user with `ranni setup` and saved in settings/layout.json.

Boxes are stored as fractions of the screen (0 to 1) instead of pixels, so a layout drawn at 1440p also works at
1080p or 4K (with the same shape of screen: a layout drawn at 16:9 doesn't fit a 16:10 screen). Each screen (for now
only "small_jar") has three boxes:
  - frame:   what the cheap check looks for (screen/check.py). Small Jar's is the popup's frame; Relic Rites and the end
             screen will get their own kind of check
  - relics:  where the relics appear (the same idea on every screen)
  - effects: where the selected relic's effect lines appear, the only part OCR reads (the same idea on every screen)
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from ranni.screen import Box

FractionBox = tuple[float, float, float, float]  # x, y, w, h as fractions of the screen's width and height


def to_pixels(box: FractionBox, image: np.ndarray) -> Box:
    """A fraction box as pixels in this image."""
    height, width = image.shape[:2]
    x, y, w, h = box
    return round(x * width), round(y * height), max(1, round(w * width)), max(1, round(h * height))


def to_fractions(box: Box, screen_size: tuple[int, int]) -> FractionBox:
    """A pixel box on a screen of this size (width, height) as fractions of it."""
    width, height = screen_size
    x, y, w, h = box
    return x / width, y / height, w / width, h / height


def crop(image: np.ndarray, box: FractionBox) -> np.ndarray:
    """The part of the image inside the box."""
    x, y, w, h = to_pixels(box, image)
    return image[y:y + h, x:x + w]


@dataclass
class ScreenLayout:
    frame: FractionBox
    relics: FractionBox
    effects: FractionBox

    def to_json(self) -> dict[str, Any]:
        return {"frame": list(self.frame), "relics": list(self.relics), "effects": list(self.effects)}

    @staticmethod
    def from_json(data: dict[str, Any]) -> ScreenLayout:
        def box(values: list[float]) -> FractionBox:
            x, y, w, h = values
            return x, y, w, h
        return ScreenLayout(box(data["frame"]), box(data["relics"]), box(data["effects"]))


class LayoutFile:
    """settings/layout.json: every screen's layout by name. A missing file is just no layouts yet."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        data = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}
        self.screens: dict[str, ScreenLayout] = {}
        for name, screen in data.items():
            try:
                self.screens[name] = ScreenLayout.from_json(screen)
            except (KeyError, ValueError, TypeError):
                print(f"note: the {name} layout in {self.path} is from an older version; run `ranni setup {name}` again")

    def save(self, name: str, layout: ScreenLayout) -> None:
        self.screens[name] = layout
        data = {screen_name: screen.to_json() for screen_name, screen in self.screens.items()}
        self.path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
