# R36SX Console Game and Media Adder

A small Windows tool that puts games on an R36SX handheld's SD card in the right folders, with covers,
and checks every copy. It works offline; with **Find covers online** ticked it also finds covers on the internet.
You pick files (or a folder, or `.zip` files), check the list, and press **Add to card**.

A second tab, **Media**, converts your own videos, books, music and pictures for the console and copies them to a
second card (the media card). See [Media tab](#media-tab) below.

<p align="center">
  <img src="docs/game-adder.png" width="85%" alt="Console Game and Media Adder window: a list of games with their console, cover and what will happen">
</p>

It is made for cards that run [FrogUI](https://github.com/tzubertowski/FrogUI) with the
[VANTA / PULSE interface](https://github.com/imtonyhere/FrogUI-VANTA). It finds the card by its `roms` and `frogui` folders.

## What it does

- **Knows the console** from the file type (`.gb`, `.gbc`, `.gba`, `.nes`, `.sfc`, `.md`, `.sms`, `.gg`, `.pce`, `.p8`/`.p8.png`,
  `.tic` and more). It copies each game to that console's folder.
- **PlayStation discs** (`.pbp`, `.chd`, `.iso`, `.img`, `.cue`, `.m3u`) go to `roms/ps1r`. A `.cue` brings its `.bin`
  tracks with it; a `.m3u` lists the discs of a game on several discs. Big discs are copied without freezing the window.
- **Arcade sets** (MAME-style `.zip` files of chip dumps, like `1942.zip`) are copied whole to `roms/arcade`, or to
  `cps1`/`cps2`/`cps3`/`neogeo`/`m2k` when they come from a folder of that name. In a folder called MAME (or arcade,
  FBA, CPS, Neo Geo) every set is found; elsewhere only clear sets, so a console game with extra files is never taken
  for one. A pack's `FILELIST.CSV` gives the full name for the cover search.
- **Asks when it can't tell:** a small `.bin` can be Mega Drive or Atari 2600, so you pick the console.
- **Covers that come with the game** are used by themselves, shrunk to fit 250 px: a picture with the game's name (or the
  `.zip`'s name, for a `.zip` with one game) next to it, inside the same `.zip`, or in a covers folder beside it
  (`IMAGES`, `covers`, `boxart`, `media\images`...). EmulationStation names such as `Contra-image.png` work too.
  A picture the size of the console's screen is a screenshot (many packs have title screens, not box art), so it is
  only used when nothing better is found. **Came with** (key C) goes back to the picture the game came with.
  Otherwise you can pick any picture, or let it make a VANTA-style name tile.
- **Keys:** Up/Down move through the list, R removes, P changes the cover, N uses the name tile, C the picture it came with.
- **Finds covers online** (optional, on by default; untick **Find covers online** to stay offline):
  - Automatic: first a box-art scan from [libretro-thumbnails](https://github.com/libretro-thumbnails) (its list of
    names is read once per console, so only the right picture is asked for); else the best of the first 10 pictures
    from a Bing image search with SafeSearch on strict. Each is judged: the game's name and "box art / cover" near it
    count for it; "gameplay", "screenshot", "cartridge", shop listings and another console's name count against it;
    box shape, colour, trusted sites and several results showing the same picture help. If none is good enough, the
    game keeps the picture it came with, or the name tile.
  - Four games are searched at a time: about 3 minutes for 500 games.
  - **Change cover...** shows 10 pictures from the search; click one to use it. **Reroll** shows the next 10.
  - Only the game's file name and console are sent. No account or key is needed.
  - A game that shares its name with another game can get that game's picture, so check each cover.
- **Converts TIC-80 games written in Fennel to Lua**, because the R36SX's TIC-80 runs Lua only. The art, sound and music
  stay byte for byte the same. This needs `fennel.exe` (see below).
- **Checks before it copies:** already on the card, picked twice, not enough space, text documents saved with a game's
  file type, Windows programs, patches, a `.cue` with a missing track, files packed for the factory system only (`.fba`)
  and 7-Zip/RAR archives each get a red line with the reason.
- **Copies safely:** each file is written under a temporary name and read back to compare. Only then does it get its real
  name. A cover already on the card is never replaced.

What it never does: download games (only cover pictures, and only when the box is ticked), patch games, or replace
or delete anything on the card.

## Media tab

For your own files only: it never downloads media. It writes the layout in [docs/media-card-format.md](docs/media-card-format.md).

- **Videos:** each file gets what it needs, and the list says which.
  - Already console-ready MP4: copied as it is.
  - The right picture in another file type (e.g. MKV): repackaged to MP4 without re-encoding.
  - Anything bigger or in other formats (1080p/4K, H.265, AVI...): converted to MP4 H.264 (up to 640x360 widescreen or 640x480), about 500 kbps, with AAC sound.
  - Small or low-quality sources get a lower bitrate, so they never grow.
  - Subtitles (text or picture tracks, or an `.srt`/`.ass` beside the video) are burned into the picture.
  - Series episodes are named `S01E05 - Title.mp4` from their file names, with `series.json`, an optional Skip-intro time and a series picture.
- **PDF books** become page pictures 480 wide, for the console's sideways reader:
  - **book:** margins trimmed
  - **manga:** right to left, double pages split, `Books\Manga\<Series>\Volume NN` (or `Chapter NNNN`)
  - **manhwa / webtoon:** the strip cut between panels into pieces about 1200 px tall, `Books\Manhwa\<Series>\Chapter NNNN`
    (`0012.5` works). For web pages printed to PDF, the stored artwork is joined and the printed headers are left out.
  - One `cover.jpg` and `book.json` per series. The kind is guessed from the folder name. EPUB and TXT are copied as they are.
- **Music:** MP3/FLAC/OGG/OPUS/WAV/M4A are copied as they are; other formats become MP3 192k with the tags kept. Each album gets a `cover.jpg`.
  - Songs are sorted into `Music\<Language>\<Genre>\<Album>\`. The language comes from the song's tag, else its letters (Tamil, Hindi, Korean, Japanese...), else a folder name like "Tamil songs"; the genre from the tag or a folder name; unknown is "Other".
  - Both can be changed in the side panel, for several songs at once. The same language and genre are written into the song's own tags without re-encoding (M4A, AAC and WAV: genre only).
- **Backgrounds:** pictures become 640x480 JPG in the games card's `frogui\wallpapers\`.
- **Before copying:** it shows the estimated size and the card's free space, and checks the real size again before each copy.
- **While copying:** each item goes on all or nothing; a failed copy is cleaned up. Every file is read back, and nothing already on a card is replaced.

It needs **FFmpeg** for videos and music. Download a Windows build, for example the "essentials" zip from [gyan.dev](https://www.gyan.dev/ffmpeg/builds/) (linked from ffmpeg.org). Put `ffmpeg.exe` and `ffprobe.exe` in a folder named `ffmpeg` next to `media_core.py`, or on your `PATH`, or set `GAME_ADDER_FFMPEG_DIR`. FFmpeg is not included in this repository.

## Requirements

- Windows 10 or 11
- An internet connection only for online covers
- [Python 3.10+](https://www.python.org/downloads/) with Tkinter (included in the python.org installer)
- Pillow and pypdfium2: `pip install -r requirements.txt`
- For the Media tab's videos and music: FFmpeg (see [Media tab](#media-tab))
- Optional, for Fennel carts only: `fennel.exe` from [fennel-lang.org](https://fennel-lang.org/setup) (the standalone Windows
  build). Put it next to `adder_core.py`, put it on your `PATH`, or set `GAME_ADDER_FENNEL` to its full path.

## Use

1. Put the console's card in the PC.
2. Double-click **Start Console Game and Media Adder.bat** (or run `pythonw "Game Adder.pyw"`). The top line shows the card it found and its
   free space. **Choose card folder...** lets you point at it yourself.
3. Press **+ Add game files...** or **+ Add a folder...**. Plain game files and `.zip` files both work.
4. Check the list:
   - **White lines** will be added.
   - **Yellow lines** need a look: pick the right console on the right-hand side.
   - **Red lines** are skipped, and the reason is shown.
5. Press **Add to card** and confirm. A log of every file written is kept in `logs\`.
6. Eject the card safely in Windows before taking it out.

Long lists have a scroll bar, and the line under the list says where you are ("41 of 150"). Keys (not while typing in a box):

| Key | What it does |
| --- | --- |
| Up / Down | Move through the list |
| R | Remove the picked line from the list (never from the card) and go to the next one |
| P | Change the picture (Change cover window; a picture from the PC when online covers are off) |
| N | Use the name tile |

The Media tab has Up / Down and R too.

## Tests

```sh
python test_adder.py
```

This runs 159 checks on a fake card in a temporary folder: file types, `.zip` handling (including names that try to leave
the folder), duplicates, covers, safe copying, PlayStation discs, arcade sets, the Fennel header, and the online cover search and judging with a pretend internet
(no real network is used). Seven more check a real Fennel translation, if you
provide a cart and the Lua cart it should become:

```sh
set ADDER_TEST_FENNEL_CART=path\to\game.fennel.tic
set ADDER_TEST_LUA_CART=path\to\game_lua.tic
python test_adder.py
```

For the Media tab (without FFmpeg, the conversion checks are skipped and the rest still run):

```sh
python test_media.py
python test_media_tab.py
```

`test_media.py` runs 452 checks:
- episode and title parsing
- sizes and card paths
- `series.json` / `book.json`
- real conversions of small generated videos (copy / repackage / convert, subtitles, Stop), songs and PDFs
- the webtoon joining, and the 480-wide book folders and pieces
- refusal of crafted files that try to open other files
- music sorting by language and genre, and the tags written back without re-encoding

`test_media_tab.py` drives the window on pretend cards in a temporary folder. It covers adding, duplicates, typing in the side panel, a copy that fails half-way, subtitle choice across episodes, and setting a song's language and genre.

`test_keys.py` opens the window briefly and checks the keys, the scroll bar, the position line, and covers that come with games (beside them, in a `.zip`, in an `IMAGES` folder, wrong-name and broken pictures, 2000 games in one folder):

```sh
python test_keys.py
```

## Files

| File | What it is |
| --- | --- |
| `adder_core.py` | All the logic (finding the card, file types, zips, covers, Fennel to Lua, checked copying). It has no window, so it can be tested. |
| `cover_search.py` | Online covers: libretro-thumbnails and Bing image search (web addresses only, size and format limits). |
| `Game Adder.pyw` | The window (Tkinter). |
| `media_core.py` | The Media tab's logic: file types, name parsing, FFmpeg and PDF work. No window. |
| `media_tab.py` | The Media tab (Tkinter). |
| `test_adder.py`, `test_media.py`, `test_media_tab.py`, `test_keys.py` | The checks. |
| `docs/media-card-format.md` | The media card layout the Media tab writes. |
| `Start Console Game and Media Adder.bat` | Opens the window without a console. |

## Please use legal games and media

There are lots of free homebrew games for these consoles, for example on [itch.io](https://itch.io/games/tag-homebrew).
The tool refuses patch files; please add only games you are allowed to use. That includes PlayStation discs and arcade sets: use homebrew, or sets their makers have released for free (MAME's site lists some). The same goes for the Media tab: add only
videos, books and music you own or are allowed to copy.

## Licence

FFmpeg and pypdfium2 are separate projects with their own licences; they are not part of this repository.

Public domain, via [The Unlicense](LICENSE). Anyone can use, copy, change, share or sell it, for any purpose, with no need to ask or give credit.
