"""
`ranni relics`: read the relics you own from the save, and print the best loadout for each build in builds.json.
Plain text in the terminal; nothing is sent to the game.
"""

from __future__ import annotations

from pathlib import Path

from ranni.loadout import Loadout, Optimizer, Valued, counted
from ranni.relics.builds import Build, Scorer
from ranni.relics.manager import EffectManager
from ranni.save import Collection, SaveError, find_saves, load_collection, load_profiles
from ranni.save.inventory import Profile

MODES = {"normal": [False], "deep": [True], "both": [False, True]}


def relics_report(manager: EffectManager, scorer: Scorer | None, save: Path | None, profile: str | None,
                  build_filter: str | None, mode: str, top: int, check: bool) -> int:
    path = save or next(iter(find_saves()), None)
    if path is None:
        raise SystemExit("No save found in %APPDATA%\\Nightreign; give its path with --save")
    try:
        chosen = _pick(load_profiles(path), profile)
    except SaveError as error:
        raise SystemExit(str(error))
    collection = load_collection(chosen, manager)
    _header(path, collection)
    if check:
        _differences(collection)
        return 0
    if scorer is None or not scorer.builds:
        raise SystemExit("No builds in builds.json: nothing to optimize for")

    builds = [b for b in scorer.builds if not build_filter or build_filter.lower() in str(b).lower()]
    if not builds:
        raise SystemExit(f"No build matches {build_filter!r}; builds: {', '.join(map(str, scorer.builds))}")
    optimizer = Optimizer(collection.relics, collection.vessels)
    for build in builds:
        print(f"\n{'=' * 72}\n{build}")
        for deep in MODES[mode]:
            _loadouts(optimizer, build, deep, top)
    return 0


def _pick(profiles: list[Profile], wanted: str | None) -> Profile:
    if wanted is None:
        if len(profiles) > 1:
            names = ", ".join(f"{p.slot + 1}: {p.name}" for p in profiles)
            print(f"note: {len(profiles)} profiles in this save ({names}); using the first, pick with --profile")
        return profiles[0]
    for p in profiles:
        if wanted == str(p.slot + 1) or wanted.lower() == p.name.lower():
            return p
    raise SystemExit(f"No profile {wanted!r}; profiles: {', '.join(f'{p.slot + 1}: {p.name}' for p in profiles)}")


def _header(path: Path, collection: Collection) -> None:
    deep = sum(r.deep for r in collection.relics)
    print(f"Save: {path}")
    print(f"Profile {collection.profile.name!r}: {len(collection.relics)} relics "
          f"({len(collection.relics) - deep} normal, {deep} deep), {len(collection.vessels)} vessels")
    if collection.unknown:
        print(f"note: {collection.unknown} relics/effects aren't in Ranni's game tables (a newer game version?); "
              f"they're left out")
    if collection.differences:
        print(f"note: {len(collection.differences)} effect texts in the save aren't worded like effects.json; "
              f"`ranni relics --check` lists them")


def _differences(collection: Collection) -> None:
    rows = sorted(collection.differences.values(), key=lambda d: (d.matched is not None, -d.count, d.text))
    missing = [d for d in rows if d.matched is None]
    print(f"\n{len(missing)} effects the save has that effects.json doesn't (worth 0; a curse rules its relic out):")
    for d in missing:
        print(f"  {d.count:>4}x  {'deep  ' if d.deep else ''}{d.text}")
    close = [d for d in rows if d.matched is not None]
    print(f"\n{len(close)} effects taken for the closest effects.json text (check these are the same effect):")
    for d in close:
        print(f"  {d.count:>4}x  {'deep  ' if d.deep else ''}{d.text}\n          -> {d.matched}")


def _loadouts(optimizer: Optimizer, build: Build, deep: bool, top: int) -> None:
    loadouts = optimizer.best(build, deep, top)
    title = "Deep of Night (3 + 3 deep slots)" if deep else "Normal (3 slots)"
    if not loadouts or loadouts[0].total <= 0:
        print(f"\n  {title}: no vessel or relic for {build.character} scores above 0")
        return
    best = loadouts[0]
    print(f"\n  {title}  ·  {best.vessel.name}  ·  {best.total:g} points")
    _slots(best)
    if len(loadouts) > 1:
        print("    next best: " + "  ·  ".join(f"{lo.vessel.name} {lo.total:g}" for lo in loadouts[1:]))


def _slots(loadout: Loadout) -> None:
    flags = counted(loadout.relics)
    for n, ((color, deep), valued, counts) in enumerate(zip(loadout.slots(), loadout.relics, flags), start=1):
        slot = f"{n}. {'deep ' if deep else ''}{color} slot:"
        if valued is None:
            print(f"    {slot} (empty)")
            continue
        points = f"{sum(p for p, used in zip(valued.points, counts) if used):g} points"
        print(f"    {slot} {valued.relic.describe()}  ·  {points}" + ("  ★" if valued.relic.favourite else ""))
        _effects(valued, counts)


def _effects(valued: Valued, counts: list[bool]) -> None:
    for effect, points, used in zip(valued.relic.effects, valued.points, counts):
        text = effect.match.official_text if effect.match is not None else effect.text
        mark = "curse " if effect.curse else ""
        note = "" if used else "   (doesn't stack: counted once)"
        shown = f"{points:+g}" if points else ""
        print(f"{'':6}{shown:>4}  • {mark}{text}{note}")
