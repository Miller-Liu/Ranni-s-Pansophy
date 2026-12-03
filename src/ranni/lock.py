"""
Input lock for full auto (`ranni run --auto 8 --buy 5`, always): while full auto runs, your keyboard and mouse don't
reach any program, so nothing can get in the way of the keys Ranni presses. Windows only.

UNTESTED: written on macOS.

How: low-level keyboard and mouse hooks (SetWindowsHookEx, WH_KEYBOARD_LL / WH_MOUSE_LL) see every key and mouse event
before any program does, and drop it. Let through:
  - Ranni's own key presses (SendInput marks them "injected").
  - Key and button releases, so nothing gets stuck down in the game (e.g. a key held when the lock started).
  - Ctrl+Alt+Space and Ctrl+Alt+End: the hooks catch these themselves and report them, since dropping the keys would
    otherwise also block Ranni's own hotkeys (hotkeys.py).
Ways out besides those: Ctrl+Alt+Del always works (Windows never lets a program block it), and the hooks go away by
themselves if Ranni quits or crashes. A gamepad isn't locked (it doesn't go through these hooks).

Why a separate process: Windows only waits a moment for a hook to answer, and silently removes a hook that's too slow.
Inside Ranni, the hook would have to wait its turn behind OCR and screen capture (Python runs one thread at a time),
and the mouse hook, called for every mouse move, got removed: the mouse wasn't locked. So the hooks run in their own
small process (`python -m ranni.lock`) that does nothing else. Ranni talks to it over its stdin / stdout, one word per
line: "lock" / "unlock" in; "toggle" / "quit" (the shortcuts) and messages out. When Ranni goes away, its stdin closes
and it quits, which removes the hooks. As a safety net, while locked it puts the hooks in again every REINSTALL seconds.

The hooks are only installed while locked. Installing, removing and running them happen on the helper's main thread,
which waits for messages (like hotkeys.py).
"""

from __future__ import annotations

import ctypes
import subprocess
import sys
import threading
from collections.abc import Callable

WH_KEYBOARD_LL, WH_MOUSE_LL = 13, 14
WM_QUIT, WM_TIMER, WM_APP = 0x0012, 0x0113, 0x8000
WM_ENGAGE, WM_RELEASE = WM_APP + 1, WM_APP + 2
WM_KEYUP, WM_SYSKEYUP = 0x0101, 0x0105
WM_LBUTTONUP, WM_RBUTTONUP, WM_MBUTTONUP, WM_XBUTTONUP = 0x0202, 0x0205, 0x0208, 0x020C
LLKHF_INJECTED, LLMHF_INJECTED = 0x10, 0x01
VK_SPACE, VK_END = 0x20, 0x23
CONTROLS, ALTS = {0x11, 0xA2, 0xA3}, {0x12, 0xA4, 0xA5}  # Ctrl / Alt, either side
REINSTALL = 2.0  # seconds between putting the hooks in again while locked


class InputLock:
    """Ranni's side: starts the helper process and tells it when to lock."""

    def __init__(self, on_toggle: Callable[[], None], on_quit: Callable[[], None]):
        """on_toggle / on_quit: Ctrl+Alt+Space / Ctrl+Alt+End pressed while locked. They run on a reader thread."""
        self.on_toggle = on_toggle
        self.on_quit = on_quit
        self.locked = False  # what was last asked for
        self._process: subprocess.Popen[str] | None = None
        self._lock = threading.Lock()

    def start(self) -> None:
        self._process = subprocess.Popen([sys.executable, "-m", "ranni.lock"], stdin=subprocess.PIPE,
                                         stdout=subprocess.PIPE, text=True, bufsize=1)
        threading.Thread(target=self._listen, daemon=True, name="input lock").start()

    def hold(self, locked: bool) -> None:
        """Lock (True) or unlock (False); does nothing if it already is. Any thread."""
        with self._lock:
            if locked == self.locked or self._process is None or self._process.stdin is None:
                return
            self.locked = locked
            try:
                self._process.stdin.write("lock\n" if locked else "unlock\n")
                self._process.stdin.flush()
            except OSError:
                print("warning: the input lock helper is gone; your keyboard and mouse are NOT locked", flush=True)

    def stop(self) -> None:
        if self._process is None:
            return
        try:
            if self._process.stdin is not None:
                self._process.stdin.close()  # the helper quits when its stdin closes
            self._process.wait(timeout=2)
        except (OSError, subprocess.TimeoutExpired):
            self._process.kill()

    def _listen(self) -> None:
        assert self._process is not None and self._process.stdout is not None
        for line in self._process.stdout:
            word = line.strip()
            try:
                if word == "toggle":
                    self.on_toggle()
                elif word == "quit":
                    self.on_quit()
                elif word:
                    print(f"lock: {word}", flush=True)
            except Exception as error:
                print(f"lock: {error}", flush=True)


class Hooks:
    """The helper's side: the hooks themselves, on the thread that calls run()."""

    def __init__(self) -> None:
        from ctypes import wintypes

        self.wintypes = wintypes
        self.user32 = ctypes.windll.user32
        lresult = ctypes.c_ssize_t
        proc = ctypes.WINFUNCTYPE(lresult, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

        class KeyboardEvent(ctypes.Structure):  # KBDLLHOOKSTRUCT
            _fields_ = [("vkCode", wintypes.DWORD), ("scanCode", wintypes.DWORD), ("flags", wintypes.DWORD),
                        ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

        class MouseEvent(ctypes.Structure):  # MSLLHOOKSTRUCT
            _fields_ = [("pt", wintypes.POINT), ("mouseData", wintypes.DWORD), ("flags", wintypes.DWORD),
                        ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

        self.keyboard_event = ctypes.POINTER(KeyboardEvent)
        self.mouse_event = ctypes.POINTER(MouseEvent)
        self.procs = (proc(self._keyboard), proc(self._mouse))  # kept: Windows calls them
        self.user32.SetWindowsHookExW.restype = ctypes.c_void_p
        self.user32.SetWindowsHookExW.argtypes = [ctypes.c_int, proc, wintypes.HINSTANCE, wintypes.DWORD]
        self.user32.CallNextHookEx.restype = lresult
        self.user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
        self.user32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
        ctypes.windll.kernel32.GetModuleHandleW.restype = wintypes.HMODULE
        self.hooks: list[int] = []
        self.held: set[int] = set()  # Ctrl / Alt keys held down (to catch the shortcuts)
        self.thread_id = 0

    def run(self, ready: threading.Event) -> None:
        """
        Wait for messages until told to quit: lock / unlock (posted by the stdin reader), and the reinstall timer.
        ready is set once messages can be posted to this thread.
        """
        msg = self.wintypes.MSG()
        self.user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)  # make the message queue before anyone posts
        self.thread_id = ctypes.windll.kernel32.GetCurrentThreadId()
        ready.set()
        timer = 0
        try:
            while self.user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == WM_ENGAGE:
                    self._install()
                    timer = timer or self.user32.SetTimer(None, 0, int(REINSTALL * 1000), None)
                elif msg.message == WM_RELEASE:
                    if timer:
                        self.user32.KillTimer(None, timer)
                        timer = 0
                    self._remove()
                elif msg.message == WM_TIMER and self.hooks:
                    old, self.hooks = self.hooks, []
                    self._install(quiet=True)  # the new hooks first, then the old ones out: no gap
                    for hook in old:
                        self.user32.UnhookWindowsHookEx(hook)
        finally:
            self._remove()

    def post(self, message: int) -> None:
        self.user32.PostThreadMessageW(self.thread_id, message, 0, 0)

    def _install(self, quiet: bool = False) -> None:
        if self.hooks:
            return
        module = ctypes.windll.kernel32.GetModuleHandleW(None)
        if not quiet:
            self.held.clear()
        for kind, proc in ((WH_KEYBOARD_LL, self.procs[0]), (WH_MOUSE_LL, self.procs[1])):
            hook = self.user32.SetWindowsHookExW(kind, proc, module, 0)
            if hook:
                self.hooks.append(hook)
            else:
                what = "keyboard" if kind == WH_KEYBOARD_LL else "mouse"
                _say(f"Windows refused the {what} lock (error {ctypes.GetLastError()}); it is NOT locked")
        if not quiet:
            _say("keyboard and mouse locked (Ctrl+Alt+Space stops, Ctrl+Alt+Del always works)")

    def _remove(self) -> None:
        if not self.hooks:
            return
        for hook in self.hooks:
            self.user32.UnhookWindowsHookEx(hook)
        self.hooks = []
        _say("keyboard and mouse unlocked")

    def _keyboard(self, code: int, wparam: int, lparam: int) -> int:
        if code >= 0:
            event = ctypes.cast(lparam, self.keyboard_event).contents
            vk, released = event.vkCode, wparam in (WM_KEYUP, WM_SYSKEYUP)
            if event.flags & LLKHF_INJECTED:
                pass  # Ranni's own key press: let it through
            elif released:
                self.held.discard(vk)  # let releases through, so no key stays stuck down
            else:
                if vk in CONTROLS or vk in ALTS:
                    self.held.add(vk)
                elif self.held & CONTROLS and self.held & ALTS and vk in (VK_SPACE, VK_END):
                    _say("toggle" if vk == VK_SPACE else "quit")
                return 1  # dropped
        return self.user32.CallNextHookEx(None, code, wparam, lparam)

    def _mouse(self, code: int, wparam: int, lparam: int) -> int:
        if code >= 0:
            event = ctypes.cast(lparam, self.mouse_event).contents
            releases = (WM_LBUTTONUP, WM_RBUTTONUP, WM_MBUTTONUP, WM_XBUTTONUP)
            if not event.flags & LLMHF_INJECTED and wparam not in releases:
                return 1  # dropped: moves, clicks, the wheel
        return self.user32.CallNextHookEx(None, code, wparam, lparam)


def _say(line: str) -> None:
    try:
        print(line, flush=True)
    except OSError:
        pass  # Ranni is gone; stdin closing will end this process


def main() -> None:
    """The helper process: read lock / unlock from stdin, run the hooks; quit when stdin closes."""
    hooks = Hooks()
    ready = threading.Event()

    def read_commands() -> None:
        ready.wait()
        for line in sys.stdin:
            word = line.strip()
            if word == "lock":
                hooks.post(WM_ENGAGE)
            elif word == "unlock":
                hooks.post(WM_RELEASE)
        hooks.post(WM_QUIT)  # Ranni closed our stdin (or quit): unhook and end

    threading.Thread(target=read_commands, daemon=True).start()
    hooks.run(ready)


if __name__ == "__main__":
    main()
