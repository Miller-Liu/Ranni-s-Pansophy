"""One full scan of a screenshot: everything the overlay needs to draw.

    find relic tiles -> read text -> pick out the selected relic's effects -> score it
    -> remember the score on its tile -> recall scores for other tiles

Works on any image (file or live capture). Without an OCR engine it only finds tiles.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

import numpy as np
import regex

from ranni.relics.builds import Score, Scorer
from ranni.relics.effect import Match
from ranni.relics.manager import EffectManager
from ranni.screen import Box
from ranni.screen.layout import line_below, union
from ranni.screen.ocr import OcrEngine, OcrLine, read_text
from ranni.screen.tiles import find_relics, find_selected
from ranni.screen.tracking import TileMemory


@dataclass
class FoundEffect:
    match: Match  # which effect, its official text, description
    box: Box | None  # where it is on screen (both lines for a wrapped effect)
    lines: tuple[int, ...] = ()  # which OCR lines it was read from (two for a wrapped effect)


@dataclass
class Scene:
    size: tuple[int, int]  # image width, height
    tiles: list[Box]  # relic tiles (the big icon in the details panel is not a tile)
    selected: int | None = None  # index into tiles of the glowing (selected) tile
    details_icon: Box | None = None  # the big relic icon in the details panel
    effects: list[FoundEffect] = field(default_factory=list)  # the selected relic's effects
    score: Score | None = None  # None: no details panel seen (or no OCR)
    tile_labels: dict[int, str] = field(default_factory=dict)  # tile index -> remembered score text
    lines: list[OcrLine] = field(default_factory=list)  # everything OCR read
    timings: dict[str, float] = field(default_factory=dict)  # step -> ms
    glow: list[float] = field(default_factory=list)  # each tile's border brightness (how find_selected decides)
    deep: bool | None = None  # live mode: whether the relic's name (the first line read) says it's a deep relic
    bullets: list[bool] = field(default_factory=list)  # live mode: for each line, whether an effect's icon is before it
    places: list[int] = field(default_factory=list)  # live mode: each tile's place in the remembered row (#0 = leftmost)
    memory: list[tuple[str, str, list[str]]] = field(default_factory=list)  # live mode: the remembered row, left to
    # right: each relic's name, score label and effects ("" and [] until it was read)
    panel: Box | None = None  # the effects area from layout.json, when known (live mode)
    frame: Box | None = None  # the popup's frame from layout.json, when known (live mode)
    read_at: float = 0.0  # live mode: when the effects shown were read (time.monotonic), 0 if nothing was
    steady: bool = False  # live mode: the effects area looks the same as when it was read
    more_right: bool = False  # live mode: the row's ">" arrow shows (more relics to the right)
    batch: int = 0  # live mode: which row of relics this is (goes up each time a new popup's row starts)
    batch_why: str = ""  # live mode: why that row was started (printed by auto mode, to see why rows restart)
    auto: tuple[str, str] | None = None  # auto mode: its state (judge, moving, selling, done, stopped) and status line


def scan(image: np.ndarray, engine: OcrEngine | None, manager: EffectManager, scorer: Scorer | None,
         memory: TileMemory | None = None) -> Scene:
    timings = {}
    t = time.perf_counter()

    def lap(step: str) -> None:
        nonlocal t
        now = time.perf_counter()
        timings[step] = (now - t) * 1000
        t = now

    boxes = find_relics(image)
    lap("find tiles")

    lines = read_text(image, engine) if engine is not None else []
    lap("read text")

    effects = find_effects(lines, manager)
    icon = _details_icon(boxes, lines)
    tiles = [b for b in boxes if b != icon]
    selected = find_selected(image, tiles)
    score = scorer.score([e.match for e in effects]) if scorer and (icon or effects) else None
    lap("score")

    labels = {}
    if memory is not None:
        thumbs = memory.thumbnails(image, tiles)
        if selected is not None and score is not None:
            memory.remember(thumbs, selected, score_text(score))
        labels = memory.recall(thumbs)
    lap("track")

    timings["total"] = sum(timings.values())
    h, w = image.shape[:2]
    return Scene((w, h), tiles, selected, icon, effects, score, labels, lines, timings)


def find_relic_effects(lines: list[OcrLine], manager: EffectManager,
                       bullets: list[bool] | None = None) -> tuple[list[FoundEffect], bool]:
    """
    Every effect of one relic, read from its details: the first line is the relic's name, then its effects.
    A deep relic's name says so ("Deep ..."), and then every line is looked up in deep_effects.json only (curses
    included); otherwise in effects.json only. Returns the effects and whether the relic is deep.
    bullets: for each line, whether it has an effect's icon in front of it (screen/layout.py has_bullet). Then a line
    with an icon starts an effect and lines without one continue it. Without bullets (`ranni scan`), lines are joined
    by how close they are instead.
    """
    deep = bool(lines) and is_deep_name(lines[0].text)
    if bullets is None:
        return _find_effects(lines, manager, deep=deep), deep
    return _find_bulleted_effects(lines, manager, deep, bullets), deep


def _find_bulleted_effects(lines: list[OcrLine], manager: EffectManager, deep: bool,
                           bullets: list[bool]) -> list[FoundEffect]:
    """
    Effects by their icons: a line with an icon in front starts an effect, and the lines below it without one are the
    rest of it (an effect that wraps onto two or more lines). Each group is looked up once, as one text; a group that
    matches nothing is just not an effect (like the relic's name), with no second guesses.
    """
    groups: list[list[int]] = []
    for i in sorted(range(len(lines)), key=lambda i: lines[i].y):
        if bullets[i] or not groups:
            groups.append([i])
        else:
            groups[-1].append(i)

    found: list[FoundEffect] = []
    for group in groups:
        match = manager.match(" ".join(lines[i].text for i in group), deep)
        if match is not None:
            box = None
            for i in group:
                box = union(box, lines[i].box)
            found.append(FoundEffect(match, box, tuple(group)))
    return found


def is_deep_name(name: str) -> bool:
    """Whether a relic's name is a deep relic's: it has the word "Deep" (one OCR typo allowed)."""
    return regex.search(r"\b(?:deep){e<=1}\b", name, regex.IGNORECASE) is not None


def find_effects(lines: list[OcrLine], manager: EffectManager) -> list[FoundEffect]:
    """
    Every effect in the OCR lines of a whole screenshot (`ranni scan`), with its box. Live mode uses
    find_relic_effects instead, which knows from the relic's name whether it is deep.
    First each line is looked up in effects.json, then deep_effects.json. If anything was only in deep_effects.json
    (a curse, or a deep-only effect), the relic is a deep relic, so all lines are read again in deep_effects.json only:
    some texts, like "Increased Maximum FP", are in both files and mean something different on a deep relic.
    """
    found = _find_effects(lines, manager, deep=None)
    if any(f.match.kind != "normal" for f in found):
        found = _find_effects(lines, manager, deep=True)
    return found


def _find_effects(lines: list[OcrLine], manager: EffectManager, deep: bool | None) -> list[FoundEffect]:
    """
    Every effect in the lines, for `ranni scan` (live mode groups lines by their icons instead). A line with another line right below it may be an effect that wraps onto two lines,
    so the two joined are tried first; then the line alone. Joined first, so the first half of a long effect can't be
    taken for a shorter effect that looks like it.
    """
    found: list[FoundEffect] = []
    used: set[int] = set()
    for i, line in enumerate(lines):
        if i in used:
            continue
        j = line_below(lines, i)
        if j is not None and j not in used:
            match = manager.match(f"{line.text} {lines[j].text}", deep)
            if match is not None:
                found.append(FoundEffect(match, union(line.box, lines[j].box), (i, j)))
                used.update((i, j))
                continue
        match = manager.match(line.text, deep)
        if match is not None:
            found.append(FoundEffect(match, line.box, (i,)))
            used.add(i)
    return found


def score_text(score: Score) -> str:
    """Short label for a tile: the score, or an X if every build forbids the relic."""
    if score.total is None:
        return "X"
    return f"{score.total:g}"


def summary(score: Score) -> str:
    """One line for the details panel, e.g. 'Score 12 (Ironeye bleed)'."""
    if score.total is None:
        return "Ruled out by every build" if score.ruled_out_by else "No builds"
    text = f"Score {score.total:g} ({score.build})"
    if score.ruled_out_by:
        text += f"  - ruled out: {', '.join(score.ruled_out_by)}"
    return text


def _details_icon(boxes: list[Box], lines: list[OcrLine]) -> Box | None:
    """The box with lines of text right next to it (the relic name and effects): the big
    icon in the details panel. Tiles in a grid don't have text beside them."""
    best, best_count = None, 1  # need at least 2 lines
    for box in boxes:
        x, y, w, h = box
        count = sum(1 for line in lines if line.box is not None
                    and x + w <= line.box[0] <= x + w + 0.6 * w
                    and y <= line.box[1] + line.box[3] / 2 <= y + 2.2 * h)
        if count > best_count:
            best, best_count = box, count
    return best
