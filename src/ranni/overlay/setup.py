"""
`ranni setup small_jar`: draw, live over the game, where things are on the Small Jar Bazaar screen. Windows only.

UNTESTED: written on macOS.

How it goes:
  1. A 5 second countdown, to switch to the game with the Small Jar popup open. Then Ranni grabs one frame of the
     screen (kept in memory only), to snap the frame box onto the real edges.
  2. A dimmed window covers the game. Unlike the normal overlay, this one takes the mouse.
  3. Drag three boxes:
       - the popup's frame (the cheap check looks for it). Drag roughly along it; the box snaps onto its edges, and
         turns red with a message if an edge can't be found
       - where the relics appear
       - where the effects appear (OCR reads only there)
     Backspace redoes the last box, Esc quits without saving.
  4. After the last box, Enter saves the layout to settings/layout.json (see screen/regions.py).
"""

from __future__ import annotations

import time
import tkinter as tk
from pathlib import Path

import numpy as np

from ranni.screen import Box
from ranni.screen.check import SIDES, snap
from ranni.screen.regions import FractionBox, LayoutFile, ScreenLayout, to_fractions

SCREENS = {"small_jar": "Small Jar Bazaar"}  # the screens setup knows; Relic Rites and the end screen come later
STEPS = [
    "Drag along the popup's outer frame (it snaps onto the edges)",
    "Drag a box around where the relics appear",
    "Drag a box around where the effects appear: wide and tall enough for long effects",
]
COUNTDOWN = 5  # seconds
DIM = 0.45  # how see-through the dimmed window is (0 invisible, 1 solid)
COLORS = ["#50b4ff", "#50dc50", "#ffdc00"]  # frame blue, relics green, effects yellow
RED = "#ff5a5a"


class SetupWindow:
    """The dimmed full-screen window where the boxes are dragged. Call run(); it returns the boxes, or None if cancelled."""

    def __init__(self, frame: np.ndarray) -> None:
        self.frame = frame  # the screen as it was before this window covered it, for snapping
        self.root = tk.Tk()
        self.root.overrideredirect(True)
        width, height = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        self.root.geometry(f"{width}x{height}+0+0")
        self.root.attributes("-topmost", True)
        self.root.attributes("-alpha", DIM)
        self.canvas = tk.Canvas(self.root, width=width, height=height, bg="black", highlightthickness=0, cursor="crosshair")
        self.canvas.pack()

        self.boxes: list[Box] = []  # the finished boxes, one per step
        self.missing: list[str] = []  # sides of the frame box that didn't snap onto an edge
        self.start: tuple[int, int] | None = None  # where the current drag started
        self.saved = False

        self.canvas.bind("<ButtonPress-1>", self._press)
        self.canvas.bind("<B1-Motion>", self._drag)
        self.canvas.bind("<ButtonRelease-1>", self._release)
        self.root.bind("<BackSpace>", self._undo)
        self.root.bind("<Return>", self._save)
        self.root.bind("<Escape>", lambda _: self.root.destroy())
        self._redraw()

    def size(self) -> tuple[int, int]:
        """The screen's width and height in pixels (the same pixels the captured frames have)."""
        return self.root.winfo_screenwidth(), self.root.winfo_screenheight()

    def run(self) -> list[Box] | None:
        self.root.focus_force()
        self.root.mainloop()
        return self.boxes if self.saved else None

    def _press(self, event: tk.Event[tk.Canvas]) -> None:
        if len(self.boxes) < len(STEPS) and not self.missing:
            self.start = (event.x, event.y)

    def _drag(self, event: tk.Event[tk.Canvas]) -> None:
        if self.start is not None:
            self._redraw(current=self._box(self.start, (event.x, event.y)))

    def _release(self, event: tk.Event[tk.Canvas]) -> None:
        if self.start is None:
            return
        box = self._box(self.start, (event.x, event.y))
        self.start = None
        if box[2] >= 5 and box[3] >= 5:  # ignore plain clicks
            if not self.boxes:  # the frame box: snap it onto the real edges
                box, found = snap(self.frame, box)
                self.missing = [side for side in SIDES if not found[side].ok]
            self.boxes.append(box)
        self._redraw()

    def _undo(self, _event: tk.Event[tk.Misc]) -> None:
        if self.boxes:
            self.boxes.pop()
        if not self.boxes:
            self.missing = []
        self._redraw()

    def _save(self, _event: tk.Event[tk.Misc]) -> None:
        if len(self.boxes) == len(STEPS):
            self.saved = True
            self.root.destroy()

    @staticmethod
    def _box(a: tuple[int, int], b: tuple[int, int]) -> Box:
        """The box between two corners, whichever way it was dragged."""
        return min(a[0], b[0]), min(a[1], b[1]), abs(a[0] - b[0]), abs(a[1] - b[1])

    def _redraw(self, current: Box | None = None) -> None:
        self.canvas.delete("all")
        boxes = self.boxes + ([current] if current else [])
        for i, (x, y, w, h) in enumerate(boxes):
            color = RED if i == 0 and self.missing else COLORS[i]
            self.canvas.create_rectangle(x, y, x + w, y + h, outline=color, width=3)
        step = len(self.boxes)
        if self.missing:
            prompt = (f"No straight edge found on the frame's {', '.join(self.missing)}. "
                      "Backspace and drag closer to it, or pick another plain rectangle")
        elif step < len(STEPS):
            prompt = f"Step {step + 1} of {len(STEPS)}: {STEPS[step]}"
        else:
            prompt = "Done: Enter saves"
        help_line = "Backspace: redo the last box    Esc: quit without saving"
        self.canvas.create_text(40, 40, text=prompt, anchor="nw", fill="white", font=("Segoe UI", 22, "bold"))
        self.canvas.create_text(40, 85, text=help_line, anchor="nw", fill="white", font=("Segoe UI", 14))


def setup(layout_path: str | Path, screen: str, capture_kind: str = "auto") -> None:
    from ranni.overlay.window import make_dpi_aware
    from ranni.screen.capture import open_capture

    make_dpi_aware()  # so the window's coordinates are real pixels, the same as captured frames
    print(f"Switch to the game and open the {SCREENS[screen]} popup. Starting in {COUNTDOWN} seconds...")
    for left in range(COUNTDOWN, 0, -1):
        print(f"  {left}")
        time.sleep(1)

    capture = open_capture(capture_kind)
    try:
        frame = capture.grab()  # before the setup window covers the game
    finally:
        capture.close()

    window = SetupWindow(frame)
    size = window.size()
    boxes = window.run()
    if boxes is None:
        print("Cancelled; nothing saved.")
        return

    frame_box, relics, effects = [to_fractions(box, size) for box in boxes]
    LayoutFile(layout_path).save(screen, ScreenLayout(frame_box, relics, effects))
    print(f"Saved {screen} to {layout_path} (as parts of the {size[0]}x{size[1]} screen):")
    print(f"  frame:   {_percent(frame_box)}")
    print(f"  relics:  {_percent(relics)}")
    print(f"  effects: {_percent(effects)}")


def _percent(box: FractionBox) -> str:
    x, y, w, h = box
    return f"x {x:.1%}  y {y:.1%}  w {w:.1%}  h {h:.1%}"
