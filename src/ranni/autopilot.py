"""
Auto mode (`ranni run --auto`): go through the Small Jar row by itself, selling the relics that score below a
threshold (pressing 3) and keeping the rest (pressing right to go on), until the last relic.

For each relic, in order:
  1. Wait for its effects to be read, and to stay the same for CONFIRM seconds (so a panel that is still changing,
     or the previous relic's panel, is never what gets judged).
  2. Judge it (judge()): below the threshold -> sell; otherwise keep. If any line of its effects matched nothing, or no
     effects were read at all, it's "unsure": kept, never sold, since its score may be wrong.
  3. Press the key, then wait until the game shows the result: after a sale, the next relic slides into the selected
     slot (new effects get read); after right, the selection moves one relic on. If nothing happens within
     TIMEOUT seconds, auto mode stops instead of guessing.
  4. It's done after the relic that is the last tile while the row's ">" arrow doesn't show (nothing more to the
     right).

It also stops when the popup closes or the row of relics can't be followed (screen/tracking.py) for a moment.
Ctrl+Alt+Space (live off) stops it at any time. dry_run judges everything but never sells: it only presses right.

The pilot only decides; pressing keys and forgetting sold relics are passed in, so it can be tested without a game.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable

from ranni.scan import Scene, score_text

CONFIRM = 0.3  # seconds a read must stay the same before it's judged
TIMEOUT = 3.0  # seconds to wait for the game to react to a key
SAME_TEXT_WAIT = 1.0  # after right: if the next relic reads exactly like the last one, accept it after this long
LOST = 1.5  # seconds without the popup or without knowing where we are in the row before giving up
NO_ARROW_FRAMES = 4  # the ">" arrow must be missing on this many frames in a row to count as gone


class AutoPilot:
    def __init__(self, threshold: float, press: Callable[[str], None], forget: Callable[[int], None],
                 dry_run: bool = False):
        """
        press(key): press "right" or "3" in the game. forget(place): the relic at this place of the row was sold, called
        once the game shows it gone.
        """
        self.threshold = threshold
        self.press = press
        self.forget = forget
        self.dry_run = dry_run
        self.state = "judge"  # judge, moving (pressed right), selling (pressed 3), done, stopped
        self.message = "waiting for the first relic's effects"
        self.kept = self.sold = self.unsure = 0
        self.log: list[str] = []  # one line per relic: what it was and what was done with it
        self.read_after = 0.0  # only reads made after this time count (after the last key press)
        self.acted_at = 0.0
        self.from_place = -1  # the place in the row where the last key was pressed
        self.last_relic = False  # the last key was for the row's last relic
        self.lost_since: float | None = None
        self.arrow: deque[bool] = deque(maxlen=NO_ARROW_FRAMES)

    @property
    def running(self) -> bool:
        return self.state not in ("done", "stopped")

    def status(self) -> str:
        """One line for the overlay."""
        sold = "would sell" if self.dry_run else "sold"
        counts = f"kept {self.kept}  ·  {sold} {self.sold}" + (f"  ·  unsure {self.unsure}" if self.unsure else "")
        mode = "Auto (dry run)" if self.dry_run else "Auto"
        return f"{mode}  ·  {self.message}  ·  {counts}"

    def stop(self, why: str) -> None:
        if self.running:
            self.state, self.message = "stopped", f"stopped: {why}"
            self.log.append(f"stopped: {why}")

    def step(self, scene: Scene | None, now: float) -> None:
        """Look at one frame (None: the popup isn't showing) and act if it's time to."""
        if not self.running:
            return
        if scene is None:
            self._lost(now, "the popup closed")
            return
        self.arrow.append(scene.more_right)
        place = _selected_place(scene)  # None while the row doesn't line up, e.g. just after a sale

        if self.state in ("moving", "selling"):
            if not self._arrived(scene, place, now):
                if now - self.acted_at >= TIMEOUT:
                    if self.last_relic:
                        self._finish()
                    else:
                        key = "right" if self.state == "moving" else "3"
                        self.stop(f"nothing changed after pressing {key}")
                return
            if self.state == "selling":  # only now: until the game shows the sale, the sold relic is still on screen
                self.forget(self.from_place)
            if self.last_relic:
                self._finish()
                return
            self.state, self.message = "judge", "reading the next relic"

        if place is None:
            self._lost(now, "lost track of the row of relics")
            return
        self.lost_since = None
        if self._ready(scene, now):
            self._act(scene, place, now)

    def _lost(self, now: float, why: str) -> None:
        """No popup, or lost in the row: wait a moment (it may be one bad frame), then give up."""
        if self.lost_since is None:
            self.lost_since = now
        elif now - self.lost_since >= LOST:
            self.stop(why)

    def _arrived(self, scene: Scene, place: int | None, now: float) -> bool:
        """Whether the game shows the result of the last key press."""
        new_read = scene.read_at > self.read_after
        if self.state == "selling":
            return new_read  # the next relic slid in: its effects were read
        if place is None or place != self.from_place + 1:
            return False
        if not new_read and now - self.acted_at >= SAME_TEXT_WAIT:  # it reads exactly like the last one
            self.read_after = scene.read_at - 1e-9  # so that read counts as this relic's
            return True
        return new_read

    def _ready(self, scene: Scene, now: float) -> bool:
        """A read of the selected relic, made after the last key press, that has stayed the same for CONFIRM."""
        return (scene.read_at > self.read_after and scene.steady and now - scene.read_at >= CONFIRM
                and bool(scene.lines))

    def _act(self, scene: Scene, place: int, now: float) -> None:
        verdict, why = judge(scene, self.threshold)
        name = scene.lines[0].text if scene.lines else "?"
        last = scene.selected == len(scene.tiles) - 1 and len(self.arrow) == NO_ARROW_FRAMES and not any(self.arrow)
        sell = verdict == "sell"
        if verdict == "sell":
            self.sold += 1
        elif verdict == "keep":
            self.kept += 1
        else:
            self.unsure += 1
        done = "would sell" if sell and self.dry_run else "sold" if sell else "kept"
        self.message = f"#{place + 1} {name}: {why} -> {done}"
        self.log.append(f"#{place + 1:<3} {name}  ·  {why}  ->  {done}")

        self.from_place, self.acted_at, self.read_after, self.last_relic = place, now, now, last
        if sell and not self.dry_run:
            if self._press("3"):
                self.state = "selling"
        elif last:  # kept the last relic: nothing more to do
            self._finish()
        elif self._press("right"):
            self.state = "moving"

    def _press(self, key: str) -> bool:
        try:
            self.press(key)
            return True
        except Exception as error:  # e.g. the game isn't the active window: no key was sent
            self.stop(str(error))
            return False

    def _finish(self) -> None:
        self.state = "done"
        self.message = "done: that was the last relic"
        self.log.append("done")


def judge(scene: Scene, threshold: float) -> tuple[str, str]:
    """
    "sell", "keep" or "unsure", and why. Unsure when the read may be wrong: no effects found, or a line that is
    neither the relic's name nor part of an effect (it matched nothing, so the score could be missing an effect).
    """
    if not scene.effects:
        return "unsure", "no effects read"
    used = {i for effect in scene.effects for i in effect.lines}
    unmatched = [i for i in range(1, len(scene.lines)) if i not in used]  # line 0 is the relic's name
    if unmatched:
        return "unsure", f"line {unmatched[0] + 1} matched no effect ({scene.lines[unmatched[0]].text!r})"
    score = scene.score
    if score is None:
        return "unsure", "not scored (no builds?)"
    if score.total is None:
        if not score.ruled_out_by:
            return "unsure", "not scored (no builds?)"
        return "sell", "ruled out by every build"
    text = f"score {score_text(score)}"
    if score.total < threshold:
        return "sell", f"{text} < {threshold:g}"
    return "keep", f"{text} >= {threshold:g}"


def _selected_place(scene: Scene) -> int | None:
    if scene.selected is None or scene.selected >= len(scene.places):
        return None
    return scene.places[scene.selected]
