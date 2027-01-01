"""Online cover search for the Game Adder. Used only when "Find covers online" is ticked.

Two sources, no accounts or keys:
- libretro-thumbnails (github.com/libretro-thumbnails): clean box-art scans, found by the game's file name.
- Bing image search with SafeSearch on strict: the 10 suggestions and the reroll.
Only the game's name (as in its file name) and console are sent. Nothing about the person or the PC is sent."""
import html
import io
import ipaddress
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from PIL import Image

UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) '
      'Chrome/131.0 Safari/537.36')
TIMEOUT = 10            # per connection step
DOWNLOAD_SECONDS = 20   # a whole download, so a server that trickles cannot hold things up
GAME_SECONDS = 30       # the whole automatic search for one game
MAX_DOWNLOAD = 8 * 1024 * 1024
MIN_SIDE = 96
KEEP_SIDE = 500         # covers are shown at 250 px; bigger is kept smaller than this
FORMATS = ('PNG', 'JPEG', 'WEBP', 'GIF', 'BMP')  # plain picture formats only


class Offline(OSError):
    """The internet could not be reached (no connection, or the search did not answer)."""


def check_url(url):
    """Only ordinary web addresses: no file:// or ftp://, no addresses inside the home network."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ('http', 'https') or not parts.hostname:
        raise ValueError('not a web address')
    host = parts.hostname.lower()
    if host == 'localhost' or host.endswith(('.localhost', '.local', '.lan', '.home')):
        raise ValueError('an address inside the home network')
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return
    if not ip.is_global:
        raise ValueError('an address inside the home network')


class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_url(newurl)  # a redirect may not lead to a file, ftp or home-network address
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_opener = urllib.request.OpenerDirector()
for _h in (urllib.request.HTTPHandler(), urllib.request.HTTPSHandler(), _SafeRedirect(),
           urllib.request.HTTPErrorProcessor(), urllib.request.HTTPDefaultErrorHandler()):
    _opener.add_handler(_h)

# libretro-thumbnails repository per console (and per file type where one console folder holds two).
LIBRETRO = {
    'gb': 'Nintendo_-_Game_Boy', '.gbc': 'Nintendo_-_Game_Boy_Color',
    'gba': 'Nintendo_-_Game_Boy_Advance', 'nes': 'Nintendo_-_Nintendo_Entertainment_System',
    'fds': 'Nintendo_-_Family_Computer_Disk_System', 'snes': 'Nintendo_-_Super_Nintendo_Entertainment_System',
    'md': 'Sega_-_Mega_Drive_-_Genesis', 'sms': 'Sega_-_Master_System_-_Mark_III', '.gg': 'Sega_-_Game_Gear',
    'pce': 'NEC_-_PC_Engine_-_TurboGrafx_16', 'lnx': 'Atari_-_Lynx', 'a26': 'Atari_-_2600',
    'a78': 'Atari_-_7800', 'ngpc': 'SNK_-_Neo_Geo_Pocket_Color', 'wswan': 'Bandai_-_WonderSwan_Color',
    'vb': 'Nintendo_-_Virtual_Boy', 'col': 'Coleco_-_ColecoVision', 'pokem': 'Nintendo_-_Pokemon_Mini',
}
REGIONS = ['', ' (World)', ' (USA)', ' (Europe)', ' (USA, Europe)', ' (Japan)']
SEARCH_NAME = {'gb': 'Game Boy', 'gba': 'Game Boy Advance', 'md': 'Mega Drive', 'sms': 'Master System',
               'snes': 'SNES', 'nes': 'NES', 'pico8': 'PICO-8', 'tic80': 'TIC-80'}


def _get(url, limit=MAX_DOWNLOAD):
    check_url(url)
    req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept-Language': 'en-US,en;q=0.8'})
    start, chunks, size = time.monotonic(), [], 0
    with _opener.open(req, timeout=TIMEOUT) as r:
        while True:
            block = r.read(64 * 1024)
            if not block:
                break
            size += len(block)
            if size > limit:
                raise ValueError('too big')
            if time.monotonic() - start > DOWNLOAD_SECONDS:
                raise TimeoutError('too slow')
            chunks.append(block)
    return b''.join(chunks)


def load_image(data):
    """A picture from downloaded bytes, or None if it is not a usable picture."""
    try:
        im = Image.open(io.BytesIO(data), formats=FORMATS)
        if im.width * im.height > 40_000_000:
            return None
        im.load()
        if min(im.size) < MIN_SIDE:
            return None
        im = im.convert('RGBA')
        if max(im.size) > KEEP_SIDE:
            im.thumbnail((KEEP_SIDE, KEEP_SIDE), Image.LANCZOS)
        return im
    except Exception:
        return None


def fetch_image(url):
    """The picture at url, or None for any problem."""
    try:
        return load_image(_get(url))
    except Exception:
        return None


def fetch_or_offline(url):
    """Like fetch_image, but a connection failure raises Offline (a missing file is just None)."""
    try:
        return load_image(_get(url))
    except urllib.error.HTTPError:
        return None
    except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
        raise Offline(str(e)) from e
    except Exception:
        return None


def query_for(title, console):
    name = SEARCH_NAME.get(console, console.upper())
    kind = 'cover' if console in ('pico8', 'tic80', 'j2me', 'arduboy', 'chip8', 'lowresnx') else 'box art'
    return f'{title} {name} {kind}'


def fast_preview(url):
    """Bing's previews, from th.bing.com: the *.mm.bing.net servers can take 15 s just to connect."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme in ('http', 'https') and (parts.hostname or '').endswith('.mm.bing.net'):
        return urllib.parse.urlunsplit(('https', 'th.bing.com', parts.path, parts.query, ''))
    return url


def parse_bing(page):
    """[(picture address, preview address)] from a Bing results page; odd entries are skipped."""
    found = []
    for raw in re.findall(r' m="([^"]+)"', page):
        try:
            meta = json.loads(html.unescape(raw))
            full, small = meta.get('murl'), meta.get('turl')
            if not isinstance(full, str) or not full.startswith(('http://', 'https://')):
                continue
            small = fast_preview(small) if isinstance(small, str) else ''
            found.append((full, small if small.startswith(('http://', 'https://')) else full))
        except Exception:
            continue
    return found


def bing_page(query, first):
    """One page of Bing image results. No internet raises Offline."""
    url = 'https://www.bing.com/images/async?' + urllib.parse.urlencode(
        {'q': query, 'first': first, 'count': 35, 'adlt': 'strict', 'mmasync': 1})
    try:
        page = _get(url, 4 * 1024 * 1024).decode('utf-8', 'replace')
    except (urllib.error.URLError, TimeoutError, ConnectionError, ValueError) as e:
        raise Offline(str(e)) from e
    return parse_bing(page)


def best_picture(full, small, fetch=None):
    """The preview when it is already big enough for a 250 px cover (quick), else the original."""
    fetch = fetch or fetch_image
    im = fetch(small) if small and small != full else None
    if im is not None and max(im.size) >= 250:
        return im
    return fetch(full) or im


class Suggestions:
    """The search results for one game, handed out ten at a time (Reroll = the next ten).
    Safe to use from two threads. An empty answer is not remembered: the next call asks again."""

    def __init__(self, title, console, page=bing_page):
        self.query = query_for(title, console)
        self.page = page
        self.items, self.seen, self.first, self.shown, self.ended = [], set(), 0, 0, False
        self.lock = threading.Lock()

    def _more(self):
        """One more page. Returns False when it brought nothing new."""
        got = self.page(self.query, self.first)
        new = [(f, s) for f, s in got if f not in self.seen]
        if not new:
            if self.items:
                self.ended = True  # a real end of the results, not a failed first answer
            return False
        self.first += 35
        for f, s in new:
            self.seen.add(f)
            self.items.append((f, s))
        return True

    def next_ten(self):
        """The next ten results; fewer (or none) when the search has no more."""
        with self.lock:
            while len(self.items) < self.shown + 10 and not self.ended:
                if not self._more():
                    break
            batch = self.items[self.shown:self.shown + 10]
            self.shown += len(batch)
            if not batch and self.items:  # went past the end: start again from the top
                batch = self.items[:10]
                self.shown = len(batch)
            return batch

    def restart(self):
        with self.lock:
            self.shown = 0


def libretro_names(game_name, title):
    stem = game_name.rsplit('.', 1)[0]
    names = [stem] + [title + r for r in REGIONS]
    out = []
    for n in names:
        n = re.sub(r'[&*/:`<>?\\|"]', '_', n).strip()
        if n and n not in out:
            out.append(n)
    return out


def libretro_cover(game_name, title, console, fetch=fetch_or_offline, keep_going=lambda: True):
    """The libretro box-art scan for this game, if it has one under one of its usual names.
    A connection failure raises Offline at once (the other names are not tried)."""
    ext = '.' + game_name.rsplit('.', 1)[-1].lower()
    repo = LIBRETRO.get(ext) or LIBRETRO.get(console)
    if not repo:
        return None
    for name in libretro_names(game_name, title):
        if not keep_going():
            return None
        url = (f'https://raw.githubusercontent.com/libretro-thumbnails/{repo}/master/Named_Boxarts/'
               + urllib.parse.quote(name + '.png'))
        im = fetch(url)
        if im is not None:
            return im
    return None


def good_cover_shape(im):
    """Box art is roughly square or portrait; skip banners and wide screenshots for the automatic pick."""
    ratio = im.width / im.height
    return 0.5 <= ratio <= 1.45


def auto_cover(game_name, title, console, suggestions=None, fetch=None, keep_going=lambda: True,
               seconds=GAME_SECONDS):
    """The best cover found online: the libretro scan, else the first search result that is a good
    cover shape. Returns (picture, where it came from) or (None, ''). Raises Offline when the
    internet cannot be reached. Stops when keep_going() turns False or the time is up."""
    end = time.monotonic() + seconds
    going = lambda: keep_going() and time.monotonic() < end  # noqa: E731
    im = libretro_cover(game_name, title, console, fetch or fetch_or_offline, going)
    if im is not None:
        return im, 'libretro box art'
    if not going():
        return None, ''
    s = suggestions or Suggestions(title, console)
    batch = s.next_ten()
    s.restart()  # the Change cover window starts from the first ten
    for full, small in batch[:6]:
        if not going():
            break
        im = best_picture(full, small, fetch or fetch_image)
        if im is not None and good_cover_shape(im):
            return im, 'image search'
    return None, ''
