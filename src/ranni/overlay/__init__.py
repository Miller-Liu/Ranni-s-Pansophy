"""SHOWING: what you see and press.

    view.py       WHAT to show: elements (chips, outlines) with ids, built from what Ranni found
    qt_window.py  the Qt overlay (--ui qt): smooth drawing, soft plates, animations        Windows
    window.py     the Tk overlay (--ui tk): the same elements, plainly                      Windows
    win32.py      the Windows calls both need (click-through, hidden from capture, DPI)     Windows
    draw.py       drawing on a saved screenshot (ranni scan --debug)
    hotkeys.py    Ctrl+Alt+Space / Ctrl+Alt+End                                             Windows
    setup.py      `ranni setup`: drag the layout boxes over the game                       Windows
    detection.py  `ranni test`: shows when a screen is detected                            Windows
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Protocol

from ranni.overlay.view import Element

UIS = ["tk", "qt"]


class OverlayWindow(Protocol):
    """What both overlay windows can do. Call them only from the thread that created them."""

    hidden_from_capture: bool  # False: captures will include our own drawings (Windows older than 10 2004)

    def size(self) -> tuple[int, int]: ...  # the screen in real pixels
    def draw(self, elements: list[Element]) -> None: ...  # show exactly these from now on
    def after(self, ms: int, callback: Callable[[], None]) -> None: ...  # run callback later, on the window's thread
    def run(self) -> None: ...  # until quit()
    def quit(self) -> None: ...
    def close(self) -> None: ...


def open_overlay(ui: str) -> OverlayWindow:
    """ui: "qt" or "tk". Open it before starting screen capture: both make the process see real pixels."""
    if ui == "qt":
        from ranni.overlay.qt_window import QtOverlay

        return QtOverlay()
    from ranni.overlay.window import TkOverlay

    return TkOverlay()
