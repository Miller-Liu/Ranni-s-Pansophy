"""
The Qt overlay (`--ui qt`): a see-through, click-through window over the whole screen, with smooth drawing and
animations. Windows for real use; on other systems it can still draw onto an image (render()) to preview the look.

UNTESTED on Windows: written on macOS.

Two parts:
  - Stage: keeps the elements on screen (overlay/view.py) and animates them by id. A new id fades in while rising a
    few pixels into place, a missing id fades out, a moved one glides, and a chip whose text changed refreshes with a
    quick half fade. It knows nothing about windows, so it can also draw onto an image.
  - QtOverlay: the window. Each pixel can be partly see-through (soft shadows, translucent plates), unlike Tk.

Cost: nothing is redrawn while nothing changes. While something animates, a timer redraws ~60 times a second, and
only the parts of the screen that changed.

Screen scaling: Qt measures in "logical" pixels (at 150% Windows scaling, 1 logical pixel = 1.5 real ones), but
everything Ranni knows is in real pixels, so painting is scaled by 1 / devicePixelRatio to draw in real pixels.
"""

from __future__ import annotations

import sys
import time
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QGuiApplication, QImage, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import QApplication, QWidget

from ranni.overlay.card import CardLayout, layout_card
from ranni.overlay.view import GOLD, MUTED, Card, Chip, Element, Outline

APPEAR = 0.18  # seconds to fade in
LEAVE = 0.16  # seconds to fade out
GLIDE = 0.14  # seconds to glide to a new place
FRAME_MS = 16  # redraw interval while animating (~60 per second)
MIN_MOVE = 4  # px: smaller moves (detection jitter) jump instead of gliding
RISE = 0.35  # a chip rises this much of its text height while fading in
SERIF = ["Palatino Linotype", "Book Antiqua", "Georgia", "Times New Roman"]  # the first one installed is used
PLATE = QColor(14, 16, 22, 215)  # the chips' dark plate
CARD = QColor(14, 16, 22, 240)  # the cards' plate: more solid, as the game's own text may be under it
SHADOW = QColor(0, 0, 0, 80)

Geometry = tuple[float, ...]  # a chip's (x, y) or an outline's (x, y, w, h)


def _ease(t: float) -> float:
    """0..1 -> 0..1, fast at first, gentle at the end."""
    t = min(1.0, max(0.0, t))
    return 1 - (1 - t) ** 3


def _since(opacity: float) -> float:
    """How far into the fade-in an item at this opacity is (the inverse of _ease), so fades can resume midway."""
    return 1 - (1 - min(1.0, max(0.0, opacity))) ** (1 / 3)


def _geometry(element: Element) -> Geometry:
    return tuple(float(v) for v in element.box) if isinstance(element, Outline) else (element.x, element.y)


@dataclass
class _Item:
    """One element on stage, with its animation state."""

    element: Element
    born: float  # when it started fading in
    leaving: float | None = None  # when it started fading out
    glide_from: Geometry | None = None
    glide_at: float = 0.0

    def geometry(self, now: float) -> Geometry:
        target = _geometry(self.element)
        if self.glide_from is None:
            return target
        t = _ease((now - self.glide_at) / GLIDE)
        if t >= 1:
            self.glide_from = None
            return target
        return tuple(a + (b - a) * t for a, b in zip(self.glide_from, target))

    def appeared(self, now: float) -> float:
        """0 just born, 1 fully faded in."""
        return _ease((now - self.born) / APPEAR)

    def opacity(self, now: float) -> float:
        o = self.appeared(now)
        if self.leaving is not None:
            o *= 1 - _ease((now - self.leaving) / LEAVE)
        return o

    def busy(self, now: float) -> bool:
        return now - self.born < APPEAR or self.leaving is not None or self.glide_from is not None


@dataclass(frozen=True)
class _ChipLayout:
    width: float
    height: float
    text_at: QPointF  # baseline start of the main text, from the chip's top-left
    note_at: QPointF  # same for the note


class Stage:
    def __init__(self) -> None:
        self.items: dict[str, _Item] = {}
        self._layouts: dict[tuple[str, str, int, float], _ChipLayout] = {}
        self._cards: dict[Card, CardLayout] = {}

    # ---- changing what is shown ----

    def set(self, elements: list[Element], now: float) -> list[QRectF]:
        """Show exactly these elements from now on. Returns the areas (real pixels) that need redrawing."""
        dirty: list[QRectF] = []
        wanted = {e.id: e for e in elements}
        for id_, item in self.items.items():
            if id_ not in wanted and item.leaving is None:
                item.leaving = now
                dirty.append(self.bounds(item, now))
        for element in elements:
            item = self.items.get(element.id)
            if item is None:
                item = self.items[element.id] = _Item(element, now)
                dirty.append(self.bounds(item, now))
                continue
            if item.element == element and item.leaving is None:
                continue
            dirty.append(self.bounds(item, now))
            old = item.element
            if item.leaving is not None:  # back before it finished fading out: fade in again from where it was
                item.born = now - _since(item.opacity(now)) * APPEAR
                item.leaving = None
            if type(old) is type(element) and _distance(_geometry(old), _geometry(element)) >= MIN_MOVE:
                item.glide_from, item.glide_at = item.geometry(now), now
            elif item.glide_from is not None and type(old) is not type(element):
                item.glide_from = None
            if (isinstance(old, Chip) and isinstance(element, Chip) and not element.quiet
                    and (old.text, old.note) != (element.text, element.note)):
                item.born = now - _since(0.4) * APPEAR  # new text: a quick refresh from 40%
            item.element = element
            dirty.append(self.bounds(item, now))
        return dirty

    def advance(self, now: float) -> list[QRectF]:
        """One animation step: the areas to redraw, and drop items that finished fading out."""
        dirty = [self.bounds(item, now) for item in self.items.values() if item.busy(now)]
        for id_ in [id_ for id_, item in self.items.items()
                    if item.leaving is not None and now - item.leaving >= LEAVE]:
            del self.items[id_]
        return dirty

    def busy(self, now: float) -> bool:
        return any(item.busy(now) for item in self.items.values())

    # ---- drawing ----

    def paint(self, painter: QPainter, now: float) -> None:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        items = list(self.items.values())
        for item in [i for i in items if isinstance(i.element, Outline)] + [i for i in items if not isinstance(i.element, Outline)]:
            opacity = item.opacity(now)
            if opacity <= 0.01:
                continue
            element = item.element
            if isinstance(element, Outline):
                self._paint_outline(painter, element, item.geometry(now), opacity)
            elif isinstance(element, Card):
                x, y = item.geometry(now)
                self._paint_card(painter, element, x, y, opacity)
            else:
                x, y = item.geometry(now)
                rise = (1 - item.appeared(now)) * RISE * element.size
                self._paint_chip(painter, element, x, y + rise, opacity)

    def bounds(self, item: _Item, now: float) -> QRectF:
        """Everything the item may cover while it animates (start and end of a glide, the rise, glow, shadow)."""
        element = item.element
        spots = [_geometry(element)] + ([item.glide_from] if item.glide_from is not None else [])
        rects: list[QRectF] = []
        for spot in spots:
            if isinstance(element, Chip):
                rect = self._chip_rect(element, spot[0], spot[1])
                rect = rect.adjusted(-4, -4, 4, RISE * element.size + 6)
            elif isinstance(element, Card):
                layout = self._card(element)
                rect = QRectF(spot[0] - 4, spot[1] - 4, layout.width + 8, layout.height + 10)
            else:
                x, y, w, h = spot
                m = element.width + 10
                rect = QRectF(x - m, y - m, w + 2 * m, h + 2 * m)
            rects.append(rect)
        out = rects[0]
        for rect in rects[1:]:
            out = out.united(rect)
        return out

    def _paint_outline(self, painter: QPainter, outline: Outline, geometry: Geometry, opacity: float) -> None:
        x, y, w, h = geometry
        rect = QRectF(x, y, w, h)
        radius = min(6.0, max(2.0, min(w, h) * 0.03))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if outline.glow:  # wide, faint strokes under the line make a soft glow
            for spread, alpha in ((8, 14), (5, 30), (3, 60)):
                painter.setPen(QPen(_color(outline.color, alpha * opacity), outline.width + 2 * spread))
                painter.drawRoundedRect(rect, radius, radius)
        pen = QPen(_color(outline.color, 255 * opacity), outline.width)
        if outline.dashed:
            pen.setDashPattern([4, 3])
        painter.setPen(pen)
        painter.drawRoundedRect(rect, radius, radius)

    def _paint_chip(self, painter: QPainter, chip: Chip, x: float, y: float, opacity: float) -> None:
        layout = self._layout(chip)
        rect = self._chip_rect(chip, x, y)
        if chip.plate:
            radius = chip.size * 0.32
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(_color(SHADOW, SHADOW.alpha() * opacity))
            painter.drawRoundedRect(rect.translated(0, chip.size * 0.08).adjusted(-1, -1, 1, 1), radius, radius)
            painter.setBrush(_color(PLATE, PLATE.alpha() * opacity))
            if chip.border:
                painter.setPen(QPen(_color(GOLD, 150 * opacity), max(1.0, chip.size / 16)))
            painter.drawRoundedRect(rect, radius, radius)

        painter.setFont(_font(chip.size, bold=True))
        at = rect.topLeft() + layout.text_at
        if not chip.plate:  # a soft shadow keeps bare text readable on bright scenes
            painter.setPen(_color("#000000", 190 * opacity))
            painter.drawText(at + QPointF(1, 1), chip.text)
        painter.setPen(_color(chip.color, 255 * opacity))
        painter.drawText(at, chip.text)
        if chip.note:
            painter.setFont(_font(_note_size(chip), bold=False))
            painter.setPen(_color(MUTED, 255 * opacity))
            painter.drawText(rect.topLeft() + layout.note_at, chip.note)

    def _paint_card(self, painter: QPainter, card: Card, x: float, y: float, opacity: float) -> None:
        layout = self._card(card)
        rect = QRectF(x, y, layout.width, layout.height)
        radius = 10.0
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(_color(SHADOW, SHADOW.alpha() * opacity))
        painter.drawRoundedRect(rect.translated(0, 2).adjusted(-1, -1, 1, 1), radius, radius)
        painter.setBrush(_color(CARD, CARD.alpha() * opacity))
        painter.setPen(QPen(_color(GOLD, 70 * opacity), 1.0))
        painter.drawRoundedRect(rect, radius, radius)
        for text in layout.texts:
            painter.setFont(_font(text.size, text.bold))
            painter.setPen(_color(text.color, 255 * opacity))
            painter.drawText(QPointF(x + text.x, y + text.y), text.text)

    def _card(self, card: Card) -> CardLayout:
        layout = self._cards.get(card)
        if layout is None:
            if len(self._cards) > 50:
                self._cards.clear()
            layout = self._cards[card] = layout_card(card, _measure, _metrics)
        return layout

    def _chip_rect(self, chip: Chip, x: float, y: float) -> QRectF:
        """Where the chip's plate is, pinned at (x, y) by its anchor."""
        layout = self._layout(chip)
        w, h = layout.width, layout.height
        if chip.anchor == "center":
            fx = fy = 0.5
        else:
            fx = 0.0 if "w" in chip.anchor else 1.0 if "e" in chip.anchor else 0.5
            fy = 0.0 if "n" in chip.anchor else 1.0 if "s" in chip.anchor else 0.5
        return QRectF(x - fx * w, y - fy * h, w, h)

    def _layout(self, chip: Chip) -> _ChipLayout:
        key = (chip.text, chip.note, chip.size, chip.note_size)
        layout = self._layouts.get(key)
        if layout is None:
            main = QFontMetricsF(_font(chip.size, bold=True))
            pad_x, pad_y = chip.size * 0.5, chip.size * 0.26
            width = main.horizontalAdvance(chip.text)
            height = main.ascent() + main.descent()
            note_at = QPointF()
            if chip.note:
                note = QFontMetricsF(_font(_note_size(chip), bold=False))
                gap = chip.size * 0.12
                note_at = QPointF(pad_x, pad_y + height + gap + note.ascent())
                width = max(width, note.horizontalAdvance(chip.note))
                height += gap + note.ascent() + note.descent()
            layout = _ChipLayout(width + 2 * pad_x, height + 2 * pad_y, QPointF(pad_x, pad_y + main.ascent()), note_at)
            if len(self._layouts) > 500:  # only a handful are in use at a time
                self._layouts.clear()
            self._layouts[key] = layout
        return layout


class _Window(QWidget):
    def __init__(self, stage: Stage) -> None:
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool | Qt.WindowType.WindowTransparentForInput
                         | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.stage = stage
        screen = QGuiApplication.primaryScreen()  # the same monitor capture grabs
        self.setGeometry(screen.geometry())
        self.dpr = screen.devicePixelRatio()

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        painter.fillRect(event.rect(), Qt.GlobalColor.transparent)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        painter.scale(1 / self.dpr, 1 / self.dpr)  # draw in real pixels
        self.stage.paint(painter, time.monotonic())
        painter.end()

    def repaint_areas(self, areas: list[QRectF]) -> None:
        for area in areas:  # real pixels -> logical
            self.update(QRectF(area.x() / self.dpr, area.y() / self.dpr, area.width() / self.dpr,
                               area.height() / self.dpr).toAlignedRect().adjusted(-2, -2, 2, 2))


class QtOverlay:
    """The overlay window. Like every Qt object, use it only from the thread that created it (the main thread)."""

    def __init__(self) -> None:
        app = QApplication.instance()
        self.app = app if isinstance(app, QApplication) else QApplication(sys.argv[:1])
        self.stage = Stage()
        self.window = _Window(self.stage)
        self.window.show()
        self.hidden_from_capture = False
        if sys.platform == "win32":
            from ranni.overlay.win32 import make_overlay

            self.hidden_from_capture = make_overlay(int(self.window.winId()))
        self.timer = QTimer()
        self.timer.setInterval(FRAME_MS)
        self.timer.timeout.connect(self._animate)

    def size(self) -> tuple[int, int]:
        """The screen in real pixels."""
        geometry = self.window.geometry()
        return round(geometry.width() * self.window.dpr), round(geometry.height() * self.window.dpr)

    def draw(self, elements: list[Element]) -> None:
        now = time.monotonic()
        self.window.repaint_areas(self.stage.set(elements, now))
        if self.stage.busy(now) and not self.timer.isActive():
            self.timer.start()

    def _animate(self) -> None:
        now = time.monotonic()
        self.window.repaint_areas(self.stage.advance(now))
        if not self.stage.busy(now):
            self.timer.stop()

    def after(self, ms: int, callback: Callable[[], None]) -> None:
        QTimer.singleShot(ms, callback)

    def run(self) -> None:
        self.app.exec()

    def quit(self) -> None:
        self.app.quit()

    def close(self) -> None:
        self.timer.stop()
        self.window.close()


def render(elements: list[Element], image: np.ndarray) -> np.ndarray:
    """Draw elements onto a copy of a BGR image, as they look once every animation is done (to preview the look)."""
    if QGuiApplication.instance() is None:
        QGuiApplication(sys.argv[:1])
    h, w = image.shape[:2]
    rgba = np.dstack([image[:, :, ::-1], np.full((h, w), 255, np.uint8)]).copy()
    canvas = QImage(rgba.data, w, h, 4 * w, QImage.Format.Format_RGBA8888)
    stage = Stage()
    stage.set(elements, 0.0)
    painter = QPainter(canvas)
    stage.paint(painter, 10.0)
    painter.end()
    return rgba[:, :, 2::-1].copy()


def _distance(a: Geometry, b: Geometry) -> float:
    return max(abs(p - q) for p, q in zip(a, b))


def _measure(text: str, size: int, bold: bool) -> float:
    return QFontMetricsF(_font(size, bold)).horizontalAdvance(text)


def _metrics(size: int, bold: bool) -> tuple[float, float]:
    metrics = QFontMetricsF(_font(size, bold))
    return metrics.ascent(), metrics.ascent() + metrics.descent()


def _note_size(chip: Chip) -> int:
    return max(9, round(chip.size * chip.note_size))


def _color(color: str | QColor, alpha: float) -> QColor:
    out = QColor(color)
    out.setAlpha(max(0, min(255, round(alpha))))
    return out


_fonts: dict[tuple[int, bool], QFont] = {}


def _font(size: int, bold: bool) -> QFont:
    font = _fonts.get((size, bold))
    if font is None:
        font = QFont()
        font.setFamilies(SERIF)
        font.setPixelSize(max(6, size))
        font.setWeight(QFont.Weight.DemiBold if bold else QFont.Weight.Normal)
        font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
        font.setFeature(QFont.Tag("lnum"), 1)  # numbers all the same height (some serif fonts draw 0 like an o)
        _fonts[(size, bold)] = font
    return font
