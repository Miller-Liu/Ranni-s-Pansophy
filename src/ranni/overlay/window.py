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

import base64
import ctypes
from collections.abc import Callable
from ctypes import wintypes

from ranni.overlay.view import GOLD, Chip, Element, Outline, Picture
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
        self._photos: list[object] = []  # Tk images on the canvas (Tk drops an image nobody holds on to)

    def size(self) -> tuple[int, int]:
        return self.width, self.height

    def draw(self, elements: list[Element]) -> None:
        if elements == self._shown:
            return
        self._shown = list(elements)
        self.canvas.delete("all")
        self._photos = []
        for element in elements:  # pictures at the bottom
            if isinstance(element, Picture):
                self._picture(element)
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

    def _picture(self, picture: Picture) -> None:
        import tkinter as tk

        h, w = picture.pixels.shape[:2]
        pgm = f"P5 {w} {h} 255 ".encode() + picture.pixels.astype("uint8").tobytes()  # Tk reads PGM images
        photo = tk.PhotoImage(data=base64.b64encode(pgm), format="PPM")
        self._photos.append(photo)
        x = picture.x - (w if "e" in picture.anchor else 0)
        y = picture.y - (h if "s" in picture.anchor else 0)
        self.canvas.create_image(x, y, image=photo, anchor="nw")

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
