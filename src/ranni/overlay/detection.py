"""
`ranni test`: runs in the background over the game and shows up only while a screen is detected. Windows only.

UNTESTED: written on macOS.

Ten times a second it grabs the screen and runs the cheap check (screen/check.py) for every screen set up in
layout.json (for now only Small Jar). While none passes, only a small "waiting for ..." line shows in the corner.
While one does, a banner says "<screen> detected" with how long the check took, and that screen's frame, relic area
and effects area are outlined with their names, so you can see they line up.
Nothing else runs: no OCR, no scoring. Ctrl+Alt+End (or Ctrl+C in the console) quits.
"""

from __future__ import annotations

import signal
import threading
from pathlib import Path

from ranni.overlay import open_overlay
from ranni.overlay.hotkeys import MOD_ALT, MOD_CONTROL, VK_END, Hotkeys
from ranni.overlay.setup import SCREENS
from ranni.overlay.view import BLUE, GREEN, YELLOW, detection_view, status_chip
from ranni.screen.capture import open_capture
from ranni.screen.check import FrameCheck
from ranni.screen.regions import LayoutFile, to_pixels

INTERVAL_MS = 100


def show_detection(layout_path: str | Path, capture_kind: str = "auto", ui: str = "tk") -> None:
    layouts = LayoutFile(layout_path).screens
    if not layouts:
        raise SystemExit(f"No screens set up in {layout_path} yet: run `ranni setup small_jar` first")
    checks = {name: (layout, FrameCheck(layout.frame)) for name, layout in layouts.items()}
    waiting = "Ranni test  ·  waiting for " + " / ".join(SCREENS.get(name, name) for name in checks)

    overlay = open_overlay(ui)  # before capture: it makes the process see real pixels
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
            overlay.quit()
            return
        image = capture.grab()
        size = (image.shape[1], image.shape[0])
        for name, (layout, check) in checks.items():
            result = check.look(image)
            if result.detected:
                boxes = [("frame", to_pixels(layout.frame, image), BLUE),
                         ("relics", to_pixels(layout.relics, image), GREEN),
                         ("effects", to_pixels(layout.effects, image), YELLOW)]
                overlay.draw(detection_view(size, SCREENS.get(name, name), boxes, result.ms))
                break
        else:
            overlay.draw([status_chip(size, waiting)])
        overlay.after(INTERVAL_MS, tick)

    overlay.after(INTERVAL_MS, tick)
    try:
        overlay.run()
    finally:
        hotkeys.stop()
        capture.close()
        overlay.close()
