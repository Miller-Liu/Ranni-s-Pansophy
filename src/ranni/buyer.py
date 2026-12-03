"""
Full auto (`ranni run --auto 8 --buy 5 --amount 10`): buy relics in the Small Jar Bazaar shop, go through each batch,
and buy again, ROUNDS times. Your keyboard and mouse are locked out meanwhile (lock.py); Ctrl+Alt+Space stops.

Before starting, highlight the relic you want to buy in the shop (normal, deep, ...). Buying is done blind, on timers,
without reading the shop's quantity box:
  1. shop      The relic popup has been gone for SHOP_WAIT: press F (opens the quantity box for the highlighted relic),
               wait OPEN_WAIT, set the amount with arrows (the box starts at 1: up AMOUNT - 1 times for 2-5; for 6-10
               down, since 1 wraps around to 10: 10 is one down, 6 is five), wait CONFIRM_WAIT, press F (buy).
  2. waiting   Wait for the relic popup (POPUP_TIMEOUT, else stop: probably not enough Murk).
  3. settling  Wait for its relics to stop moving (it opens with an animation): the row must look the same for SETTLE.
               With skip_animation, press F once as soon as the relics are seen moving, to skip the animation. Only
               then: on a popup that has stopped moving, F would close it instead.
               Then the reader remembers the row from scratch (restart), for the overlay's scores.
  4. row       A BatchPilot (batch.py) goes through exactly AMOUNT relics: sells below the score, keeps the rest.
  5. dismiss   Press F to close the popup (unless it closed by itself: everything sold), and back to 1.
The one thing still checked on screen besides the relics' effects is whether the relic popup is showing: 3 and right
are only pressed while it is, and F only at the steps above. Ctrl+Alt+Space stops everything.

Pausing: keys are only sent while the game is in front. If it isn't (e.g. a touchpad gesture opened Task View, which
the input lock can't block), full auto pauses: nothing is pressed, the lock lets go, and the waits stop counting.
resume() (Ctrl+Alt+Space, once the game is back in front) goes on from the same step, each wait starting over.

The buyer only decides; pressing keys is passed in, so it can be tested without a game.
"""

from __future__ import annotations

from collections.abc import Callable

from ranni.batch import BatchPilot, Tally
from ranni.keys import NotInGame
from ranni.scan import Scene

SHOP_WAIT = 0.8  # seconds the popup must be gone before buying (its closing animation)
OPEN_WAIT = 0.8  # seconds after F for the quantity box to open
KEY_GAP = 0.15  # seconds between arrow presses
CONFIRM_WAIT = 0.4  # seconds after the last arrow before F
MAX_AMOUNT = 10  # the most the quantity box goes to; down from 1 wraps around to it
POPUP_TIMEOUT = 8.0  # the relic popup must appear within this after buying
SETTLE = 1.0  # seconds the new row must look the same before going through it
SETTLE_TIMEOUT = 10.0  # the row must settle within this after appearing
SNAP = 8  # pixels: tiles that moved less than this count as not moved
DONE_WAIT = 0.3  # seconds after the batch is done before dismissing the popup
DISMISS_TIMEOUT = 3.0  # the popup must close within this after F
GONE_TIMEOUT = 3.0  # the popup gone this long in the middle of a batch: take it as closed (all sold)

RowLook = tuple[tuple[tuple[int, ...], ...], int | None]  # where the row's tiles are (rounded), which is selected


class Buyer:
    def __init__(self, threshold: float, press: Callable[[str], None], rounds: int, amount: int,
                 forget: Callable[[int], None] = lambda place: None, restart: Callable[[], None] = lambda: None,
                 skip_animation: bool = False, in_game: Callable[[], bool] = lambda: True):
        """
        threshold: sell relics scoring below it. press(key): "f", "up", "down", "3" or "right" in the game.
        amount: 1 to MAX_AMOUNT. skip_animation: press F once more after buying, to skip the opening animation.
        in_game(): whether the game is in front (if not, it pauses).
        forget(place): a relic of the reader's row was sold. restart(): have the reader remember the row from scratch.
        """
        self.threshold = threshold
        self.press = press
        self.rounds = rounds
        self.amount = amount
        self.forget = forget
        self.restart = restart
        self.skip_animation = skip_animation
        self.in_game = in_game
        self.paused = False
        self.skipped = False  # this round's skip F was pressed
        self.state = "start"  # start, shop, buying, waiting, settling, row, dismissing, done, stopped
        self.message = "starting"
        self.bought = 0  # purchases made
        self.log: list[str] = []
        self.tally = Tally()
        self.pilot: BatchPilot | None = None
        self.since = 0.0  # when the current step started
        self.keys: list[tuple[str, float]] = []  # buying: keys still to press, each with the wait before it
        self.bought_at = 0.0
        self.gone_since: float | None = None  # since when the relic popup isn't showing
        self.steady: tuple[RowLook, float] | None = None  # settling: how the row looks, and since when
        self.done_at: float | None = None  # when the batch was done

    @property
    def running(self) -> bool:
        return self.state not in ("done", "stopped")

    def status(self) -> str:
        return f"Full auto  ·  bought {self.bought}/{self.rounds} x{self.amount}  ·  {self.message}  ·  {self.tally}"

    def stop(self, why: str) -> None:
        if self.running:
            self.state, self.message = "stopped", f"stopped: {why}"
            self.log.append(self.message)

    def pause(self, why: str) -> None:
        if self.running and not self.paused:
            self.paused = True
            self.message = f"paused: {why}. Click back into the game, then Ctrl+Alt+Space to resume"
            self.log.append(f"paused: {why}")

    def resume(self, now: float) -> bool:
        """Go on after a pause, if the game is in front again. Every wait starts over."""
        if not self.paused:
            return False
        if not self.in_game():
            self.message = "still paused: click back into the game first, then Ctrl+Alt+Space"
            return False
        self.paused = False
        self.since, self.gone_since, self.steady, self.done_at = now, None, None, None
        if self.pilot is not None:
            self.pilot.resume(now)
        self.message = "resumed"
        self.log.append("resumed")
        return True

    def step(self, scene: Scene | None, now: float) -> None:
        """Look at one frame (scene None: the relic popup isn't showing) and act if it's time to."""
        if not self.running or self.paused:
            return
        if not self.in_game():
            self.pause("the game isn't in front")
            return
        if scene is None:
            self.gone_since = self.gone_since if self.gone_since is not None else now
        else:
            self.gone_since = None
        try:
            getattr(self, f"_{self.state}")(scene, now)
        except NotInGame:
            self.pause("the game isn't in front")

    def _start(self, scene: Scene | None, now: float) -> None:
        if scene is None:
            self._go("shop", now, "in the shop")
        else:  # started on an open popup: go through it as a batch of AMOUNT first
            self._new_batch(0.0)  # the read already on screen counts
            self._go("row", now, f"going through this popup's relics first (as {self.amount})")

    def _shop(self, scene: Scene | None, now: float) -> None:
        if scene is not None:  # a popup is showing after all (it hadn't closed yet): wait for it to close
            self.message = "waiting for the popup to close"
            return
        if self.bought >= self.rounds:
            self.state, self.message = "done", f"done: bought {self.bought} times"
            self.log.append(self.message)
            return
        assert self.gone_since is not None
        if now - self.gone_since >= SHOP_WAIT:
            arrows = amount_keys(self.amount)
            self.keys = [("f", 0.0)] + [(key, OPEN_WAIT if i == 0 else KEY_GAP) for i, key in enumerate(arrows)] + \
                        [("f", CONFIRM_WAIT if arrows else OPEN_WAIT + CONFIRM_WAIT)]
            self._go("buying", now, f"buying {self.amount}")

    def _buying(self, scene: Scene | None, now: float) -> None:
        if scene is not None:
            self.stop("the relic popup showed up before the purchase was confirmed")
            return
        key, wait = self.keys[0]
        if now - self.since < wait or not self._press(key):
            return
        self.keys.pop(0)
        self.since = now
        if not self.keys:
            self.bought += 1
            self.bought_at = now
            self.skipped = False
            self.log.append(f"bought {self.amount} ({self.bought}/{self.rounds})")
            self._go("waiting", now, "waiting for the relics")

    def _waiting(self, scene: Scene | None, now: float) -> None:
        if scene is not None and scene.tiles:
            self.steady = None
            self._go("settling", now, "waiting for the new relics to settle")
        elif now - self.since > POPUP_TIMEOUT:
            self.stop("no relics appeared after buying (not enough Murk? the quantity box may still be open)")

    def _settling(self, scene: Scene | None, now: float) -> None:
        if scene is None or not scene.tiles:
            self.steady = None
            if now - self.since > POPUP_TIMEOUT:
                self.stop("the relic popup went away before its relics settled")
            return
        look = _row_look(scene)
        if self.steady is None or self.steady[0] != look:
            moving = self.steady is not None  # it looked different on the last frame: the animation is playing
            self.steady = (look, now)
            if moving and self.skip_animation and not self.skipped:
                self.skipped = True
                if self._press("f"):
                    self.log.append("F: skipping the opening animation")
        elif now - self.steady[1] >= SETTLE:
            self.restart()
            self._new_batch(self.bought_at)
            self._go("row", now, "going through the new relics")
            return
        if now - self.since > SETTLE_TIMEOUT:
            self.stop("the new relics never stopped moving")

    def _row(self, scene: Scene | None, now: float) -> None:
        pilot = self.pilot
        assert pilot is not None
        pilot.step(scene, now)
        if pilot.state == "stopped":
            self.stop(pilot.message.removeprefix("stopped: "))
            return
        if pilot.running:
            self.message = pilot.message
            if self.gone_since is not None and now - self.gone_since > GONE_TIMEOUT:
                self.log.append("the popup closed during the batch; taking it as done")
                self._go("shop", now, "in the shop")
            return
        if scene is None:  # the popup closed by itself (everything was sold)
            self._go("shop", now, "batch done")
            return
        if self.done_at is None:
            self.done_at, self.message = now, "batch done"
        if now - self.done_at >= DONE_WAIT and self._press("f"):
            self._go("dismissing", now, "F: closing the popup")

    def _dismissing(self, scene: Scene | None, now: float) -> None:
        if scene is None:
            self._go("shop", now, "in the shop")
        elif now - self.since > DISMISS_TIMEOUT:
            self.stop("the relic popup didn't close after F")

    def _new_batch(self, since: float) -> None:
        self.pilot = BatchPilot(self.amount, self.threshold, self.press, self.forget, self.log, self.tally, since)

    def _go(self, state: str, now: float, message: str) -> None:
        self.state, self.since, self.done_at = state, now, None
        if message:
            self.message = message

    def _press(self, key: str) -> bool:
        try:
            self.press(key)
            return True
        except NotInGame:
            raise  # step() pauses; nothing was sent
        except Exception as error:  # e.g. Windows refused the key: no key was sent
            self.stop(str(error))
            return False


def amount_keys(amount: int) -> list[str]:
    """The arrows that take the quantity box from 1 to amount: up for 2-5, down (wrapping from 1 to 10) for 6-10."""
    if amount <= MAX_AMOUNT // 2:
        return ["up"] * (amount - 1)
    return ["down"] * (MAX_AMOUNT + 1 - amount)


def _row_look(scene: Scene) -> RowLook:
    """What the row looks like, roughly: where its tiles are and which is selected (small shifts don't count)."""
    tiles = tuple(tuple(round(v / SNAP) for v in tile) for tile in scene.tiles)
    return tiles, scene.selected
