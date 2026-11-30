"""
`ranni test`: shows, live over the game, whether the cheap check sees the Small Jar popup. Windows only.

UNTESTED: written on macOS.

Ten times a second it grabs the screen and runs the check (screen/check.py), then draws:
  - "Small Jar: DETECTED" or "Small Jar: not detected" at the top, with how long the check took
  - the relic box from layout.json (thin grey), every square found in it (green) and the selected one (yellow)
Nothing else runs: no OCR, no scoring. Ctrl+Alt+End (or Ctrl+C in the console) quits.
"""

from __future__ import annotations

import signal
import threading
from pathlib import Path

from ranni.overlay.hotkeys import MOD_ALT, MOD_CONTROL, VK_END, Hotkeys
from ranni.overlay.window import GREEN, WHITE, YELLOW, Overlay, make_dpi_aware
from ranni.screen.capture import open_capture
from ranni.screen.check import CheckResult, ScreenCheck
from ranni.screen.regions import LayoutFile, to_pixels

INTERVAL_MS = 100
GREY, RED = "#9a9a9a", "#ff5a5a"


def show_detection(layout_path: str | Path, capture_kind: str = "auto") -> None:
    layout = LayoutFile(layout_path).screens.get("small_jar")
    if layout is None:
        raise SystemExit(f"No Small Jar layout in {layout_path} yet: run `ranni setup` first")

    make_dpi_aware()
    check = ScreenCheck(layout)
    overlay = Overlay(show_text_boxes=False)
    capture = open_capture(capture_kind)
    print(f"capture: {capture.name}.  Showing the check over the game.  Ctrl+Alt+End (or Ctrl+C here): quit")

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
        frame = capture.grab()
        result = check.look(frame)
        x, y, w, h = to_pixels(layout.relics, frame)
        _draw(overlay, result, (x, y, w, h))
        overlay.root.after(INTERVAL_MS, tick)

    overlay.root.after(INTERVAL_MS, tick)
    try:
        overlay.root.mainloop()
    finally:
        hotkeys.stop()
        capture.close()
        overlay.root.destroy()


def _draw(overlay: Overlay, result: CheckResult, relic_box: tuple[int, int, int, int]) -> None:
    overlay.clear()
    x, y, w, h = relic_box
    overlay.canvas.create_rectangle(x, y, x + w, y + h, outline=GREY, width=1, dash=(6, 4))
    for i, (tx, ty, tw, th) in enumerate(result.tiles):
        selected = i == result.selected
        overlay.canvas.create_rectangle(tx, ty, tx + tw, ty + th, outline=YELLOW if selected else GREEN,
                                        width=4 if selected else 2)

    if result.detected:
        selected = f", #{result.selected + 1} selected" if result.selected is not None else ""
        text, color = f"Small Jar: DETECTED  ({len(result.tiles)} relics{selected})", GREEN
    else:
        text, color = f"Small Jar: not detected  ({len(result.tiles)} squares)", RED
    overlay.badge(f"{text}    check {result.ms:.0f} ms", 40, 40, 20, color)
    overlay.badge("ranni test  |  Ctrl+Alt+End: quit", 40, 100, 11, WHITE)
