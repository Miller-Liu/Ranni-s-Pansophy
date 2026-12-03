# Ranni — Project Context

## What this is

**Ranni** is a lightweight background helper for the game *Elden Ring Nightreign* (Windows, Steam). The goal: when the user presses a hotkey on a relic screen, it captures one frame, reads the selected relic's effects, applies the user's keep/sell rules, and shows the verdict as a click-through overlay.

By default it is a **passive reader**: it never reads or writes game memory and never sends inputs to the game. The one exception is **auto mode** (`ranni run --auto SCORE`, `src/ranni/autopilot.py` + `src/ranni/keys.py`), which the user asked for and opted into knowing the Easy Anti-Cheat risk: it presses only right arrow (next relic) and 3 (sell) in Small Jar Bazaar, only while nightreign.exe is the active window, and stops on anything unexpected. **Full auto** (`--auto SCORE --buy ROUNDS [--amount N]`, `src/ranni/buyer.py`, asked for by the user 2026-12-01) also presses F (buy the relic the user highlighted in the shop / confirm / dismiss the popup / optionally skip the opening animation, `--skip-animation`) and up/down (quantity: up for 2-5, down wrapping from 1 to 10 for 6-10; `--amount` 1-10). Since 2026-12-02, at the user's request, buying is blind (timed F, up x amount-1, F; no quantity-box OCR) and each batch is gone through by counting (`batch.py`, no row tracking); 3/right are still only pressed while the relic popup shows. The input lock (`lock.py`, asked for by the user; always on with `--buy`, no opt-out, at the user's request) drops the user's own keyboard/mouse input via low-level hooks while full auto runs, letting through Ranni's injected keys, key releases and Ctrl+Alt+Space/End. If the game leaves the front (touchpad gestures can't be hooked), full auto pauses and unlocks; Ctrl+Alt+Space resumes it (app.py routes the shortcut to resume while paused). Don't add other inputs or make auto/full auto the default. Never read or write game memory.

**Save file (read-only)**: `ranni relics` reads the relics and vessels the user owns from `%APPDATA%/Nightreign/<id>/NR0000.sl2` (OK'd by the user 2026-12-01, read-only). It only ever reads the file into memory (decrypts AES-CBC entries, parses the inventory); never write to, copy over, or modify the save.

How the game shows relics: relic **tiles** show icons only; the effects appear only in one **details panel** (relic name + up to 3 effects, each with a small icon in front; wrapped effects are indented; an empty slot shows `-`) for the selected relic. Screens seen so far: Relic Rites (inventory grid), Small Jar Bazaar (purchase popup), End Screen (expedition rewards).

## Hard constraints and priorities

- **Runtime efficiency is the top priority.** Idle at ~0% CPU; work only while live mode is on (toggled by hotkey).
- **No ML for finding relics.** The UI is fixed, so classical CV finds the tiles.
- **Windows is the only target.** The only OCR engine is Windows OCR. No Tesseract, no Mac support. On the Mac everything except OCR runs, for development.
- Target: hotkey press → overlay visible in **< 300 ms**. Measure, don't assume.

## Goal (simplified)

Recognize a relic → score it. Scores come from `settings/builds.json`: character → build → section (`normal effect` / `deep effect` / `deep curse`) → {official text: points}; `@name` is a wildcard for a named group. A relic's score for a build is the sum of its effects' and curses' points (unlisted effects 0); an unlisted curse rules that build out; the relic shows the best build's score. Scores are drawn by a full-screen overlay on the tiles themselves.

## How it works

`scan(image, engine, manager, scorer, memory) -> Scene` (`src/ranni/scan.py`) is the whole-screenshot pipeline used by `ranni scan` (live mode uses `LiveReader`, below):

1. **Find tiles** (`screen/tiles.py`, `find_relics`): no settings; straight-line square scoring at 540 px height. ~100 ms.
2. **Read text** (`screen/ocr.py`, `read_text`): Windows OCR of the whole screen (lines + boxes).
3. **Match effects** (`scan.find_effects` → `relics/manager.py`, `EffectManager.match`): each line against every pattern in `settings/effects.json`, then `settings/deep_effects.json`; if anything is only in the deep file (a curse or deep-only effect), the relic is deep and all its lines are re-read in the deep file only. Each group option is its own named group (selector), so a match tells which option it was even with typos. Exact match first, else fuzzy with the `regex` package (≤ 10% of the length in edits, ≥ 1, never on digits; lines of 30+ chars only try the 5 most similar effects by rapidfuzz first). Spaces match any spaces; a stray leading icon character is tolerated; unmatched lines are tried joined with the line below (wrapped effects). Gives the official text (`Vigor +2`, the key builds.json uses), the options and the filled-in description. Deep vs normal is decided from the text only (a deep relic with no curse and only effects that also exist as normal ones is read as normal).
4. **Details icon**: the box with ≥ 2 text lines just to its right; it's not a tile.
5. **Selected tile** (`screen/tiles.py`, `find_selected`): its border band is ≥ 1.6× brighter than any other tile's.
6. **Score** (`relics/builds.py`, `Scorer`): one `Build` per character's build, by official text and kind.
7. **Track** (`screen/tracking.py`, `TileMemory`, session only): remember the selected tile's score by a 12×12 thumbnail of its art plus its neighbours' thumbnails (reading order); recall it on tiles that look the same and have ≥ 1 matching neighbour. Conflicting memories → no label. Handles scrolling, selling and identical-looking relics.

Live mode (`ranni run`, `src/ranni/app.py`, Windows): hotkey thread (Ctrl+Alt+Space live on/off, Ctrl+Alt+End quit; `GetMessageW`, no CPU) → scanner thread (while live: capture → `LiveReader.look` (`src/ranni/reader.py`), every 0.1 s; while off nothing runs, not even the cheap check). LiveReader: cheap check (fails → "waiting" line only) → relics in the relic area → OCR the effects area only when it changed and settled for one frame (else reuse) → effects (`find_relic_effects`: the first line is the relic's name; "Deep ..." → deep_effects.json only, else effects.json only; lines are grouped into effects only by the icon before each effect, `screen/layout.py has_bullet`: a line with one starts an effect, lines without continue it; each group is matched once) → score → RowMemory (which relic is where, and what each was read as), forgotten after the popup is gone 1 s → overlay on the main thread (the Qt or Tk window polls a queue every 50 ms and draws `live_view(scene)`; Qt draws in real pixels by scaling the painter by 1/devicePixelRatio). Capture is dxcam (DXGI Desktop Duplication), falling back to mss. The overlay is click-through and excluded from capture (`SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)`) so Ranni never detects its own drawings.

**All Windows code (screen/capture.py, screen/windows_ocr.py, overlay/window.py, overlay/qt_window.py, overlay/win32.py, overlay/hotkeys.py, app.py) was written on macOS and is UNTESTED.** Library APIs were checked against the installed versions' sources/stubs (dxcam 0.3.0, mss 10.2, pywinrt 3.2.1). See TESTING.md.

Samples: `End Screen #1` and `Small Jar #1/#3`. Real in-game PNGs of Relic Rites are needed.

## Code organization: seeing, knowing, showing

```
settings/builds.json     the user's builds: points per effect / deep effect / curse
settings/effects.json    every regular relic effect: pattern (regex; a group named (?P<status>...) fills @status in the description), description, stackable
settings/deep_effects.json  the same for deep relics; its "Curse" section is the curses
src/ranni/
  screen/                SEEING: screenshot -> tiles + text. Knows nothing about effects. Box lives in __init__.py
    capture.py             take a screenshot (dxcam / mss)                       Windows
    tiles.py               find_relics (tiles), find_relics_in (inside a relic area, sizes relative to the screen, ~7 ms), find_selected
    ocr.py                 read_text, default_engine, OcrLine, OcrEngine
    prep.py                cover_icons: the effects area in grey for OCR, with each effect's icon painted over in the panel colour
    windows_ocr.py         the Windows OCR engine                                Windows
    layout.py              line_below, union (wrapped effects)
    tracking.py            RowMemory (live): the row of relics left to right, lined up each frame by the order of their icons' colour fingerprints; each remembers its name, effects and score. TileMemory: the old per-tile memory, for `ranni scan`
    regions.py             LayoutFile / ScreenLayout: settings/layout.json, boxes as fractions of the screen (frame, relics, effects)
    check.py               FrameCheck: the cheap Small Jar check (a line on all 4 sides of the saved popup frame), ~0.2 ms; snap() for setup
  relics/                KNOWING: text -> effect -> score. Pure Python, plain strings only, no screen imports
    manager.py             EffectManager: loads effects.json, decides which effect a line shows
    effect.py              Effect (checks itself on load, fills its description), Match, EffectsError
    pattern.py             EffectPattern: every regex detail
    builds.py              Scorer (loads builds.json, checks every entry against the right file and section), Build (one character's build), Score
  overlay/               SHOWING: what the user sees and presses
    view.py                WHAT to show: Chip / Outline elements with stable ids (live_view, detection_view, status_chip; debug_view / debug_report for `ranni run --debug`: layout, relics, each OCR line -> effect [kind] -> points)
    qt_window.py           Qt overlay (--ui qt): per-pixel alpha, Stage animates by id (fade/rise in, fade out, glide)   Windows
    window.py              Tk overlay (--ui tk, default for now): the same elements, plainly     Windows
    win32.py               make_dpi_aware, make_overlay (click-through, no focus, hidden from capture)   Windows
    __init__.py            OverlayWindow protocol (size/draw/after/run/quit/close), open_overlay(ui)
    draw.py                draw a Scene on a saved image (--debug)
    hotkeys.py             global hotkeys thread                                 Windows
    setup.py               `ranni setup small_jar`: drag frame (snaps), relics and effects boxes live    Windows
    detection.py           `ranni test`: hidden until a set-up screen is detected, then shows its boxes  Windows
  scan.py                the pipeline -> Scene; joins screen/ and relics/ (find_effects: OCR lines -> FoundEffect with box)
  reader.py              LiveReader: the per-frame live pipeline for one screen (check -> relics -> OCR when changed -> score -> track)
  app.py                 live mode wiring                                      Windows
  autopilot.py           auto mode: judge each relic (sell below SCORE / keep / unsure=keep), press, wait for the game; stops on anything odd
  buyer.py               full auto: blind F, up x amount-1, F -> wait for the popup + settle -> BatchPilot -> F dismiss, ROUNDS times
  batch.py               full auto's pilot: goes through exactly AMOUNT relics by counting (judge, 3/right, wait for a new read)
  lock.py                full auto's input lock (always on with --buy), run in a helper process (`python -m ranni.lock`) so Windows doesn't drop the slow mouse hook: low-level keyboard/mouse hooks drop the user's input while full auto runs   Windows
  keys.py                SendInput scan codes (right, 3; up, f for full auto), only while nightreign.exe is in front   Windows
  save/                  READING THE SAVE (read-only): sl2.py decrypt entries, inventory.py owned relics + items by id,
                         gamedata.py + game_data.json (ids -> effect text, relic colour/deep, vessel slots; made by tools/make_game_data.py),
                         collection.py match each effect text to effects.json (MatchCache: .cache/save_matches.json)
  loadout.py             Optimizer: best relics per vessel for a build (colours, white = any, deep slots, non-stacking counted once)
  loadout_report.py      `ranni relics`: prints the best loadouts per build; --check lists wording differences
  cli.py                 `ranni scan <image> [--debug]`, `ranni run`
interactive.py           type lines, see every matching step and the score (logging at DEBUG shows EffectManager's steps)
```

Dependencies go one way: screen/ and relics/ never import each other or overlay/; scan.py joins them; overlay/ draws a Scene. Windows-only packages load lazily (inside functions, or windows_ocr.py only through default_engine) so everything else imports on macOS.

## Tech stack

`numpy`, `opencv-python-headless`, `regex` (fuzzy matching), `rapidfuzz` (quick similarity prefilter); Python's built-in `tkinter` (overlay `--ui tk`, setup window) and `pyside6-essentials` (overlay `--ui qt`, added 2026-11-30 at the user's request); `cryptography` (AES for the save, 2026-12-01); on Windows `dxcam` + `mss` (capture) and the `winrt-*` packages (OCR) (platform markers in `pyproject.toml`). Managed with `uv`, Python 3.12: `uv sync` installs the project editable into `.venv/` and provides the `ranni` command.

Prefer small, boring dependencies. Ask before adding anything heavy (ML frameworks, GUI toolkits).

## Open questions

- Does the untested Windows code run? (first Windows test pending)
- Which screens matter most (Relic Rites, Small Jar Bazaar, End Screen)?
- The user's resolution / aspect ratio (Small Jar #3 is 2560x1600 with the game letterboxed).
- Exact game process name on Windows.

## Working conventions for Claude Code

- **Propose before building, and ask about uncertain design decisions.** Wait for agreement before creating code or files.
- **Keep code small and intuitive.** Don't pre-build options or fallbacks that aren't needed yet.
- Each stage is inspectable via `ranni scan --debug`. Performance claims are measured, not assumed.

---

## Windows notes

- **Capture:** `dxcam` (DXGI) or `windows-capture` (WGC, can target the game window). Create the capture object when the game is detected, not on hotkey. Avoid `PIL.ImageGrab`, `pyautogui.screenshot`, GDI BitBlt.
- **Hotkey:** one thread owns a Win32 message loop (`GetMessageW`, sleeps at 0% CPU). Hotkey registered with `hWnd=None` belongs to that thread; register/unregister/`WM_HOTKEY` all on it. `SetTimer(None, 0, 2000, None)` → on `WM_TIMER` check `psutil` for the game process; `RegisterHotKey` (with `MOD_NOREPEAT`) when it appears, `UnregisterHotKey` when gone. Optional stricter mode: `SetWinEventHook(EVENT_SYSTEM_FOREGROUND)` (keep a reference to the ctypes callback). On `WM_HOTKEY` push to a `queue.Queue`; scan on another thread. Don't use the `keyboard` library (global low-level hook).
- **Overlay:** tkinter window, layered + click-through + topmost via `ctypes` (`WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST`), created hidden at arm time; Tk isn't thread-safe, so the scan thread signals it. PySide6 overlay added as opt-in `--ui qt` (2026-11-30); Tk stays the default until Qt is confirmed live.
- **DPI:** `user32.SetProcessDpiAwarenessContext(-4)` at startup.
- **Borderless windowed** mode required.
- **Launching:** tray app that starts with Windows and arms itself when the game appears; alternative Steam launch option `"C:\path\launch.bat" %command%`.
- **Packaging:** Nuitka (faster startup) or PyInstaller.
