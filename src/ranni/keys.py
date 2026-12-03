"""
Pressing keys in the game, for auto mode (`ranni run --auto`; with --buy also F, up and down, for buyer.py). Windows only.

UNTESTED: written on macOS.

Keys are sent with SendInput as scan codes (the physical key), not as characters: games read the keyboard that way,
and it doesn't depend on the keyboard layout. The key goes to whatever window has focus, so press() first checks that
it's the game's: alt-tabbing away must never send "3" or arrows to another program.
"""

from __future__ import annotations

import ctypes
import time
from ctypes import wintypes

KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_SCANCODE = 0x1, 0x2, 0x8
INPUT_KEYBOARD = 1
GAME = "nightreign"  # the game's program is nightreign.exe; keys are only sent while it's the active window
HOLD = 0.05  # seconds a key is held down: long enough for a game that checks the keyboard once a frame

# name -> (scan code, extended): the arrow keys are "extended" keys
KEYS: dict[str, tuple[int, bool]] = {
    "right": (0x4D, True),
    "3": (0x04, False),
    "up": (0x48, True),  # full auto (buyer.py): one more in the shop's quantity box
    "down": (0x50, True),  # full auto: one less (from 1 it wraps to the most, 10: quicker for 6-10)
    "f": (0x21, False),  # full auto: confirm (buy the highlighted relic, OK in the quantity box, dismiss the popup)
}


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]


class _MOUSEINPUT(ctypes.Structure):  # only here so the union below has the size Windows expects
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("ki", _KEYBDINPUT), ("mi", _MOUSEINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


class NotInGame(RuntimeError):
    """The game isn't the active window, so no key was sent."""


def in_game() -> bool:
    """Whether the game is the active window (keys would reach it)."""
    return GAME in active_program().lower()


def press(name: str) -> None:
    """Press and release one key from KEYS, in the game. Raises NotInGame if the game isn't the active window."""
    program = active_program()
    if GAME not in program.lower():
        raise NotInGame(f"the game isn't the active window ({program or 'unknown'} is)")
    scan, extended = KEYS[name]
    flags = KEYEVENTF_SCANCODE | (KEYEVENTF_EXTENDEDKEY if extended else 0)
    _send(scan, flags)
    time.sleep(HOLD)
    _send(scan, flags | KEYEVENTF_KEYUP)


def active_program() -> str:
    """The file name of the program whose window is in front (like "nightreign.exe"), or "" if unknown."""
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    user32.GetForegroundWindow.restype = wintypes.HWND  # handles are 64-bit: ctypes would cut them to 32 bits
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                    ctypes.POINTER(wintypes.DWORD)]
    hwnd = user32.GetForegroundWindow()
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    process = kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not process:
        return ""
    try:
        buffer = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(len(buffer))
        if not kernel32.QueryFullProcessImageNameW(process, 0, buffer, ctypes.byref(size)):
            return ""
        return buffer.value.replace("/", "\\").rsplit("\\", 1)[-1]
    finally:
        kernel32.CloseHandle(process)


def _send(scan: int, flags: int) -> None:
    event = _INPUT(type=INPUT_KEYBOARD, u=_INPUTUNION(ki=_KEYBDINPUT(0, scan, flags, 0, None)))
    if ctypes.windll.user32.SendInput(1, ctypes.byref(event), ctypes.sizeof(_INPUT)) != 1:
        raise OSError("Windows refused the key press (SendInput); is another program blocking input?")
