# Ranni

A screen-reading helper for *Elden Ring Nightreign* on Windows. On the **Small Jar Bazaar** popup it reads each relic's
effects with Windows OCR, scores the relic against your builds, and shows the scores on a click-through overlay. It
remembers which relic is which as you scroll the row. With `--auto` it also goes through the row for you, selling the
relics that score too low; with `--buy` (full auto) it buys the relics too, over and over.

It never reads or writes game memory, and only ever reads the save file. Without `--auto` it sends no input to the
game. With `--auto` it presses only **→** (next relic) and **3** (sell); full auto adds **F**, **↑** and **↓** (to buy).
Keys are only sent while the game is the active window.

> Status: works in game for Small Jar Bazaar (live overlay, tracking, auto mode, full auto). Relic Rites and the end
> screen are not done yet. Windows only; developed on a Mac, where everything except capture, OCR, hotkeys and the
> overlay runs.

---

## Quick start (Windows, PowerShell)

```powershell
winget install --id=Git.Git -e
winget install --id=astral-sh.uv -e          # then open a new terminal
git clone <repo-url> Ranni
cd Ranni
uv sync                                       # installs Python 3.12 and everything else
```

Windows OCR needs the English language pack:
`Get-WindowsCapability -Online | Where-Object { $_.Name -like 'Language.OCR*en-US*' }` should say `Installed`
(otherwise: Settings > Time & language > Language & region > add English (United States)).
To update later: `git pull`, then `uv sync`.

Set the game to **Borderless Windowed**, then:

```powershell
uv run ranni setup small_jar             # once: with the Small Jar popup open, drag 3 boxes over it
uv run ranni test --ui qt                # optional: check the popup gets detected
uv run ranni run --ui qt                 # the live overlay
uv run ranni run --ui qt --debug         # ...plus how it got there (every OCR line, its match, its points)
uv run ranni run --auto 8 --dry-run      # auto mode, trying it out: goes right through the row, never sells
uv run ranni run --auto 8                # auto mode: sells relics scoring below 8, keeps the rest
uv run ranni run --auto 8 --buy 5        # full auto: buys 10 of the highlighted shop relic, sells/keeps, 5 times
uv run ranni run --auto 8 --buy 5 --amount 6 --skip-animation   # ...6 at a time, skipping the opening animation
uv run ranni scan <screenshot> --debug   # one screenshot file, for checking things offline
uv run ranni relics                      # your relics from the save: the best loadout for each build
```

Hotkeys: **Ctrl+Alt+Space** turns live mode on/off (and stops auto mode; resumes a paused full auto),
**Ctrl+Alt+End** quits.
[TESTING.md](TESTING.md) has the step-by-step test plan.

---

## How it works

### The big picture

```
        Ctrl+Alt+Space (live on)
                 │
   ┌─────────────▼──────────────┐  ~10 times a second, on its own thread
   │ capture the screen         │  dxcam (DXGI), or mss as a fallback
   └─────────────┬──────────────┘
   ┌─────────────▼──────────────┐
   │ cheap check: is the Small  │  ~1 ms. No → only a small "waiting" line, nothing else runs
   │ Jar popup on screen?       │
   └─────────────┬──────────────┘
   ┌─────────────▼──────────────┐
   │ find the relic tiles and   │  in the relic area only
   │ which one is selected      │
   └─────────────┬──────────────┘
   ┌─────────────▼──────────────┐
   │ effects area changed and   │  no → reuse the last read (no OCR)
   │ settled?  → OCR it         │
   └─────────────┬──────────────┘
   ┌─────────────▼──────────────┐
   │ lines → effects → score    │  effects.json / deep_effects.json, builds.json
   └─────────────┬──────────────┘
   ┌─────────────▼──────────────┐
   │ row memory: which relic is │  remembers every relic's read, across scrolling
   │ where, and what it was     │
   └─────────────┬──────────────┘
          ┌──────┴───────┐
   ┌──────▼─────┐  ┌─────▼──────────────┐
   │  overlay   │  │ auto mode (--auto) │  presses → or 3, waits for the game
   └────────────┘  └────────────────────┘
```

While live mode is off nothing runs at all, not even the cheap check, so Ranni costs the game nothing.

### 1. Setup and the cheap check (`overlay/setup.py`, `screen/check.py`, `screen/regions.py`)

`ranni setup small_jar` grabs one frame and lets you drag three boxes over the game:

| Box | What it's for |
|---|---|
| **frame** (blue) | the popup's outer frame: what the cheap check looks for. It snaps onto the real edges, and turns red if an edge can't be found |
| **relics** (green) | where the relic tiles are |
| **effects** (yellow) | where the selected relic's name and effects are: the only part OCR ever reads |

They're saved in `settings/layout.json` as fractions of the screen, so a layout drawn at 1440p also works at 1080p.

The **cheap check** looks for a straight line along each of the frame's four sides (a brightness jump in the same row
along most of the side). All four must be there. It takes about a millisecond, so it runs on every frame, and only
when it passes does anything else happen. It's specific to Small Jar; Relic Rites and the end screen will get their
own checks, while the relic and effects areas work the same on every screen.

### 2. Relic tiles (`screen/tiles.py`)

Inside the relic area Ranni looks for **squares with straight borders** (relic art is never straight) at a relic's
size, on a small copy of the area so it's fast. Every tile then gets the row's typical size, so the same relic always
gets the same box. The **selected** tile is the one whose border glows (at least 1.6× as bright as any other; about 2×
on the samples). If the glow pulses so that none stands out for a moment, the last selected tile stays selected.

It also checks for the row's **">" arrow** past the last tile (a few percent of white pixels in that strip), which
means there are more relics to scroll to.

### 3. Reading the effects (`reader.py`, `screen/prep.py`, `screen/ocr.py`, `screen/windows_ocr.py`)

OCR is the slow part, so it only runs when needed:
- A tiny copy of the effects area is compared with the last frame's **pixel by pixel**. Even one changed character
  counts as a change.
- When it changed and then **stayed the same for one more frame** (so a panel that's still animating is never read
  half-drawn), it's read. Otherwise the last read is reused.

Before OCR the area is turned grey and **each effect's little icon is painted over** with the panel's colour: OCR used
to swallow the first word after an icon (like "[Raider]"). It's then enlarged a bit (as if the screen were 1620 px
tall) and read by Windows OCR. Pieces of text on the same row are joined back together.

**Reading a line again.** Windows OCR sometimes leaves out a short word at the end of a line, like the "+2" of
"Mind +2", which then matches no effect. So a line that matched nothing (other than the relic's name) is read again on
its own, enlarged more, three ways until one matches: as dark letters on white (what Windows OCR reads best), as the
plain grey line, and the part right of the text read alone (where a dropped "+2" sits). The new read is only used if
it turns the line into an effect, and the line's box grows to cover what it found. Each re-read prints a line to the
console: `read again: line 2 'Mind' -> tries [...] -> 'Mind +2'`. This only happens when a line fails, so it costs
nothing on normal relics.

### 4. Lines → effects (`scan.py`, `relics/manager.py`, `relics/pattern.py`, `relics/effect.py`)

- **The first line is the relic's name.** If it says "Deep" (with one typo allowed), it's a deep relic and its lines
  are looked up in `deep_effects.json` only (effects and curses); otherwise in `effects.json` only.
- **Effects are grouped by their icons.** Every effect has an icon in front of it, so a line with an icon starts an
  effect and lines without one continue it. That's how an effect wrapped onto two lines becomes one.
- **Each group is matched to an effect.** Each effect in the JSON files has a `pattern`: the game's wording, with
  options like `(?P<stat>Vigor|Mind|...) \+(1|2|3)`. Matching is forgiving of OCR mistakes, in this order:
  1. Junk before the first letter (the icon read as "©" or "lil") is dropped.
  2. "+l", "+I" or "+|" is read as "+1", and "+Z" as "+2".
  3. An **exact** match is tried, then a version with all spaces removed (OCR drops and adds spaces).
  4. Then a **fuzzy** match allows a few typos (1 per 10 characters, at least 1). A quick edit-distance check first
     rules out the effects that can't be that close, so this stays fast. Digits are never treated as typos: "+2"
     never becomes "+3".
  5. If a character tag like "[Duchess]" was misread, it's matched without the tag, as long as only one effect fits.

### 5. Scoring (`relics/builds.py`)

`settings/builds.json` lists, for each character and build, how many points each effect is worth (written the way the
game writes it). For each build Ranni adds up the relic's effects (unlisted effects are worth 0; an unlisted **curse**
rules the build out). The relic's score is the **best build's total**, and the overlay names that build.

When Ranni starts, every entry in `builds.json` is checked against the effect files. A typo stops it with a message
(often with "did you mean ...?"), since a misspelled entry would otherwise quietly never score.

### 6. Remembering the row (`screen/tracking.py`)

The popup shows 6 relics at a time out of a longer row. Ranni keeps the **whole row, left to right**, like a person
would:
- Each relic gets a **fingerprint**: a histogram of its icon's colours (only the art, not the dark tile background, so
  the selection glow doesn't change it).
- Each frame, the visible tiles are **lined up against the remembered row in order**. A whole stretch of icons must
  match one after another, so two relics that look alike are told apart by their neighbours. Scrolling shifts the
  stretch by one, and the new relic is added at that end.
- When the effects are read, the name, effects and score are stored on the selected relic. A sold relic is removed
  once the game shows it gone.
- **Each new popup is a new row.** Everything is forgotten once the popup has been gone for 0.25 s (or if the visible
  relics stop lining up with the row for 2 s).

### 7. The overlay (`overlay/view.py`, `overlay/qt_window.py`, `overlay/window.py`, `overlay/card.py`, `overlay/win32.py`)

`view.py` decides **what** to show, as a list of elements with stable ids:
- a gold glow on the selected relic, and each relic's **score hanging under its tile** (X = ruled out by every build)
- a **number above each tile**: its place in the row (1 = the leftmost seen)
- **points next to each effect**, and a **score card** naming the best build
- the **relic list** left of the popup: every relic seen with its number, name, score and effects (one bullet each),
  or "not read yet"; the selected one in gold. A long list keeps the relics around the selected one
- in auto mode, a **banner** above the popup saying what it's doing
- a status line with the time per frame (`--debug`: per step), plus `--debug`'s layout boxes, OCR line boxes, and a
  panel listing each OCR line → its effect → its points

Two windows can draw them. **Qt** (`--ui qt`) has translucent plates, fades, glides and soft shadows; it animates by
id, so an element that appears fades in and one that moves glides. **Tk** (the default) draws the same things plainly.
Both are click-through, always on top, and **hidden from screen capture**, so Ranni never reads its own drawings.

### 8. Auto mode (`autopilot.py`, `keys.py`)

`ranni run --auto 8` goes through the row by itself. For each relic:
1. Wait until its effects were read **after the last key press** and have **stayed the same for 0.3 s**.
2. Judge it:
   - **score below 8** → sell (press **3**); the next relic slides into place
   - **8 or more** → keep (press **→**)
   - **unsure** (a line matched no effect, or nothing was read) → always kept, never sold
3. Wait for the game to show the result before going on. If nothing happens within 3 s, **stop** rather than guess.
4. After the last tile with no ">" arrow past it, the row is done. Open the next batch and it goes on with that row.

Safety: keys are sent as scan codes with `SendInput`, **only while `nightreign.exe` is the active window**. If you
alt-tab away it stops instead of typing into another program. Closing the popup between relics just pauses it.
`--dry-run` judges everything but only presses →. Each decision is printed to the console
(`auto: #3 Grand Scene · score 7 < 8 -> sold`), so you know what was sold.

### 8b. Full auto (`buyer.py`, `batch.py`, `lock.py`)

Three tiers: `ranni run` only rates (no keys); `--auto 8` sells/keeps the relics on screen; `--auto 8 --buy 5
--amount 10` also buys. Highlight the relic to buy in the Small Jar shop (normal, deep...) and turn live on. Each round:

1. Blind, on timers: **F** on the highlighted relic (opens the quantity box at 1), arrows to the amount (**↑** for
   2–5; **↓** for 6–10, since 1 wraps around to 10: 10 is one ↓), **F** (buy). `--amount` is 1–10. With
   `--skip-animation`, one more **F** skips the relics' opening animation, pressed only once the relics are seen
   moving (on a popup that has stopped moving, F would close it).
2. The relic popup appears → wait until its relics stop moving (it opens with an animation).
3. Go through exactly `--amount` relics by counting: rate, **3** (sell) or **→** (keep), wait for the next relic's
   effects, repeat. No row tracking: it knows how many it bought. If the game bought fewer (Murk ran short) or a key
   got lost, the leftover steps land on the last relic (→ does nothing) or a relic is left unrated (kept); what it
   sells is always the relic it just rated on screen.
4. **F** closes the popup (skipped if it closed by itself) → back to 1, until `--buy` rounds are bought.

3 and → are only pressed while the relic popup shows. It stops if the popup doesn't appear (8 s), doesn't close, or the
game isn't in front. `--buy` can't be combined with `--dry-run` (buying spends Murk). If it stops after buying with
"no relics appeared", the quantity box may still be open: close it yourself. Being blind, if the first F doesn't open
the box, the arrow presses move the shop's cursor: check it before running again.

Full auto always locks your keyboard and mouse out while it runs (low-level hooks drop your input; Ranni's own keys,
key releases and **Ctrl+Alt+Space** / **Ctrl+Alt+End** still work). It unlocks when full auto finishes or stops, when
live is turned off, or if Ranni quits or crashes. **Ctrl+Alt+Del** always works. A gamepad isn't locked.

Touchpad gestures (e.g. three fingers up for Task View) are handled by Windows before any program sees them, so the
lock can't block them; turning them off in Settings → Bluetooth & devices → Touchpad avoids it. If the game leaves the
front anyway, full auto **pauses** (no keys, unlocked, its waits stop counting): click back into the game and press
**Ctrl+Alt+Space** to resume from the same step (while paused, Ctrl+Alt+End quits).

### 9. Best loadouts from your save (`save/`, `loadout.py`, `loadout_report.py`)

`ranni relics` reads every relic and vessel you own from the save file and prints, for each build in `builds.json`,
the best relics to put in which vessel: for normal expeditions (3 slots) and for Deep of Night (3 + 3 deep slots).
It doesn't need the game running, and **only reads** the save; it never writes to it.

1. **The save** (`save/sl2.py`): `%APPDATA%\Nightreign\<Steam ID>\NR0000.sl2` is a container of encrypted entries
   (AES-128-CBC with the game's public key). Entries 0–9 are the profiles.
2. **The inventory** (`save/inventory.py`): each relic's item id, 3 effect ids and 3 curse ids; the vessels owned.
3. **What the ids mean** (`save/gamedata.py`, `game_data.json`): the game's own tables give each effect's official
   text, each relic's colour and whether it's deep, and each vessel's slot colours (white = any colour). Made by
   `tools/make_game_data.py` from the open-source save editor's game tables; rerun it after a game update.
4. **Matching** (`save/collection.py`): each effect text goes through the same matcher as OCR lines. Where
   `effects.json` words an effect differently (or doesn't have it), the closest one is taken and listed by
   `ranni relics --check`. Matches are cached in `.cache/` until the effects files change (first run ~10 s, then <1 s).
5. **Optimizing** (`loadout.py`): for each vessel the build's character can use (plus the grails), every combination
   of the 15 best-fitting relics per slot is scored: effects add up, except non-stacking ones (`"stackable": false`),
   which count once (the best level); a relic with a curse the build doesn't list can't be used.

```powershell
uv run ranni relics                      # every build, normal and Deep of Night
uv run ranni relics --build Duchess      # only builds whose name has "Duchess"
uv run ranni relics --mode normal        # normal | deep | both
uv run ranni relics --check              # effect texts in the save that effects.json words differently
uv run ranni relics --profile 2          # another profile in the save (number or name)
```

### Threads (`app.py`)

| Thread | Does |
|---|---|
| main | the overlay window; picks up the newest result every 50 ms |
| hotkeys | waits for Ctrl+Alt+Space / Ctrl+Alt+End (sleeps in `GetMessageW`, no CPU) |
| scanner | while live: capture → reader → auto mode → hand the result to the overlay |

---

## Files

```
settings/
  effects.json          every normal relic effect: pattern (the game's wording), description, stackable
  deep_effects.json     deep relic effects and curses
  builds.json           your builds: points per effect
  layout.json           where the boxes are (made by `ranni setup`)
src/ranni/
  cli.py                the `ranni` command
  app.py                live mode: threads, hotkeys, overlay, auto mode
  reader.py             the per-frame live pipeline (check → tiles → OCR when changed → score → track)
  autopilot.py          auto mode's decisions
  buyer.py              full auto: buy in the shop, go through the batch (batch.py), close it, again
  batch.py              full auto: go through one bought batch by counting
  lock.py               full auto's input lock: keeps your keyboard and mouse out while full auto runs
  keys.py               pressing keys in the game (only while it's the active window)
  save/                 reading the save (read-only): decrypt, inventory, game tables, matching
  loadout.py            the loadout optimizer; loadout_report.py prints `ranni relics`
  scan.py               lines → effects (by icons), deep relics, and `ranni scan` for screenshot files
  screen/               seeing: capture, cheap check, tiles, icon covering, OCR, line layout, row memory
  relics/               knowing: effects, patterns, matching, builds and scoring
  overlay/              showing: what to draw, the Qt and Tk windows, setup, `ranni test`, hotkeys
tools/make_game_data.py remakes save/game_data.json from the game's tables (after a game update)
interactive.py          type effect lines and watch every matching step and the score
```

[CLAUDE.md](CLAUDE.md) has the developer notes; [TESTING.md](TESTING.md) the Windows test plan.

## Development (macOS)

Everything except capture, OCR, hotkeys and the overlay runs on the Mac:

```bash
uv sync
uv run python interactive.py                            # type effect lines, see the match and score
uv run ranni scan "samples/Small Jar #1.webp" --debug   # tiles only (no OCR on the Mac)
uvx pyright                                             # type check (should say 0 errors)
```

## What's next

- Checks for **Relic Rites** and the **end screen** (the relic and effects areas already work the same way)
- Tuning numbers from live play: the selected-tile glow threshold, the arrow check
- Making the Qt overlay the default once it's been used enough
