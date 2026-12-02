"""
Reading the shop's quantity box (full auto, buyer.py): is it open, which number does it show, and is OK the button
that's highlighted (so F buys instead of cancelling)?

There's no saved layout for it: the middle of the screen is read with OCR, and the box is found by its "OK" button.
Buttons are looked at word by word: Windows OCR joins words on the same row into one line ("OK Cancel").
  - quantity: the numbers on the lines above OK (the box's other numbers, like the price, are there too; what matters
    is whether the wanted amount is among them, see Dialog.shows).
  - highlighted: the highlighted button is drawn brighter. The area around OK's text is compared with the area around
    the other buttons on its row: OK must be at least HOVER_RATIO brighter than each. If OK is alone on its row,
    it's the only button, so it's the highlighted one. Too close to tell: None (and the buyer stops).
UNTESTED against the game: the numbers in Dialog.detail are printed so the thresholds can be tuned.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import cv2
import numpy as np

from ranni.screen import Box
from ranni.screen.ocr import OcrEngine, OcrWord, read_text

AREA = (0.2, 0.15, 0.6, 0.7)  # the part of the screen read: x, y, w, h as fractions (the box is in the middle)
OK = re.compile(r"^\W*[o0]k\W*$", re.IGNORECASE)  # OCR sometimes reads the O as a zero
BUTTON_MAX_CHARS = 12  # longer words on OK's row aren't buttons
HOVER_RATIO = 1.15


@dataclass
class Dialog:
    open: bool  # an OK button was found
    numbers: list[int] = field(default_factory=list)  # every number on the lines above OK
    highlighted: bool | None = None  # OK is the highlighted button; None: can't tell
    detail: str = ""  # what was read, for the console

    def shows(self, amount: int) -> bool:
        return amount in self.numbers


def read_dialog(frame: np.ndarray, engine: OcrEngine) -> Dialog:
    height, width = frame.shape[:2]
    x0, y0 = int(AREA[0] * width), int(AREA[1] * height)
    gray = cv2.cvtColor(frame[y0:y0 + int(AREA[3] * height), x0:x0 + int(AREA[2] * width)], cv2.COLOR_BGR2GRAY)
    lines = [line for line in read_text(gray, engine) if line.box is not None]
    texts = " | ".join(line.text for line in lines)
    words = [word for line in lines for word in line.word_list()]
    ok = next((word for word in words if OK.match(word.text)), None)
    if ok is None:
        return Dialog(False, detail=f"no OK button; read: {texts}")

    top = ok.box[1]
    numbers = [n for line in lines if line.box is not None and line.box[1] + line.box[3] <= top
               for n in _numbers(line.text)]
    others = [word for word in words if word is not ok and _same_row(word, ok) and _button_like(word.text)]
    ok_light = _brightness(gray, ok.box)
    lights = {word.text: _brightness(gray, word.box) for word in others}
    if not lights:
        highlighted: bool | None = True
    elif all(ok_light >= HOVER_RATIO * light for light in lights.values()):
        highlighted = True
    elif any(light >= HOVER_RATIO * ok_light for light in lights.values()):
        highlighted = False
    else:
        highlighted = None
    buttons = ", ".join(f"{text} {light:.0f}" for text, light in lights.items())
    detail = f"numbers {numbers}; brightness OK {ok_light:.0f}" + (f" vs {buttons}" if buttons else "") + \
             f"; read: {texts}"
    return Dialog(True, numbers, highlighted, detail)


def _numbers(text: str) -> list[int]:
    """The numbers in a line; "1,500" (or "1.500") is one number, not 1 and 500."""
    return [int(re.sub(r"[,.]", "", n)) for n in re.findall(r"\d+(?:[,.]\d{3})*", text)]


def _same_row(word: OcrWord, ok: OcrWord) -> bool:
    center = word.box[1] + word.box[3] / 2
    return abs(center - (ok.box[1] + ok.box[3] / 2)) <= ok.box[3] * 0.6


def _button_like(text: str) -> bool:
    """A button's label (Cancel, Back...): a short word with at least 2 letters, not a stray symbol or digit."""
    return len(text) <= BUTTON_MAX_CHARS and sum(c.isalpha() for c in text) >= 2


def _brightness(gray: np.ndarray, box: Box) -> float:
    """How bright the area around a button's text is (its background: where a highlight shows)."""
    x, y, w, h = box
    pad_x, pad_y = int(h * 1.5), int(h * 0.6)
    area = gray[max(0, y - pad_y):y + h + pad_y, max(0, x - pad_x):x + w + pad_x]
    return float(area.mean()) if area.size else 0.0
