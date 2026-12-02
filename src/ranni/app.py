"""Live mode: hotkey -> capture -> reader -> overlay. Windows only.

UNTESTED: written on macOS.

Threads:
  main      the overlay (Tk must stay on one thread); checks for new results every 50 ms
  hotkeys   waits for Ctrl+Alt+Space (live on/off) and Ctrl+Alt+End (quit); no CPU while waiting
  scanner   while live: capture -> LiveReader (reader.py) -> hand the result to the overlay, ~10 times a second.
            While the Small Jar popup isn't showing, only the cheap check runs and a small "waiting" line shows.
            While not live it does nothing at all (not even the check), so Ranni costs the game nothing.
            With --auto, each time live is turned on a new AutoPilot (autopilot.py) goes through the row from the
            selected relic, pressing keys from this thread; turning live off stops it.
            With --buy too, a Buyer (buyer.py) drives the AutoPilot: buy in the shop, go through the row, dismiss,
            again.
"""

from __future__ import annotations

import queue
import signal
import threading
import time
import traceback

import numpy as np

from ranni.screen.capture import open_capture
from ranni.relics.manager import EffectManager
from ranni.overlay.hotkeys import MOD_ALT, MOD_CONTROL, VK_END, VK_SPACE, Hotkeys
from ranni.screen.dialog import Dialog, read_dialog
from ranni.screen.ocr import OcrEngine, default_engine
from ranni.overlay import open_overlay
from ranni.overlay.view import debug_report, debug_view, live_view, status_chip
from ranni.autopilot import AutoPilot
from ranni.buyer import Buyer
from ranni.reader import LiveReader
from ranni.scan import Scene
from ranni.relics.builds import Scorer
from ranni.screen.regions import ScreenLayout

WAITING = "Ranni  ·  waiting for Small Jar Bazaar"


def run(manager: EffectManager, scorer: Scorer | None, layout: ScreenLayout, capture_kind: str = "auto",
        interval: float = 0.1, show_text_boxes: bool = False, ui: str = "tk", debug: bool = False,
        sell_below: float | None = None, dry_run: bool = False, buy: tuple[int, int] | None = None) -> None:
    """
    debug: also show how Ranni got there (overlay/view.py debug_view), and print every read to the console.
    sell_below: auto mode: sell relics scoring below this, keep the rest, until the last relic (autopilot.py).
    dry_run: auto mode presses right only, never sells.
    buy: full auto (buyer.py), (rounds, amount): buy `amount` of the highlighted shop relic, `rounds` times.
    """
    overlay = open_overlay(ui)  # before any capture: it makes the process see real pixels
    if not overlay.hidden_from_capture:
        print("warning: this Windows version can't hide the overlay from capture; "
              "Ranni may detect its own boxes")

    events: queue.Queue[str] = queue.Queue()
    results: queue.Queue[Scene | str] = queue.Queue()  # a finished scan, or an error message
    live, stop = threading.Event(), threading.Event()
    session = [0]  # counts how many times live was turned on: a new auto mode run each time

    hotkeys = Hotkeys([
        (MOD_CONTROL | MOD_ALT, VK_SPACE, lambda: events.put("toggle")),
        (MOD_CONTROL | MOD_ALT, VK_END, lambda: events.put("quit")),
    ])
    hotkeys.start()
    for error in hotkeys.errors:
        print("warning:", error)
    auto = (sell_below, dry_run, session, buy) if sell_below is not None else None
    scanner = threading.Thread(target=_scan_loop, args=(manager, scorer, layout, capture_kind, interval, live, stop,
                                                        results, debug, auto), daemon=True, name="scanner")
    scanner.start()
    signal.signal(signal.SIGINT, lambda *_: events.put("quit"))  # Ctrl+C in the console

    def tick() -> None:
        while not events.empty():
            event = events.get()
            if event == "quit":
                overlay.quit()
                return
            if live.is_set():
                live.clear()
                overlay.draw([])
                print("live: off")
            else:
                session[0] += 1
                live.set()
                overlay.draw([status_chip(overlay.size(), "Ranni  ·  starting...")])
                print("live: on")
        latest = None
        while not results.empty():
            latest = results.get()
        if latest is not None and live.is_set():
            if isinstance(latest, str):
                overlay.draw([status_chip(overlay.size(), latest)])  # not detected: only the status line
            elif debug:
                overlay.draw(live_view(latest, _status(latest.timings, True)) + debug_view(latest, layout))
            else:
                overlay.draw(live_view(latest, _status(latest.timings, False), show_text_boxes))
        overlay.after(50 if live.is_set() else 200, tick)

    print("Ranni is running.  Ctrl+Alt+Space: live overlay on/off   Ctrl+Alt+End (or Ctrl+C): quit")
    if buy is not None:
        print(f"FULL AUTO: once live, Ranni BUYS {buy[1]} of the relic highlighted in the shop (F, up, F), {buy[0]} "
              f"times,\n  SELLS relics scoring below {sell_below:g} from each batch, and closes the popup (F).\n"
              "  Start in the Small Jar shop with the relic to buy highlighted and the game in front. "
              "Ctrl+Alt+Space stops it.")
    elif sell_below is not None:
        what = "only presses right (dry run)" if dry_run else f"SELLS relics scoring below {sell_below:g} (presses 3)"
        print(f"AUTO MODE: once live, Ranni {what} and goes right until the last relic.\n"
              "  Start with the game in front and the first relic to check selected. Ctrl+Alt+Space stops it.")
    overlay.after(50, tick)
    try:
        overlay.run()
    finally:
        stop.set()
        live.set()  # wake the scanner so it can exit
        hotkeys.stop()
        scanner.join(timeout=3)
        overlay.close()


def _status(timings: dict[str, float], detailed: bool) -> str:
    """The status line while the popup is showing: how long a frame took (detailed: each step too)."""
    total = timings.get("total", 0)
    if not detailed:
        return f"Ranni  ·  {total:.0f} ms  ·  Ctrl+Alt+Space: off"
    parts = [f"{step} {ms:.1f}" if ms < 10 else f"{step} {ms:.0f}" for step, ms in timings.items() if step != "total"]
    return f"Ranni  ·  {'  '.join(parts)}  ·  total {total:.0f} ms  ·  Ctrl+Alt+Space: off"


def _scan_loop(manager: EffectManager, scorer: Scorer | None, layout: ScreenLayout, capture_kind: str,
               interval: float, live: threading.Event, stop: threading.Event,
               results: queue.Queue[Scene | str], debug: bool,
               auto: tuple[float, bool, list[int], tuple[int, int] | None] | None) -> None:
    capture = engine = reader = None
    pilot: AutoPilot | None = None
    buyer: Buyer | None = None
    pilot_session = 0
    logged = bought_logged = 0  # how many of the pilot's / buyer's log lines were printed
    try:
        while not stop.is_set():
            if not live.wait(timeout=0.5) or stop.is_set():
                continue
            started = time.perf_counter()
            try:
                if capture is None:
                    capture = open_capture(capture_kind)
                    print(f"capture: {capture.name}")
                    try:
                        engine = default_engine()
                    except Exception as error:
                        print(f"OCR unavailable ({error}); showing relics only")
                    reader = LiveReader(layout, engine, manager, scorer)
                assert reader is not None
                if auto is not None and auto[2][0] != pilot_session:  # live was turned on (again): a new run
                    pilot_session, logged, bought_logged = auto[2][0], 0, 0
                    pilot = _new_pilot(auto[0], auto[1], reader)
                    buyer = _new_buyer(pilot, engine, auto[3], reader) if auto[3] is not None else None
                frame = capture.grab()
                grabbed = time.perf_counter()
                scene = reader.look(frame)
                if buyer is not None:
                    buyer.step(scene, frame, time.monotonic())
                elif pilot is not None:
                    pilot.step(scene, time.monotonic())
                if pilot is not None:
                    for line in pilot.log[logged:]:
                        print(f"auto: {line}", flush=True)
                    logged = len(pilot.log)
                if buyer is not None:
                    for line in buyer.log[bought_logged:]:
                        print(f"full auto: {line}", flush=True)
                    bought_logged = len(buyer.log)
                driver = buyer or pilot
                if scene is None:
                    results.put(f"Ranni  ·  {buyer.status()}" if buyer is not None else
                                WAITING + (f"  ·  {pilot.status()}" if pilot is not None else ""))
                else:
                    scene.timings = {"capture": (grabbed - started) * 1000, **scene.timings}
                    if driver is not None:
                        scene.auto = (driver.state, driver.status())
                    results.put(scene)
                    if debug and "read" in scene.timings:  # a new read of the effects area
                        print(debug_report(scene), flush=True)
            except Exception as error:
                traceback.print_exc()
                results.put(f"Ranni error: {error}  (details in the console)")
                time.sleep(1)
            time.sleep(max(0.0, interval - (time.perf_counter() - started)))
    finally:
        if capture is not None:
            capture.close()


def _new_buyer(pilot: AutoPilot, engine: OcrEngine | None, buy: tuple[int, int], reader: LiveReader) -> Buyer:
    from ranni import keys

    rounds, amount = buy

    def read(frame: np.ndarray) -> Dialog:
        if engine is None:
            return Dialog(False, detail="no OCR: the quantity box can't be read")
        return read_dialog(frame, engine)
    return Buyer(pilot, keys.press, read, rounds, amount,
                 lambda: reader.start_over("full auto: the new relics settled"))


def _new_pilot(sell_below: float, dry_run: bool, reader: LiveReader) -> AutoPilot:
    from ranni import keys

    return AutoPilot(sell_below, keys.press, reader.row.remove, dry_run)
