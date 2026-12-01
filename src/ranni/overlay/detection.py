"""
`ranni test`: runs in the background over the game and pops up only while a screen is detected. Windows only.

UNTESTED: written on macOS.

Ten times a second it grabs the screen and runs the cheap check (screen/check.py) for every screen set up in
layout.json (for now only Small Jar). While none passes, only a small "Ranni: waiting for ..." line shows in the
corner. While one does, it shows "<screen> DETECTED" with how long the check took, and outlines that screen's frame
(blue), relic area (green) and effects area (yellow), so you can see they line up.
Nothing else runs: no OCR, no scoring. Ctrl+Alt+End (or Ctrl+C in the console) quits.
"""

from __future__ import annotations

import signal
import threading
from pathlib import Path

import numpy as np

from ranni.overlay.hotkeys import MOD_ALT, MOD_CONTROL, VK_END, Hotkeys
from ranni.overlay.setup import COLORS, SCREENS
from ranni.overlay.window import GREEN, WHITE, Overlay, make_dpi_aware
from ranni.screen.capture import open_capture
from ranni.screen.check import FrameCheck
from ranni.screen.regions import FractionBox, LayoutFile, ScreenLayout, to_pixels

INTERVAL_MS = 100


def show_detection(layout_path: str | Path, capture_kind: str = "auto") -> None:
    layouts = LayoutFile(layout_path).screens
    if not layouts:
        raise SystemExit(f"No screens set up in {layout_path} yet: run `ranni setup small_jar` first")
    checks = {name: (layout, FrameCheck(layout.frame)) for name, layout in layouts.items()}
    waiting = "Ranni: waiting for " + " / ".join(SCREENS.get(name, name) for name in checks)

    make_dpi_aware()
    overlay = Overlay(show_text_boxes=False)
    capture = open_capture(capture_kind)
    print(f"capture: {capture.name}.  {waiting}.  Ctrl+Alt+End (or Ctrl+C here): quit")

    stop = threading.Event()
    hotkeys = Hotkeys([(MOD_CONTROL | MOD_ALT, VK_END, stop.set)])
    hotkeys.start()
    for error in hotkeys.errors:
        print("warning:", error)
    signal.signal(signal.SIGINT, lambda *_: stop.set())

    def tick() -> None:
        if stop.is_set():
            overlay.root.quit()
            return
        image = capture.grab()
        overlay.clear()
        for name, (layout, check) in checks.items():
            result = check.look(image)
            if result.detected:
                _draw_detected(overlay, image, SCREENS.get(name, name), layout, result.ms)
                break
        else:
            overlay.badge(waiting, 20, image.shape[0] - 40, 10, WHITE)
        overlay.root.after(INTERVAL_MS, tick)

    overlay.root.after(INTERVAL_MS, tick)
    try:
        overlay.root.mainloop()
    finally:
        hotkeys.stop()
        capture.close()
        overlay.root.destroy()


def _draw_detected(overlay: Overlay, image: np.ndarray, title: str, layout: ScreenLayout, ms: float) -> None:
    boxes: list[FractionBox] = [layout.frame, layout.relics, layout.effects]
    for box, color in zip(boxes, COLORS):
        x, y, w, h = to_pixels(box, image)
        overlay.canvas.create_rectangle(x, y, x + w, y + h, outline=color, width=2)
    overlay.badge(f"{title} DETECTED    check {ms:.1f} ms", 40, 40, 20, GREEN)
    overlay.badge("ranni test  |  Ctrl+Alt+End: quit", 40, 100, 11, WHITE)
