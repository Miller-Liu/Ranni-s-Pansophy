"""Command line.

    ranni scan <image> [--debug]     one screenshot: tiles, selected relic, effects, score
    ranni setup small_jar            draw where things are on that screen, live over the game (Windows)
    ranni test                       runs over the game, pops up only while a set-up screen is detected (Windows)
    ranni run [--ui qt] [--debug]    live overlay (Windows): Ctrl+Alt+Space on/off, Ctrl+Alt+End quit
    ranni run --auto 8 [--dry-run]   also go through the row by itself, selling relics scoring below 8
    ranni run --auto 8 --buy 5 [--amount 10]   full auto: buy in the shop, sell/keep, close, 5 times
    ranni relics [--build TEXT]      read your relics from the save (read-only), print the best loadout per build
    ranni relics --check             list the save's effect texts that effects.json words differently
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import cv2

from ranni.relics.manager import EffectManager
from ranni.relics.builds import Scorer

UIS = ["tk", "qt"]  # same as ranni.overlay.UIS (not imported here, to keep `ranni scan` light)
SCREENS = ["small_jar"]  # screens `ranni setup` knows (overlay/setup.py imports tkinter, so it isn't imported here)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ranni")
    parser.add_argument("--builds", type=Path, default=Path("settings/builds.json"))
    parser.add_argument("--effects", type=Path, default=Path("settings/effects.json"))
    parser.add_argument("--deep-effects", type=Path, default=Path("settings/deep_effects.json"))
    parser.add_argument("--layout", type=Path, default=Path("settings/layout.json"))
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("scan", help="scan one screenshot file")
    p.add_argument("image", type=Path)
    p.add_argument("--debug", action="store_true", help="save debug/<name>/scene.png with everything drawn")

    p = sub.add_parser("setup", help="draw where things are on a screen, live over the game (Windows)")
    p.add_argument("screen", choices=list(SCREENS))
    p.add_argument("--capture", choices=["auto", "dxcam", "mss"], default="auto")

    p = sub.add_parser("test", help="runs over the game, pops up only while a set-up screen is detected (Windows)")
    p.add_argument("--capture", choices=["auto", "dxcam", "mss"], default="auto")
    p.add_argument("--ui", choices=UIS, default="tk", help="overlay window: tk (plain) or qt (smooth, animated)")

    p = sub.add_parser("run", help="live overlay (Windows)")
    p.add_argument("--capture", choices=["auto", "dxcam", "mss"], default="auto")
    p.add_argument("--interval", type=float, default=0.1, help="seconds between looks at the screen while live")
    p.add_argument("--ui", choices=UIS, default="tk", help="overlay window: tk (plain) or qt (smooth, animated)")
    p.add_argument("--text-boxes", action="store_true", help="outline every line of text OCR found")
    p.add_argument("--auto", type=float, metavar="SCORE", dest="sell_below",
                   help="auto mode: go through the row by itself, selling (3) relics scoring below SCORE "
                        "and keeping the rest (right), until the last relic")
    p.add_argument("--dry-run", action="store_true", help="with --auto: never sell, only press right")
    p.add_argument("--buy", type=int, metavar="ROUNDS",
                   help="with --auto: full auto: buy the relic highlighted in the shop, go through the batch, close "
                        "it, ROUNDS times")
    p.add_argument("--amount", type=int, default=10, help="with --buy: how many to buy each time, 1-10 (default 10)")
    p.add_argument("--skip-animation", action="store_true",
                   help="with --buy: press F once more after buying, to skip the relics' opening animation")
    p.add_argument("--debug", action="store_true",
                   help="show how Ranni got its answer (layout, relics, OCR lines, matches, points) and print each read")

    p = sub.add_parser("relics", help="read your relics from the save file (read-only) and print the best loadouts")
    p.add_argument("--save", type=Path, help="the save file (default: the newest %%APPDATA%%/Nightreign/*/NR0000.sl2)")
    p.add_argument("--profile", help="which profile in the save: its number (1-10) or name (default: the first)")
    p.add_argument("--build", help="only builds whose name contains this, e.g. Duchess")
    p.add_argument("--mode", choices=["normal", "deep", "both"], default="both",
                   help="normal: 3 slots; deep: Deep of Night, 3 + 3 deep slots; both (default)")
    p.add_argument("--top", type=int, default=3, help="how many vessels to show per build (the best one in full)")
    p.add_argument("--check", action="store_true",
                   help="list the effect texts from the save that effects.json words differently or doesn't have")

    args = parser.parse_args(argv)
    if args.cmd == "setup":
        if sys.platform != "win32":
            raise SystemExit("`ranni setup` needs Windows (it draws over the game)")
        from ranni.overlay.setup import setup

        setup(args.layout, args.screen, args.capture)
        return 0
    if args.cmd == "test":
        if sys.platform != "win32":
            raise SystemExit("`ranni test` needs Windows (it draws over the game)")
        from ranni.overlay.detection import show_detection

        show_detection(args.layout, args.capture, args.ui)
        return 0

    manager = EffectManager(args.effects, args.deep_effects)
    scorer = Scorer(args.builds, manager) if args.builds.exists() else None
    if scorer is None:
        print(f"note: no builds loaded from {args.builds}; relics won't be scored")

    if args.cmd == "relics":
        from ranni.loadout_report import relics_report

        return relics_report(manager, scorer, args.save, args.profile, args.build, args.mode, args.top, args.check)

    if args.cmd == "run":
        if sys.platform != "win32":
            raise SystemExit("`ranni run` needs Windows (screen capture, hotkeys and overlay are Windows-only)")
        from ranni.app import run
        from ranni.screen.regions import LayoutFile

        layout = LayoutFile(args.layout).screens.get("small_jar")
        if layout is None:
            raise SystemExit(f"No Small Jar layout in {args.layout} yet: run `ranni setup small_jar` first")
        if args.dry_run and args.sell_below is None:
            raise SystemExit("--dry-run goes with --auto SCORE")
        if args.buy is not None:
            if args.sell_below is None:
                raise SystemExit("--buy goes with --auto SCORE (it sells from each batch it buys)")
            if args.dry_run:
                raise SystemExit("--buy can't be a dry run (buying spends Murk); try --auto SCORE --dry-run first")
            if args.buy < 1:
                raise SystemExit("--buy must be at least 1")
            if not 1 <= args.amount <= 10:
                raise SystemExit("--amount must be 1 to 10 (the most the shop's quantity box goes to)")
        if args.skip_animation and args.buy is None:
            raise SystemExit("--skip-animation goes with --buy")
        buy = (args.buy, args.amount) if args.buy is not None else None
        run(manager, scorer, layout, args.capture, args.interval, args.text_boxes, args.ui, args.debug,
            args.sell_below, args.dry_run, buy, args.skip_animation)
        return 0
    return _scan_file(args, manager, scorer)


def _scan_file(args: argparse.Namespace, manager: EffectManager, scorer: Scorer | None) -> int:
    from ranni.overlay.draw import draw_scene
    from ranni.screen.ocr import default_engine
    from ranni.scan import scan, summary

    image = cv2.imread(str(args.image), cv2.IMREAD_COLOR)
    if image is None:
        raise SystemExit(f"cannot read {args.image} (use PNG/JPG/WebP)")
    engine = default_engine()
    if engine is None:
        print("note: no OCR on this platform (Windows only); finding tiles only")

    scene = scan(image, engine, manager, scorer)

    print(f"{len(scene.tiles)} tiles" + (f", selected: #{scene.selected}" if scene.selected is not None else ""))
    for i, (x, y, w, _) in enumerate(scene.tiles):
        print(f"  #{i:<2} x={x} y={y} size={w}" + ("   <- selected" if i == scene.selected else ""))
    if engine is not None:
        print(f"\ntext read ({len(scene.lines)} lines):")
        for line in scene.lines:
            print(f"  {line.text}")
        print(f"\neffects recognized ({len(scene.effects)}):")
        for i, e in enumerate(scene.effects):
            pts = scene.score.points_of(i) if scene.score else None
            print(f"  {e.match.official_text}  ({e.match.kind})" + (f"   {pts:+g}" if pts is not None else ""))
        if scene.score is not None:
            print(f"\n{summary(scene.score)}")
    print("\n" + "  ".join(f"{k} {v:.0f}ms" for k, v in scene.timings.items()))

    if args.debug:
        out = Path("debug") / args.image.stem
        out.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(out / "scene.png"), draw_scene(image, scene))
        print(f"debug image: {out / 'scene.png'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
