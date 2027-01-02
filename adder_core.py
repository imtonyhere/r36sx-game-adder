"""Game Adder: the logic, with no window, so it can be tested.

Works fully offline. Finds the R36SX card, works out each game's console from its file type,
converts what the console needs (TIC-80 Fennel carts to Lua, covers to 250 px), and copies with
a check that each copy matches. Nothing is downloaded and no game is patched."""
import hashlib
import os
import re
import shutil
import string
import subprocess
import tempfile
import zipfile
from dataclasses import dataclass, field

from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))


def find_fennel():
    """The Fennel translator (fennel.exe from fennel-lang.org): GAME_ADDER_FENNEL if set, else next
    to this file, in ../fennel, or on the PATH. '' if none is found."""
    for cand in (os.environ.get('GAME_ADDER_FENNEL', ''), os.path.join(HERE, 'fennel.exe'),
                 os.path.join(HERE, '..', 'fennel', 'fennel.exe'), shutil.which('fennel') or ''):
        if cand and os.path.isfile(cand):
            return cand
    return ''


COVER_MAX = 250
MAX_GAME = 64 * 1024 * 1024  # bigger is not a game for these consoles
MAX_DISC = 1024 * 1024 * 1024  # a PlayStation disc (CD, at most about 800 MB)

# Console name, card folders to use (first one that exists wins; else the first), label on covers.
CONSOLES = {
    'gb':      ('Game Boy / Color', ['gb'], 'GAME BOY'),
    'gba':     ('Game Boy Advance', ['gba'], 'GBA'),
    'nes':     ('NES', ['nes', 'FC'], 'NES'),
    'fds':     ('Famicom Disk', ['fds'], 'FAMICOM DISK'),
    'snes':    ('SNES', ['snes'], 'SNES'),
    'md':      ('Mega Drive', ['MD'], 'MEGA DRIVE'),
    'sms':     ('Master System / Game Gear', ['gg'], 'MASTER SYSTEM'),
    'pce':     ('PC Engine', ['pce'], 'PC ENGINE'),
    'lnx':     ('Atari Lynx', ['lnx'], 'LYNX'),
    'a26':     ('Atari 2600', ['a26'], 'ATARI 2600'),
    'a78':     ('Atari 7800', ['a78'], 'ATARI 7800'),
    'ngpc':    ('Neo Geo Pocket', ['ngpc'], 'NEO GEO POCKET'),
    'wswan':   ('WonderSwan', ['wswan'], 'WONDERSWAN'),
    'vb':      ('Virtual Boy', ['vb'], 'VIRTUAL BOY'),
    'col':     ('ColecoVision', ['col'], 'COLECOVISION'),
    'pokem':   ('Pokemon Mini', ['pokem'], 'POKEMON MINI'),
    'pico8':   ('PICO-8', ['pico8'], 'PICO-8'),
    'tic80':   ('TIC-80', ['tic80'], 'TIC-80'),
    'j2me':    ('Java phone game', ['j2me'], 'JAVA'),
    'arduboy': ('Arduboy', ['arduboy'], 'ARDUBOY'),
    'chip8':   ('CHIP-8', ['chip8'], 'CHIP-8'),
    'lowresnx': ('LowRes NX', ['lowres-nx'], 'LOWRES NX'),
    'psx':     ('PlayStation', ['ps1r', 'ps1'], 'PLAYSTATION'),  # ps1r = PCSX ReARMed on the card
    'arcade':  ('Arcade', ['arcade'], 'ARCADE'),  # a whole arcade board in one .zip, added as it is
    'm2k':     ('Arcade - MAME 2000', ['m2k'], 'ARCADE'),
    'cps1':    ('Arcade - Capcom CPS-1', ['cps1'], 'CPS-1'),
    'cps2':    ('Arcade - Capcom CPS-2', ['cps2'], 'CPS-2'),
    'cps3':    ('Arcade - Capcom CPS-3', ['cps3'], 'CPS-3'),
    'neogeo':  ('Arcade - Neo Geo', ['neogeo'], 'NEO GEO'),
}
ARCADE_KINDS = ('arcade', 'm2k', 'cps1', 'cps2', 'cps3', 'neogeo')  # one family: checked together on the card

EXTENSIONS = {
    '.gb': 'gb', '.gbc': 'gb', '.gba': 'gba', '.nes': 'nes', '.unf': 'nes', '.fds': 'fds',
    '.sfc': 'snes', '.smc': 'snes', '.md': 'md', '.gen': 'md', '.smd': 'md',
    '.sms': 'sms', '.gg': 'sms', '.pce': 'pce', '.lnx': 'lnx', '.lyx': 'lnx',
    '.a26': 'a26', '.a78': 'a78', '.ngp': 'ngpc', '.ngc': 'ngpc', '.ws': 'wswan', '.wsc': 'wswan',
    '.vb': 'vb', '.col': 'col', '.min': 'pokem', '.p8': 'pico8', '.tic': 'tic80',
    '.jar': 'j2me', '.arduboy': 'arduboy', '.hex': 'arduboy', '.ch8': 'chip8', '.nx': 'lowresnx',
    '.pbp': 'psx', '.chd': 'psx', '.iso': 'psx', '.img': 'psx', '.cue': 'psx', '.m3u': 'psx',
}
# PlayStation discs. A .cue (and a .m3u for several discs) is a short list of the files that make the disc:
# those files go to the card with it.
DISC_KINDS = {'.pbp', '.chd', '.iso', '.img', '.cue', '.m3u'}
LIST_KINDS = {'.cue', '.m3u'}
# One file type, several consoles: the person chooses; the first is the guess.
AMBIGUOUS = {'.bin': ['md', 'a26']}

REFUSED = {
    '.exe': 'a Windows program, not a console game',
    '.msi': 'a Windows installer, not a console game',
    '.bat': 'a Windows script, not a console game',
    '.ips': 'a patch for another game: patched games are not added',
    '.bps': 'a patch for another game: patched games are not added',
    '.ups': 'a patch for another game: patched games are not added',
    '.xdelta': 'a patch for another game: patched games are not added',
    '.fba': 'a game packed for the factory system only: FrogUI cannot run this format',
    '.7z': 'a 7-Zip archive: unpack it first, then add the game inside',
    '.rar': 'a RAR archive: unpack it first, then add the game inside',
}
PICTURES = {'.png', '.jpg', '.jpeg', '.webp', '.bmp', '.gif'}
MAX_PICTURE = 30 * 1024 * 1024
TEXT_ROMS = {'.p8', '.cue', '.m3u'}  # plain text; every other game file is binary
DOC_NAMES = re.compile(r'^(readme|read me|license|licence|changelog|changes|history|notes?|manual|install)\b', re.I)
BAD_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


@dataclass
class Game:
    source: str              # the file on the PC (unpacked if it came in a .zip)
    name: str                # file name it will have on the card
    console: str = ''        # key of CONSOLES; '' = unknown
    choices: list = field(default_factory=list)  # more than one: the person picks
    cover: str = ''          # a picture to use; '' = a designed name tile
    problem: str = ''        # why it cannot be added ('' = fine)
    note: str = ''           # what will be done to it, in plain words
    fennel: bool = False     # a TIC-80 cart written in Fennel: converted to Lua
    origin: str = ''         # the .zip it came from, if any
    cover_from: str = ''     # 'searching', 'online', 'none' (nothing found online), 'pc'
    came_with: str = ''      # the picture that came with the game (even a screenshot), to go back to
    parts: list = field(default_factory=list)  # files that go with it (a .cue's .bin tracks), full paths
    full_title: str = ''     # a longer name than the file's (an arcade set's "1942 (Revision B)")

    @property
    def stem(self):
        """The name without its file type, as the card's covers use it ("Celeste.p8" for .p8.png)."""
        return self.name.rsplit('.', 1)[0]

    @property
    def title(self):
        if self.full_title:
            return re.sub(r'\s*[\(\[][^\)\]]*[\)\]]', '', self.full_title).strip() or self.full_title
        t = re.sub(r'\.p8$', '', self.stem).replace('_', ' ')
        return re.sub(r'\s*[\(\[][^\)\]]*[\)\]]', '', t).strip() or t.strip()


# ---- the card ---------------------------------------------------------------

def is_card(root):
    return os.path.isdir(os.path.join(root, 'roms')) and os.path.isdir(os.path.join(root, 'frogui'))


def find_cards():
    """Drive roots that look like an R36SX card (roms and frogui folders)."""
    found = []
    for letter in string.ascii_uppercase[3:]:
        root = f'{letter}:\\'
        try:
            if is_card(root):
                found.append(root)
        except OSError:
            pass
    return found


def free_bytes(root):
    return shutil.disk_usage(root).free


def target_folder(card, console):
    folders = CONSOLES[console][1]
    for f in folders:
        if os.path.isdir(os.path.join(card, 'roms', f)):
            return f
    return folders[0]


def on_card(card, game):
    """The card path if this game's file name is already in any folder of its console (for an arcade
    set: in any arcade folder, since the same set may sit under CPS-2 or Arcade)."""
    kinds = ARCADE_KINDS if game.console in ARCADE_KINDS else (game.console,)
    for folder in [f for k in kinds for f in CONSOLES[k][1]]:
        p = os.path.join(card, 'roms', folder, game.name)
        if os.path.exists(p):  # Windows and the card's FAT32 ignore upper/lower case
            return p
    return ''


def destination(card, game):
    folder = target_folder(card, game.console)
    return (os.path.join(card, 'roms', folder, game.name),
            os.path.join(card, 'roms', folder, 'Imgs', game.stem + '.png'))


# ---- reading what the person picked ----------------------------------------

def file_type(name):
    low = name.lower()
    if low.endswith('.p8.png'):
        return '.p8.png'
    return os.path.splitext(low)[1]


def tic_code(data):
    """The code of a TIC-80 cart, banks joined as TIC-80 joins them (highest bank first)."""
    banks, i = {}, 0
    while i + 4 <= len(data):
        kind, bank = data[i] & 31, data[i] >> 5
        size = data[i + 1] | data[i + 2] << 8
        if kind == 5 and size == 0:
            size = 65536
        if kind == 5:
            banks[bank] = data[i + 4:i + 4 + size]
        i += 4 + size
    return b''.join(banks[b] for b in sorted(banks, reverse=True))


def is_fennel_cart(path):
    try:
        code = tic_code(open(path, 'rb').read())
    except OSError:
        return False
    head = code[:400].decode('utf-8', 'replace').lower()
    return bool(re.search(r'(;;|--)\s*script\s*:\s*fennel', head))


def looks_like_text(path):
    """A document saved with a game's file type (README.md is not a Mega Drive game)."""
    try:
        head = open(path, 'rb').read(4096)
    except OSError:
        return False
    if not head or b'\x00' in head:
        return False
    try:
        head.decode('utf-8')
        return True
    except UnicodeDecodeError:
        return False


TRACK_KINDS = {'.bin', '.img', '.iso', '.wav', '.ogg', '.flac'}  # what a .cue may list
M3U_KINDS = {'.cue', '.chd', '.pbp', '.iso', '.img', '.bin'}  # what a .m3u of discs may list


def _listed_names(path):
    """The names a .cue or .m3u lists, as written (no checks). Reads UTF-8 (with or without the
    marker some editors put first), else the older Windows encoding."""
    try:
        raw = open(path, 'rb').read(256 * 1024)
    except OSError:
        raise ValueError('could not be read') from None
    try:
        text = raw.decode('utf-8-sig')
    except UnicodeDecodeError:
        text = raw.decode('cp1252', 'replace')
    if file_type(path) == '.cue':
        return [a or b for a, b in re.findall(r'^\s*FILE\s+(?:"([^"]+)"|(\S+))', text, re.I | re.M)]
    return [ln.strip() for ln in text.splitlines() if ln.strip() and not ln.strip().startswith('#')]


def listed_paths(path):
    """Full paths of what a .cue or .m3u lists, even when the list is broken (so its pieces are never
    offered as games of their own)."""
    folder = os.path.dirname(os.path.abspath(path))
    try:
        names = _listed_names(path)
    except ValueError:
        return []
    out = [os.path.abspath(os.path.join(folder, n.replace('\\', '/'))) for n in names]
    for p in list(out):
        if file_type(p) == '.cue' and os.path.isfile(p) and os.path.normcase(p) != os.path.normcase(path):
            out += listed_paths_flat(p)
    return out


def listed_paths_flat(path):
    folder = os.path.dirname(os.path.abspath(path))
    try:
        return [os.path.abspath(os.path.join(folder, n.replace('\\', '/'))) for n in _listed_names(path)]
    except ValueError:
        return []


def disc_parts(path, depth=0):
    """The files a .cue or .m3u lists (full paths, in the same folder), each once. A missing file, one
    outside the folder, or one that is not part of a disc raises ValueError with a plain reason."""
    folder = os.path.dirname(os.path.abspath(path))
    kind = file_type(path)
    names = _listed_names(path)
    if not names:
        raise ValueError('this list names no disc files')
    allowed = TRACK_KINDS if kind == '.cue' else M3U_KINDS
    out = []
    for n in names:
        n = n.replace('\\', '/')
        full = os.path.abspath(os.path.join(folder, n))
        base = os.path.basename(full)
        if os.path.dirname(full) != folder or BAD_NAME.search(base):
            raise ValueError(f'lists "{n}", which is not in the same folder')
        if os.path.normcase(full) == os.path.normcase(os.path.abspath(path)):
            raise ValueError('this list names itself')
        if file_type(base) not in allowed:
            raise ValueError(f'lists "{base}", which is not part of a game disc'
                             + (' (a music playlist?)' if kind == '.m3u' else ''))
        if not os.path.isfile(full):
            raise ValueError(f'"{base}" is missing from the folder')
        if full not in out:
            out.append(full)
        if file_type(full) == '.cue' and depth == 0:  # a .m3u of .cue discs: their tracks too
            out += [p for p in disc_parts(full, 1) if p not in out]
    return out


def classify(path, name=None):
    """A Game for one file on the PC, with its console guessed and any problem found."""
    name = name or os.path.basename(path)
    g = Game(source=path, name=name)
    kind = file_type(name)
    if BAD_NAME.search(name):
        g.problem = 'the file name has characters the card cannot store'
    elif not os.path.isfile(path):
        g.problem = 'the file is no longer there'
    elif kind in REFUSED:
        g.problem = REFUSED[kind]
    elif kind == '.p8.png':
        g.console = 'pico8'
    elif kind in EXTENSIONS:
        g.console = EXTENSIONS[kind]
    elif kind in AMBIGUOUS:
        g.choices = AMBIGUOUS[kind]
        g.console = g.choices[0]
        g.note = 'Check the console: this file type is used by more than one'
    else:
        g.problem = f'"{kind or name}" files are not a console game this card knows'
    if kind == '.bin' and not g.problem and os.path.isfile(path) and os.path.getsize(path) > MAX_GAME:
        g.console, g.choices = 'psx', []  # too big for a cartridge: a PlayStation disc without its .cue
        g.note = 'A PlayStation disc without its .cue file: add the .cue if there is one'
    if g.console and not g.problem:
        if DOC_NAMES.match(name) or (kind not in TEXT_ROMS and kind != '.p8.png' and looks_like_text(path)):
            g.problem, g.console, g.choices = 'a text document, not a game', '', []
        elif kind in LIST_KINDS:
            try:
                g.parts = disc_parts(path)
            except ValueError as e:
                g.problem = str(e)
        if not g.problem:
            if g.console == 'psx':  # each disc on its own (a .m3u lists several discs)
                sizes = [os.path.getsize(path) + sum(os.path.getsize(p) for p in g.parts)] if kind == '.cue' else \
                        [os.path.getsize(p) for p in [path] + g.parts]
                too_big = max(sizes) > MAX_DISC
            else:
                too_big = os.path.getsize(path) > MAX_GAME
            if too_big:
                g.problem = 'too big for a game this console runs'
    if g.console == 'tic80' and not g.problem:
        g.fennel = is_fennel_cart(path)
        if g.fennel:
            g.note = 'Written in Fennel: will be translated to Lua so it runs'
    return g


# Folders that game packs keep their covers in, next to the games (checked after the game's own folder).
COVER_FOLDERS = ('images', 'imgs', 'covers', 'cover', 'boxart', 'box art', 'boxarts', 'named_boxarts',
                 os.path.join('media', 'images'), os.path.join('media', 'covers'), os.path.join('media', 'box2dfront'),
                 os.path.join('media', 'boxart'), 'downloaded_images')
# How those packs name a cover: "Contra.png", or EmulationStation's "Contra-image.png" / "Contra-boxart.png".
COVER_ENDINGS = ('', '-image', '-boxart', '-cover', '-thumb')


def _listing(d, cache):
    """{lower-case name: name on disk} for one folder, read once per gather (a dict passed in as cache)."""
    if d not in cache:
        try:
            cache[d] = {n.lower(): n for n in os.listdir(d)}
        except OSError:
            cache[d] = {}
    return cache[d]


def _real_folder(folder, where, cache):
    """folder/where with each part spelled as it is on disk (IMAGES, not images), or '' if missing."""
    d = folder
    for part in [p for p in where.split(os.sep) if p]:
        real = _listing(d, cache).get(part)
        if not real or not os.path.isdir(os.path.join(d, real)):
            return ''
        d = os.path.join(d, real)
    return d


def cover_names(stem):
    """The names a cover may have for this game: the full name first; "Celeste" for "Celeste.p8" only
    when the ending is a real file type (never "Super Mario Bros" for "Super Mario Bros. 3")."""
    names = [stem]
    base, dot, tail = stem.rpartition('.')
    if dot and base and ('.' + tail.lower()) in (set(EXTENSIONS) | {'.p8', '.tic'}):
        names.append(base)
    return names


# Screen sizes of the consoles (and of the factory packs' 320x240 pictures). A picture of exactly this
# size is a screenshot (title screen or gameplay), not box art, so it is never used as a cover.
SCREEN_SIZES = {(320, 240), (256, 224), (256, 240), (256, 239), (240, 160), (160, 144), (160, 152),
                (256, 192), (240, 224), (224, 256), (224, 240), (320, 224), (384, 224), (304, 224), (512, 448),
                (512, 224), (640, 480), (336, 240), (256, 232), (224, 144), (224, 288), (288, 224)}


def is_screenshot(size):
    """True for a picture that is a console screen grab: an exact screen size, or a small landscape picture
    shaped like a TV screen. Box-art scans are bigger, and most are taller than wide."""
    w, h = size
    if (w, h) in SCREEN_SIZES or (h, w) in SCREEN_SIZES:
        return True
    for sw, sh in SCREEN_SIZES:  # a screen grab scaled up 2x, 3x, 4x (common for screenshots online)
        for k in (2, 3, 4, 5):
            if (w, h) in ((sw * k, sh * k), (sh * k, sw * k)):
                return True
    return w > h and max(w, h) <= 400 and 1.15 <= w / h <= 1.6


def picture_size(p):
    """(width, height) of a real, readable picture within the size limit, else None."""
    try:
        if not 0 < os.path.getsize(p) <= MAX_PICTURE:
            return None
        with Image.open(p) as im:
            size = im.size
            im.verify()
        return size
    except Exception:
        return None


def good_picture(p):
    """A real, readable picture within the size limit that is a cover, not a screenshot
    (an empty or broken file, or a screen grab, is not a cover)."""
    size = picture_size(p)
    return size is not None and not is_screenshot(size)


def picture_beside(path, *stems, cache=None, shots=None):
    """A picture that came with the game, used as its cover: same name next to it, or in a covers
    folder beside it (IMAGES, covers, boxart, media/images...). Names are tried in order: every place
    for the first name before the next name, so the game's own name always wins."""
    cache = {} if cache is None else cache
    folder = os.path.dirname(path)
    names = []
    # shots: a list that gets the first screenshot seen (kept so the person can still choose it)
    for stem in stems:
        for n in cover_names(stem):
            if n and n not in names:
                names.append(n)
    key = ('places', folder)
    if key not in cache:  # the covers folders beside this folder, found once per folder
        cache[key] = [d for d in [folder] + [_real_folder(folder, w, cache) for w in COVER_FOLDERS] if d]
    places = cache[key]
    for name in names:
        for d in places:
            files = _listing(d, cache)
            for end in COVER_ENDINGS:
                for ext in PICTURES:
                    real = files.get((name + end + ext).lower())
                    if real:
                        p = os.path.join(d, real)
                        if os.path.normcase(p) == os.path.normcase(path) or not os.path.isfile(p):
                            continue
                        size = picture_size(p)
                        if size and not is_screenshot(size):
                            return p
                        if size and shots is not None and not shots:
                            shots.append(p)
    return ''


def _extract(z, info, folder, name):
    """One zip entry into folder under name; folder is a fresh one, so nothing can escape it."""
    target = os.path.join(folder, name)
    if os.path.dirname(os.path.abspath(target)) != os.path.abspath(folder):
        raise ValueError('bad name')
    with z.open(info) as src, open(target, 'xb') as dst:
        copied = 0
        for block in iter(lambda: src.read(1 << 20), b''):
            copied += len(block)
            if copied > (MAX_DISC if file_type(name) in DISC_KINDS or file_type(name) == '.bin' else MAX_GAME):
                raise ValueError('too big')
            dst.write(block)
    return target


ARCADE_NAME = re.compile(r'^[a-z0-9_]{1,20}$', re.I)  # MAME's short set names: "1942", "sf2ce", "kof97"
NOT_CHIPS = PICTURES | {'.txt', '.md', '.nfo', '.diz', '.pdf', '.htm', '.html', '.url', '.ini', '.cfg', '.dat', ''}


ARCADE_FOLDERS = re.compile(r'^(mame|arcade|fba|fbneo|fbalpha|fb ?alpha|cps ?[123]?|neo ?geo|m2k)', re.I)
# the card folder for sets that come from a folder of one board
FOLDER_KIND = [(re.compile(r'^cps ?1', re.I), 'cps1'), (re.compile(r'^cps ?2', re.I), 'cps2'),
               (re.compile(r'^cps ?3', re.I), 'cps3'), (re.compile(r'^neo ?geo', re.I), 'neogeo'),
               (re.compile(r'^(m2k|mame ?2000|mame2k)', re.I), 'm2k')]
# never in an arcade set: programs, other archives, discs, media, saves
NOT_ARCADE = {'.exe', '.dll', '.zip', '.7z', '.rar', '.cue', '.mdf', '.mds', '.ecm', '.ccd', '.iso', '.chd', '.pbp',
              '.m3u', '.wad', '.pak', '.sav', '.srm', '.state', '.mp3', '.wav', '.ogg', '.flac', '.mp4', '.mkv',
              '.avi', '.apk', '.jar', '.json', '.xml', '.sfo', '.elf', '.so', '.py', '.sh', '.bat', '.js', '.lnk',
              '.fba', '.db'}
# outside a MAME folder, these also mean "a console game's extras" (symbols, maps, source code)
EXTRAS = {'.sym', '.map', '.lua', '.c', '.h', '.s', '.asm', '.o', '.sub', '.inc', '.cfg', '.ini', '.dat', '.nfo'}
CHIP_NAME = re.compile(r'^[\w\-]+\.(?:[a-z]?\d\w{0,3}|[a-z]{1,2}\d+)$', re.I)  # "dk3cj.7e", "prg0.u22", "253-p1.p1"


def arcade_folder(folder):
    """The zip sits in a MAME or arcade folder (or one level below one, like MAME\\A)."""
    parts = [os.path.basename(folder.rstrip('\\/')), os.path.basename(os.path.dirname(folder.rstrip('\\/')))]
    return any(ARCADE_FOLDERS.match(p) for p in parts if p)


def arcade_kind(folder):
    name = os.path.basename(folder.rstrip('\\/'))
    return next((kind for rx, kind in FOLDER_KIND if rx.match(name)), 'arcade')


def is_arcade_zip(zname, infos, folder='', listed=False):
    """An arcade set: a short MAME-style name and chip files. In a MAME or arcade folder chips may be
    called anything ("a", "tpa", "hr.c"); elsewhere the pack's FILELIST must name it, or it must hold
    three or more chip-style names ("dk3cj.7e", "prg0.u22") and no console file, no extras (.sym, .lua,
    LICENSE). Anything with a program, another archive, a disc, a save or music is never a set."""
    stem, kind = os.path.splitext(zname)
    if kind.lower() != '.zip' or not ARCADE_NAME.match(stem):
        return False
    strict = not arcade_folder(folder)
    chips, named_chips, console = 0, 0, 0
    for i in infos:
        if i.is_dir():
            continue
        base = os.path.basename(i.filename.replace('\\', '/'))
        if not base or base.startswith('.') or base.lower() in ('thumbs.db', 'desktop.ini'):
            continue
        k = file_type(base)
        if k in NOT_ARCADE:
            return False
        if k in PICTURES or k in ('.txt', '.md', '.pdf', '.htm', '.html', '.url', '.diz'):
            continue  # a picture or a note
        if k in EXTENSIONS and k != '.bin' or k == '.p8.png' or k in REFUSED:
            console += 1
            continue
        if strict and (k in EXTRAS or (k == '' and not re.search(r'\d', base))):
            return False  # a console game's extras or papers (LICENSE, AUTHORS)
        if strict and k == '.bin':
            continue  # outside a MAME folder a .bin is a Mega Drive game, not evidence of a set
        chips += 1
        named_chips += bool(CHIP_NAME.match(base))
    if not strict:
        return chips >= 1 and console <= 1  # a chip can be called "b02_17.p8"
    if console:
        return False
    return chips >= 1 if listed else named_chips >= 3


def arcade_title(zpath, cache=None):
    """The full name of an arcade set from the FILELIST.CSV next to it (game packs keep one), or ''."""
    folder = os.path.dirname(os.path.abspath(zpath))
    key = ('filelist', folder)
    if cache is None or key not in cache:
        names = {}
        for f in (list(_listing(folder, cache).values()) if cache is not None else os.listdir(folder)):
            if f.lower() == 'filelist.csv':
                try:
                    import csv  # noqa: PLC0415
                    with open(os.path.join(folder, f), encoding='utf-8-sig', errors='replace', newline='') as fh:
                        for row in csv.reader(fh):
                            if len(row) >= 2 and row[0].strip():
                                names.setdefault(os.path.splitext(row[0].strip())[0].lower(), row[1].strip())
                except Exception:  # a broken list: the names are only a nicety
                    names = {}
        if cache is None:
            return names.get(os.path.splitext(os.path.basename(zpath))[0].lower(), '')
        cache[key] = names
    return cache[key].get(os.path.splitext(os.path.basename(zpath))[0].lower(), '')


def arcade_game(zpath, cache=None):
    """An arcade set is added as it is: the whole .zip, named in small letters as MAME expects."""
    zname = os.path.basename(zpath)
    g = Game(source=zpath, name=zname.lower(), console=arcade_kind(os.path.dirname(os.path.abspath(zpath))))
    g.full_title = arcade_title(zpath, cache)
    if os.path.getsize(zpath) > MAX_DISC:
        g.problem = 'too big for a game this console runs'
        return g
    shots = []
    g.cover = picture_beside(zpath, os.path.splitext(zname)[0], cache=cache, shots=shots)
    if g.cover:
        g.cover_from = 'pack'
    g.came_with = g.cover or (shots[0] if shots else '')
    return g


def unpack_zip(zpath, workdir, cache=None):
    """Games inside a .zip, each unpacked to its own fresh folder. A picture in the zip with the
    same name is its cover. A bad entry becomes a red line; the others still come through."""
    zname = os.path.basename(zpath)
    try:
        z = zipfile.ZipFile(zpath)
        infos = [i for i in z.infolist() if not i.is_dir()]
    except (zipfile.BadZipFile, OSError, ValueError, NotImplementedError):
        return [], [Game(source=zpath, name=zname, problem='this .zip could not be opened')]
    if is_arcade_zip(zname, infos, os.path.dirname(os.path.abspath(zpath)), listed=bool(arcade_title(zpath, cache))):
        g = arcade_game(zpath, cache)
        return ([], [g]) if g.problem else ([g], [])
    pictures = {}
    for i in infos:
        base = os.path.basename(i.filename.replace('\\', '/'))
        if file_type(base) in PICTURES and i.file_size <= MAX_PICTURE:
            pictures.setdefault(base.lower(), i)
    games, problems = [], []
    zip_listed = set()  # files a .cue or .m3u in the zip lists
    for i in infos:
        if file_type(i.filename) in LIST_KINDS and i.file_size <= 256 * 1024:
            try:
                raw = z.read(i)
                text = raw.decode('utf-8-sig', 'replace')
                for a, b in re.findall(r'^\s*FILE\s+(?:"([^"]+)"|(\S+))', text, re.I | re.M) or \
                        [(ln.strip(), '') for ln in text.splitlines() if ln.strip() and not ln.startswith('#')]:
                    zip_listed.add(os.path.basename((a or b).replace('\\', '/')).lower())
            except Exception:
                pass
    for info in infos:
        base = os.path.basename(info.filename.replace('\\', '/'))
        kind = file_type(base)
        if not base or base.startswith('.') or (kind in PICTURES and kind != '.p8.png'):
            continue
        if kind not in EXTENSIONS and kind not in AMBIGUOUS and kind != '.p8.png' and kind not in REFUSED:
            continue
        if BAD_NAME.search(base):
            problems.append(Game(source=zpath, name=base, origin=zname,
                                 problem='the file name has characters the card cannot store'))
            continue
        if kind in LIST_KINDS:
            problems.append(Game(source=zpath, name=base, origin=zname,
                                 problem='a disc in several files: unpack the .zip first, then add the .cue'))
            continue
        if base.lower() in zip_listed:
            continue  # a track of a .cue in this zip: the red line above covers it
        if info.file_size > (MAX_DISC if kind in DISC_KINDS or kind == '.bin' else MAX_GAME):
            problems.append(Game(source=zpath, name=base, origin=zname,
                                 problem='too big for a game this console runs'))
            continue
        folder = tempfile.mkdtemp(prefix='z', dir=workdir)
        try:
            target = _extract(z, info, folder, base)
        except Exception:  # encrypted, damaged, unsupported packing, too big
            problems.append(Game(source=zpath, name=base, origin=zname,
                                 problem='could not be unpacked from the .zip'))
            continue
        g = classify(target, base)
        g.origin = zname
        if not g.problem:
            found = False
            for name in cover_names(g.stem):
                for end in COVER_ENDINGS:
                    for ext in PICTURES:
                        pic = pictures.get((name + end + ext).lower())
                        if not pic:
                            continue
                        try:
                            p = _extract(z, pic, folder, 'cover' + ext)
                            size = picture_size(p)
                            if size and not is_screenshot(size):
                                g.cover, g.cover_from, found = p, 'pack', True
                            elif size and not g.came_with:
                                g.came_with = p  # a screenshot: not the cover, but it can be chosen
                        except Exception:
                            pass  # no cover then: the name tile is used
                        break
                    if found:
                        break
                if found:
                    break
        games.append(g)
    # a cover next to the .zip, or in a covers folder beside it: the game's own name first; the zip's
    # name only when the zip holds one game (else every game in it would get the same picture)
    real = [g for g in games if not g.problem]
    for g in real:
        if not g.cover:
            names = (g.stem, os.path.splitext(zname)[0]) if len(real) == 1 else (g.stem,)
            shots = []
            g.cover = picture_beside(zpath, *names, cache=cache, shots=shots)
            if g.cover:
                g.cover_from = 'pack'
            elif shots and not g.came_with:
                g.came_with = shots[0]
        if g.cover_from == 'pack':
            g.came_with = g.cover
    if not games and not problems:
        problems.append(Game(source=zpath, name=zname,
                             problem='no console game inside this .zip'))
    return games, problems


def gather(paths, workdir):
    """Games for every file or folder picked (folders are searched, .zip files unpacked)."""
    files = []
    for p in paths:
        if os.path.isdir(p):
            for dirpath, _, names in os.walk(p):
                files += [os.path.join(dirpath, n) for n in sorted(names)]
        else:
            files.append(p)
    games = []
    cache = {}  # folder listings, read once for the whole gather (thousands of games stay fast)
    brought = set()  # tracks a picked .cue or .m3u brings with it: not listed as games of their own
    for f in files:
        if file_type(f) in LIST_KINDS:
            brought.update(os.path.normcase(p) for p in listed_paths(f)
                           if os.path.normcase(p) != os.path.normcase(os.path.abspath(f)))
    for f in files:
        kind = file_type(os.path.basename(f))
        if os.path.normcase(os.path.abspath(f)) in brought:
            continue
        try:
            if kind == '.zip':
                found, bad = unpack_zip(f, workdir, cache)
                games += found + bad
            elif kind in PICTURES or os.path.basename(f).lower() == 'filelist.csv':
                continue  # a cover, picked up beside its game; a game pack's list of names
            else:
                g = classify(f)
                if not g.problem and not g.cover:
                    shots = []
                    g.cover = picture_beside(f, g.stem, cache=cache, shots=shots)
                    if g.cover:
                        g.cover_from = 'pack'
                    g.came_with = g.cover or (shots[0] if shots else '')
                games.append(g)
        except Exception:  # one odd file must not lose the rest of the list
            games.append(Game(source=f, name=os.path.basename(f), problem='could not be read'))
    return games


def recheck_sources(games):
    """Mark listed games whose file has gone (deleted, or a USB stick pulled out)."""
    for g in games:
        if not g.problem and not os.path.isfile(g.source):
            g.problem = 'the file is no longer there'
        elif not g.problem and any(not os.path.isfile(p) for p in g.parts):
            g.problem = 'a file of this disc is no longer there'


DUPLICATE = ('already on the card', 'picked twice')


def check_against_card(card, games):
    """Mark games already on the card, and two picked games that would land on the same file."""
    seen = set()
    for g in games:
        if g.problem or not g.console:
            continue
        rom, _ = destination(card, g)
        key = os.path.normcase(rom)
        parts = [os.path.normcase(os.path.join(os.path.dirname(rom), os.path.basename(p))) for p in g.parts]
        if on_card(card, g):
            g.problem = 'already on the card'
        elif key in seen:
            g.problem = 'picked twice'
        elif any(k in seen for k in parts):
            g.problem = 'shares a track name with another game picked: put it in its own folder name first'
        else:
            for p, k in zip(g.parts, parts):
                if os.path.exists(k) and (os.path.getsize(k) != os.path.getsize(p) or sha1(k) != sha1(p)):
                    g.problem = f'a different "{os.path.basename(p)}" is already on the card'
                    break
        seen.add(key)
        seen.update(parts)


# ---- converting -------------------------------------------------------------

def _font(size, bold=True):
    for name in (('segoeuib.ttf' if bold else 'segoeui.ttf'), 'arialbd.ttf', 'arial.ttf'):
        try:
            return ImageFont.truetype(os.path.join('C:/Windows/Fonts', name), size)
        except OSError:
            continue
    return ImageFont.load_default()


def name_tile(title, console):
    """The VANTA box cover used when a game has no picture: same look as the card's covers."""
    W = H = COVER_MAX
    c = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(c)
    d.rounded_rectangle([0, 0, W - 1, H - 1], 14, fill=(14, 24, 42, 255), outline=(142, 200, 255, 120), width=2)
    for y in range(36):
        d.line([(2, 2 + y), (W - 3, 2 + y)], fill=(30 + y, 58 + y, 100 + y, 255))
    d.text((12, 8), 'VANTA', font=_font(15), fill=(240, 244, 250, 255))
    label = CONSOLES[console][2]
    tw = d.textlength(label, font=_font(12))
    d.text((W - 12 - tw, 11), label, font=_font(12), fill=(190, 215, 245, 255))
    for i in range(150):
        d.line([(12, 44 + i), (W - 13, 44 + i)], fill=(40 + i // 3, 60 + i // 4, 110 - i // 5, 255))
    size = 22
    while d.textlength(title, font=_font(size)) > 226 and size > 13:
        size -= 1
    if d.textlength(title, font=_font(size)) <= 226:
        lines = [title]
    else:
        words = title.split(' ')
        half = len(words) // 2 or 1
        lines = [' '.join(words[:half]), ' '.join(words[half:])]
    y0 = 208 if len(lines) == 1 else 200
    for i, line in enumerate(lines):
        while d.textlength(line, font=_font(size)) > 236 and len(line) > 4:
            line = line[:-2] + '…'
        lw = d.textlength(line, font=_font(size))
        d.text(((W - lw) / 2, y0 + i * (size + 3) - size // 2), line, font=_font(size), fill=(243, 246, 251, 255))
    return c


def make_cover(game):
    """The cover picture: the person's picture shrunk to fit 250 px, or the name tile."""
    if game.cover:
        try:
            if os.path.getsize(game.cover) > MAX_PICTURE:
                raise ValueError('picture too big')
            im = Image.open(game.cover)
            im.load()
            im = im.convert('RGBA')
            s = min(1.0, COVER_MAX / im.width, COVER_MAX / im.height)  # shrink only
            return im.resize((max(1, round(im.width * s)), max(1, round(im.height * s))), Image.LANCZOS)
        except (OSError, ValueError, Image.DecompressionBombError):
            pass  # an unreadable picture: fall back to the tile
    return name_tile(game.title, game.console)


KEEP_META = {'title', 'author', 'desc', 'site', 'license', 'version', 'saveid', 'menu'}


def lua_header(code):
    """The cart's information lines (title, author, saveid...) in Lua comments. saveid matters:
    TIC-80 keeps the game's saved data under it. "input: keyboard" is left out: there is no keyboard."""
    out = []
    for raw in code.decode('utf-8', 'replace').replace('\r\n', '\n').split('\n'):
        line = raw.strip()
        if not line:
            continue
        if not line.startswith(';;'):
            break
        m = re.match(r';;\s*([a-z]+)\s*:(.*)$', line)
        if not m:
            continue
        key = m.group(1)
        if key == 'script':
            out.append('-- script: lua')
        elif key in KEEP_META:
            out.append('-- ' + line[2:].lstrip())
    if '-- script: lua' not in out:
        out.append('-- script: lua')
    out.append('-- translated from Fennel to Lua for the R36SX')
    return ('\n'.join(out) + '\n').encode('utf-8')


def fennel_to_lua(cart_path, out_path):
    """Translate a Fennel TIC-80 cart to Lua: art, sound and music are kept as they are."""
    data = open(cart_path, 'rb').read()
    code = tic_code(data)
    with tempfile.TemporaryDirectory() as tmp:
        fnl = os.path.join(tmp, 'game.fnl')
        open(fnl, 'wb').write(code)
        fennel = find_fennel()
        if not fennel:
            raise ValueError('the Fennel translator (fennel.exe) is missing: see the README')
        run = subprocess.run([fennel, '--globals', '*', '--compile', fnl], capture_output=True,
                             timeout=120, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        if run.returncode != 0 or not run.stdout.strip():
            raise ValueError('the Fennel translation failed: ' + run.stderr.decode('utf-8', 'replace')[:200])
    lua = run.stdout.replace(b'\r\n', b'\n')
    lua = b'\n'.join(line.lstrip(b' \t') for line in lua.split(b'\n'))  # indentation only
    lua = lua_header(code) + lua
    out, i = bytearray(), 0
    while i + 4 <= len(data):  # every chunk but the code, unchanged
        kind = data[i] & 31
        size = data[i + 1] | data[i + 2] << 8
        if kind == 5 and size == 0:
            size = 65536
        if kind != 5:
            out += data[i:i + 4 + size]
        i += 4 + size
    BANK = 65535
    parts = [lua[k:k + BANK] for k in range(0, len(lua), BANK)]
    if len(parts) > 8:
        raise ValueError('the translated game is too big for a TIC-80 cart')
    for n, p in enumerate(parts):  # TIC-80 joins code banks highest first
        bank = len(parts) - 1 - n
        out += bytes([5 | bank << 5, len(p) & 255, len(p) >> 8, 0]) + p
    open(out_path, 'wb').write(bytes(out))


# ---- copying ----------------------------------------------------------------

def sha1(path):
    h = hashlib.sha1()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def bytes_needed(games):
    total = 0
    for g in games:
        if not g.problem:
            try:
                total += os.path.getsize(g.source) + sum(os.path.getsize(p) for p in g.parts) + 200_000
            except OSError:
                pass
    return total


def copy_checked(src, dst):
    """Copy under a temporary name, read it back, then give it its name. A copy that fails or
    does not match is removed; an existing file is never replaced."""
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    tmp = f'{dst}.{os.getpid()}.adding'
    try:
        h = hashlib.sha1()
        with open(src, 'rb') as a, open(tmp, 'xb') as b:
            for block in iter(lambda: a.read(1 << 20), b''):
                h.update(block)
                b.write(block)
        if sha1(tmp) != h.hexdigest():
            raise OSError('the copy on the card did not match')
        os.rename(tmp, dst)  # fails if dst appeared meanwhile
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def add_game(card, game, workdir):
    """Put one game (and its cover) on the card. Returns (paths written, warning or '')."""
    if on_card(card, game):
        raise OSError('already on the card')
    rom, cover = destination(card, game)
    src = game.source
    if game.fennel:
        src = os.path.join(tempfile.mkdtemp(prefix='lua', dir=workdir), game.name)
        fennel_to_lua(game.source, src)
    pic = os.path.join(tempfile.mkdtemp(prefix='cov', dir=workdir), 'cover.png')
    make_cover(game).save(pic)
    written = []
    try:
        for part in game.parts:  # the disc's tracks first, then the list that starts the game
            dst = os.path.join(os.path.dirname(rom), os.path.basename(part))
            if os.path.exists(dst):
                if os.path.getsize(dst) == os.path.getsize(part) and sha1(dst) == sha1(part):
                    continue  # the very same track is already there (the game was half-added before)
                raise OSError(f'a different "{os.path.basename(part)}" is already on the card')
            copy_checked(part, dst)
            written.append(dst)
        copy_checked(src, rom)
    except BaseException:
        for p in written:  # a game that could not be added leaves nothing half-done behind
            try:
                os.remove(p)
            except OSError:
                pass
        raise
    written.append(rom)
    if os.path.exists(cover):  # never replace a cover already there
        return written, 'kept the cover already on the card'
    try:
        copy_checked(pic, cover)
    except OSError as e:
        return written, f'added without a cover ({e})'
    return written + [cover], ''
