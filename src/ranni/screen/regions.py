"""
Where things are on a game screen, drawn by the user with `ranni setup` and saved in settings/layout.json.

Boxes are stored as fractions of the screen (0 to 1) instead of pixels, so a layout drawn at 1440p also works at
1080p or 4K. Each screen (for now only "small_jar") has:
  - effects:   the box around the relic's effect lines (the only part OCR reads)
  - landmarks: a few boxes around parts of that screen that never change (its title, a frame), each with a tiny
               grayscale picture of what's there; comparing those tells whether that screen is showing
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from ranni.screen import Box

FractionBox = tuple[float, float, float, float]  # x, y, w, h as fractions of the screen's width and height
THUMBNAIL_SIZE = 16  # a landmark's picture is 16 x 16 grayscale pixels


def to_pixels(box: FractionBox, image: np.ndarray) -> Box:
    """A fraction box as pixels in this image."""
    height, width = image.shape[:2]
    x, y, w, h = box
    return round(x * width), round(y * height), max(1, round(w * width)), max(1, round(h * height))


def to_fractions(box: Box, image: np.ndarray) -> FractionBox:
    """A pixel box in this image as fractions of its size."""
    height, width = image.shape[:2]
    x, y, w, h = box
    return x / width, y / height, w / width, h / height


def crop(image: np.ndarray, box: FractionBox) -> np.ndarray:
    """The part of the image inside the box."""
    x, y, w, h = to_pixels(box, image)
    return image[y:y + h, x:x + w]


def thumbnail(image: np.ndarray, box: FractionBox) -> np.ndarray:
    """A tiny grayscale picture of what's inside the box, for quick comparisons."""
    part = crop(image, box)
    gray = cv2.cvtColor(part, cv2.COLOR_BGR2GRAY) if part.ndim == 3 else part
    return cv2.resize(gray, (THUMBNAIL_SIZE, THUMBNAIL_SIZE), interpolation=cv2.INTER_AREA)


@dataclass
class Landmark:
    box: FractionBox
    picture: np.ndarray  # thumbnail() of the box when it was drawn


@dataclass
class ScreenLayout:
    effects: FractionBox
    landmarks: list[Landmark]

    def to_json(self) -> dict[str, Any]:
        return {"effects": list(self.effects),
                "landmarks": [{"box": list(l.box), "picture": l.picture.tolist()} for l in self.landmarks]}

    @staticmethod
    def from_json(data: dict[str, Any]) -> ScreenLayout:
        def box(values: list[float]) -> FractionBox:
            x, y, w, h = values
            return x, y, w, h
        landmarks = [Landmark(box(l["box"]), np.array(l["picture"], dtype=np.uint8)) for l in data["landmarks"]]
        return ScreenLayout(box(data["effects"]), landmarks)


class LayoutFile:
    """settings/layout.json: every screen's layout by name. A missing file is just no layouts yet."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        data = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}
        self.screens = {name: ScreenLayout.from_json(screen) for name, screen in data.items()}

    def save(self, name: str, layout: ScreenLayout) -> None:
        self.screens[name] = layout
        data = {screen_name: screen.to_json() for screen_name, screen in self.screens.items()}
        self.path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
