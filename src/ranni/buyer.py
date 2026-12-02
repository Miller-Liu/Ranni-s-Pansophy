"""
Full auto (`ranni run --auto 8 --buy 5 --amount 10`): buy relics in the Small Jar Bazaar shop, go through each batch
with auto mode (autopilot.py), and buy again, ROUNDS times.

Before starting, highlight the relic you want to buy in the shop (normal, deep, ...): Ranni never moves the shop's
cursor, it only presses F on whatever is highlighted. One round:
  1. shop      The relic popup has been gone for SHOP_WAIT: press F on the highlighted relic.
  2. opening   Wait for the quantity box (found by its OK button, screen/dialog.py).
  3. counting  Press up AMOUNT - 1 times (the box starts at 1).
  4. checking  Only press F once the box shows AMOUNT and OK is the highlighted button. If it doesn't within
               CHECK_TIMEOUT (e.g. not enough Murk for that many, or Cancel is highlighted), stop.
  5. buying    Wait for the relic popup (POPUP_TIMEOUT, else stop: probably not enough Murk), then for its relics to
               stop moving (the popup opens with an animation): the row must look the same for SETTLE. Only then is
               the row remembered from scratch (restart) and the auto pilot let in, so it never learns the row from
               half-drawn tiles (it would then lose track of it right after pressing a key, and stop).
  6. row       The auto pilot goes through the row: sells below the score, keeps the rest.
  7. dismiss   When the row is done, press F to close the popup, and back to 1.
Anything unexpected stops it (no guessing), as does Ctrl+Alt+Space. Keys are only sent while the game is in front.

The buyer only decides; pressing keys and reading the quantity box are passed in, so it can be tested without a game.
"""

from __future__ import annotations

from collections.abc import Callable

import numpy as np

from ranni.autopilot import AutoPilot
from ranni.scan import Scene
from ranni.screen.dialog import Dialog

SHOP_WAIT = 0.8  # seconds the popup must be gone before pressing F in the shop (its closing animation)
OPEN_WAIT = 0.3  # seconds after F before looking for the quantity box
OPEN_TIMEOUT = 3.0  # the quantity box must open within this
KEY_GAP = 0.15  # seconds between up presses
CHECK_WAIT = 0.3  # seconds after the last up before reading the box
CHECK_TIMEOUT = 2.0  # the box must show the amount, with OK highlighted, within this
POPUP_TIMEOUT = 8.0  # the relic popup must appear within this after buying
SETTLE = 1.0  # seconds the new row must look the same before going through it
SETTLE_TIMEOUT = 10.0  # the row must settle within this after appearing
SNAP = 8  # pixels: tiles that moved less than this count as not moved

RowLook = tuple[tuple[tuple[int, ...], ...], int | None]  # where the row's tiles are (rounded), which is selected
DONE_WAIT = 0.3  # seconds after the row is done before dismissing the popup
DISMISS_TIMEOUT = 3.0  # the popup must close within this after F
ROW_GONE_TIMEOUT = 3.0  # the popup closing in the middle of a row: stop if it doesn't come back within this


class Buyer:
    def __init__(self, pilot: AutoPilot, press: Callable[[str], None], read: Callable[[np.ndarray], Dialog],
                 rounds: int, amount: int, restart: Callable[[], None] = lambda: None):
        """
        press(key): "f" or "up" in the game. read(frame): the quantity box on the screen. restart(): have the reader
        remember the row from scratch (reader.LiveReader.start_over).
        """
        self.pilot = pilot
        self.press = press
        self.read = read
        self.restart = restart
        self.rounds = rounds
        self.amount = amount
        self.state = "start"  # start, shop, opening, counting, checking, buying, row, dismissing, done, stopped
        self.message = "starting"
        self.bought = 0  # purchases made
        self.log: list[str] = []
        self.since = 0.0  # when the current step started (a key was pressed, a screen showed...)
        self.gone_since: float | None = None  # since when the relic popup isn't showing
        self.ups_left = 0
        self.done_at: float | None = None  # when the auto pilot finished the current row
        self.steady: tuple[RowLook, float] | None = None  # after buying: how the row looks, and since when

    @property
    def running(self) -> bool:
        return self.state not in ("done", "stopped")

    def status(self) -> str:
        return f"Full auto  ·  bought {self.bought}/{self.rounds} x{self.amount}  ·  {self.message}  ·  " \
               f"{self.pilot.counts()}"

    def stop(self, why: str) -> None:
        if self.state != "stopped":
            self.state, self.message = "stopped", f"stopped: {why}"
            self.log.append(f"stopped: {why}")

    def step(self, scene: Scene | None, frame: np.ndarray, now: float) -> None:
        """Look at one frame (scene None: the relic popup isn't showing) and act if it's time to."""
        if not self.running:
            return
        if scene is None:
            self.gone_since = self.gone_since if self.gone_since is not None else now
        else:
            self.gone_since = None
        if self.state != "buying":  # while a new popup settles, the auto pilot isn't shown it yet
            self.pilot.step(scene, now)  # it sees every other frame, to notice new rows; it only acts in its own rows
            if self.pilot.state == "stopped":
                self.stop(f"auto mode {self.pilot.message}")
                return
        getattr(self, f"_{self.state}")(scene, frame, now)

    def _start(self, scene: Scene | None, frame: np.ndarray, now: float) -> None:
        # started on the popup: go through that row first; otherwise start by buying
        self._go("row" if scene is not None else "shop", now, "going through this row first" if scene else "")

    def _shop(self, scene: Scene | None, frame: np.ndarray, now: float) -> None:
        if scene is not None:  # a popup is showing after all (e.g. it hadn't closed yet): deal with it first
            self._go("row", now, "back in the relic popup")
            return
        if self.bought >= self.rounds:
            self.state, self.message = "done", f"done: bought {self.bought} times"
            self.log.append(self.message)
            return
        assert self.gone_since is not None
        self.message = "in the shop"
        if now - self.gone_since >= SHOP_WAIT and self._press("f"):
            self._go("opening", now, "F: buying the highlighted relic")

    def _opening(self, scene: Scene | None, frame: np.ndarray, now: float) -> None:
        if scene is not None:
            self.stop("the relic popup opened instead of the quantity box")
            return
        if now - self.since < OPEN_WAIT:
            return
        dialog = self.read(frame)
        if dialog.open:
            self.ups_left = self.amount - 1
            self._go("counting", now, f"setting the amount to {self.amount}")
        elif now - self.since > OPEN_TIMEOUT:
            self.stop(f"the quantity box didn't open after F; is the relic to buy highlighted? ({dialog.detail})")

    def _counting(self, scene: Scene | None, frame: np.ndarray, now: float) -> None:
        if self.ups_left > 0:
            if now - self.since >= KEY_GAP and self._press("up"):
                self.ups_left -= 1
                self.since = now
        elif now - self.since >= CHECK_WAIT:
            self._go("checking", now, "checking the quantity box")

    def _checking(self, scene: Scene | None, frame: np.ndarray, now: float) -> None:
        dialog = self.read(frame)
        if not dialog.open:
            self.stop(f"the quantity box closed ({dialog.detail})")
            return
        if dialog.shows(self.amount) and dialog.highlighted is True:
            if self._press("f"):
                self.bought += 1
                self.log.append(f"bought {self.amount} ({self.bought}/{self.rounds})")
                self._go("buying", now, "waiting for the relics")
            return
        if now - self.since > CHECK_TIMEOUT:
            if not dialog.shows(self.amount):
                why = f"the quantity box doesn't show {self.amount} (not enough Murk?)"
            elif dialog.highlighted is False:
                why = "OK isn't the highlighted button"
            else:
                why = "can't tell if OK is the highlighted button"
            self.stop(f"{why}; nothing bought ({dialog.detail})")

    def _buying(self, scene: Scene | None, frame: np.ndarray, now: float) -> None:
        if scene is None or not scene.tiles:
            self.steady = None
            if now - self.since > POPUP_TIMEOUT:
                self.stop("no relics appeared after buying (not enough Murk?)")
            return
        look = _row_look(scene)
        if self.steady is None or self.steady[0] != look:
            self.steady = (look, now)
            self.message = "waiting for the new relics to settle"
        elif now - self.steady[1] >= SETTLE:
            self.steady = None
            self.restart()  # remember the row from this settled view; the pilot sees it as a new row next frame
            self._go("row", now, "going through the new relics")
            return
        if now - self.since > POPUP_TIMEOUT + SETTLE_TIMEOUT:
            self.stop("the new relics never stopped moving")

    def _row(self, scene: Scene | None, frame: np.ndarray, now: float) -> None:
        if self.pilot.state != "done":
            self.message = self.pilot.message
            if self.gone_since is not None and now - self.gone_since > ROW_GONE_TIMEOUT:
                self.stop("the relic popup closed before the row was done")
            return
        if scene is None:  # the popup closed by itself (e.g. every relic was sold)
            self._go("shop", now, "row done")
            return
        if self.done_at is None:
            self.done_at, self.message = now, "row done"
        if now - self.done_at >= DONE_WAIT and self._press("f"):
            self._go("dismissing", now, "F: closing the popup")

    def _dismissing(self, scene: Scene | None, frame: np.ndarray, now: float) -> None:
        if scene is None:
            self._go("shop", now, "in the shop")
        elif now - self.since > DISMISS_TIMEOUT:
            self.stop("the relic popup didn't close after F")

    def _go(self, state: str, now: float, message: str) -> None:
        self.state, self.since, self.done_at = state, now, None
        if message:
            self.message = message

    def _press(self, key: str) -> bool:
        try:
            self.press(key)
            return True
        except Exception as error:  # e.g. the game isn't the active window: no key was sent
            self.stop(str(error))
            return False


def _row_look(scene: Scene) -> RowLook:
    """What the row looks like, roughly: where its tiles are and which is selected (small shifts don't count)."""
    tiles = tuple(tuple(round(v / SNAP) for v in tile) for tile in scene.tiles)
    return tiles, scene.selected
