"""Media Adder: the logic, with no window, so it can be tested.

Turns the person's own videos, books, music and pictures into what the console can read (see
MEDIA-CARD-FORMAT.md). Works fully offline: FFmpeg is only allowed to open files on this PC.
The Tk tab (media_tab.py) calls the functions here."""
import ctypes
import hashlib
import io
import json
import math
import os
import re
import shutil
import string
import subprocess
import tempfile
import threading
import unicodedata
from collections import Counter
from dataclasses import dataclass, field

from PIL import Image, ImageChops, ImageOps

import adder_core

HERE = os.path.dirname(os.path.abspath(__file__))
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0
# FFmpeg follows addresses written inside some files (playlists); this keeps it to files on the PC.
# The format list keeps out concat and playlist readers, which would open other files on the PC.
FORMATS = 'mov,matroska,webm,avi,asf,flv,live_flv,mpegts,mpeg,m4v,mp3,flac,ogg,wav,aac,ape,wv,aiff,srt,ass,webvtt'
LOCAL_ONLY = ['-protocol_whitelist', 'file,pipe', '-format_whitelist', FORMATS]

VIDEO_EXT = {'.mp4', '.mkv', '.avi', '.mov', '.webm', '.m4v', '.wmv', '.flv', '.ts'}
PDF_EXT = {'.pdf'}
TEXT_EXT = {'.epub', '.txt'}
MUSIC_EXT = {'.mp3', '.flac', '.ogg', '.opus', '.wav', '.m4a', '.aac', '.wma', '.ape', '.wv', '.aif',
             '.aiff', '.mka', '.alac'}
PICTURE_EXT = {'.png', '.jpg', '.jpeg', '.webp', '.bmp'}
KEPT_MUSIC = {'.mp3', '.flac', '.ogg', '.opus', '.wav', '.m4a', '.aac'}
SUB_EXT = ('.srt', '.ass')
TEXT_SUBS = {'ass', 'ssa', 'subrip', 'srt', 'mov_text', 'webvtt', 'text'}
PICTURE_SUBS = {'hdmv_pgs_subtitle', 'dvd_subtitle', 'dvb_subtitle'}
MAX_PIXELS = 40_000_000  # one rendered PDF page; more would fill the PC's memory
# book pictures, for the console's sideways reader (480 wide x 640 tall; see SIDEWAYS-READER-FORMAT.md)
BOOK_WIDTH = 480
PIECE_MAX = 1600  # tallest page or piece, in pixels
MAX_BYTES = 400 * 1024  # a page or piece is made smaller until it fits
MAX_PAGES = 999  # pictures in one chapter folder
BAND_AT = 8000  # a page taller than this at 480 wide is rendered a band at a time
BAND_TALL = 4000

LANGUAGES = {'jpn': 'Japanese', 'eng': 'English', 'kor': 'Korean', 'chi': 'Chinese', 'zho': 'Chinese',
             'tam': 'Tamil', 'hin': 'Hindi', 'spa': 'Spanish', 'fre': 'French', 'fra': 'French',
             'ger': 'German', 'deu': 'German', 'ita': 'Italian', 'por': 'Portuguese', 'rus': 'Russian',
             'en': 'English', 'ja': 'Japanese', 'ko': 'Korean', 'zh': 'Chinese', 'ta': 'Tamil', 'hi': 'Hindi',
             'es': 'Spanish', 'fr': 'French', 'de': 'German', 'it': 'Italian', 'pt': 'Portuguese', 'ru': 'Russian',
             'tel': 'Telugu', 'te': 'Telugu', 'mal': 'Malayalam', 'ml': 'Malayalam', 'kan': 'Kannada', 'kn': 'Kannada',
             'ben': 'Bengali', 'bn': 'Bengali', 'mar': 'Marathi', 'mr': 'Marathi', 'pan': 'Punjabi', 'pa': 'Punjabi',
             'ara': 'Arabic', 'ar': 'Arabic'}
# pictures with these names belong to the videos or songs beside them
ART_NAMES = {'poster', 'cover', 'folder', 'front', 'fanart', 'banner', 'thumb', 'backdrop', 'logo'}
_DOC_TEXT = re.compile(r'(?:read[ _.-]?me\b.*|(?:licen[cs]e|changelog|changes|history|notes?|manual|install|info'
                       r'|description|nfo)(?:[ _.-]*\(?\d*\)?)?|.*\bnfo)$', re.I)


class Stopped(Exception):
    """The person pressed Stop."""


class ConvertError(Exception):
    """FFmpeg could not do it; the text says why."""


@dataclass
class Item:
    kind: str            # 'video' | 'book' | 'text' | 'music' | 'background' | 'skip'
    source: str          # full path of the user's file
    name: str            # shown in the list (file name)
    problem: str = ''    # why it cannot be added ('' = fine)
    # video
    series: str = ''     # '' = a single video, else the series title
    season: int = 1
    episode: int = 0     # also the chapter number of a book (whole part)
    ep_title: str = ''
    folder: str = 'Movies'   # single videos: Videos\<folder>\
    subs: int = -1       # index among the file's subtitle streams (0-based), -2 = external file, -1 = none
    subs_file: str = ''  # external .srt/.ass beside the video with the same stem
    duration: float = 0.0
    width: int = 0
    height: int = 0
    description: str = ''
    info: dict = field(default_factory=dict)  # probe result (streams, chapters)
    # book
    title: str = ''
    author: str = ''
    book_kind: str = 'book'   # 'book' | 'manga' | 'manhwa'
    direction: str = 'ltr'    # manga defaults to 'rtl'
    pages: int = 0
    chapter: str = ''    # the chapter as written in the name: '12', '12.5', '0.1'
    # music
    tags: dict = field(default_factory=dict)
    convert: bool = False     # True = to MP3 192k
    album_dir: str = ''
    language: str = ''        # music: the folder Music\<language>\<genre>\ and the tags written
    genre: str = ''
    # background
    fit: str = 'fill'         # 'fill' | 'fit'


# ---- running FFmpeg ---------------------------------------------------------

def find_ffmpeg():
    """(ffmpeg, ffprobe) from GAME_ADDER_FFMPEG_DIR, ./ffmpeg or the PATH, else (None, None)."""
    exe = '.exe' if os.name == 'nt' else ''
    for d in (os.environ.get('GAME_ADDER_FFMPEG_DIR', ''), os.path.join(HERE, 'ffmpeg')):
        if d:
            pair = os.path.join(d, 'ffmpeg' + exe), os.path.join(d, 'ffprobe' + exe)
            if all(os.path.isfile(p) for p in pair):
                return pair
    pair = shutil.which('ffmpeg'), shutil.which('ffprobe')
    return pair if all(pair) else (None, None)


def _tool(probe_tool=False):
    path = find_ffmpeg()[1 if probe_tool else 0]
    if not path:
        raise ConvertError('FFmpeg was not found.')
    return path


def _run(args, cwd=None, stop=None, on_line=None, check=True):
    """Run a program to its end. Returns (exit code, stdout bytes, last lines of stderr)."""
    if stop is not None and stop.is_set():
        raise Stopped()
    with tempfile.TemporaryFile() as err:
        proc = subprocess.Popen(args, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=err, creationflags=NO_WINDOW)
        done = threading.Event()

        def watch():  # kills FFmpeg even while it is silent
            while not done.wait(0.1):
                if stop.is_set():
                    proc.kill()
                    return

        if stop is not None:
            threading.Thread(target=watch, daemon=True).start()
        try:
            if on_line:
                for line in proc.stdout:
                    on_line(line.decode('utf-8', 'replace').strip())
                out = b''
            else:
                out = proc.stdout.read()
            proc.wait()
        finally:
            done.set()
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            proc.stdout.close()
        if stop is not None and stop.is_set():
            raise Stopped()
        err.seek(0)
        tail = '\n'.join(err.read().decode('utf-8', 'replace').splitlines()[-15:])
    if check and proc.returncode:
        raise ConvertError(tail or f'FFmpeg stopped with error {proc.returncode}.')
    return proc.returncode, out, tail


def _part_name(out_path):
    base, ext = os.path.splitext(out_path)
    return f'{base}.{os.getpid()}.part{ext}'


def _remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


# ---- probing ----------------------------------------------------------------

def probe(path):
    """ffprobe's report on a file: format, streams and chapters."""
    _, out, _ = _run([_tool(True), '-v', 'error', *LOCAL_ONLY, '-print_format', 'json', '-show_format',
                      '-show_streams', '-show_chapters', os.path.abspath(path)])
    return json.loads(out.decode('utf-8', 'replace') or '{}')


def _tags(d):
    return {k.lower(): v for k, v in (d.get('tags') or {}).items()}


def _streams(info, kind):
    return [s for s in info.get('streams', []) if s.get('codec_type') == kind]


def _picture_attached(s):
    return bool((s.get('disposition') or {}).get('attached_pic'))


def _video_stream(info):
    return next((s for s in _streams(info, 'video') if not _picture_attached(s)), None)


def _audio_stream(info):
    audio = _streams(info, 'audio')
    return next((s for s in audio if (s.get('disposition') or {}).get('default')), audio[0] if audio else None)


def subtitle_tracks(info):
    """[(index among the subtitle streams, language, codec, title)]"""
    out = []
    for i, s in enumerate(_streams(info, 'subtitle')):
        t = _tags(s)
        out.append((i, t.get('language', ''), s.get('codec_name', ''), t.get('title', '')))
    return out


def pick_subs(info, lang='eng'):
    """The track in that language (a full one before a signs/songs one), else the first, else -1."""
    tracks = subtitle_tracks(info)
    wanted = {lang, lang[:2]}
    mine = [t for t in tracks if t[1].lower() in wanted]
    full = [t for t in mine if not re.search(r'sign|song|forced', t[3], re.I)]
    best = full or mine or tracks
    return best[0][0] if best else -1


def language_name(code):
    """'jpn' -> 'Japanese'; an unknown code is returned as it is."""
    return LANGUAGES.get(code.lower(), code)


# ---- music sorting: Music\<language>\<genre>\<album>\ ----
OTHER = 'Other'
MUSIC_LANGUAGES = ['Tamil', 'English', 'Hindi', 'Telugu', 'Malayalam', 'Kannada', 'Bengali', 'Marathi', 'Punjabi',
                   'Korean', 'Japanese', 'Chinese', 'Arabic', 'Spanish', 'French', 'German', 'Italian', 'Portuguese',
                   'Russian', 'Instrumental']
MUSIC_GENRES = ['Melody', 'Pop', 'Rock', 'Hip Hop', 'Rap', 'R&B', 'Electronic', 'EDM', 'Lo-fi', 'Jazz', 'Blues',
                'Classical', 'Carnatic', 'Folk', 'Devotional', 'Soundtrack', 'Kuthu', 'Gaana', 'Metal', 'Indie',
                'Country', 'Reggae', 'K-pop', 'Anime']
# writing systems: a title in Tamil letters is a Tamil song, and so on (Latin letters say nothing)
_SCRIPTS = [(0x0B80, 0x0BFF, 'Tamil'), (0x0900, 0x097F, 'Hindi'), (0x0C00, 0x0C7F, 'Telugu'),
            (0x0C80, 0x0CFF, 'Kannada'), (0x0D00, 0x0D7F, 'Malayalam'), (0x0980, 0x09FF, 'Bengali'),
            (0x0A00, 0x0A7F, 'Punjabi'), (0xAC00, 0xD7AF, 'Korean'), (0x1100, 0x11FF, 'Korean'),
            (0x3040, 0x30FF, 'Japanese'), (0x0600, 0x06FF, 'Arabic'), (0x4E00, 0x9FFF, 'Chinese')]
_LANG_WORDS = {w.lower(): w for w in MUSIC_LANGUAGES}
_LANG_WORDS.update({'kollywood': 'Tamil', 'tollywood': 'Telugu', 'bollywood': 'Hindi', 'mollywood': 'Malayalam',
                    'kpop': 'Korean', 'k-pop': 'Korean', 'jpop': 'Japanese', 'j-pop': 'Japanese'})
_GENRE_WORDS = {g.lower(): g for g in MUSIC_GENRES}
_GENRE_WORDS.update({'hiphop': 'Hip Hop', 'lofi': 'Lo-fi', 'ost': 'Soundtrack', 'bgm': 'Soundtrack',
                     'melodies': 'Melody', 'film': 'Soundtrack', 'movie': 'Soundtrack', 'kpop': 'K-pop'})


def _words(text):
    return re.findall(r"[a-z&']+", text.lower())  # 'Tamil-songs' and 'Hip-Hop' split into words


def script_language(text):
    """The language its letters show ('' for Latin letters or none)."""
    counts = {}
    for ch in text:
        o = ord(ch)
        for lo, hi, lang in _SCRIPTS:
            if lo <= o <= hi:
                counts[lang] = counts.get(lang, 0) + 1
    if counts.get('Japanese') and counts.get('Chinese'):  # kanji with kana is Japanese
        counts['Japanese'] += counts.pop('Chinese')
    return max(counts, key=counts.get) if counts else ''


def folder_word(path, table):
    """A known word in the names of the folders holding the file ('Tamil songs' -> Tamil), nearest first."""
    parts = os.path.normpath(os.path.dirname(path)).split(os.sep)
    for part in reversed(parts[-4:]):
        words = _words(part)
        for i in range(len(words)):
            for size in (2, 1):
                key = ' '.join(words[i:i + size]) if size == 2 else words[i]
                if key in table:
                    return table[key]
                if size == 2 and key.replace(' ', '') in table:
                    return table[key.replace(' ', '')]
    return ''


def music_language(item):
    """Tag first, then the letters of the title/artist/album, then the folder names; else Other."""
    # file tag, else the sound stream's (OGG/Opus keep their tags there); M4A's 'und' and the like are skipped below
    tag = (item.tags.get('language') or item.tags.get('lang') or '').split(';')[0].strip()
    if tag:
        name = _LANG_WORDS.get(language_name(tag).lower())  # known languages only: 'und', 'zxx', 'mul'... are skipped
        if name:
            return name
    text = ' '.join(item.tags.get(k, '') for k in ('title', 'artist', 'album', 'album_artist')) + ' ' + item.name
    return script_language(text) or folder_word(item.source, _LANG_WORDS) or OTHER


def music_genre(item):
    """Genre tag (the first of several), else a genre word in the folder names; else Other."""
    tag = re.split(r'[;/|]', item.tags.get('genre', '') or '')[0].strip()
    tag = re.sub(r'^\(\d+\)\s*', '', tag).strip()
    if tag and not tag.isdigit():
        known = _GENRE_WORDS.get(tag.lower()) or _GENRE_WORDS.get(' '.join(_words(tag))) or \
            _GENRE_WORDS.get(''.join(_words(tag)))
        return known or (tag.title() if tag.islower() or tag.isupper() else tag)[:30]
    return folder_word(item.source, _GENRE_WORDS) or OTHER


def _tag_changes(item):
    """-metadata arguments for the genre/language the person chose, when they differ from the file's own."""
    args = []
    if item.genre and item.genre != OTHER and item.genre.lower() != (item.tags.get('genre') or '').strip().lower():
        args += ['-metadata', f'genre={item.genre}']
    if os.path.splitext(item.source)[1].lower() in ('.m4a', '.aac', '.wav') and not item.convert:
        return args  # M4A has no standard language tag (and WAV/AAC tags are not rewritten)
    have = (item.tags.get('language') or '').strip()
    if item.language and item.language not in (OTHER, 'Instrumental') and \
            item.language.lower() not in (have.lower(), language_name(have).lower() if have else ''):
        args += ['-metadata', f'language={item.language}']
    return args


RETAG_KINDS = {'.mp3', '.flac', '.ogg', '.opus', '.m4a'}  # files whose tags FFmpeg can rewrite without re-encoding


def needs_retag(item):
    return not item.convert and os.path.splitext(item.source)[1].lower() in RETAG_KINDS and bool(_tag_changes(item))


def retag_command(item, out_path):
    """Same sound, same pictures, new genre/language tags (stream copy: no quality loss)."""
    ext = os.path.splitext(item.source)[1].lower()
    changes = _tag_changes(item)
    if ext in ('.ogg', '.opus'):  # Vorbis comments live on the sound stream, not the file
        changes = [('-metadata:s:a:0' if c == '-metadata' else c) for c in changes]
        keep = ['-map_metadata', '0', '-map_metadata:s:a:0', '0:s:a:0']
    else:
        keep = ['-map_metadata', '0']
    extra = ['-id3v2_version', '3'] if ext == '.mp3' else []
    # OGG/Opus cannot take a cover picture stream back in: keep only the sound (the album cover.jpg is made
    # from the original file)
    streams = ['-map', '0:a'] if ext in ('.ogg', '.opus') else ['-map', '0']
    return [_tool(), '-y', '-v', 'error', *LOCAL_ONLY, '-i', os.path.abspath(item.source), *streams, '-c', 'copy',
            *keep, *changes, *extra, os.path.abspath(out_path)]


def _written_tags(path):
    info = probe(path)
    tags = {}
    for s in _streams(info, 'audio')[:1]:
        tags.update(_tags(s))
    tags.update(_tags(info.get('format', {})))
    return tags


def run_retag(item, out_path, stop=threading.Event()):
    part = _part_name(os.path.abspath(out_path))
    try:
        _run(retag_command(item, part), stop=stop)
        got = _written_tags(part)  # FFmpeg can succeed and still not write a tag: look before trusting it
        for key, value in (c.split('=', 1) for c in _tag_changes(item) if '=' in c):
            if (got.get(key) or '').strip().lower() != value.lower():
                raise ConvertError(f'the {key} tag could not be written into this file')
        if not all(got.get(k) == v for k, v in item.tags.items() if k in ('title', 'artist', 'album')):
            raise ConvertError('rewriting the tags lost the title, artist or album')
        os.rename(part, out_path)
    finally:
        _remove(part)


def audio_language(info):
    s = _audio_stream(info)
    return LANGUAGES.get(_tags(s).get('language', '').lower(), '') if s else ''


def _shape(stream):
    """(width, height, pixel shape) as the picture is shown, after any phone rotation."""
    w, h = int(stream.get('width') or 0), int(stream.get('height') or 0)
    sar = 1.0
    m = re.match(r'(\d+):(\d+)$', stream.get('sample_aspect_ratio') or '')
    if m and int(m[1]) and int(m[2]):
        sar = int(m[1]) / int(m[2])
    if _rotation(stream) % 180 == 90:
        w, h, sar = h, w, 1 / sar
    return w, h, sar


def _rotation(stream):
    turn = _tags(stream).get('rotate', 0)
    for side in stream.get('side_data_list') or []:
        turn = side.get('rotation', turn)
    return round(float(turn)) % 360


# ---- names ------------------------------------------------------------------

def _is_year(n):
    return 1900 <= n <= 2099


_TECH = re.compile(r'(?<![A-Za-z0-9])(?:\d{3,4}[pi]|\d{3,4}x\d{3,4}|[hx][ .]?26[45]|hevc|av1|(?:10|8)[ -]?bit'
                   r'|(?:aac|ddp?|dts|ac3)? ?[257][ .][01]|blu-?ray|bdrip|web[ -]?dl|web[ -]?rip|hdtv|4k|uhd)'
                   r'(?![A-Za-z0-9])', re.I)
_SEASON_WORD = re.compile(r'(?<![A-Za-z0-9])(?:season ?(\d{1,2})|s(\d{1,2}))(?![A-Za-z0-9])', re.I)
# (pattern, has a season group); tried in this order
_EPISODE = [
    (re.compile(r'(?<![A-Za-z0-9])s(\d{1,2}) ?e(\d{1,4})(?:v\d)?(?![A-Za-z0-9])', re.I), True),
    (re.compile(r'(?<![A-Za-z0-9])(\d{1,2})x(\d{2,3})(?![A-Za-z0-9])', re.I), True),
    (re.compile(r'(?<![A-Za-z0-9])(?:(?:episode|ep) *|e ?)(\d{1,4})(?:v\d)?(?![A-Za-z0-9])', re.I), False),
    (re.compile(r'\[(?!480\]|720\])(\d{1,3})(?:v\d)?\]'), False),
    # "Show - 05", "Show - 05 [tags]", "Show - 05 - Title"; not "Lumet - 12 Angry Men"
    (re.compile(r' - (\d{1,4})(?:v\d)?(?![A-Za-z0-9.,])', re.I), False),
]
# books only: "John Wick Chapter 4" is a film
_CHAPTER = (re.compile(r'(?<![A-Za-z0-9])(?:chapter|chap|ch) *(\d{1,4})(?![A-Za-z0-9])', re.I), False)
_YEAR = re.compile(r'(?<!\d)(?:19|20)\d\d(?!\d)')
_LAST_NUMBER = re.compile(r'(?<= )(\d{1,3})(?:v\d)?(?= *(?:[\[\(][^\[\]\(\)]*[\]\)] *)*$)')


def _find_episode(filename):
    """(spaced name, season, episode, start of marker, end of marker)"""
    stem, ext = os.path.splitext(os.path.basename(filename))
    if ext.lower() not in VIDEO_EXT | PDF_EXT | TEXT_EXT | MUSIC_EXT | set(SUB_EXT):
        stem += ext
    text = stem.replace('_', ' ')
    if ' ' not in text.strip():
        text = text.replace('.', ' ')
    else:
        text = re.sub(r'\.(?!\d)', ' ', text)
    text = _TECH.sub(' ', text)
    patterns = _EPISODE if ext.lower() in VIDEO_EXT else _EPISODE[:3] + [_CHAPTER] + _EPISODE[3:]
    for rx, with_season in patterns:
        for m in rx.finditer(text):
            n = int(m[m.lastindex])
            if not with_season and _is_year(n):
                continue
            # with a year in the name, "Lumet - 12 Angry Men" is a film; "Show (2019) - 05" is not
            if rx is _EPISODE[-1][0] and _YEAR.search(text) and not re.match(r' *(?:$|[\[\(\{]| - )', text[m.end():]):
                continue
            return text, int(m[1]) if with_season else None, n, m.start(), m.end()
    m = _LAST_NUMBER.search(text)
    # "Apollo 13" may be a film: a bare number counts only beside release tags and with no year
    if m and re.search(r'[\[\(]', filename) and not _YEAR.search(text):
        return text, None, int(m[1]), m.start(), m.end()
    return text, None, None, len(text), len(text)


def _tidy(text):
    text = re.sub(r'\[[^\]]*\]|\([^\)]*\)|\{[^}]*\}', ' ', text)
    text = re.sub(r'\s+', ' ', text)
    return text.strip(' -–_|:,.~')


_HALF = re.compile(r'(?:(?<![A-Za-z0-9])(?:chapter|chap|ch|episode|ep)[ .]*|(?<=[ .-])|^)(\d{1,4})\.(\d)(?![\d.])', re.I)


def _half_chapter(filename):
    """(match, the text searched) for a book numbered like "Tower 12.5", else None."""
    stem, ext = os.path.splitext(os.path.basename(filename))
    if ext.lower() != '.pdf':
        return None
    text = _tidy(stem.replace('_', ' '))
    m = _HALF.search(text)
    return (m, text) if m else None


def parse_episode(filename):
    """(season or None, episode or None, the episode's title). A half chapter "12.5" is episode 12
    with the title "12.5"."""
    text, season, episode, _, end = _find_episode(filename)
    rest = _tidy(text[end:]) if episode is not None else ''
    if rest.lower() in ('end', 'fin', 'final'):
        rest = ''
    half = _half_chapter(filename)
    if half:
        episode, rest = int(half[0][1]), f'{half[0][1]}.{half[0][2]}'
    if season is None:
        m = _SEASON_WORD.search(text)
        if m:
            season = int(m[1] or m[2])
    return season, episode, rest


_SEASON_FOLDER = re.compile(r'^(?:season[ ._-]*\d+|s\d{1,2}|specials?|extras?)$', re.I)
_GENERIC = re.compile(r'^(?:|\d+|episode|ep|e|chapter|chap|ch|video|videos|movie|movies|series|anime|shows?|tv|downloads?|desktop'
                      r'|documents|new folder(?: \(\d+\))?|manga|manhwa|manwah|manhua|webtoons?|e?books?)$', re.I)


def guess_series(path):
    """The series name: the file name before the episode number, else the folder's name."""
    text, _, _, start, _ = _find_episode(path)
    name = _tidy(_SEASON_WORD.sub(' ', _tidy(text[:start])))
    return name if not _GENERIC.match(name) else _folder_series(path)


def _folder_series(path):
    folder = os.path.dirname(os.path.abspath(path))
    while _SEASON_FOLDER.match(os.path.basename(folder)):
        folder = os.path.dirname(folder)
    name = _tidy(os.path.basename(folder).replace('_', ' '))
    return '' if _GENERIC.match(name) else name


_JUNK = re.compile(r'^(?:(?:pdf ?room|z ?-?lib(?:rary)?(?: org)?|text)\s*)+$', re.I)


def clean_title(stem):
    """A file name as a title: "Death Note Volume 1 - PDF Room_text" -> "Death Note Vol 1"."""
    text = re.sub(r'\[[^\]]*\]|\([^\)]*\)', ' ', stem.replace('_', ' ').replace('.', ' '))
    text = re.sub(r'\s+', ' ', text).strip()
    m = re.search(r'\b(?:volume|vol) ?(\d+)\b', text, re.I)
    if m:
        text = f'{text[:m.start()]}Vol {m[1]}'
    else:
        parts = text.split(' - ')
        while len(parts) > 1 and _JUNK.match(parts[-1].strip()):
            parts.pop()
        text = ' - '.join(parts)
    return text.strip(' -–|:,') or stem


def guess_book_kind(path):
    folders = [p.lower() for p in re.split(r'[\\/]+', os.path.dirname(path))]
    for name in reversed(folders):
        if re.search(r'manhwa|manwah|webtoon|manhua', name):
            return 'manhwa'
        if 'manga' in name:
            return 'manga'
    return 'book'


_RESERVED = re.compile(r'^(?:con|prn|aux|nul|com\d|lpt\d)(?:\.|$)', re.I)


def safe_name(s):
    """A name the memory card accepts."""
    s = re.sub(r'\s+', ' ', adder_core.BAD_NAME.sub(' ', str(s))).strip()
    s = s[:120].rstrip('. ')
    if _RESERVED.match(s):
        s = '_' + s
    return s or 'Untitled'


def book_name(s):
    """A book's folder name: letters (any script, with their vowel signs), digits, spaces, - . and '.
    No leading dot (hidden on the console) and no Windows device name (kept readable: "Con Book")."""
    kept = (c if c.isalnum() or c in " -.'\u200c\u200d" or unicodedata.category(c).startswith('M') else ' '
            for c in str(s))
    name = re.sub(r'\s+', ' ', ''.join(kept)).strip().lstrip('.').strip()
    if _RESERVED.match(name):
        name += ' Book'
    return safe_name(name)


def norm_chapter(text):
    """'12' -> '12', '12.50' -> '12.5', '12.0' -> '12', '007' -> '7': one spelling per chapter."""
    whole, _, part = str(text).strip().partition('.')
    part = part.rstrip('0')
    return f'{int(whole)}.{part}' if part else str(int(whole))


# "Skyline Runner - Chapter 12.5", as Page Printer names its files
_PAGE_PRINTER = re.compile(r'^(.+?)\s+-\s+Chapter\s+(\d+(?:\.\d+)?)$', re.I)
_VOLUME_NAMED = re.compile(r'(?<![A-Za-z0-9])(?:volume|vol)(?![a-z])[ ._]*(\d{1,3})(?!\d)', re.I)
_CHAPTER_NAMED = re.compile(r'(?<![A-Za-z0-9])(?:chapter|chap|ch)(?![a-z])[ ._]*(\d{1,4}(?:\.\d+)?)(?!\d)', re.I)
# the volume or chapter part of a title, and what follows it
_PART_OF_TITLE = re.compile(r'[\s,_-]*(?<![A-Za-z0-9])(?:volume|vol|chapter|chap|ch)(?![a-z])\.?\s*\d.*$', re.I)


def series_name(item):
    """The series (or book) title: a manga or manhwa title without its volume or chapter part."""
    title = item.title or clean_title(os.path.splitext(os.path.basename(item.source))[0])
    if item.book_kind == 'book':
        return title
    if item.info.get('bare_series') and title == item.info.get('bare_title'):
        return item.info['bare_series']  # "Naruto 05" -> "Naruto" (a title the person typed is kept as typed)
    return _PART_OF_TITLE.sub('', title).strip() or title


def chapter_of(item):
    """The chapter as text ('12', '12.5', '0.1'). item.chapter holds the number read from the name or typed
    in the side panel; 0 is a number."""
    if item.chapter:
        return norm_chapter(item.chapter)
    if item.episode or item.info.get('bare') is not None:
        return str(int(item.episode))
    return '1'


def chapter_folder(chapter):
    """'12' -> 'Chapter 0012', '0.1' -> 'Chapter 0000.1'."""
    whole, dot, part = chapter.partition('.')
    return f'Chapter {int(whole):04d}{dot}{part}'


def fit_size(w, h, box_w=640, box_h=480, sar=1.0):
    """The picture size inside the box: same shape as shown, never bigger, even numbers."""
    shown = w * sar
    scale = min(1.0, box_w / shown, box_h / h)
    return max(2, int(shown * scale / 2 + 1e-6) * 2), max(2, int(h * scale / 2 + 1e-6) * 2)


# ---- classifying ------------------------------------------------------------

def _sub_language_code(video_path, subs_path):
    """'en' for x.en.srt beside x.mkv, else ''."""
    video = os.path.splitext(os.path.basename(video_path))[0].lower()
    subs = os.path.splitext(os.path.basename(subs_path))[0].lower()
    code = subs[len(video) + 1:] if subs.startswith(video + '.') else ''
    return code if code in LANGUAGES else ''


def _external_subs(path):
    stem = os.path.splitext(path)[0]
    exact = next((stem + e for e in SUB_EXT if os.path.isfile(stem + e)), '')
    if exact:
        return exact
    for code in ['en', 'eng'] + sorted(LANGUAGES):  # English first
        for e in SUB_EXT:
            if os.path.isfile(f'{stem}.{code}{e}'):
                return f'{stem}.{code}{e}'
    return ''


def subs_language(item):
    """The language of the chosen subtitles, '' when unknown or there are none."""
    if item.subs == -2:
        return LANGUAGES.get(_sub_language_code(item.source, item.subs_file), '')
    tracks = subtitle_tracks(item.info)
    return LANGUAGES.get(tracks[item.subs][1].lower(), '') if 0 <= item.subs < len(tracks) else ''


def _trailing_number(filename):
    """(name, number as written) for "Naruto 09 [1080p].mkv", else None."""
    text = _tidy(_TECH.sub(' ', os.path.splitext(filename)[0]))
    m = re.match(r'(.*[^\d ._-])[ ._]+(\d{1,3})$', text)
    return (_tidy(re.sub(r'[._]', ' ', m[1])), m[2]) if m else None


def _numbered_set(path):
    """(series, episode) for "Naruto 09" when the folder holds its siblings ("Naruto 10"). Without
    release tags one of them must be zero-padded: "Toy Story 2" and "Toy Story 3" are films."""
    name = os.path.basename(path)
    mine = _trailing_number(name)
    if not mine or _YEAR.search(name):
        return None
    numbers = {}
    for other in os.listdir(os.path.dirname(path)):
        hit = _trailing_number(other) if os.path.splitext(other)[1].lower() in VIDEO_EXT else None
        if hit and hit[0].lower() == mine[0].lower() and not _YEAR.search(other):
            numbers[int(hit[1])] = hit[1]
    tagged = re.search(r'[\[\(]', name)
    if len(numbers) < 2 or not (tagged or any(n.startswith('0') for n in numbers.values())):
        return None
    return mine[0], int(mine[1])


def _classify_video(item):
    item.info = probe(item.source)
    video = _video_stream(item.info)
    if not video:
        item.problem = 'There is no picture in this video.'
        return
    item.width, item.height = int(video.get('width') or 0), int(video.get('height') or 0)
    item.duration = float(item.info.get('format', {}).get('duration') or 0)
    season, episode, rest = parse_episode(item.name)
    series = ''
    # a number with nothing marking it ("Apollo 13 [1080p]") needs siblings in the folder
    bare = episode is not None and not any(rx.search(_find_episode(item.name)[0]) for rx, _ in _EPISODE)
    if episode is None or bare:
        found = _numbered_set(item.source)
        if found:
            series, episode = found
        else:
            episode, rest = None, ''
    if episode is not None:
        folder = os.path.basename(os.path.dirname(item.source))
        m = re.match(r'(?:season[ ._-]*|s)(\d+)$', folder, re.I)
        item.series = series or guess_series(item.source) or 'Series'
        item.season = season if season is not None else int(m[1]) if m else 1
        item.episode, item.ep_title = episode, rest
    item.title = clean_title(os.path.splitext(item.name)[0])
    item.subs_file = _external_subs(item.source)
    item.subs = -2 if item.subs_file else pick_subs(item.info)


def _title_case(name):
    small = {'a', 'an', 'and', 'in', 'of', 'on', 'the', 'to'}
    return ' '.join(w if i and w in small else w.capitalize() for i, w in enumerate(name.split()))


def _classify_book(item):
    stem = os.path.splitext(item.name)[0]
    item.book_kind = guess_book_kind(item.source)
    item.title = clean_title(stem)
    pdf = open_pdf(item.source)
    try:
        item.pages = pdf.pages
        item.author = pdf.author
        meta = pdf.title
        shapes = [pdf.page_shape(i) for i in range(pdf.pages)]
    finally:
        pdf.close()
    # how many 1200 px pieces the pages would make at width 480
    item.info['strip_pieces'] = math.ceil(sum(h / w for w, h in shapes) * BOOK_WIDTH / 1200)
    # no folder says what it is, and the pages are long strips: a webtoon
    if item.book_kind == 'book' and shapes and sum(h for _, h in shapes) > 3 * sum(w for w, _ in shapes):
        item.book_kind = 'manhwa'
    if item.book_kind == 'book' and _PAGE_PRINTER.match(stem.strip()):
        item.book_kind = 'manhwa'  # a Page Printer chapter, even a short one, belongs with its series'
    item.direction = 'rtl' if item.book_kind == 'manga' else 'ltr'
    # the numbers are read whatever the kind, so the person can change the kind afterwards
    volume, chapter = _VOLUME_NAMED.search(stem), _CHAPTER_NAMED.search(stem)
    printed = _PAGE_PRINTER.match(stem.strip())
    if printed:
        item.chapter = norm_chapter(printed[2])
        item.info['page_printer'] = True
    elif chapter:
        item.chapter = norm_chapter(chapter[1])
    if volume and not printed:
        item.info['volume'] = int(volume[1])
    elif not (printed or chapter):  # "Naruto 05": a bare number at the end: a manga's volume, a webtoon's chapter
        bare = re.match(r'^(.*?\S)[ ._-]+(\d{1,3})$', _tidy(stem.replace('_', ' ')))
        if bare and not _GENERIC.match(bare[1]):
            item.info['bare'] = int(bare[2])
            item.info['bare_series'] = bare[1]
            item.info['bare_title'] = item.title
            item.episode = int(bare[2])
    if item.chapter:
        item.episode = int(item.chapter.split('.')[0])

    if item.book_kind == 'book':
        # a scan's own title is often the whole set's, so it is only trusted for plain books
        if meta and not re.search(r'^untitled|^microsoft word|\.(pdf|docx?|indd)$', meta, re.I):
            item.title = meta
    elif printed:
        item.title = _tidy(printed[1].replace('_', ' ')) or item.title
    elif item.book_kind == 'manga':
        marker = volume or chapter
        if marker and not _tidy(stem[:marker.start()].replace('_', ' ')):  # "Vol 2.pdf" in manga\Naruto
            item.title = _folder_series(item.source) or item.title
    elif chapter:  # "Tower Chapter 12.25": the named chapter, as read above (the guesses below lose the part)
        item.title = _tidy(_PART_OF_TITLE.sub('', stem.replace('_', ' '))) or _folder_series(item.source) or item.title
        if '.' in item.chapter:
            item.ep_title = item.chapter  # a part chapter, as the older code kept it
    else:
        _, episode, rest = parse_episode(item.name)
        name = guess_series(item.source)
        half = _half_chapter(item.name)
        if half:
            item.ep_title = rest
            item.chapter = norm_chapter(f'{episode}.{half[0][2]}')
            before = _tidy(half[1][:half[0].start()].replace('.', ' '))
            name = before if not _GENERIC.match(before) else _folder_series(item.source)
        elif episode is None:  # "Tower 12"
            plain = _tidy(stem.replace('_', ' '))
            m = re.search(r'(?:^|[ .-])(\d{1,4})$', plain)
            if m and not _is_year(int(m[1])):
                episode = int(m[1])
                before = _tidy(plain[:m.start()])
                name = before if not _GENERIC.match(before) else _folder_series(item.source)
        if episode is not None:
            item.chapter = item.chapter if half else str(episode)
            item.episode = episode  # 0 is a real chapter number
        elif not item.chapter:
            item.episode = 1
        name = name or rest or item.title
        item.title = _title_case(name) if name.islower() else name
    if not item.pages:
        item.problem = 'This PDF has no pages.'


def _classify_music(item):
    item.info = probe(item.source)
    audio = _audio_stream(item.info)
    if not audio:
        item.problem = 'There is no sound in this file.'
        return
    item.tags = {**_tags(audio), **_tags(item.info.get('format', {}))}
    item.duration = float(item.info.get('format', {}).get('duration') or 0)
    item.convert = needs_convert(item.source, item.info)
    item.title = item.tags.get('title') or clean_title(os.path.splitext(item.name)[0])
    item.album_dir = (item.tags.get('album', '').strip() or item.tags.get('artist', '').strip()
                      or os.path.basename(os.path.dirname(item.source)))
    item.language = music_language(item)
    item.genre = music_genre(item)


def classify(path):
    """What a file is, with our guesses filled in. Never raises: trouble goes in .problem."""
    source = os.path.abspath(path)
    name = os.path.basename(source)
    ext = os.path.splitext(name)[1].lower()
    kind = ('video' if ext in VIDEO_EXT else 'book' if ext in PDF_EXT else 'text' if ext in TEXT_EXT
            else 'music' if ext in MUSIC_EXT else 'background' if ext in PICTURE_EXT else 'skip')
    item = Item(kind, source, name)
    try:
        if not os.path.isfile(source):
            item.problem = 'The file was not found.'
        elif kind == 'skip':
            item.problem = 'This type of file cannot be added.'
        elif kind == 'video':
            _classify_video(item)
        elif kind == 'book':
            _classify_book(item)
        elif kind == 'text':
            item.title = clean_title(os.path.splitext(name)[0])
        elif kind == 'music':
            _classify_music(item)
        else:
            with Image.open(source) as im:
                item.width, item.height = im.size
    except Exception as e:  # a broken file must not stop the list
        item.problem = f'This file could not be read: {str(e).strip().splitlines()[-1] if str(e).strip() else type(e).__name__}'
    return item


def _hidden(entry):
    if entry.name.startswith('.'):
        return True
    return bool(getattr(entry.stat(follow_symlinks=False), 'st_file_attributes', 0) & 2)


def _walk(folder):
    try:
        entries = sorted(os.scandir(folder), key=lambda e: e.name.lower())
    except OSError:
        return
    videos = {os.path.splitext(e.name)[0].lower() for e in entries
              if os.path.splitext(e.name)[1].lower() in VIDEO_EXT}
    has_media = bool(videos) or any(os.path.splitext(e.name)[1].lower() in MUSIC_EXT for e in entries)
    for e in entries:
        stem, ext = (s.lower() for s in os.path.splitext(e.name))
        if _hidden(e):
            continue
        if e.is_dir(follow_symlinks=False):
            if not e.is_junction():
                yield from _walk(e.path)
        elif ext in SUB_EXT and (stem in videos or stem.rpartition('.')[0] in videos):
            continue  # goes with its video
        elif has_media and ext in PICTURE_EXT and stem in ART_NAMES:
            continue  # art for the videos or songs, not a wallpaper
        elif ext == '.txt' and _DOC_TEXT.match(stem):
            continue  # a read-me or licence, not a book
        else:
            yield e.path


def gather(paths):
    """Files and folders as a list of Items."""
    items = []
    for p in paths:
        items += [classify(f) for f in _walk(p)] if os.path.isdir(p) else [classify(p)]
    return items


# ---- where things go --------------------------------------------------------

def destination(item):
    """The path on the card, relative to its root (games card for backgrounds)."""
    stem, ext = os.path.splitext(os.path.basename(item.source))
    file = None  # a book is a folder
    if item.kind == 'video':
        if item.series:
            s, e = int(item.season), int(item.episode)
            folders = ['Videos', item.series, f'Season {s}']
            file = safe_name(f'S{s:02d}E{e:02d} - {item.ep_title or f"Episode {e:02d}"}') + '.mp4'
        else:
            folders, file = ['Videos', item.folder], safe_name(stem) + '.mp4'
    elif item.kind == 'book':
        shelf = {'manga': 'Manga', 'manhwa': 'Manhwa'}.get(item.book_kind, 'Books')
        folders = ['Books', shelf, book_name(series_name(item))]
        volume = item.info.get('volume', item.info.get('bare'))
        if item.book_kind == 'manhwa' or (item.book_kind == 'manga' and item.chapter):
            # a chapter is the finer number: "Naruto Vol 5 Chapter 40" goes to Chapter 0040
            folders.append(chapter_folder(chapter_of(item)))
        elif item.book_kind == 'manga':
            folders.append(f'Volume {volume:02d}' if volume is not None else 'Volume 01')
    elif item.kind == 'text':
        folders, file = ['Books'], safe_name(item.title or clean_title(stem)) + ext.lower()
    elif item.kind == 'music':
        folders = ['Music', item.language or OTHER, item.genre or OTHER,
                   item.album_dir or os.path.basename(os.path.dirname(item.source))]
        file = safe_name(stem) + ('.mp3' if item.convert else ext.lower())
    elif item.kind == 'background':
        folders, file = ['frogui', 'wallpapers'], safe_name(stem) + '.jpg'
    else:
        raise ValueError(f'{item.name} has no place on the card')
    return os.path.join(*[safe_name(f) for f in folders], *([file] if file else []))


def estimate_bytes(item):
    """Roughly how much room the item will take on the card."""
    if item.kind == 'video':
        video, audio = 500, 64
        if _video_stream(item.info):  # never probes here: the tab asks often
            plan = video_plan(item)
            if plan['mode'] != 'convert':
                try:
                    return os.path.getsize(item.source)
                except OSError:
                    pass
            video, audio = plan['video_kbps'], plan['audio_kbps']
        return int(item.duration * (video + audio) * 1000 / 8 * 1.03)
    if item.kind == 'music' and item.convert:
        return int(item.duration * 192_000 / 8)
    if item.kind in ('music', 'text'):
        try:
            return os.path.getsize(item.source)
        except OSError:
            return 0
    if item.kind == 'book':
        per_page = {'manga': 110, 'manhwa': 200}.get(item.book_kind, 120)  # roughly, at 480 wide
        return max(item.pages, item.info.get('strip_pieces', 0)) * per_page * 1024
    return 150 * 1024 if item.kind == 'background' else 0


def series_json(title, complete=True, language='', subtitles='', intro=None):
    d = {'title': title, 'kind': 'series', 'complete': complete, 'language': language,
         'subtitles': subtitles, 'cover': 'cover.jpg'}
    if intro:
        d['intro'] = {'start': intro['start'], 'length': intro['length']}
    return d


def intro_from_chapters(chapters):
    for c in chapters or []:
        if re.search(r'\b(?:opening|op|intro)\b', _tags(c).get('title', ''), re.I):
            start, end = float(c.get('start_time', 0)), float(c.get('end_time', 0))
            if end > start:
                return {'start': round(start), 'length': round(end - start)}
    return None


def book_json(title, author, kind, direction, chapters, source):
    return {'title': title, 'author': author, 'kind': kind, 'direction': direction, 'width': BOOK_WIDTH,
            'chapters': chapters, 'source': os.path.basename(source)}


def book_info(item, chapters):
    """The book.json of the item's series (or book)."""
    source = 'Page Printer' if item.info.get('page_printer') else item.source
    return book_json(series_name(item), item.author, item.book_kind, item.direction, chapters, source)


def count_chapters(series_dir):
    """The whole chapter or volume folders in a series folder (a whole one has its first page)."""
    return sum(1 for e in os.scandir(series_dir)
               if e.is_dir() and re.match(r'(?:Chapter \d{4,}(?:\.\d+)?|Volume \d{2,})$', e.name)
               and any(os.path.isfile(os.path.join(e.path, n)) for n in ('0001.jpg', '0001.png')))


def _our_book_json(path):
    try:
        with open(path, encoding='utf-8') as f:
            data = json.load(f)
        return data.get('width') == BOOK_WIDTH and data.get('kind') in ('book', 'manga', 'manhwa')
    except (OSError, ValueError, AttributeError):
        return False


def put_book_json(src, dst):
    """Copy book.json into its folder. Only one made by us is replaced; False means a foreign one was kept."""
    if not os.path.exists(dst):
        adder_core.copy_checked(src, dst)
        return True
    if not _our_book_json(dst):
        return False
    new = f'{dst}.{os.getpid()}.new'
    _remove(new)
    adder_core.copy_checked(src, new)
    try:
        os.replace(new, dst)
    finally:
        _remove(new)
    return True


# ---- video ------------------------------------------------------------------

def _info(item):
    if not item.info:
        item.info = probe(item.source)
    return item.info


def _burn_kind(item):
    """'' (no subtitles), 'text' or 'picture'."""
    if item.subs == -2 and item.subs_file:
        return 'text'
    tracks = subtitle_tracks(_info(item))
    if not 0 <= item.subs < len(tracks):
        return ''
    codec = tracks[item.subs][2]
    if codec in TEXT_SUBS:
        return 'text'
    if codec in PICTURE_SUBS:
        return 'picture'
    raise ConvertError(f'These subtitles ({codec}) cannot be put on the picture. Choose another track or none.')


def _copy_as_utf8(src, dst):
    data = open(src, 'rb').read()
    if data[:2] in (b'\xff\xfe', b'\xfe\xff'):
        text = data.decode('utf-16', 'replace')
    else:
        try:
            text = data.decode('utf-8-sig')
        except UnicodeDecodeError:
            text = data.decode('cp1252', 'replace')
    open(dst, 'wb').write(text.encode('utf-8'))


def prepare_subs(item, work_dir, stop=None):
    """Put the chosen subtitles (and the file's fonts) in work_dir, ready for video_command."""
    if _burn_kind(item) != 'text':
        return
    fonts = os.path.join(work_dir, 'fonts')
    os.makedirs(fonts, exist_ok=True)
    out = os.path.abspath(os.path.join(work_dir, 'subs.ass'))
    source = os.path.abspath(item.source)
    if item.subs == -2:
        # the subtitle filter has no file limits of its own, so it is only given a file we wrote
        copy = os.path.join(os.path.abspath(work_dir), 'given' + os.path.splitext(item.subs_file)[1].lower())
        _copy_as_utf8(item.subs_file, copy)
        _run([_tool(), '-y', '-v', 'error', *LOCAL_ONLY, '-i', copy, '-c:s', 'ass', out], stop=stop)
        return
    _run([_tool(), '-y', '-v', 'error', *LOCAL_ONLY, '-i', source, '-map', f'0:s:{item.subs}', '-c:s', 'ass', out],
         stop=stop)
    # Fonts are saved under our own names: the names inside a video file could point anywhere on the PC.
    dumps = []
    for s in _streams(_info(item), 'attachment'):
        t = _tags(s)
        ext = os.path.splitext(t.get('filename', ''))[1].lower()
        if ext in ('.ttf', '.otf', '.ttc') or 'font' in t.get('mimetype', ''):
            ext = ext if ext in ('.ttf', '.otf', '.ttc') else '.ttf'
            dumps += [f'-dump_attachment:{int(s["index"])}', f'font{int(s["index"])}{ext}']
    if dumps:  # FFmpeg reports an error because there is no output file; the fonts are written anyway
        _run([_tool(), '-y', '-v', 'error', *LOCAL_ONLY, *dumps, '-i', source], cwd=fonts, stop=stop, check=False)


CODEC_NAMES = {'h264': 'H.264', 'hevc': 'H.265', 'mpeg4': 'MPEG-4', 'mpeg2video': 'MPEG-2', 'vp9': 'VP9',
               'vp8': 'VP8', 'av1': 'AV1', 'wmv3': 'WMV', 'vc1': 'VC-1'}
CONSOLE_MAX_KBPS = 1000  # above this a file is made smaller


def _rate(fraction):
    m = re.match(r'(\d+)/(\d+)$', fraction or '')
    return int(m[1]) / int(m[2]) if m and int(m[2]) else 0


def _kbps(value):
    try:
        return int(value) / 1000
    except (TypeError, ValueError):
        return 0


def _stream_kbps(stream):
    """A stream's bitrate, 0 when the file does not say."""
    tags = _tags(stream)
    return _kbps(stream.get('bit_rate') or tags.get('bps') or tags.get('bps-eng'))


def video_plan(item):
    """What will be done to a video: {'mode': 'copy' | 'remux' | 'convert', 'video_kbps', 'audio_kbps',
    'size': (w, h), 'reason'}."""
    info = _info(item)
    video = _video_stream(info)
    if not video:
        raise ConvertError('There is no picture in this video.')
    audio = _audio_stream(info)
    form = info.get('format', {})
    w, h, sar = _shape(video)
    if w <= 0 or h <= 0:
        raise ConvertError('The picture size of this video cannot be read.')
    total = _kbps(form.get('bit_rate'))
    if not total and item.duration:
        try:
            total = os.path.getsize(item.source) * 8 / item.duration / 1000
        except OSError:
            pass
    audio_rate = _stream_kbps(audio) if audio else 0
    video_rate = _stream_kbps(video) or (max(0, total - audio_rate) if total else 0)

    fps = _rate(video.get('avg_frame_rate'))
    sound_ok = not audio or (audio.get('codec_name') == 'aac' and audio.get('profile', 'LC') == 'LC'
                             and int(audio.get('channels') or 0) <= 2
                             and str(audio.get('sample_rate')) in ('44100', '48000'))
    # what is left in the file once the sound is replaced
    kept_rate = total if sound_ok else max(0, total - audio_rate)
    picture_ok = (not info.get('force_convert')  # set by the tab after a failed repackage
                  and video.get('codec_name') == 'h264'
                  and video.get('profile') in ('Baseline', 'Constrained Baseline', 'Main')
                  and 0 < int(video.get('level') or 0) <= 30 and video.get('pix_fmt') == 'yuv420p'
                  and len(_streams(info, 'audio')) <= 1  # a copy keeps every sound track
                  and w <= 640 and h <= 480 and abs(sar - 1) < 0.01 and 0 < fps <= 31
                  and not _rotation(video) and item.subs == -1 and 0 < kept_rate <= CONSOLE_MAX_KBPS)
    if picture_ok:
        mp4 = (os.path.splitext(item.source)[1].lower() in ('.mp4', '.m4v')
               and 'mp4' in form.get('format_name', ''))
        plan = {'video_kbps': round(video_rate), 'audio_kbps': round(audio_rate) if sound_ok else 64, 'size': (w, h)}
        if mp4 and sound_ok:
            return {'mode': 'copy', **plan, 'reason': 'already fits the console: copied as it is'}
        reason = ('right format, wrong box: repackaged to MP4 (no quality loss)' if sound_ok else
                  'picture already fits: kept as it is, only the sound is converted to AAC')
        return {'mode': 'remux', **plan, 'reason': reason}

    size = fit_size(w, h, sar=sar)
    kbps = min(500, max(200, 500 * size[0] * size[1] / (640 * 360)))
    if video_rate:
        kbps = min(kbps, video_rate)  # a low-quality source must not grow
    kbps = max(1, round(kbps))
    sound = round(max(32, min(64, audio_rate or 64))) if audio else 0
    codec = video.get('codec_name', '')
    reason = f'{w}x{h} {CODEC_NAMES.get(codec, codec.upper())} -> {size[0]}x{size[1]} H.264, {kbps} kbps'
    if item.subs != -1:
        reason += ', subtitles burned in'
    return {'mode': 'convert', 'video_kbps': kbps, 'audio_kbps': sound, 'size': size, 'reason': reason}


def video_command(item, out_path, work_dir):
    """(the FFmpeg command, the folder to run it in)."""
    info = _info(item)
    video = _video_stream(info)
    if not video:
        raise ConvertError('There is no picture in this video.')
    plan = video_plan(item)
    audio = _audio_stream(info)
    ending = ['-movflags', '+faststart', '-sn', '-dn', '-map_chapters', '-1', '-progress', 'pipe:1', '-nostats',
              os.path.abspath(out_path)]
    if plan['mode'] != 'convert':  # the picture is copied untouched
        args = [_tool(), '-y', '-v', 'error', *LOCAL_ONLY, '-i', os.path.abspath(item.source),
                '-map', f'0:{int(video["index"])}']
        if audio:
            args += ['-map', f'0:{int(audio["index"])}']
        args += ['-c', 'copy']
        if audio and plan['reason'].startswith('picture already fits'):
            args += ['-c:a', 'aac', '-b:a', '64k', '-ac', '2', '-ar', '44100']
        return args + ending, os.path.abspath(work_dir)
    w, h, _ = _shape(video)
    w2, h2 = plan['size']
    kbps = plan['video_kbps']
    chain = [f'scale={w2}:{h2}', 'setsar=1']
    rate = re.match(r'(\d+)/(\d+)$', video.get('avg_frame_rate') or '')
    if rate and int(rate[2]) and int(rate[1]) / int(rate[2]) > 31:
        chain.insert(0, 'fps=30')  # level 3.0 cannot carry 50 or 60 pictures a second
    burn = _burn_kind(item)
    args = [_tool(), '-y', '-v', 'error', *LOCAL_ONLY, '-i', os.path.abspath(item.source)]
    vmap = f'0:{int(video["index"])}'
    if burn == 'picture':
        # a 1920x1080 subtitle canvas over a cropped 1920x800 film would put the words off the screen
        graph = f'[0:s:{item.subs}]scale={w}:{h}[s];[{vmap}][s]overlay[v];[v]{",".join(chain)}[o]'
        args += ['-filter_complex', graph, '-map', '[o]']
    else:
        if burn:
            chain.append('subtitles=subs.ass:fontsdir=fonts')
        args += ['-map', vmap, '-vf', ','.join(chain)]
    if audio:
        args += ['-map', f'0:{int(audio["index"])}', '-c:a', 'aac', '-b:a', f'{plan["audio_kbps"]}k', '-ac', '2',
                 '-ar', '44100']
    if burn == 'picture':
        # the last picture subtitle can be stamped far past the end, which MP4 refuses
        length = item.duration or float(info.get('format', {}).get('duration') or 0)
        if length:
            args += ['-t', f'{length:.3f}']
    args += ['-c:v', 'libx264', '-profile:v', 'main', '-level', '3.0', '-pix_fmt', 'yuv420p', '-b:v', f'{kbps}k',
             '-maxrate', f'{round(kbps * 1.4)}k', '-bufsize', f'{kbps * 2}k', '-preset', 'medium',
             '-force_key_frames', 'expr:gte(t,n_forced*2)']
    return args + ending, os.path.abspath(work_dir)


def convert_video(item, out_path, work_dir, progress=lambda frac: None, stop=threading.Event()):
    os.makedirs(work_dir, exist_ok=True)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    if os.path.exists(out_path):
        raise ConvertError(f'{os.path.basename(out_path)} is already there.')
    part = _part_name(os.path.abspath(out_path))
    duration = item.duration or float(_info(item).get('format', {}).get('duration') or 0)

    def line(text):
        key, _, value = text.partition('=')
        if key == 'out_time_us' and value.isdigit() and duration:
            progress(min(1.0, int(value) / 1e6 / duration))

    try:
        if video_plan(item)['mode'] == 'copy':
            with open(item.source, 'rb') as a, open(part, 'wb') as b:
                for chunk in iter(lambda: a.read(1 << 20), b''):
                    if stop.is_set():
                        raise Stopped()
                    b.write(chunk)
        else:
            prepare_subs(item, work_dir, stop)
            args, cwd = video_command(item, part, work_dir)
            _run(args, cwd=cwd, stop=stop, on_line=line)
        os.rename(part, out_path)
    finally:
        _remove(part)
    progress(1.0)


def _frame(video_path, at):
    _, out, tail = _run([_tool(), '-v', 'error', *LOCAL_ONLY, '-ss', f'{at:.3f}', '-i',
                         os.path.abspath(video_path), '-an', '-map', '0:V:0', '-frames:v', '1',
                         '-f', 'image2pipe', '-c:v', 'png', 'pipe:1'])
    if not out:
        raise ConvertError(tail or 'No picture could be taken from this video.')
    return Image.open(io.BytesIO(out)).convert('RGB')


def _save_filled(image, out_jpg, size, quality):
    os.makedirs(os.path.dirname(os.path.abspath(out_jpg)), exist_ok=True)
    ImageOps.fit(image, size, Image.LANCZOS).save(out_jpg, 'JPEG', quality=quality)


def make_poster(video_path, out_jpg, duration):
    _save_filled(_frame(video_path, duration * 0.1), out_jpg, (320, 180), 85)


def series_cover(video_path, out_jpg, duration):
    """The series' key art when the person picks no picture."""
    _save_filled(_frame(video_path, duration * 0.1), out_jpg, (640, 360), 85)


def _load_picture(src):
    """A picture the right way up, as RGB, see-through parts on black."""
    with Image.open(src) as im:
        im = ImageOps.exif_transpose(im).convert('RGBA')
    return Image.alpha_composite(Image.new('RGBA', im.size, (0, 0, 0, 255)), im).convert('RGB')


def series_cover_from_picture(src, out_jpg):
    _save_filled(_load_picture(src), out_jpg, (640, 360), 85)


def make_background(src, out_jpg, fit='fill'):
    image = _load_picture(src)
    op = ImageOps.pad if fit == 'fit' else ImageOps.fit
    os.makedirs(os.path.dirname(os.path.abspath(out_jpg)), exist_ok=True)
    op(image, (640, 480), Image.LANCZOS).save(out_jpg, 'JPEG', quality=90)


# ---- music ------------------------------------------------------------------

def needs_convert(path, info):
    ext = os.path.splitext(path)[1].lower()
    if ext not in KEPT_MUSIC:
        return True
    return ext == '.m4a' and any(s.get('codec_name') == 'alac' for s in _streams(info, 'audio'))


def music_command(item, out_path):
    return [_tool(), '-y', '-v', 'error', *LOCAL_ONLY, '-i', os.path.abspath(item.source), '-map', '0:a:0',
            '-c:a', 'libmp3lame', '-b:a', '192k', '-map_metadata', '0', *_tag_changes(item), '-id3v2_version', '3', '-vn',
            os.path.abspath(out_path)]


def run_music(item, out_path, stop=threading.Event()):
    """Run music_command through a temporary name."""
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    if os.path.exists(out_path):
        raise ConvertError(f'{os.path.basename(out_path)} is already there.')
    part = _part_name(os.path.abspath(out_path))
    try:
        _run(music_command(item, part), stop=stop)
        os.rename(part, out_path)
    finally:
        _remove(part)


# what a broken or oversized picture can raise
PICTURE_ERRORS = (ConvertError, OSError, ValueError, SyntaxError, Image.DecompressionBombError)


def album_cover(src, out_jpg):
    """The song's own picture, else cover/folder/front beside it. False when there is none."""
    try:
        _save_filled(_frame_of_cover(src), out_jpg, (300, 300), 90)
        return True
    except PICTURE_ERRORS:
        pass
    folder = os.path.dirname(os.path.abspath(src))
    for name in ('cover', 'folder', 'front'):
        for ext in ('.jpg', '.jpeg', '.png'):
            path = os.path.join(folder, name + ext)
            if os.path.isfile(path):
                try:
                    _save_filled(_load_picture(path), out_jpg, (300, 300), 90)
                    return True
                except PICTURE_ERRORS:
                    pass
    return False


def _frame_of_cover(src):
    _, out, _ = _run([_tool(), '-v', 'error', *LOCAL_ONLY, '-i', os.path.abspath(src), '-an', '-map', '0:v:0',
                      '-frames:v', '1', '-f', 'image2pipe', '-c:v', 'png', 'pipe:1'])
    if not out:
        raise ConvertError('no picture inside')
    return Image.open(io.BytesIO(out)).convert('RGB')


# ---- PDF books --------------------------------------------------------------

_PDF_LOCK = threading.RLock()  # the PDF libraries must not be used by two threads at once


def _scale_for(w, h, width, height):
    scale = width / w if width else height / h if height else 1.0
    if w * h * scale * scale > MAX_PIXELS:
        scale = (MAX_PIXELS / (w * h)) ** 0.5
    return scale


class _Pdfium:
    def __init__(self, lib, path):
        self.image_type = lib.raw.FPDF_PAGEOBJ_IMAGE
        with _PDF_LOCK:
            self.doc = lib.PdfDocument(path)
            self.pages = len(self.doc)
            meta = self.doc.get_metadata_dict()
        self.title = (meta.get('Title') or '').strip()
        self.author = (meta.get('Author') or '').strip()

    def page_shape(self, i):
        with _PDF_LOCK:
            return self.doc.get_page_size(i)

    def render(self, i, width=None, height=None):
        with _PDF_LOCK:
            page = self.doc[i]
            try:
                w, h = page.get_size()
                return page.render(scale=_scale_for(w, h, width, height)).to_pil().convert('RGB')
            finally:
                page.close()

    def render_band(self, i, width, top_frac, bottom_frac):
        """The part of page i between two fractions of its height (0 = top), `width` pixels wide."""
        with _PDF_LOCK:
            page = self.doc[i]
            try:
                w, h = page.get_size()
                scale = (width - 0.001) / w  # never rounds up to one pixel more
                tall = math.ceil(h * scale)
                top, bottom = round(tall * top_frac), round(tall * bottom_frac)
                # pdfium rounds the crop up to whole pixels, hence the half pixel
                crop = (0, max(0, tall - bottom - 0.5) / scale, 0, max(0, top - 0.5) / scale)
                return page.render(scale=scale, crop=crop).to_pil().convert('RGB')
            finally:
                page.close()

    def _pictures(self, page):
        found = list(page.get_objects(filter=[self.image_type], max_depth=4))
        if all(o.level == 0 for o in found):  # top of the page first
            found.sort(key=lambda o: -o.get_bounds()[3])
        return found

    def picture_sizes(self, i):
        """[(width, height, upright)] of the pictures stored on page i."""
        with _PDF_LOCK:
            page = self.doc[i]
            try:
                out = []
                for o in self._pictures(page):
                    a, b, c, d = o.get_matrix().get()[:4]
                    out.append((*o.get_px_size(), a > 0 and d > 0 and not b and not c))
                return out
            finally:
                page.close()

    def pictures(self, i, width):
        """The stored pictures of about that pixel width on page i, as they are in the file."""
        with _PDF_LOCK:
            page = self.doc[i]
            try:
                return [o.get_bitmap(render=False).to_pil().convert('RGB') for o in self._pictures(page)
                        if _is_art(*o.get_px_size(), width)]
            finally:
                page.close()

    def close(self):
        with _PDF_LOCK:
            self.doc.close()


class _Fitz:
    def __init__(self, lib, path):
        self.lib = lib
        with _PDF_LOCK:
            self.doc = lib.open(path)
            if self.doc.needs_pass:
                self.doc.close()
                raise ValueError('This PDF needs a password.')
            self.pages = self.doc.page_count
            meta = self.doc.metadata or {}
        self.title = (meta.get('title') or '').strip()
        self.author = (meta.get('author') or '').strip()

    def page_shape(self, i):
        with _PDF_LOCK:
            rect = self.doc[i].rect
            return rect.width, rect.height

    def render(self, i, width=None, height=None):
        with _PDF_LOCK:
            page = self.doc[i]
            scale = _scale_for(page.rect.width, page.rect.height, width, height)
            pix = page.get_pixmap(matrix=self.lib.Matrix(scale, scale), alpha=False)
            return Image.frombytes('RGB', (pix.width, pix.height), pix.samples)

    def render_band(self, i, width, top_frac, bottom_frac):
        """The part of page i between two fractions of its height (0 = top), `width` pixels wide."""
        with _PDF_LOCK:
            page = self.doc[i]
            rect = page.rect
            scale = width / rect.width
            tall = round(rect.height * scale)
            clip = self.lib.Rect(rect.x0, rect.y0 + round(tall * top_frac) / scale,
                                 rect.x1, rect.y0 + round(tall * bottom_frac) / scale)
            pix = page.get_pixmap(matrix=self.lib.Matrix(scale, scale), clip=clip, alpha=False)
            return Image.frombytes('RGB', (pix.width, pix.height), pix.samples)

    def close(self):
        with _PDF_LOCK:
            self.doc.close()


def open_pdf(path):
    try:
        import pypdfium2
    except ImportError:
        import fitz
        return _Fitz(fitz, path)
    return _Pdfium(pypdfium2, path)


def _has_colour(image):
    small = image.copy()
    small.thumbnail((200, 200))
    r, g, b = small.split()
    spread = ImageChops.difference(ImageChops.lighter(ImageChops.lighter(r, g), b),
                                   ImageChops.darker(ImageChops.darker(r, g), b))
    return spread.getextrema()[1] > 12


def _trim(image, pad=12, min_width=640):
    """Cut off the white margins. The crop stays at least min_width wide, so a page with one short
    line is not blown up into giant letters."""
    box = image.convert('L').point(lambda v: 255 if v < 240 else 0).getbbox()
    if not box:
        return image
    left, top = max(0, box[0] - pad), max(0, box[1] - pad)
    right, bottom = min(image.width, box[2] + pad), min(image.height, box[3] + pad)
    want = min(min_width, image.width)
    if right - left < want:
        left = max(0, min(left - (want - (right - left)) // 2, image.width - want))
        right = left + want
    return image.crop((left, top, right, bottom))


def _gap_cut(strip, lo=1000, hi=1400, want=1200):
    """The height to cut at: the middle of the one-colour band nearest `want`, else `want`."""
    hi = min(hi, strip.height)
    grey = strip.crop((0, lo, strip.width, hi)).convert('L')
    runs, start = [], None
    for y in range(grey.height + 1):
        flat = False
        if y < grey.height:
            low, high = grey.crop((0, y, grey.width, y + 1)).getextrema()
            flat = high - low <= 10
        if flat and start is None:
            start = y
        elif not flat and start is not None:
            runs.append((lo + start, lo + y))
            start = None
    if not runs:
        return min(max(want, lo), hi)
    wide = [r for r in runs if r[1] - r[0] >= 8] or runs  # a thin line may be part of a panel
    a, b = min(wide, key=lambda r: 0 if r[0] <= want < r[1] else min(abs(r[0] - want), abs(r[1] - 1 - want)))
    return (a + b) // 2


def _stack(top, bottom):
    if top is None:
        return bottom
    out = Image.new('RGB', (top.width, top.height + bottom.height), 'white')
    out.paste(top, (0, 0))
    out.paste(bottom, (0, top.height))
    return out


def _is_art(w, h, width):
    """A piece of the webtoon: within 15% of its width, and small enough to open."""
    return abs(w - width) <= 0.15 * width and w * h <= MAX_PIXELS


def _too_big(w, h):
    """A stored picture too big to open by itself: its page is rendered instead."""
    return w >= 300 and w * h > MAX_PIXELS


def _art_width(pdf, total):
    """The pixel width of a webtoon's own pictures when the PDF is a wrapper around them (a printed
    web page), else 0: then the pages are rendered as they look."""
    if not hasattr(pdf, 'picture_sizes'):  # the PyMuPDF backup only renders pages
        return 0
    pages = [pdf.picture_sizes(i) for i in range(total)]
    widths = Counter(w for page in pages for w, h, _ in page if w >= 300 and w * h <= MAX_PIXELS)
    if not widths:
        return 0
    width = widths.most_common(1)[0][0]
    having = sum(1 for page in pages if any(_is_art(w, h, width) for w, h, _ in page))
    turned = any(not upright for page in pages for w, h, upright in page if _is_art(w, h, width))
    # most pages must carry them, or the book is mostly text and drawings that would be lost
    return width if having >= 0.8 * total and not turned else 0


def _art_span(pdf, total, width):
    """The first and last page holding artwork; what is outside is web page (header, comments, footer).
    width 0: every page counts."""
    if not width:
        return 0, total - 1
    art = [i for i in range(total)
           if any(_is_art(w, h, width) or _too_big(w, h) for w, h, _ in pdf.picture_sizes(i))]
    return art[0], art[-1]


def _to_width(image, width=BOOK_WIDTH):
    if image.width == width:
        return image
    return image.resize((width, max(1, round(image.height * width / image.width))), Image.LANCZOS)


def _very_tall(w, h):
    """Too tall to render in one go at 480 wide."""
    tall = h * BOOK_WIDTH / w
    return tall > BAND_AT or BOOK_WIDTH * tall > MAX_PIXELS


def _page_blocks(pdf, i):
    """Page i as 480 wide pictures, top to bottom: the whole page, or one band at a time when very tall."""
    w, h = pdf.page_shape(i)
    if not _very_tall(w, h):
        yield _to_width(pdf.render(i, width=BOOK_WIDTH))
        return
    n = math.ceil(h * BOOK_WIDTH / w / min(BAND_TALL, max(1, MAX_PIXELS // BOOK_WIDTH)))
    for k in range(n):
        yield _to_width(pdf.render_band(i, BOOK_WIDTH, k / n, (k + 1) / n))


def _webtoon_blocks(pdf, total, width, span, stop):
    """(page number, pieces of strip 480 wide), in reading order. width 0: render every page."""
    seen = set()  # a printed web page repeats a picture that runs over onto the next page
    for i in range(total):
        if stop.is_set():
            raise Stopped()
        if not span[0] <= i <= span[1]:
            yield i, []
            continue
        pictures = []
        if width and not any(_too_big(w, h) for w, h, _ in pdf.picture_sizes(i)):
            pictures = pdf.pictures(i, width)
        if not pictures:  # nothing to take from this page: show it as it looks, so nothing is lost
            yield i, _page_blocks(pdf, i)
            continue
        blocks = []
        for image in pictures:
            key = image.size, hashlib.sha1(image.tobytes()).digest()
            if key not in seen:
                seen.add(key)
                blocks.append(_to_width(image))
        yield i, blocks


def _cut_tall(image):
    """The picture as pages no taller than PIECE_MAX, cut at gaps where there are any."""
    while image.height > PIECE_MAX:
        y = _gap_cut(image)
        yield image.crop((0, 0, image.width, y))
        image = image.crop((0, y, image.width, image.height))
    yield image


def _save_picture(image, stem, jpg):
    """Save as stem.png (grey) or stem.jpg, making a JPG smaller until it is about MAX_BYTES or less."""
    if not jpg:
        image = image.convert('L')
        image.save(stem + '.png', format='PNG', optimize=True)
        if os.path.getsize(stem + '.png') <= MAX_BYTES:
            return
        os.remove(stem + '.png')
    for quality in (85, 80, 75, 70, 65, 60):
        image.save(stem + '.jpg', format='JPEG', quality=quality)
        if os.path.getsize(stem + '.jpg') <= MAX_BYTES:
            return


def render_book(item, out_dir, progress=lambda frac: None, stop=threading.Event(), max_pages=None):
    """Write the page pictures (0001.jpg/.png...) and a cover.jpg from the first one. Returns the number of
    pages; book.json is written when they are copied to the card (put_book_json).
    max_pages: only read the first so many PDF pages. For a manhwa, item.info['webtoon_mode'] says
    whether the PDF's own pictures were joined ('pictures') or its pages rendered ('pages'), and
    item.info['webtoon_dropped'] how many pages before and after the artwork were left out."""
    os.makedirs(out_dir, exist_ok=True)
    written = []
    pages = 0
    strip = None
    kind = item.book_kind

    def save_page(image, jpg):
        nonlocal pages
        for piece in _cut_tall(image):
            # a plain book's folder also holds cover.jpg and book.json: 999 files in all
            limit = MAX_PAGES - (2 if kind == 'book' else 0)
            if pages >= limit:
                what = 'book' if kind == 'book' else 'chapter'
                raise ConvertError(f'this {what} would need more than {limit} pictures; split the PDF')
            pages += 1
            if pages == 1:
                path = os.path.join(out_dir, 'cover.jpg')
                written.append(path)
                ImageOps.fit(piece, (200, 280), Image.LANCZOS).convert('RGB').save(path, format='JPEG', quality=85)
            stem = os.path.join(out_dir, f'{pages:04d}')
            written.extend((stem + '.png', stem + '.jpg'))
            _save_picture(piece, stem, jpg)

    def check():
        if stop.is_set():
            raise Stopped()

    def cut(y):
        """Save the top y pixels of the strip as a page."""
        nonlocal strip
        piece = strip.crop((0, 0, BOOK_WIDTH, y))
        save_page(piece, jpg=kind == 'manhwa' or _has_colour(piece))
        strip = strip.crop((0, y, BOOK_WIDTH, strip.height)) if y < strip.height else None

    def add_to_strip(block):
        nonlocal strip
        strip = _stack(strip, block)
        while strip.height >= 2200:  # what is left over stays at least 800 tall
            check()
            cut(_gap_cut(strip))

    def end_strip():
        while strip is not None and strip.height > PIECE_MAX:
            hi = min(1400, strip.height - 800)
            cut(_gap_cut(strip, lo=1000 if hi >= 1000 else 800, hi=max(hi, 801), want=min(1200, max(hi, 800))))
        if strip is not None:
            cut(strip.height)

    pdf = open_pdf(item.source)
    try:
        total = min(pdf.pages, max_pages) if max_pages else pdf.pages
        webtoon = None
        if kind == 'manhwa':
            width = _art_width(pdf, total)
            item.info['webtoon_mode'] = 'pictures' if width else 'pages'
            span = _art_span(pdf, total, width)
            item.info['webtoon_dropped'] = total - (span[1] - span[0] + 1)
            webtoon = _webtoon_blocks(pdf, total, width, span, stop)
        for i in range(total):
            check()
            if kind == 'manhwa':
                for block in next(webtoon)[1]:
                    add_to_strip(block)
                progress((i + 1) / total)
                continue
            w, h = pdf.page_shape(i)
            if _very_tall(w, h):  # a page that is really a long strip: cut like one
                for block in _page_blocks(pdf, i):
                    check()
                    add_to_strip(block)
                end_strip()
            elif kind == 'manga':
                spread = w > h
                page = pdf.render(i, width=1920 if spread else 960)  # each page is rendered 960 wide
                halves = [page]
                if spread:
                    mid = page.width // 2
                    halves = [page.crop((0, 0, mid, page.height)), page.crop((mid, 0, page.width, page.height))]
                    if item.direction == 'rtl':
                        halves.reverse()
                for half in halves:
                    half = _to_width(half)
                    save_page(half, jpg=_has_colour(half))
            else:
                page = pdf.render(i, width=1280)
                page = _to_width(_trim(page, min_width=page.width // 2))
                save_page(page, jpg=_has_colour(page))
            progress((i + 1) / total)
        end_strip()
    except BaseException:
        for path in written:
            _remove(path)
        raise
    finally:
        pdf.close()
    return pages


# ---- the media card ---------------------------------------------------------

def readme_text():
    return ('R36SX media card\n'
            '\n'
            'Made on the PC by the Game Adder (Media tab). The console only reads this card.\n'
            '\n'
            'Music\\   Language\\Genre\\Album (for example Music\\Tamil\\Melody\\<album>)\n'
            'Videos\\  films in folders; series in Series\\Season N\\\n'
            'Books\\   page pictures 480 wide: Manhwa and Manga by series (Chapter / Volume folders) and Books;\n'
            '         .epub and .txt files as they are\n'
            '\n'
            'Wallpapers go on the games card (frogui\\wallpapers), not on this one.\n')


def is_media_card(root):
    if adder_core.is_card(root):
        return False
    return (any(os.path.isdir(os.path.join(root, d)) for d in ('Music', 'Videos', 'Books'))
            or os.path.isfile(os.path.join(root, 'READ-ME-MEDIA-CARD.txt')))


def _drive_roots():
    return [f'{letter}:\\' for letter in string.ascii_uppercase[3:]]


def _removable(root):
    if os.name != 'nt':
        return False
    return ctypes.windll.kernel32.GetDriveTypeW(root) == 2  # DRIVE_REMOVABLE


def find_media_cards():
    """Removable drives that look like a media card, and any drive with our read-me file (never the
    games card). An internal disk with a Music folder is not one."""
    found = []
    for root in _drive_roots():
        try:
            marked = os.path.isfile(os.path.join(root, 'READ-ME-MEDIA-CARD.txt'))
            if (marked or _removable(root)) and is_media_card(root):
                found.append(root)
        except OSError:
            pass
    return found
