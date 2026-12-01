"""
The cheap check that runs before anything else: is the Small Jar Bazaar popup on screen?

Small Jar only: Relic Rites and the end screen look different and will get their own checks.

The popup has a plain rectangular frame that is always in the same place. `ranni setup` saves that frame's box (snapped
onto the real edges), and the check looks for a straight line along each of its four sides, in a thin band a few pixels
wide. All four sides must have one. That takes about a millisecond, so it can run on every frame, and only when it
passes does Ranni look at the relic and effects areas.

How one side is checked (on a strip along it, the middle 80% of its length; the corners have ornaments):
  - brightness jumps across the side: a thin line makes a strong jump in the same row all along it
  - the row where the most of the length jumps is the line; at least MIN_COVERAGE of the length must jump there
  - the other rows of the strip must be mostly calm, otherwise it's texture or noise, not a line
"""

from __future__ import annotations

import time
from dataclasses import dataclass

import cv2
import numpy as np

from ranni.screen import Box
from ranni.screen.regions import FractionBox, to_pixels

JUMP = 20  # brightness difference (0-255) between neighbouring pixels that counts as an edge
MIN_COVERAGE = 0.6  # how much of a side must be a line
MAX_NOISE = 0.3  # how much of the rest of the strip may also jump
REACH = 0.004  # how far from the saved position a side may be found at check time, as a part of the screen height
SNAP_REACH = 0.02  # how far setup looks for the real edge around where it was drawn
SIDES = ("top", "bottom", "left", "right")


@dataclass
class SideFound:
    position: int  # the row (top/bottom) or column (left/right) of the line, in screen pixels
    coverage: float  # how much of the side is a line there, 0 to 1
    noise: float  # how much of the rest of the strip jumps too, 0 to 1

    @property
    def ok(self) -> bool:
        return self.coverage >= MIN_COVERAGE and self.noise <= MAX_NOISE


def find_side(image: np.ndarray, box: Box, side: str, reach: int) -> SideFound:
    """The strongest straight line within `reach` pixels of one side of the box."""
    x, y, w, h = box
    if side in ("top", "bottom"):
        at = y if side == "top" else y + h
        start = max(0, at - reach)
        strip = image[start:at + reach + 1, x + w // 10:x + w - w // 10]
    else:
        at = x if side == "left" else x + w
        start = max(0, at - reach)
        strip = image[y + h // 10:y + h - h // 10, start:at + reach + 1].transpose(1, 0, 2)  # turned so rows run along it
    if strip.shape[0] < 2 or strip.shape[1] == 0:
        return SideFound(at, 0.0, 1.0)

    gray = cv2.cvtColor(np.ascontiguousarray(strip), cv2.COLOR_BGR2GRAY).astype(np.int16)
    jumps = np.abs(np.diff(gray, axis=0)) > JUMP  # between each row and the next
    coverage = jumps.mean(axis=1)  # per row: how much of the side jumps there
    best = int(coverage.argmax())
    # A line 1-2 px thick jumps on both of its edges, so the rows right next to the best one don't count as noise.
    rest = np.delete(coverage, range(max(0, best - 2), min(len(coverage), best + 3)))
    noise = float(rest.mean()) if len(rest) else 0.0
    return SideFound(start + best + 1, float(coverage[best]), noise)


def snap(image: np.ndarray, box: Box) -> tuple[Box, dict[str, SideFound]]:
    """Move each side of a hand-drawn box onto the real edge near it. Returns the snapped box and what each side found."""
    reach = max(3, round(SNAP_REACH * image.shape[0]))
    found = {side: find_side(image, box, side, reach) for side in SIDES}
    x, y, w, h = box
    left = found["left"].position if found["left"].ok else x
    top = found["top"].position if found["top"].ok else y
    right = found["right"].position if found["right"].ok else x + w
    bottom = found["bottom"].position if found["bottom"].ok else y + h
    return (left, top, right - left, bottom - top), found


@dataclass
class CheckResult:
    detected: bool
    sides: dict[str, SideFound]
    ms: float  # how long the check took


class FrameCheck:
    """Is a screen showing? Yes when its frame (a box saved by `ranni setup`) has a line on all four sides."""

    def __init__(self, frame: FractionBox):
        self.frame = frame

    def look(self, image: np.ndarray) -> CheckResult:
        start = time.perf_counter()
        box = to_pixels(self.frame, image)
        reach = max(2, round(REACH * image.shape[0]))
        sides = {side: find_side(image, box, side, reach) for side in SIDES}
        detected = all(found.ok for found in sides.values())
        return CheckResult(detected, sides, (time.perf_counter() - start) * 1000)
