"""The Windows calls both overlay windows (Qt and Tk) need. Windows only (only called there).

UNTESTED: written on macOS.
"""

from __future__ import annotations

import ctypes

GWL_EXSTYLE = -20
WS_EX_LAYERED, WS_EX_TRANSPARENT, WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x80000, 0x20, 0x80, 0x08000000
WDA_EXCLUDEFROMCAPTURE = 0x11


def make_dpi_aware() -> None:
    """Call before any window or capture, so window coordinates and captured frames are both in real pixels."""
    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # per-monitor v2
    except Exception:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)


def make_overlay(hwnd: int) -> bool:
    """
    Make a window click-through, keep it out of the taskbar and from taking focus, and hide it from screen capture,
    so Ranni never sees (and re-detects) its own drawings. Returns whether hiding from capture worked: it needs
    Windows 10 2004 or newer.
    """
    user32 = ctypes.windll.user32
    style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    user32.SetWindowLongW(hwnd, GWL_EXSTYLE,
                          style | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE)
    return bool(user32.SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE))
