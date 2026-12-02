"""
Collection: every relic and vessel a profile owns, ready to score: each effect's official text (from the game's tables)
matched to an effect of effects.json / deep_effects.json, the same way an OCR line is.

The save gives exact texts, so most match their effect exactly. When effects.json words an effect differently from
the game (or doesn't have it), the closest effect is used, like for OCR, and the difference is kept in `differences`
so it can be shown (`ranni relics --check`): there it can be seen if a match is wrong, e.g. a missing
"Improved Frost Resistance" taken for "Improved Rot Resistance".

Matching a text that isn't word for word in effects.json is slow (the typo search, ~50 ms each, and a save has
hundreds), so what each text matched is kept in MatchCache's file until effects.json or deep_effects.json changes.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path

from ranni.relics.effect import Match
from ranni.relics.manager import EffectManager
from ranni.save.gamedata import GameData, VesselInfo
from ranni.save.inventory import Profile


@dataclass(frozen=True)
class OwnedEffect:
    text: str  # the game's text for it
    match: Match | None  # the effect of effects.json it is; None if nothing fits
    curse: bool


@dataclass(frozen=True)
class OwnedRelic:
    handle: int
    name: str
    color: str
    deep: bool
    effects: tuple[OwnedEffect, ...]  # effects first, then curses
    favourite: bool

    def describe(self) -> str:
        return f"{self.name} ({self.color}{', deep' if self.deep else ''})"


@dataclass
class Difference:
    """An effect text from the save that effects.json doesn't have word for word."""

    text: str  # the game's text
    deep: bool
    matched: str | None  # the effects.json text it was taken for; None if none
    count: int = 0  # how many owned relics have it


class MatchCache:
    """
    What each effect text matched, kept on disk: text -> the official text of its effect (or None). Using it, the text
    is matched again from its official text, which is an exact match, so instant. The file belongs to one version of
    the effects files (a hash of every effect's name and pattern): any edit starts it over.
    """

    def __init__(self, manager: EffectManager, path: Path = Path(".cache/save_matches.json")):
        self.manager = manager
        self.path = path
        self.version = hashlib.sha256(json.dumps(
            [[e.kind, e.name, e.pattern.pattern] for deep in (False, True) for e in manager.effects(deep)]
        ).encode()).hexdigest()[:16]
        self.official: dict[str, str | None] = {}
        self.changed = False
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
            if saved.get("version") == self.version:
                self.official = saved["matches"]
        except (OSError, ValueError, KeyError):
            pass  # no cache yet, or a broken one: start over

    def match(self, text: str, deep: bool) -> Match | None:
        key = f"{'deep' if deep else 'normal'}|{text}"
        if key in self.official:
            official = self.official[key]
            return None if official is None else self.manager.match(official, deep=deep)
        match = self.manager.match(text, deep=deep)
        self.official[key] = match.official_text if match else None
        self.changed = True
        return match

    def save(self) -> None:
        if not self.changed:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps({"version": self.version, "matches": self.official}), encoding="utf-8")
        except OSError:
            pass  # only a cache: the next run is just slower


@dataclass
class Collection:
    profile: Profile
    relics: list[OwnedRelic]
    vessels: list[VesselInfo]
    unknown: int = 0  # relics or effects whose ids the game tables don't have (a newer game version)
    differences: dict[tuple[str, bool], Difference] = field(default_factory=dict)

    @classmethod
    def build(cls, profile: Profile, game: GameData, manager: EffectManager) -> Collection:
        collection = cls(profile, [], game.owned_vessels(profile.items))
        cache = MatchCache(manager)
        matches: dict[tuple[str, bool], Match | None] = {}  # the same text is matched once
        for saved in profile.relics:
            info = game.relics.get(saved.item)
            if info is None:
                collection.unknown += 1
                continue
            effects: list[OwnedEffect] = []
            for effect_id, curse in [(e, False) for e in saved.effects] + [(c, True) for c in saved.curses]:
                effect = game.effects.get(effect_id)
                if effect is None:
                    collection.unknown += 1
                    effects.append(OwnedEffect(f"unknown effect {effect_id}", None, curse))
                    continue
                key = (effect.text, info.deep)
                if key not in matches:
                    matches[key] = cache.match(effect.text, info.deep)
                match = matches[key]
                collection._note(effect.text, info.deep, match)
                effects.append(OwnedEffect(effect.text, match, curse))
            collection.relics.append(OwnedRelic(saved.handle, info.name, info.color, info.deep, tuple(effects),
                                                saved.favourite))
        cache.save()
        return collection

    def _note(self, text: str, deep: bool, match: Match | None) -> None:
        if match is not None and _same(match.official_text, text):
            return
        difference = self.differences.setdefault((text, deep), Difference(text, deep,
                                                                          match.official_text if match else None))
        difference.count += 1


def _same(a: str, b: str) -> bool:
    return " ".join(a.lower().split()) == " ".join(b.lower().split())
