"""
Input lock for full auto (`ranni run --auto 8 --buy 5`; on unless --no-lock): while full auto runs, your keyboard and mouse don't
reach any program, so nothing can get in the way of the keys Ranni presses. Windows only.

UNTESTED: written on macOS.

How: low-level keyboard and mouse hooks (SetWindowsHookEx, WH_KEYBOARD_LL / WH_MOUSE_LL) see every key and mouse event
before any program does, and drop it. Let through:
  - Ranni's own key presses (SendInput marks them "injected").
  - Key and button releases, so nothing gets stuck down in the game (e.g. a key held when the lock started).
  - Ctrl+Alt+Space and Ctrl+Alt+End: the hooks catch these themselves and call on_toggle / on_quit, since dropping the
    keys would otherwise also block Ranni's own hotkeys (hotkeys.py).
Ways out besides those: Ctrl+Alt+Del always works (Windows never lets a program block it), and the hooks go away by
themselves if Ranni quits, crashes or hangs (Windows skips a hook that doesn't answer within about a second).
A gamepad isn't locked (it doesn't go through these hooks).

The hooks are only installed while locked. Installing, removing and running them must all happen on one thread that
waits for messages, like hotkeys.py: engage() and release() ask that thread to do it.
"""

from __future__ import annotations

import ctypes
import threading
from collections.abc import Callable
from ctypes import wintypes

WH_KEYBOARD_LL, WH_MOUSE_LL = 13, 14
WM_QUIT, WM_APP = 0x0012, 0x8000
WM_ENGAGE, WM_RELEASE = WM_APP + 1, WM_APP + 2
WM_KEYUP, WM_SYSKEYUP = 0x0101, 0x0105
WM_LBUTTONUP, WM_RBUTTONUP, WM_MBUTTONUP, WM_XBUTTONUP = 0x0202, 0x0205, 0x0208, 0x020C
LLKHF_INJECTED, LLMHF_INJECTED = 0x10, 0x01
VK_SPACE, VK_END = 0x20, 0x23
CONTROLS, ALTS = {0x11, 0xA2, 0xA3}, {0x12, 0xA4, 0xA5}  # Ctrl / Alt, either side

LRESULT = ctypes.c_ssize_t
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)


class _KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("vkCode", wintypes.DWORD), ("scanCode", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("pt", wintypes.POINT), ("mouseData", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class InputLock(threading.Thread):
    def __init__(self, on_toggle: Callable[[], None], on_quit: Callable[[], None]):
        """on_toggle / on_quit: Ctrl+Alt+Space / Ctrl+Alt+End pressed while locked. They run on the lock's thread."""
        super().__init__(daemon=True, name="input lock")
        self.on_toggle = on_toggle
        self.on_quit = on_quit
        self.locked = False  # what was last asked for (engage / release)
        self.error = ""
        self._thread_id = 0
        self._ready = threading.Event()
        self._hooks: list[int] = []
        self._held: set[int] = set()  # Ctrl / Alt keys held down (to catch the shortcuts)
        self._procs = (HOOKPROC(self._keyboard), HOOKPROC(self._mouse))  # kept: Windows calls them

        user32 = ctypes.windll.user32
        user32.SetWindowsHookExW.restype = ctypes.c_void_p
        user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
        user32.CallNextHookEx.restype = LRESULT
        user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
        user32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
        ctypes.windll.kernel32.GetModuleHandleW.restype = wintypes.HMODULE

    def start(self) -> None:
        super().start()
        self._ready.wait(2)

    def hold(self, locked: bool) -> None:
        """Lock (True) or unlock (False); does nothing if it already is. Any thread."""
        if locked != self.locked and self._thread_id:
            self.locked = locked
            ctypes.windll.user32.PostThreadMessageW(self._thread_id, WM_ENGAGE if locked else WM_RELEASE, 0, 0)

    def stop(self) -> None:
        if self._thread_id:
            ctypes.windll.user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)

    def run(self) -> None:
        user32 = ctypes.windll.user32
        self._thread_id = ctypes.windll.kernel32.GetCurrentThreadId()
        msg = wintypes.MSG()
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)  # create this thread's message queue before posting
        self._ready.set()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == WM_ENGAGE:
                    self._install()
                elif msg.message == WM_RELEASE:
                    self._remove()
        finally:
            self._remove()

    def _install(self) -> None:
        if self._hooks:
            return
        user32 = ctypes.windll.user32
        module = ctypes.windll.kernel32.GetModuleHandleW(None)
        self._held.clear()
        for kind, proc in ((WH_KEYBOARD_LL, self._procs[0]), (WH_MOUSE_LL, self._procs[1])):
            hook = user32.SetWindowsHookExW(kind, proc, module, 0)
            if hook:
                self._hooks.append(hook)
            else:
                self.error = f"Windows refused the input lock (error {ctypes.GetLastError()})"
        if self.error:
            print(f"warning: {self.error}; your keyboard and mouse are NOT locked", flush=True)
            self._remove()
        else:
            print("lock: keyboard and mouse locked (Ctrl+Alt+Space stops, Ctrl+Alt+Del always works)", flush=True)

    def _remove(self) -> None:
        if not self._hooks:
            return
        for hook in self._hooks:
            ctypes.windll.user32.UnhookWindowsHookEx(hook)
        self._hooks = []
        print("lock: keyboard and mouse unlocked", flush=True)

    def _keyboard(self, code: int, wparam: int, lparam: int) -> int:
        if code >= 0:
            event = ctypes.cast(lparam, ctypes.POINTER(_KBDLLHOOKSTRUCT)).contents
            vk, released = event.vkCode, wparam in (WM_KEYUP, WM_SYSKEYUP)
            if event.flags & LLKHF_INJECTED:
                pass  # Ranni's own key press: let it through
            elif released:
                self._held.discard(vk)  # let releases through, so no key stays stuck down
            else:
                if vk in CONTROLS or vk in ALTS:
                    self._held.add(vk)
                elif self._held & CONTROLS and self._held & ALTS and vk in (VK_SPACE, VK_END):
                    self._safely(self.on_toggle if vk == VK_SPACE else self.on_quit)
                return 1  # dropped
        return ctypes.windll.user32.CallNextHookEx(None, code, wparam, lparam)

    def _mouse(self, code: int, wparam: int, lparam: int) -> int:
        if code >= 0:
            event = ctypes.cast(lparam, ctypes.POINTER(_MSLLHOOKSTRUCT)).contents
            releases = (WM_LBUTTONUP, WM_RBUTTONUP, WM_MBUTTONUP, WM_XBUTTONUP)
            if not event.flags & LLMHF_INJECTED and wparam not in releases:
                return 1  # dropped: moves, clicks, the wheel
        return ctypes.windll.user32.CallNextHookEx(None, code, wparam, lparam)

    @staticmethod
    def _safely(callback: Callable[[], None]) -> None:
        try:
            callback()
        except Exception as error:  # an exception must never escape a hook (Windows would drop it)
            print(f"lock: {error}", flush=True)
