# Testing Ranni on Windows

All Windows parts (screen capture, hotkeys, overlay, Windows OCR) were written on a Mac and
have **never been run**. Expect a fix or two. If something fails, copy the **whole console
output** (and the debug image if there is one) back to Claude.

Go in order: each step tests one more piece.

## 0. Setup (once)

1. Copy the project folder to the Windows PC (or push/pull it with git).
2. Install uv (PowerShell):
   ```powershell
   powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
   ```
3. In the project folder:
   ```powershell
   uv sync
   ```
   This installs Python 3.12 and everything else, including the Windows-only packages.
4. Windows OCR needs an English language pack with OCR. Check (PowerShell):
   ```powershell
   Get-WindowsCapability -Online | Where-Object { $_.Name -like 'Language.OCR*en-US*' }
   ```
   `State : Installed` is good. If not: Settings > Time & language > Language & region > add English (United States).

## 1. OCR + scoring on a screenshot (no game needed)

```powershell
uv run ranni scan "samples\End Screen #1.jpg" --debug
```
Expected:
- `5 tiles, selected: #0`
- under **text read**: the lines on screen, including `Polished Burning Scene`, `Improved Dragon Cult Incantations`, `Faith +1`
- under **effects recognized**: `Improved Dragon Cult Incantations (normal)`, `Faith +1 (normal)`, each with its points
- a `Score ...` line for the best build in `settings\builds.json`
- open `debug\End Screen #1\scene.png`: tiles boxed, the selected one yellow with its score, points next to the effects

Also try `"samples\Small Jar #1.webp"` and `"samples\Small Jar #3.png"`.

This tests Windows OCR. If it fails, this is the most likely place: send the error.

## 2. Live overlay, without the game

1. Once, with the Small Jar popup open in game: `uv run ranni setup small_jar`.
2. In a terminal:
   ```powershell
   uv run ranni run            # or: uv run ranni run --ui qt
   ```
   It prints `Ranni is running...` and which capture it uses (`capture: dxcam`).
3. Press **Ctrl+Alt+Space**. Away from the popup only a small "waiting for Small Jar Bazaar" line shows. In it:
   - a gold glow on the selected relic, and a score hanging under each relic you have visited (X: ruled out)
   - points next to each recognized effect, and a score card above the effects area's right end
   - a number above each relic (1 = the leftmost relic seen), and left of the popup the relic list: every relic
     seen with that number, its name, score and effects (bullets) once read, "not read yet" otherwise. The selected
     one is gold. A long list keeps the relics around the selected one ("n more before / after")
   - bottom-left status line: how long a frame takes (`--debug`: each step: check / relics / read or reuse / ...)
   - `--text-boxes` also outlines every line OCR read
4. **Ctrl+Alt+Space** again turns it off. **Ctrl+Alt+End** (or Ctrl+C in the terminal) quits.

Clicks should go through the overlay to whatever is underneath.

## 3. In the game

1. Set the game to **Borderless Windowed** (exclusive fullscreen hides overlays and can give black captures).
2. `uv run ranni run`, open Relic Rites (or the bazaar / end screen), press **Ctrl+Alt+Space**.
3. Move the selection over a few relics. Each selected relic should get a score on its tile, and
   **tiles you already visited should keep their score** (tracking) as you move on and scroll.
4. Take a few screenshots for `samples\` (Win+PrtScn saves PNGs to Pictures\Screenshots),
   especially **Relic Rites**. Real screenshots are the best way to tune detection.

## 3b. Auto mode

Auto mode goes through the Small Jar row by itself: below the score it sells (presses 3), otherwise it keeps and
presses right, until the last relic (the last tile, with no ">" arrow past it). Sold relics can be undone by resetting.

1. First a dry run (never sells, only presses right): `uv run ranni run --auto 8 --dry-run --ui qt`
2. Open Small Jar, select the first relic, click the game so it's in front, press **Ctrl+Alt+Space**.
3. A banner above the popup says what it's doing; the console prints one line per relic
   (`auto: #3 Grand Scene ... · score 5 < 8 -> would sell`). Check the verdicts match what you'd do.
4. Then for real: `uv run ranni run --auto 8 --ui qt`.

After the last relic of a row it waits: dismiss the popup and open the next batch, and it goes through that row too
(every new popup is a new row; counts add up). Closing the popup between relics just pauses it.

It stops for good (red banner, and a line in the console) when: a key didn't change anything within 3 s, the popup
closed or the row changed while it was waiting for the game to react to a key, or the game isn't the active window (keys are only sent to nightreign.exe; if the
banner names the game's program as something else, tell me its name). **Ctrl+Alt+Space** stops it any time. Relics
whose effects didn't fully match ("unsure") are always kept, never sold. Don't press keys yourself while it runs.

If keys don't do anything in game at all, the game may ignore simulated input: tell me.

### Full auto (buying too)

1. In the Small Jar shop, put the cursor on the relic to buy. Click the game so it's in front.
2. Start small: `uv run ranni run --auto 8 --buy 1 --amount 2 --ui qt`, then **Ctrl+Alt+Space**.
3. Watch: F (quantity box) → ↑ once → F (buys 2) → "waiting for the new relics to settle" → `full auto:  1/2 ...`,
   `2/2 ...` → "batch done" → F closes the popup → "done: bought 1 times".
4. If the quantity box opens slower than Ranni presses ↑ (the count ends up wrong), tell me: the waits are guesses.
5. Then for real: `uv run ranni run --auto 8 --buy 5 --amount 10 --ui qt`.
6. The lock is always on with `--buy`. While it runs, your keys and mouse should do nothing (the console says "lock: keyboard and
   mouse locked"). Press **Ctrl+Alt+Space**: it must stop and unlock ("lock: ... unlocked"). If the lock ever doesn't
   let go: **Ctrl+Alt+Del** → Task Manager → end Python.
7. Pause: while it runs, swipe three fingers up (Task View). The console should say `full auto: paused: the game isn't
   in front` and your mouse should work again. Click back into the game, press **Ctrl+Alt+Space**: `resumed`, it locks
   again and carries on with the same batch.

## 3c. Best loadouts from your save

No game needed (it only reads the save file; it never changes it):

1. `uv run ranni relics --check`: the header should show your profile's name and about as many relics as you have.
   The lists are effect texts from your save that `effects.json` words differently or doesn't have; send me the output
   if you want them lined up with the game's wording.
2. `uv run ranni relics`: for each build, the best vessel and the relic for each slot, with each effect's points.
   Check one in game (Relic Rites → that vessel): do the colours fit, and does it look like the best you have?
3. If it says the save wasn't found, give it with `--save "C:\Users\<you>\AppData\Roaming\Nightreign\<id>\NR0000.sl2"`.
   If it can't read it, close the game (or wait a moment, it may have been saving) and try again.

## 4. Your builds

Edit `settings\builds.json`: for each character, each build, how many points each effect is worth.
Effects are written as the game shows them (the official text, e.g. `Vigor +2`; case and spacing don't matter):

```json
{
  "Duchess": {
    "Favorite Build": {
      "normal effect": {"Improve Daggers Attack Power": 9, "Magic Attack Up +2": 9},
      "deep effect":   {"Dormant Power Helps Discover @weapon": -1},
      "deep curse":    {"Reduced Vigor and Arcane": 0, "Reduced Rune Acquisition": -2}
    }
  }
}
```

A relic's score for a build = the sum of its effects' and curses' points (unlisted effects = 0).
A curse that isn't listed rules that build out. The relic shows the best build's score.
`@weapon` stands for any value of the effect's group named `weapon` (see the patterns in the effects files).
Ranni checks every entry when it starts and names any that isn't a real effect of its section.

## If something goes wrong

| Symptom | Try / send |
|---|---|
| `dxcam unavailable (...)`, or black / frozen captures | `uv run ranni run --capture mss` |
| `warning: hotkey #1 is already used by another program` | Another app owns Ctrl+Alt+Space. Tell Claude which key to use instead. |
| `warning: ... can't hide the overlay from capture` | Windows is older than 10 (2004). Ranni may detect its own boxes. |
| `OCR unavailable (...)` / no text read | Check step 0.4 (language pack); send the error |
| Boxes are offset from the tiles | Display scaling issue: tell Claude your resolution and scaling % |
| Overlay too slow | Send the bottom-left status line (it shows ms per step) |
| Anything else | The whole console output, plus `debug\...\scene.png` if it was a `scan` |

Options: `ranni run --interval 0.5` (scan less often), `ranni run --no-text-boxes` (hide the blue text outlines).
