# R36SX Game Adder

A small Windows tool that puts games on an R36SX handheld's SD card in the right folders, with covers,
and checks every copy. It works offline; with **Find covers online** ticked it also finds covers on the internet.
You pick files (or a folder, or `.zip` files), check the list, and press **Add to card**.

<p align="center">
  <img src="docs/game-adder.png" width="85%" alt="Game Adder window: a list of games with their console, cover and what will happen">
</p>

It is made for cards that run [FrogUI](https://github.com/tzubertowski/FrogUI) with the
[VANTA / PULSE interface](https://github.com/imtonyhere/FrogUI-VANTA). It finds the card by its `roms` and `frogui` folders.

## What it does

- **Knows the console** from the file type (`.gb`, `.gbc`, `.gba`, `.nes`, `.sfc`, `.md`, `.sms`, `.gg`, `.pce`, `.p8`/`.p8.png`,
  `.tic` and more, 22 consoles in all). It copies each game to that console's folder.
- **Asks when it can't tell:** `.bin` can be Mega Drive or Atari 2600, so you pick the console.
- **Covers:** a picture with the same name as the game, next to it or in the same `.zip`, becomes its cover, shrunk to fit 250 px.
  Otherwise you can pick any picture, or let it make a VANTA-style name tile.
- **Finds covers online** (optional, on by default; untick **Find covers online** to stay offline):
  - Automatic: first a box-art scan from [libretro-thumbnails](https://github.com/libretro-thumbnails),
    found by the game's name; else the first box-shaped picture from a Bing image search with SafeSearch on strict.
  - **Change cover...** shows 10 pictures from the search; click one to use it. **Reroll** shows the next 10.
  - Only the game's file name and console are sent. No account or key is needed.
  - A game that shares its name with another game can get that game's picture, so check each cover.
- **Converts TIC-80 games written in Fennel to Lua**, because the R36SX's TIC-80 runs Lua only. The art, sound and music
  stay byte for byte the same. This needs `fennel.exe` (see below).
- **Checks before it copies:** already on the card, picked twice, not enough space, text documents saved with a game's
  file type, Windows programs, patches, disc images and 7-Zip/RAR archives each get a red line with the reason.
- **Copies safely:** each file is written under a temporary name and read back to compare. Only then does it get its real
  name. A cover already on the card is never replaced.

What it never does: download games (only cover pictures, and only when the box is ticked), patch games, or replace
or delete anything on the card.

## Requirements

- Windows 10 or 11
- An internet connection only for online covers
- [Python 3.10+](https://www.python.org/downloads/) with Tkinter (included in the python.org installer)
- Pillow: `pip install -r requirements.txt`
- Optional, for Fennel carts only: `fennel.exe` from [fennel-lang.org](https://fennel-lang.org/setup) (the standalone Windows
  build). Put it next to `adder_core.py`, put it on your `PATH`, or set `GAME_ADDER_FENNEL` to its full path.

## Use

1. Put the console's card in the PC.
2. Double-click **Start Game Adder.bat** (or run `pythonw "Game Adder.pyw"`). The top line shows the card it found and its
   free space. **Choose card folder...** lets you point at it yourself.
3. Press **+ Add game files...** or **+ Add a folder...**. Plain game files and `.zip` files both work.
4. Check the list:
   - **White lines** will be added.
   - **Yellow lines** need a look: pick the right console on the right-hand side.
   - **Red lines** are skipped, and the reason is shown.
5. Press **Add to card** and confirm. A log of every file written is kept in `logs\`.
6. Eject the card safely in Windows before taking it out.

## Tests

```sh
python test_adder.py
```

This runs 86 checks on a fake card in a temporary folder: file types, `.zip` handling (including names that try to leave
the folder), duplicates, covers, safe copying, the Fennel header, and the online cover search with a pretend internet
(no real network is used). Seven more check a real Fennel translation, if you
provide a cart and the Lua cart it should become:

```sh
set ADDER_TEST_FENNEL_CART=path\to\game.fennel.tic
set ADDER_TEST_LUA_CART=path\to\game_lua.tic
python test_adder.py
```

## Files

| File | What it is |
| --- | --- |
| `adder_core.py` | All the logic (finding the card, file types, zips, covers, Fennel to Lua, checked copying). It has no window, so it can be tested. |
| `cover_search.py` | Online covers: libretro-thumbnails and Bing image search (web addresses only, size and format limits). |
| `Game Adder.pyw` | The window (Tkinter). |
| `test_adder.py` | The checks. |
| `Start Game Adder.bat` | Opens the window without a console. |

## Please use legal games

There are lots of free homebrew games for these consoles, for example on [itch.io](https://itch.io/games/tag-homebrew).
The tool refuses patch files; please add only games you are allowed to use.

## Licence

Public domain, via [The Unlicense](LICENSE). Anyone can use, copy, change, share or sell it, for any purpose, with no need to ask or give credit.
