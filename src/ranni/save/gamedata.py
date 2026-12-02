"""
The game's own tables, for what the ids in the save mean (game_data.json, made by tools/make_game_data.py):
  - effects: effect id -> its official English text, and whether it's a curse
  - relics:  relic item id -> its name, colour, and whether it's a deep relic
  - vessels: vessel (goods) id -> its name, whose it is (None: any character), and its slots' colours
Colours are "red", "blue", "yellow", "green", or "white" (a white slot takes a relic of any colour).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

DATA = Path(__file__).with_name("game_data.json")


@dataclass(frozen=True)
class EffectInfo:
    text: str
    curse: bool


@dataclass(frozen=True)
class RelicInfo:
    name: str
    color: str
    deep: bool


@dataclass(frozen=True)
class VesselInfo:
    id: int
    name: str
    character: str | None  # e.g. "Duchess"; None for the grails, which any character can use
    slots: tuple[str, str, str]  # the 3 relic slots' colours
    deep_slots: tuple[str, str, str]  # the 3 deep relic slots' colours (used in Deep of Night)
    starter: bool  # every character has it from the start, so it's never in the inventory


class GameData:
    def __init__(self, path: Path = DATA):
        data = json.loads(path.read_text(encoding="utf-8"))
        self.effects = {int(k): EffectInfo(v["text"], v["curse"]) for k, v in data["effects"].items()}
        self.relics = {int(k): RelicInfo(v["name"], v["color"], v["deep"]) for k, v in data["relics"].items()}
        self.vessels = {int(k): VesselInfo(int(k), v["name"], v["character"], tuple(v["slots"]), tuple(v["deep_slots"]),
                                           v["starter"])
                        for k, v in data["vessels"].items()}

    def owned_vessels(self, items: frozenset[int]) -> list[VesselInfo]:
        """The vessels a profile has: the starters, and those in its inventory."""
        return [v for v in self.vessels.values() if v.starter or v.id in items]
