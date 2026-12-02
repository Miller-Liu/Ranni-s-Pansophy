"""
Reading the game's save file, NR0000.sl2. READ-ONLY: the file is opened for reading, its bytes are copied into memory,
and nothing is ever written back. (Ranni never touches game memory either; this is just a file on disk.)

The save is a "BND4" container: a header, then one entry per part of the save. Each entry is encrypted with AES-128 in
CBC mode; its first 16 bytes are the IV (the starting value for the decryption), the rest is the encrypted data. The
key is the same for every PC save of the game; it's public (the community save tools all use it, found by TKGP).
Entries 0 to 9 are the ten character slots ("profiles"), each holding that profile's inventory (see inventory.py).

Layout learned from the open-source save editor github.com/alfizari/Elden-Ring-Nightreign-Save-Editor (MIT).
"""

from __future__ import annotations

import os
import struct
from pathlib import Path

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

KEY = bytes.fromhex("18f6326605bd178a5524523ac0a0c609")
MAGIC = b"BND4"
ENTRY_MAGIC = b"\x40\x00\x00\x00\xff\xff\xff\xff"
HEADER_SIZE = 64  # the container's header; the entries' headers follow it
ENTRY_HEADER_SIZE = 32
IV_SIZE = 16
SAVE_NAME = "NR0000.sl2"


class SaveError(ValueError):
    """The file isn't a save Ranni can read (or it was being written while it was read)."""


def find_saves() -> list[Path]:
    """
    The save files on this PC: %APPDATA%/Nightreign/<Steam ID>/NR0000.sl2, one folder per Steam account.
    Newest first, so with several accounts the one played last comes first.
    """
    appdata = os.environ.get("APPDATA")
    if not appdata:
        return []
    saves = list((Path(appdata) / "Nightreign").glob(f"*/{SAVE_NAME}"))
    return sorted(saves, key=lambda p: p.stat().st_mtime, reverse=True)


def read_entries(path: Path) -> list[bytes]:
    """Every entry of the save, decrypted, in order. Raises SaveError if the file isn't a save."""
    raw = path.read_bytes()  # one read into memory: the file itself is never opened for writing
    if raw[:4] != MAGIC:
        raise SaveError(f"{path} isn't a Nightreign save (it doesn't start with BND4)")
    count = struct.unpack_from("<i", raw, 12)[0]
    entries: list[bytes] = []
    for i in range(count):
        at = HEADER_SIZE + ENTRY_HEADER_SIZE * i
        if raw[at:at + 8] != ENTRY_MAGIC:
            raise SaveError(f"{path}: entry {i} has a broken header")
        size, _, offset = struct.unpack_from("<iii", raw, at + 8)
        if size <= IV_SIZE or offset <= 0 or offset + size > len(raw) or (size - IV_SIZE) % 16:
            raise SaveError(f"{path}: entry {i} points outside the file")
        entries.append(_decrypt(raw[offset:offset + size]))
    return entries


def _decrypt(entry: bytes) -> bytes:
    decryptor = Cipher(algorithms.AES(KEY), modes.CBC(entry[:IV_SIZE])).decryptor()
    return decryptor.update(entry[IV_SIZE:]) + decryptor.finalize()
