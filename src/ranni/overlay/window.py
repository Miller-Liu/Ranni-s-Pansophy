"""
The Tk overlay (`--ui tk`, the default for now): a see-through, click-through, always-on-top window over the whole
screen. Windows only.

UNTESTED: written on macOS.

tkinter (built into Python) draws on a full-screen canvas whose background color is made see-through. That's all
Tk can do: each pixel is either fully drawn or fully see-through, so there are no soft shadows, translucent plates or
fades. It draws the same elements as the Qt overlay (overlay/view.py), plainly, with no animation.
Tk is not thread-safe: only call TkOverlay from the thread that created it.
"""

from __future__ import annotations

import ctypes
from collections.abc import Callable
from ctypes import wintypes
from tkinter import font as tkfont

from ranni.overlay.card import layout_card
from ranni.overlay.view import GOLD, Card, Chip, Element, Outline
from ranni.overlay.win32 import make_dpi_aware, make_overlay

TRANSPARENT = "#010101"  # this exact color becomes see-through
PLATE = "#14161c"
FONT = "Palatino Linotype"
GA_ROOT = 2


class TkOverlay:
    def __init__(self) -> None:
        import tkinter as tk

        make_dpi_aware()  # so the window's coordinates are real pixels, the same as captured frames
        user32 = ctypes.windll.user32
        self.width, self.height = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)  # primary monitor

        self.root = tk.Tk()
        self.root.overrideredirect(True)  # no title bar or border
        self.root.geometry(f"{self.width}x{self.height}+0+0")
        self.root.attributes("-topmost", True)
        self.root.attributes("-transparentcolor", TRANSPARENT)
        self.root.configure(bg=TRANSPARENT)
        self.canvas = tk.Canvas(self.root, width=self.width, height=self.height, bg=TRANSPARENT, highlightthickness=0)
        self.canvas.pack()
        self.root.update()

        user32.GetAncestor.restype = wintypes.HWND
        user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        self.hidden_from_capture = make_overlay(user32.GetAncestor(self.root.winfo_id(), GA_ROOT))
        self._shown: list[Element] = []
        self._fonts: dict[tuple[int, bool], tkfont.Font] = {}

    def size(self) -> tuple[int, int]:
        return self.width, self.height

    def draw(self, elements: list[Element]) -> None:
        if elements == self._shown:
            return
        self._shown = list(elements)
        self.canvas.delete("all")
        for element in elements:  # outlines under chips
            if isinstance(element, Outline):
                x, y, w, h = element.box
                if element.glow:
                    self.canvas.create_rectangle(x - 3, y - 3, x + w + 3, y + h + 3, outline=element.color, width=1)
                self.canvas.create_rectangle(x, y, x + w, y + h, outline=element.color, width=element.width,
                                             dash=(4, 3) if element.dashed else ())
        for element in elements:
            if isinstance(element, Chip):
                self._chip(element)
            elif isinstance(element, Card):
                self._card(element)

    def _font(self, size: int, bold: bool) -> tkfont.Font:
        font = self._fonts.get((size, bold))
        if font is None:
            font = self._fonts[(size, bold)] = tkfont.Font(
                root=self.root, family=FONT, size=-max(8, size), weight="bold" if bold else "normal")
        return font

    def _card(self, card: Card) -> None:
        layout = layout_card(card, lambda text, size, bold: self._font(size, bold).measure(text),
                             lambda size, bold: (self._font(size, bold).metrics("ascent"),
                                                 self._font(size, bold).metrics("linespace")))
        self.canvas.create_rectangle(card.x, card.y, card.x + layout.width, card.y + layout.height, fill=PLATE,
                                     outline="#4a4334")
        for text in layout.texts:  # Tk places text by its top, not its baseline
            font = self._font(text.size, text.bold)
            self.canvas.create_text(card.x + text.x, card.y + text.y - font.metrics("ascent"), text=text.text,
                                    anchor="nw", fill=text.color, font=font)

    def _chip(self, chip: Chip) -> None:
        text = chip.text + (f"\n{chip.note}" if chip.note else "")
        item = self.canvas.create_text(chip.x, chip.y, text=text, anchor=chip.anchor,  # pyright: ignore[reportArgumentType]
                                       fill=chip.color, font=(FONT, -max(8, chip.size), "bold"))
        if not chip.plate:
            return
        # The plate grows around the text by some padding; move the text by that much so the plate stays pinned.
        pad_x, pad_y = chip.size // 2, chip.size // 4
        dx = pad_x if "w" in chip.anchor else -pad_x if "e" in chip.anchor else 0
        dy = pad_y if "n" in chip.anchor else -pad_y if "s" in chip.anchor else 0
        if chip.anchor == "center":
            dx = dy = 0
        self.canvas.move(item, dx, dy)
        x0, y0, x1, y1 = self.canvas.bbox(item)
        plate = self.canvas.create_rectangle(x0 - pad_x, y0 - pad_y, x1 + pad_x, y1 + pad_y,
                                             fill=PLATE, outline=GOLD if chip.border else "")
        self.canvas.tag_lower(plate, item)

    def after(self, ms: int, callback: Callable[[], None]) -> None:
        self.root.after(ms, callback)

    def run(self) -> None:
        self.root.mainloop()

    def quit(self) -> None:
        self.root.quit()

    def close(self) -> None:
        self.root.destroy()
