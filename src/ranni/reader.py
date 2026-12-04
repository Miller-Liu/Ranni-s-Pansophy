"""
The live pipeline for one screen (for now Small Jar Bazaar), run on every frame while `ranni run` is on:

    cheap check -> find the relics in the relic area -> read the effects area (only when it changed) -> score
    -> remember the score on the selected relic -> recall scores for the other relics

Doing as little as possible on each frame:
  - If the cheap check fails, nothing else runs (~0.2 ms).
  - OCR (the slow part) only runs when the effects area changed (or another relic got selected) and then stayed the
    same for one more frame: the same relic as last time reuses the last result, and a panel that is still animating
    isn't read half-drawn. "Changed" compares a small copy of the area pixel by pixel, so a different relic's text
    always counts, even though most of the area (the dark background) stays the same.
  - The effects area starts with the relic's name: "Deep ..." means a deep relic, whose effects are looked up in
    deep_effects.json only; any other relic's in effects.json only (scan.find_relic_effects).
  - OCR reads only the effects area, enlarged a little so the text is a comfortable size for it.

Scores are remembered per relic (screen/tracking.py). Each time the popup shows up again it's a new row of relics
(a new batch): everything is forgotten once the popup is gone for a moment, or once the visible relics haven't lined
up with the remembered row for RESTART_AFTER seconds (in case the popup was swapped without disappearing).
"""

from __future__ import annotations

import time

import cv2
import numpy as np

from ranni.relics.builds import Scorer
from ranni.relics.manager import EffectManager
from ranni.scan import Scene, find_relic_effects, score_text
from ranni.screen.check import FrameCheck
from ranni.screen.layout import has_bullet, join_rows, union
from ranni.screen.prep import cover_icons
from ranni.screen.ocr import OcrEngine, OcrLine, read_text
from ranni.screen.regions import ScreenLayout, to_pixels
from ranni.screen import Box
from ranni.screen.tiles import border_brightness, even_out, find_relics_in, find_selected, more_to_the_right
from ranni.screen.tracking import RowMemory, fingerprints

OCR_SCREEN_HEIGHT = 1620  # OCR reads the effects area enlarged as if the screen were this tall (1.5x at 1080p)
# To tell whether the effects area changed, a copy of it shrunk as if the screen were PANEL_SCREEN_HEIGHT tall (text
# still shows) is compared pixel by pixel: it changed if more than PANEL_CHANGED of its pixels moved by PANEL_PIXEL.
PANEL_SCREEN_HEIGHT = 360
PANEL_PIXEL = 24  # brightness 0-255
PANEL_CHANGED = 0.0003  # ~5 pixels of a 1080p effects area: one changed digit is more
FORGET_AFTER = 0.25  # seconds the popup must be gone before its row is forgotten (a new popup is a new row)
RESTART_AFTER = 2.0  # seconds the visible relics may not line up with the remembered row before starting a new one
REREAD_HEIGHT = 48  # a line read again on its own is enlarged so its letters are about this many pixels tall


class LiveReader:
    def __init__(self, layout: ScreenLayout, engine: OcrEngine | None, manager: EffectManager, scorer: Scorer | None):
        self.layout = layout
        self.check = FrameCheck(layout.frame)
        self.engine = engine
        self.manager = manager
        self.scorer = scorer
        self.row = RowMemory()  # the row of relics, and what each one turned out to be
        self.previous: np.ndarray | None = None  # the effects area's thumbnail on the last frame
        self.read: tuple[np.ndarray, Scene] | None = None  # the thumbnail of the panel last read, and what was read
        self.read_from: Box | None = None  # the selected tile when it was read
        self.read_at = 0.0  # when it was read (time.monotonic)
        self.stored: Scene | None = None  # the last read stored in the row memory
        self.selected: Box | None = None  # the last tile seen selected
        self.gone_since: float | None = None  # when the popup was last seen closing
        self.unplaced_since: float | None = None  # since when the visible relics don't line up with the row
        self.why = "first look"  # why the current row was started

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

        tiles = even_out(find_relics_in(image, self.layout.relics))
        selected = self._selected(image, tiles)
        lap("relics")

        panel = self._panel_thumbnail(image)
        tile = tiles[selected] if selected is not None else None
        step = "reuse"
        same_relic = tile is None or self.read_from is None or _same_tile(tile, self.read_from)
        if self.read is not None and _same(panel, self.read[0]) and same_relic:
            last = self.read[1]  # the same panel as last read: reuse it
        elif self.previous is not None and _same(panel, self.previous):
            last = self._read_panel(image)  # changed, and now settled: read it
            self.read, self.read_from, self.read_at = (panel, last), tile, time.monotonic()
            step = "read"
        else:
            last, step = None, "settle"  # still changing: wait for it to settle
        self.previous = panel
        lap(step)

        looks = fingerprints(image, tiles)
        places = self.row.place(looks)  # where each visible tile is in the remembered row
        if places is None and tiles:
            now = time.monotonic()
            if self.unplaced_since is None:
                self.unplaced_since = now
            elif now - self.unplaced_since >= RESTART_AFTER:  # a different row: start over with this one
                self.start_over(f"the {len(tiles)} relics on screen didn't match the {len(self.row.relics)} "
                                f"remembered for {RESTART_AFTER:g}s")
                places = self.row.place(looks)
        else:
            self.unplaced_since = None
        # Store a new read on the selected relic: on the frame it was read, or the first one after where the row lines
        # up (it may not for a frame or two, while the row moves after a relic was sold).
        if last is not None and last is not self.stored and selected is not None and places is not None:
            self.stored = last
            name = last.lines[0].text if last.lines else ""
            label = score_text(last.score) if last.score is not None else ""
            self.row.remember(places[selected], name, [e.match.official_text for e in last.effects], label)
        labels = {i: self.row.relics[p].label for i, p in enumerate(places or []) if self.row.relics[p].label}
        lap("track")

        timings["total"] = sum(timings.values())
        h, w = image.shape[:2]
        scene = Scene((w, h), tiles, selected, None, [], None, labels, [], timings,
                      panel=to_pixels(self.layout.effects, image), frame=to_pixels(self.layout.frame, image),
                      glow=border_brightness(image, tiles))
        scene.places = places or []
        scene.batch, scene.batch_why = self.row.batch, self.why
        scene.more_right = more_to_the_right(image, tiles)
        scene.memory = [(r.name, r.label, r.effects) for r in self.row.relics]
        if last is not None:  # what was read from the effects area
            scene.effects, scene.score, scene.lines, scene.deep = last.effects, last.score, last.lines, last.deep
            scene.bullets = last.bullets
            scene.read_at, scene.steady = self.read_at, step == "reuse"
        return scene

    def _selected(self, image: np.ndarray, tiles: list[Box]) -> int | None:
        """
        The highlighted tile. The game's highlight can fade or pulse so that no tile clearly stands out for a moment;
        then the tile where the last one was stays selected, until another one clearly lights up.
        """
        selected = find_selected(image, tiles)
        if selected is None and self.selected is not None:
            near = [i for i, tile in enumerate(tiles) if _same_tile(tile, self.selected)]
            selected = near[0] if near else None
        if selected is not None:
            self.selected = tiles[selected]
        return selected

    def _gone(self) -> None:
        now = time.monotonic()
        if self.gone_since is None:
            self.gone_since = now
        elif now - self.gone_since >= FORGET_AFTER and (self.row.relics or self.read is not None):
            self.start_over(f"the popup was out of sight for {FORGET_AFTER:g}s")

    def start_over(self, why: str = "asked to start over") -> None:
        """A new row of relics: forget the old one, and what was read from it."""
        self.why = why
        self.row.forget()
        self.previous = self.read = self.read_from = self.selected = self.stored = None
        self.unplaced_since = None

    def _panel_thumbnail(self, image: np.ndarray) -> np.ndarray:
        x, y, w, h = to_pixels(self.layout.effects, image)
        gray = cv2.cvtColor(image[y:y + h, x:x + w], cv2.COLOR_BGR2GRAY)
        f = min(1.0, PANEL_SCREEN_HEIGHT / image.shape[0])
        return cv2.resize(gray, None, fx=f, fy=f, interpolation=cv2.INTER_AREA).astype(np.int16)

    def _read_panel(self, image: np.ndarray) -> Scene:
        """OCR the effects area and score what it says. Only effects, score and lines of the result are used."""
        h, w = image.shape[:2]
        lines = self._ocr(image)
        bullets = [line.box is not None and has_bullet(image, line.box) for line in lines]
        effects, deep = find_relic_effects(lines, self.manager, bullets)
        for i, line in enumerate(lines):  # a line that matched nothing (not the name): read it again on its own
            if i == 0 or line.box is None or any(i in e.lines for e in effects):
                continue
            tries = self._reread(image, line.box, line.text)
            fixed = None
            for text, box in tries:
                if not text or text == line.text:
                    continue
                retry = lines[:i] + [OcrLine(text, line.y, union(line.box, box))] + lines[i + 1:]
                for marks in (bullets, bullets[:i] + [True] + bullets[i + 1:]):  # as read, or as starting an effect
                    found, found_deep = find_relic_effects(retry, self.manager, marks)
                    if len(found) > len(effects):  # only if it now matches; a worse read changes nothing
                        lines, bullets, effects, deep, fixed = retry, marks, found, found_deep, text
                        break
                if fixed:
                    break
            print(f"read again: line {i + 1} {line.text!r} -> tries {[text for text, _ in tries]} -> "
                  f"{repr(fixed) if fixed else 'still no effect'}", flush=True)
        score = self.scorer.score([e.match for e in effects]) if self.scorer and effects else None
        return Scene((w, h), [], effects=effects, score=score, lines=lines, deep=deep if lines else None,
                     bullets=bullets)

    def _ocr(self, image: np.ndarray) -> list[OcrLine]:
        """
        The lines of text in the effects area, in screen pixels, pieces of one row joined (screen/layout.py).
        OCR reads it in grey, with the effects' icons covered (screen/prep.py), enlarged a little.
        """
        if self.engine is None:
            return []
        h = image.shape[0]
        x0, y0, bw, bh = to_pixels(self.layout.effects, image)
        part = image[y0:y0 + bh, x0:x0 + bw]
        prepared = cover_icons(part, h)
        f = max(1.0, OCR_SCREEN_HEIGHT / h)
        if f > 1.0:
            prepared = cv2.resize(prepared, None, fx=f, fy=f, interpolation=cv2.INTER_CUBIC)
        lines = read_text(prepared, self.engine)
        for line in lines:  # back to screen pixels
            line.y = line.y / f + y0
            if line.box is not None:
                x, y, lw, lh = line.box
                line.box = (round(x / f) + x0, round(y / f) + y0, round(lw / f), round(lh / f))
        return join_rows(lines)

    def _reread(self, image: np.ndarray, box: Box, text: str) -> list[tuple[str, Box | None]]:
        """
        Read one line again, on its own and enlarged more, a few ways; returns what each way read, and where on screen.
        Windows OCR sometimes leaves out a short word at the end of a line, like the "+2" of "Mind +2". Only done for a
        line that matched nothing, so it's rare. The ways, from the line's first letter to the effects area's right edge:
          1. dark letters on white (black and white only), which Windows OCR reads best;
          2. the plain grey line;
          3. the line as first read, plus only the part right of it (where a dropped "+2" is), read alone.
        """
        if self.engine is None:
            return []
        ex, _, ew, _ = to_pixels(self.layout.effects, image)
        x, y, w, h = box
        margin = max(2, h // 3)
        top, bottom = max(0, y - margin), y + h + margin
        line = _Strip.cut(image, max(0, x - margin), ex + ew, top, bottom, h)
        if line is None:
            return []
        tries = [self._read_strip(line, dark_on_white=True), self._read_strip(line)]
        tail = _Strip.cut(image, x + w, ex + ew, top, bottom, h)
        if tail is not None:
            rest, where = self._read_strip(tail, dark_on_white=True)
            tries.append((f"{text} {rest}", where) if rest else ("", None))
        return tries

    def _read_strip(self, strip: _Strip, dark_on_white: bool = False) -> tuple[str, Box | None]:
        """What OCR reads in a strip, left to right, and the box around it in screen pixels."""
        assert self.engine is not None
        gray = strip.gray
        if dark_on_white:
            gray = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)[1]
        lines = read_text(gray, self.engine)
        lines.sort(key=lambda line: line.box[0] if line.box else 0)
        box = None
        for line in lines:
            box = union(box, strip.to_screen(line.box))
        return " ".join(line.text for line in lines).strip(), box


class _Strip:
    """A part of the screen in grey, enlarged so letters are about REREAD_HEIGHT tall, with empty panel around."""

    def __init__(self, gray: np.ndarray, left: int, top: int, f: float):
        self.gray, self.left, self.top, self.f = gray, left, top, f

    @classmethod
    def cut(cls, image: np.ndarray, left: int, right: int, top: int, bottom: int, h: int) -> _Strip | None:
        if right - left < 2 or bottom - top < 2:
            return None
        gray = cv2.cvtColor(image[top:bottom, left:right], cv2.COLOR_BGR2GRAY)
        f = max(2.0, REREAD_HEIGHT / max(1, h))
        gray = cv2.resize(gray, None, fx=f, fy=f, interpolation=cv2.INTER_CUBIC)
        pad = REREAD_HEIGHT  # OCR reads text best with room around it
        gray = cv2.copyMakeBorder(gray, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=int(np.median(gray)))
        return cls(gray, left - round(pad / f), top - round(pad / f), f)

    def to_screen(self, box: Box | None) -> Box | None:
        """A box in the strip's pixels -> screen pixels."""
        if box is None:
            return None
        x, y, w, h = box
        return (round(x / self.f) + self.left, round(y / self.f) + self.top, round(w / self.f), round(h / self.f))

def _same(a: np.ndarray, b: np.ndarray) -> bool:
    """Whether two thumbnails of the effects area show the same thing."""
    return a.shape == b.shape and float((np.abs(a - b) > PANEL_PIXEL).mean()) <= PANEL_CHANGED


def _same_tile(a: Box | None, b: Box | None) -> bool:
    """Whether two boxes are the same tile (found again a few pixels off), or both None."""
    if a is None or b is None:
        return a is None and b is None
    return abs((a[0] + a[2] / 2) - (b[0] + b[2] / 2)) < a[2] / 2 and abs((a[1] + a[3] / 2) - (b[1] + b[3] / 2)) < a[3] / 2
