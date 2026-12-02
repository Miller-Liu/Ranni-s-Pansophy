"""
Loadout optimizer: for a build in builds.json, the best relics to put in which vessel, from the relics you own
(save/collection.py).

A vessel has 3 relic slots, plus 3 deep relic slots that count only in Deep of Night. Each slot has a colour and takes
a relic of that colour (a white slot takes any colour); normal slots take normal relics, deep slots deep relics.
A vessel is usable by its character, and the grails by everyone.

How a loadout is scored, with the build's points (relics/builds.py):
  - Every effect of every relic adds its points; an effect the build doesn't list is worth 0.
  - A relic with a curse the build doesn't list can't be used (as when scoring one relic).
  - Effects that don't stack ("stackable": false in effects.json) count once: two "Magic Attack Power Up" count as
    one, and with +1 and +2, only the +2 counts. Effects marked null ("depends") are counted as stacking.
  - Relics worth 0 or less are left out; a slot can stay empty.

How the best is found: for each vessel, each slot's candidates are the relics that fit it, best first, and only the
top CANDIDATES of each are tried (a better relic left out would have to lose to 15 others that fit the same slot, which
only non-stacking duplicates could make happen). Every combination of those is scored. For Deep of Night, the best
normal sets and the best deep sets of each vessel are then combined.
"""

from __future__ import annotations

import itertools
from collections.abc import Iterable
from dataclasses import dataclass

from ranni.relics.builds import Build
from ranni.save.collection import OwnedEffect, OwnedRelic
from ranni.save.gamedata import VesselInfo

CANDIDATES = 15  # relics tried per slot
KEEP = 10  # best sets of 3 kept per vessel, for combining normal and deep slots

StackKey = tuple[str, tuple[str, ...]] | None  # effects with the same key don't stack; None stacks with anything


@dataclass(frozen=True)
class Valued:
    """A relic, as worth to one build: each effect's points and whether it stacks."""

    relic: OwnedRelic
    points: tuple[float, ...]  # by effect, same order as relic.effects
    keys: tuple[StackKey, ...]

    @property
    def total(self) -> float:
        return sum(self.points)


@dataclass(frozen=True)
class Loadout:
    build: Build
    vessel: VesselInfo
    relics: tuple[Valued | None, ...]  # one per slot: the 3 normal slots, then (Deep of Night) the 3 deep slots
    total: float

    @property
    def deep(self) -> bool:
        return len(self.relics) > 3

    def slots(self) -> list[tuple[str, bool]]:
        """Each slot's (colour, deep), same order as relics."""
        slots = [(c, False) for c in self.vessel.slots]
        return slots + [(c, True) for c in self.vessel.deep_slots] if self.deep else slots


class Optimizer:
    def __init__(self, relics: Iterable[OwnedRelic], vessels: Iterable[VesselInfo]):
        self.relics = list(relics)
        self.vessels = list(vessels)

    def best(self, build: Build, deep_of_night: bool, count: int = 3) -> list[Loadout]:
        """The best loadouts for the build, best first, each in a different vessel."""
        valued = [v for r in self.relics if (v := value(build, r)) is not None and v.total > 0]
        loadouts: list[Loadout] = []
        for vessel in self.vessels_for(build.character):
            normal = _best_sets(vessel.slots, [v for v in valued if not v.relic.deep])
            if not deep_of_night:
                sets = normal[:1]
            else:
                deep = _best_sets(vessel.deep_slots, [v for v in valued if v.relic.deep])
                sets = [a + b for a, b in itertools.product(normal, deep)]
            if sets:
                best = max(sets, key=set_total)
                loadouts.append(Loadout(build, vessel, best, set_total(best)))
        loadouts.sort(key=lambda loadout: loadout.total, reverse=True)
        return loadouts[:count]

    def vessels_for(self, character: str) -> list[VesselInfo]:
        return [v for v in self.vessels if v.character is None or _name(v.character) == _name(character)]


def value(build: Build, relic: OwnedRelic) -> Valued | None:
    """What the relic is worth to the build, or None if the build can't use it (a curse it doesn't list)."""
    points: list[float] = []
    for effect in relic.effects:
        p = build.effect_points(effect.match) if effect.match is not None else None if effect.curse else 0.0
        if p is None:
            return None
        points.append(p)
    return Valued(relic, tuple(points), tuple(_stack_key(e) for e in relic.effects))


def set_total(relics: Iterable[Valued | None]) -> float:
    """The points of relics used together: effects that don't stack count once (the best one)."""
    total = 0.0
    best: dict[tuple[str, tuple[str, ...]], float] = {}
    for valued in relics:
        if valued is None:
            continue
        for points, key in zip(valued.points, valued.keys):
            if key is None:
                total += points
            elif key not in best or points > best[key]:
                best[key] = points
    return total + sum(best.values())


def counted(relics: Iterable[Valued | None]) -> list[list[bool]]:
    """For each relic, for each effect: whether set_total() counted it (a non-stacking duplicate isn't)."""
    relics = list(relics)
    best: dict[tuple[str, tuple[str, ...]], tuple[float, int, int]] = {}  # key -> (points, relic, effect)
    for r, valued in enumerate(relics):
        for e, (points, key) in enumerate(zip(valued.points, valued.keys) if valued else []):
            if key is not None and (key not in best or points > best[key][0]):
                best[key] = (points, r, e)
    winners = {(r, e) for _, r, e in best.values()}
    return [[key is None or (r, e) in winners for e, key in enumerate(valued.keys)] if valued else []
            for r, valued in enumerate(relics)]


def _best_sets(colors: tuple[str, ...], valued: list[Valued]) -> list[tuple[Valued | None, ...]]:
    """The best KEEP ways to fill slots of these colours (each relic used once, empty allowed), best first."""
    choices = []
    for color in colors:
        fitting = sorted((v for v in valued if color == "white" or v.relic.color == color),
                         key=lambda v: v.total, reverse=True)
        choices.append([None, *fitting[:CANDIDATES]])
    seen: set[frozenset[int]] = set()
    sets: list[tuple[float, tuple[Valued | None, ...]]] = []
    for combo in itertools.product(*choices):
        handles = [v.relic.handle for v in combo if v is not None]
        if len(set(handles)) < len(handles):
            continue  # the same relic twice
        key = frozenset(handles)
        if key in seen:
            continue  # the same relics in other slots (slots of the same colour)
        seen.add(key)
        sets.append((set_total(combo), combo))
    sets.sort(key=lambda s: s[0], reverse=True)
    return [combo for _, combo in sets[:KEEP]]


def _stack_key(effect: OwnedEffect) -> StackKey:
    """Same key: these two don't stack. The effect, with what it read except its level (+1, +2, +3)."""
    match = effect.match
    if match is None or match.effect.stackable is not False:
        return None
    level = match.effect.pattern.level_group()
    return match.effect.name, tuple(v for i, v in enumerate(match.values) if i != level)


def _name(character: str) -> str:
    return "".join(c for c in character.lower() if c.isalpha())  # "Iron Eye" and "Ironeye" are the same
