"""
Makes src/ranni/save/game_data.json: what the ids in the save mean (effect texts, relic colours, vessel slots).

It's made from the game's own tables, as exported by the save editor github.com/alfizari/Elden-Ring-Nightreign-Save-Editor
(MIT licence): its src/Resources folder has the params as CSV and the English texts as FMG XML. After a game update:
    git clone --depth 1 https://github.com/alfizari/Elden-Ring-Nightreign-Save-Editor
    uv run python tools/make_game_data.py Elden-Ring-Nightreign-Save-Editor/src/Resources
"""

from __future__ import annotations

import csv
import html
import json
import re
import sys
from pathlib import Path

OUT = Path(__file__).parents[1] / "src/ranni/save/game_data.json"
COLORS = ["red", "blue", "yellow", "green", "white"]  # the params' colour numbers; a white slot takes any colour
HEROES = ["Wylder", "Guardian", "Ironeye", "Duchess", "Raider", "Revenant", "Recluse", "Executor", "Scholar",
          "Undertaker"]  # the params' heroType 1-10; 11 is everyone (the grails)


def main(resources: Path) -> None:
    effect_text = _texts(resources, "AttachEffectName")
    relic_name = _texts(resources, "AntiqueName")
    goods_name = _texts(resources, "GoodsName")

    effects = {}
    for row in _rows(resources, "AttachEffectParam"):
        text = effect_text.get(int(row["attachTextId"]))
        if text:
            effects[row["ID"]] = {"text": text, "curse": row["isDebuff"] == "1"}
    relics = {row["ID"]: {"name": relic_name.get(int(row["ID"]), ""), "color": COLORS[int(row["relicColor"])],
                          "deep": row["isDeepRelic"] == "1"}
              for row in _rows(resources, "EquipParamAntique")}
    vessels = {}
    for row in _rows(resources, "AntiqueStandParam"):
        hero, goods = int(row["heroType"]), int(row["goodsId"])
        vessels[str(goods)] = {
            "name": goods_name.get(goods, f"vessel {goods}"),
            "character": HEROES[hero - 1] if hero <= len(HEROES) else None,
            "slots": [COLORS[int(row[f"relicSlot{i}"])] for i in (1, 2, 3)],
            "deep_slots": [COLORS[int(row[f"deepRelicSlot{i}"])] for i in (1, 2, 3)],
            "starter": row["unlockFlag"] == "0",  # unlocked from the start, so never in the inventory
        }
    data = {"about": "Made by tools/make_game_data.py from the game tables in "
                     "github.com/alfizari/Elden-Ring-Nightreign-Save-Editor (MIT).",
            "effects": effects, "relics": relics, "vessels": vessels}
    OUT.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"{OUT}: {len(effects)} effects, {len(relics)} relics, {len(vessels)} vessels")


def _texts(resources: Path, name: str) -> dict[int, str]:
    """id -> English text, from the base game's file and the DLC's."""
    texts: dict[int, str] = {}
    for path in sorted((resources / "Text/en_US").glob(f"{name}*.fmg.xml")):
        for m in re.finditer(r'<text id="(-?\d+)">(.*?)</text>', path.read_text(encoding="utf-8-sig"), re.S):
            text = " ".join(html.unescape(m.group(2)).split())
            if text and text != "%null%":
                texts[int(m.group(1))] = text
    return texts


def _rows(resources: Path, param: str) -> list[dict[str, str]]:
    with open(resources / f"Param/{param}.csv", encoding="utf-8") as f:
        return list(csv.DictReader(f))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
