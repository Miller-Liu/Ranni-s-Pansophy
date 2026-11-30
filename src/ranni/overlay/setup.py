"""
`ranni setup`: draw, live over the game, where things are on the Small Jar screen. Windows only.

UNTESTED: written on macOS.

How it goes:
  1. A 5 second countdown, to switch to the game with the Small Jar popup open (and a relic in it).
  2. One frame of the screen is grabbed, and a dimmed window covers the game. Unlike the normal overlay, this one
     takes the mouse.
  3. Drag a box for each step it asks for. Backspace redoes the last box, Esc quits without saving.
  4. After the last box, Enter saves the layout to settings/layout.json (see screen/regions.py).
"""

from __future__ import annotations

import time
import tkinter as tk
from pathlib import Path

import numpy as np

from ranni.screen import Box
from ranni.screen.capture import open_capture
from ranni.screen.regions import Landmark, LayoutFile, ScreenLayout, thumbnail, to_fractions

SCREEN = "small_jar"
STEPS = [
    "Drag a box around the relic's effect lines (all of them, with a little room around)",
    "Drag a box around something on the Small Jar popup that never changes, like its title",
    "Drag a box around another part that never changes, like a corner of its frame",
]
COUNTDOWN = 5  # seconds
DIM = 0.45  # how see-through the dimmed window is (0 invisible, 1 solid)
COLORS = ["#ffdc00", "#50dc50", "#50dc50"]  # effects box yellow, landmarks green


class SetupWindow:
    """The dimmed full-screen window where the boxes are dragged. Call run(); it returns the boxes, or None if cancelled."""

    def __init__(self) -> None:
        self.root = tk.Tk()
        self.root.overrideredirect(True)
        width, height = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        self.root.geometry(f"{width}x{height}+0+0")
        self.root.attributes("-topmost", True)
        self.root.attributes("-alpha", DIM)
        self.canvas = tk.Canvas(self.root, width=width, height=height, bg="black", highlightthickness=0, cursor="crosshair")
        self.canvas.pack()

        self.boxes: list[Box] = []  # the finished boxes, one per step
        self.start: tuple[int, int] | None = None  # where the current drag started
        self.saved = False

        self.canvas.bind("<ButtonPress-1>", self._press)
        self.canvas.bind("<B1-Motion>", self._drag)
        self.canvas.bind("<ButtonRelease-1>", self._release)
        self.root.bind("<BackSpace>", self._undo)
        self.root.bind("<Return>", self._save)
        self.root.bind("<Escape>", lambda _: self.root.destroy())
        self._redraw()

    def run(self) -> list[Box] | None:
        self.root.focus_force()
        self.root.mainloop()
        return self.boxes if self.saved else None

    def _press(self, event: tk.Event[tk.Canvas]) -> None:
        if len(self.boxes) < len(STEPS):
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
            self.boxes.append(box)
        self._redraw()

    def _undo(self, _event: tk.Event[tk.Misc]) -> None:
        if self.boxes:
            self.boxes.pop()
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
            self.canvas.create_rectangle(x, y, x + w, y + h, outline=COLORS[min(i, len(COLORS) - 1)], width=3)
        step = len(self.boxes)
        prompt = (f"Step {step + 1} of {len(STEPS)}: {STEPS[step]}" if step < len(STEPS)
                  else "Done: Enter saves")
        help_line = "Backspace: redo the last box    Esc: quit without saving"
        self.canvas.create_text(40, 40, text=prompt, anchor="nw", fill="white", font=("Segoe UI", 22, "bold"))
        self.canvas.create_text(40, 85, text=help_line, anchor="nw", fill="white", font=("Segoe UI", 14))


def setup(layout_path: str | Path, capture_kind: str = "auto") -> None:
    from ranni.overlay.window import make_dpi_aware

    make_dpi_aware()  # so the window's coordinates are the frame's pixels
    print(f"Switch to the game and open the Small Jar popup with a relic in it. Starting in {COUNTDOWN} seconds...")
    for left in range(COUNTDOWN, 0, -1):
        print(f"  {left}")
        time.sleep(1)

    capture = open_capture(capture_kind)
    try:
        frame: np.ndarray = capture.grab()
    finally:
        capture.close()

    boxes = SetupWindow().run()
    if boxes is None:
        print("Cancelled; nothing saved.")
        return

    effects, *landmarks = [to_fractions(box, frame) for box in boxes]
    layout = ScreenLayout(effects, [Landmark(box, thumbnail(frame, box)) for box in landmarks])
    LayoutFile(layout_path).save(SCREEN, layout)
    print(f"Saved to {layout_path}:")
    print(f"  effects:   {_percent(effects)}")
    for box in landmarks:
        print(f"  landmark:  {_percent(box)}")


def _percent(box: tuple[float, float, float, float]) -> str:
    x, y, w, h = box
    return f"x {x:.1%}  y {y:.1%}  w {w:.1%}  h {h:.1%}"
