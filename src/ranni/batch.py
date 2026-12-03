"""
Full auto's pilot (buyer.py): go through one batch of relics that was just bought, by counting.

Full auto knows how many relics it bought, so unlike auto mode (autopilot.py) it doesn't need to keep track of where it
is in the row (icons, the ">" arrow): it goes through exactly `count` relics from the selected one. For each:
  1. Wait for a read of the effects area made after the last key press, that has stayed the same for CONFIRM.
  2. Judge it (autopilot.judge): below the threshold -> sell (3); otherwise keep (right). Unsure -> keep.
  3. Wait for the game to show the next relic (a new read). If the panel doesn't change within SAME_TEXT_WAIT, the next
     relic reads exactly like the last one (or the key got lost): go on anyway. Whatever is sold is always the relic
     that was just judged on screen, so being off by one only means a relic at the end is left unjudged (kept).
After the last one it's done. The popup closing after a sale means every relic was sold: done too.

Keys are only pressed on frames where the popup shows (step() is given a scene), never in the shop.
If the game isn't in front, press() raises NotInGame: nothing was sent or recorded, and it's passed on to the buyer,
which pauses (resume() then restarts the waits).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from ranni.autopilot import judge
from ranni.keys import NotInGame
from ranni.scan import Scene

CONFIRM = 0.3  # seconds a read must stay the same before it's judged
SAME_TEXT_WAIT = 1.0  # after a key: no new read within this -> the next relic reads the same; go on
STALL = 4.0  # waiting this long for a usable read of a relic (e.g. OCR read no text): judge what there is (unsure)


@dataclass
class Tally:
    """Relics kept / sold / kept because unsure, over every batch."""

    kept: int = 0
    sold: int = 0
    unsure: int = 0

    def __str__(self) -> str:
        return f"kept {self.kept}  ·  sold {self.sold}" + (f"  ·  unsure {self.unsure}" if self.unsure else "")


class BatchPilot:
    def __init__(self, count: int, threshold: float, press: Callable[[str], None], forget: Callable[[int], None],
                 log: list[str], tally: Tally, since: float):
        """
        count: relics in the batch. press(key): "3" or "right" in the game. forget(place): the relic at this place of
        the reader's row was sold (keeps the overlay's scores in place). log, tally: shared with the buyer.
        since: only reads made after this time count (when the batch was bought).
        """
        self.count = count
        self.threshold = threshold
        self.press = press
        self.forget = forget
        self.log = log
        self.tally = tally
        self.state = "judge"  # judge, moving (pressed right), selling (pressed 3), done, stopped
        self.message = "reading the first relic"
        self.index = 0  # which relic of the batch is being judged, 0 = the first
        self.read_after = since
        self.waiting_since: float | None = None  # when the current relic started being waited for (first frame)
        self.acted_at = 0.0
        self.place: int | None = None  # where the sold relic was in the reader's row, to forget it

    @property
    def running(self) -> bool:
        return self.state not in ("done", "stopped")

    def step(self, scene: Scene | None, now: float) -> None:
        """Look at one frame (None: the popup isn't showing) and act if it's time to."""
        if not self.running:
            return
        if self.waiting_since is None:
            self.waiting_since = now
        if scene is None:
            if self.state == "selling":  # the popup closed with the sale: that was the last relic in it
                self._forget()
                self._finish("every relic was sold")
            else:
                self.message = "waiting for the popup"
            return
        if self.state in ("moving", "selling"):
            new_read = scene.read_at > self.read_after
            if not new_read and now - self.acted_at < SAME_TEXT_WAIT:
                return
            if self.state == "selling":
                self._forget()
            if not new_read:  # the panel didn't change: take the read on screen as the next relic's
                self.read_after = scene.read_at - 1e-9
            self.index += 1
            if self.index >= self.count:
                self._finish(f"went through all {self.count}")
                return
            self.state, self.waiting_since, self.message = "judge", now, f"reading relic {self.index + 1}"
        ready = (scene.read_at > self.read_after and scene.steady and now - scene.read_at >= CONFIRM
                 and bool(scene.lines))
        stalled = scene.read_at > 0 and now - self.waiting_since >= STALL
        if ready or stalled:
            self._act(scene, now)

    def _act(self, scene: Scene, now: float) -> None:
        verdict, why = judge(scene, self.threshold)
        name = scene.lines[0].text if scene.lines else "?"
        sell = verdict == "sell"
        n = self.index + 1
        last_kept = not sell and n >= self.count  # kept the last one: nothing more to press
        if not last_kept and not self._press("3" if sell else "right"):
            return
        if sell:
            self.tally.sold += 1
        elif verdict == "keep":
            self.tally.kept += 1
        else:
            self.tally.unsure += 1
        self.message = f"{n}/{self.count} {name}: {why} -> {'sold' if sell else 'kept'}"
        self.log.append(f"{n:>2}/{self.count}  {name}  ·  {why}  ->  {'sold' if sell else 'kept'}")
        self.acted_at, self.read_after = now, now
        if sell:
            self.place = scene.places[scene.selected] if scene.selected is not None and \
                scene.selected < len(scene.places) else None
            self.state = "selling"
        elif last_kept:
            self._finish(f"went through all {self.count}")
        else:
            self.state = "moving"

    def resume(self, now: float) -> None:
        """After a pause: whatever was being waited for gets its full wait again."""
        self.waiting_since = self.acted_at = now

    def _forget(self) -> None:
        if self.place is not None:
            self.forget(self.place)
            self.place = None

    def _finish(self, why: str) -> None:
        self.state, self.message = "done", f"batch done ({why})"
        self.log.append(self.message)

    def _press(self, key: str) -> bool:
        try:
            self.press(key)
            return True
        except NotInGame:
            raise  # the buyer pauses
        except Exception as error:  # e.g. Windows refused the key: no key was sent
            self.state, self.message = "stopped", f"stopped: {error}"
            self.log.append(self.message)
            return False
