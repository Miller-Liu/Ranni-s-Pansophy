"""
Reading the relics and vessels you own from the game's save file (read-only), for the loadout optimizer.

    sl2.py         the save file: find it, decrypt its entries
    inventory.py   one profile's owned relics (effect ids) and items (vessel ids)
    gamedata.py    the game's tables: what those ids are (texts, colours, slots); game_data.json
    collection.py  all of it together, with each effect matched to effects.json
"""

from __future__ import annotations

from pathlib import Path

from ranni.relics.manager import EffectManager
from ranni.save.collection import Collection
from ranni.save.gamedata import GameData
from ranni.save.inventory import Profile, read_profiles
from ranni.save.sl2 import SaveError, find_saves, read_entries

__all__ = ["Collection", "SaveError", "find_saves", "load_profiles", "load_collection"]


def load_profiles(path: Path) -> list[Profile]:
    profiles = read_profiles(read_entries(path))
    if not profiles:
        raise SaveError(f"{path}: no profile found in the save (or the game was saving while it was read; try again)")
    return profiles


def load_collection(profile: Profile, manager: EffectManager) -> Collection:
    return Collection.build(profile, GameData(), manager)
