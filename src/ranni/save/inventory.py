"""
A profile's inventory, from one decrypted character-slot entry of the save (sl2.py): which relics it owns, with their
effect ids, and which vessels. Only ids here; gamedata.py turns them into colours, texts and slots.

A slot entry holds, in order:
  1. Item states, from byte 0x14: 5120 records of different sizes, one per item instance. The first 4 bytes are the
     instance's handle: its top 4 bits say what it is (0xC = relic, 0x8 = weapon, 0x9 = armour), which also gives the
     record's size. A relic's record (80 bytes) has its item id at +4, its 3 effect ids at +16 and its 3 curse ids at
     +56 (0xFFFFFFFF = none).
  2. 0x94 bytes later, the profile's name (UTF-16, up to 16 characters).
  3. 0x5B8 bytes after the name, the number of items owned, then 3065 inventory records of 14 bytes: handle (4),
     amount (4), acquisition number (4), favourite (1), new (1). A relic is owned if its handle is here; a vessel is
     owned if its id (a "goods" item, handle 0xB...) is here.
Empty slots and other entries fail the checks in read_profile() and are skipped.

Layout learned from github.com/alfizari/Elden-Ring-Nightreign-Save-Editor (MIT).
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

STATES_AT = 0x14
STATE_COUNT = 5120
NAME_AFTER_STATES = 0x94
COUNT_AFTER_NAME = 0x5B8
RECORD_COUNT = 3065
RECORD_SIZE = 14
NONE = 0xFFFFFFFF

RELIC, WEAPON, ARMOUR, GOODS = 0xC0000000, 0x80000000, 0x90000000, 0xB0000000
STATE_SIZE = {RELIC: 80, WEAPON: 88, ARMOUR: 16}  # anything else (or an empty record) is 8 bytes
PROFILE_SLOTS = 10  # entries 0-9 of the save are the character slots


@dataclass(frozen=True)
class SavedRelic:
    handle: int  # this relic's own number in the save (two copies of the same relic have different handles)
    item: int  # what relic it is: an id in game_data.json's "relics"
    effects: tuple[int, ...]  # effect ids, in the order the game lists them
    curses: tuple[int, ...]  # curse ids (deep relics), in order
    favourite: bool


@dataclass(frozen=True)
class Profile:
    slot: int  # 0-9
    name: str
    relics: tuple[SavedRelic, ...]
    items: frozenset[int]  # ids of the goods owned (vessels are among them)


def read_profiles(entries: list[bytes]) -> list[Profile]:
    """The profiles in use, from the save's entries."""
    profiles = (read_profile(i, data) for i, data in enumerate(entries[:PROFILE_SLOTS]))
    return [p for p in profiles if p is not None]


def read_profile(slot: int, data: bytes) -> Profile | None:
    """One character slot, or None if it's empty or doesn't look like a profile."""
    try:
        states, end = _states(data)
        at = end + NAME_AFTER_STATES
        name = data[at:at + 32].decode("utf-16-le", errors="replace").split("\x00")[0]
        at += COUNT_AFTER_NAME
        count = struct.unpack_from("<I", data, at)[0]
        records = [struct.unpack_from("<IIIBB", data, at + 4 + RECORD_SIZE * i) for i in range(RECORD_COUNT)]
    except struct.error:
        return None
    owned = [r for r in records if r[0] != 0]
    if not name or not name.isprintable() or "�" in name or count != len(owned):
        return None  # an empty slot, or not a profile at all

    relics: list[SavedRelic] = []
    items: set[int] = set()
    for handle, _amount, _number, favourite, _new in owned:
        if handle & 0xF0000000 == RELIC:
            if handle not in states:
                return None  # an owned relic without its record: not the layout this code knows
            relics.append(_relic(handle, states[handle], bool(favourite)))
        elif handle & 0xF0000000 == GOODS:
            items.add(handle & 0x0FFFFFFF)
    return Profile(slot, name, tuple(relics), frozenset(items))


def _states(data: bytes) -> tuple[dict[int, bytes], int]:
    """Each relic's 80-byte record, by handle; and where the item states end."""
    relics: dict[int, bytes] = {}
    at = STATES_AT
    for _ in range(STATE_COUNT):
        handle = struct.unpack_from("<I", data, at)[0]
        kind = handle & 0xF0000000
        size = STATE_SIZE.get(kind, 8) if handle else 8
        if kind == RELIC and handle:
            relics[handle] = data[at:at + size]
        at += size
    return relics, at


def _relic(handle: int, state: bytes, favourite: bool) -> SavedRelic:
    item = struct.unpack_from("<I", state, 4)[0] & 0x00FFFFFF
    effects = tuple(e for e in struct.unpack_from("<3I", state, 16) if e != NONE)
    curses = tuple(c for c in struct.unpack_from("<3I", state, 56) if c != NONE)
    return SavedRelic(handle, item, effects, curses, favourite)
