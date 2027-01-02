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
    'vb': 'Nintendo_-_Virtual_Boy', 'psx': 'Sony_-_PlayStation', 'arcade': 'MAME', 'm2k': 'MAME', 'cps1': 'MAME', 'cps2': 'MAME', 'cps3': 'MAME',
    'neogeo': 'SNK_-_Neo_Geo', 'col': 'Coleco_-_ColecoVision', 'pokem': 'Nintendo_-_Pokemon_Mini',
}
REGIONS = ['', ' (World)', ' (USA)', ' (Europe)', ' (USA, Europe)', ' (Japan)']
SEARCH_NAME = {'gb': 'Game Boy', 'gba': 'Game Boy Advance', 'md': 'Mega Drive', 'sms': 'Master System',
               'snes': 'SNES', 'nes': 'NES', 'psx': 'PlayStation', 'arcade': 'arcade', 'm2k': 'arcade', 'cps1': 'arcade', 'cps2': 'arcade',
               'cps3': 'arcade', 'neogeo': 'Neo Geo', 'pico8': 'PICO-8', 'tic80': 'TIC-80'}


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


class Hit(tuple):
    """One search result: (picture address, preview address), plus .text: the words Bing shows with it
    (its title and the page it is on), used to judge whether it is box art."""
    def __new__(cls, full, small, text=''):
        hit = super().__new__(cls, (full, small))
        hit.text = text
        return hit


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
            words = ' '.join(str(meta.get(k, '')) for k in ('t', 'purl', 'desc') if isinstance(meta.get(k), str))
            found.append(Hit(full, small if small.startswith(('http://', 'https://')) else full, words + ' ' + full))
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
        new = [h for h in got if h[0] not in self.seen]
        if not new:
            if self.items:
                self.ended = True  # a real end of the results, not a failed first answer
            return False
        self.first += 35
        for h in new:
            self.seen.add(h[0])
            self.items.append(h if isinstance(h, Hit) else Hit(h[0], h[1]))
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


# ---- libretro's list of box-art names, fetched once per console (one quick request) ----
INDEX_RETRY = 600  # a failed list is asked again after 10 minutes (or at once with forget_failed_lists)
_INDEX, _INDEX_LOCK, _REPO_LOCKS = {}, threading.Lock(), {}
_REGION_RANK = ['world', 'usa', 'usa, europe', 'europe', 'usa, australia', 'japan, usa', 'japan']
_REGION_WORDS = ('world', 'usa', 'europe', 'japan', 'asia', 'korea', 'brazil', 'australia', 'germany', 'france',
                 'spain', 'italy', 'uk', 'canada', 'china', 'taiwan', 'hong kong', 'sweden', 'netherlands')
_SKIP_TAGS = ('beta', 'proto', 'demo', 'sample', 'pirate', 'hack', 'kiosk')


def parse_index(tree_json):
    """{plain title: [file names]} from GitHub's list, or None when it is cut short or empty. Links
    (mode 120000) are left out: the address of a link gives its target's name, not a picture."""
    data = json.loads(tree_json)
    if not isinstance(data, dict) or data.get('truncated'):
        return None
    names = {}
    for e in data.get('tree') or []:
        if not isinstance(e, dict) or e.get('mode') != '100644':
            continue
        path = str(e.get('path', ''))
        if path.lower().endswith('.png'):
            names.setdefault(_plain(path[:-4].split(' (')[0]), []).append(path[:-4])
    return names or None


def libretro_index(repo):
    """The list of box art in one libretro set (see parse_index), or None if it could not be had.
    Each console has its own lock, so a list being fetched never holds up another console's games."""
    with _INDEX_LOCK:
        lock = _REPO_LOCKS.setdefault(repo, threading.Lock())
    with lock:
        got = _INDEX.get(repo)
        if got is not None and (got[1] is not None or time.monotonic() - got[0] < INDEX_RETRY):
            return got[1]
        try:
            names = parse_index(_get(f'https://api.github.com/repos/libretro-thumbnails/{repo}'
                                     '/git/trees/master:Named_Boxarts', 16 * 1024 * 1024))
        except Exception:
            names = None
        _INDEX[repo] = (time.monotonic(), names)
        return names


def forget_failed_lists():
    """Ask again for lists that failed (the internet is back)."""
    with _INDEX_LOCK:
        for repo in [r for r, got in _INDEX.items() if got[1] is None]:
            del _INDEX[repo]


def _plain(text):
    return re.sub(r'[^a-z0-9]+', '', text.lower())


def _version_key(name):
    """Numbers compared as numbers: Rev 10 is newer than Rev 9, v1.10 newer than v1.9."""
    return [int(p) if p.isdigit() else p for p in re.split(r'(\d+)', name.lower())]


def _index_pick(names, game_name, title):
    """The best box-art name in the list for this game: its exact file name, else its title with the
    best region (World, USA, Europe ... Japan), never a beta, prototype, demo or bad dump."""
    stem = re.sub(r'[&*/:`<>?\\|"]', '_', game_name.rsplit('.', 1)[0]).strip()
    for key in {_plain(stem.split(' (')[0]), _plain(title)}:
        for n in names.get(key, []):
            if n.lower() == stem.lower():
                return n
    best = None
    for n in names.get(_plain(title), []):
        if '[' in n:
            continue  # [b] bad dump, [h] hack, [t] trainer ...
        tags = [t.lower() for t in re.findall(r'\(([^)]*)\)', n)]
        if any(t.startswith(_SKIP_TAGS) for t in tags):
            continue
        first = tags[0] if tags else 'world'
        if not any(w in first.split(', ') for w in _REGION_WORDS):
            continue  # "Tetris (Bulletproof)" is another game, not a region of "Tetris"
        rank = (_REGION_RANK.index(first) if first in _REGION_RANK else len(_REGION_RANK), len(tags))
        if best is None or rank < best[0] or (rank == best[0] and _version_key(n) > _version_key(best[1])):
            best = (rank, n)  # a tie: the newer version
    return best[1] if best else None


def libretro_cover(game_name, title, console, fetch=fetch_or_offline, keep_going=lambda: True, index=None):
    """The libretro box-art scan for this game. With libretro's list of names (one request per console)
    only the right picture is asked for; without it, the usual names are tried one by one.
    A connection failure raises Offline at once. index: the list source (default: the real list, used
    only with the real download, so tests with a made-up fetch never reach the internet)."""
    ext = '.' + game_name.rsplit('.', 1)[-1].lower()
    repo = LIBRETRO.get(ext) or LIBRETRO.get(console)
    if not repo or not keep_going():
        return None
    if index is None:
        index = libretro_index if fetch is fetch_or_offline else (lambda r: None)
    base = f'https://raw.githubusercontent.com/libretro-thumbnails/{repo}/master/Named_Boxarts/'
    names = index(repo)
    if names is not None:
        pick = _index_pick(names, game_name, title)
        return fetch(base + urllib.parse.quote(pick + '.png')) if pick and keep_going() else None
    for name in libretro_names(game_name, title):
        if not keep_going():
            return None
        im = fetch(base + urllib.parse.quote(name + '.png'))
        if im is not None:
            return im
    return None


def good_cover_shape(im):
    """Box art is roughly square or portrait (Japanese boxes up to 1.45 wide); skip banners, and skip
    screenshots: an exact console screen size, or a small TV-shaped picture, for the automatic pick."""
    from adder_core import is_screenshot  # noqa: PLC0415 - one rule for both places
    ratio = im.width / im.height
    return 0.5 <= ratio <= 1.45 and not is_screenshot(im.size)


# ---- judging search results ----
GOOD_WORDS = {'box', 'boxart', 'cover', 'front', 'scan', 'packaging'}
BAD_WORDS = {'screenshot', 'screenshots', 'screen', 'screens', 'gameplay', 'walkthrough', 'cartridge', 'cart', 'carts',
             'label', 'manual', 'instructions', 'review', 'ebay', 'lot', 'bundle', 'logo', 'wallpaper', 'fanart',
             'fan', 'custom', 'repro', 'reproduction', 'sprite', 'sprites', 'map', 'youtube', 'back', 'rear',
             'poster', 'shirt', 'sticker', 'console', 'controller', 'tier', 'meme', 'reddit', 'trailer', 'video',
             'prices', 'price', 'loose', 'cib', 'sale', 'buy', 'shop', 'store', 'used', 'nuevo', 'precintar',
             'aliexpress', 'amazon', 'ocdreproductions', 'reproductions', 'wtb', 'unboxing'}
# sites that keep clean box scans
GOOD_SITES = ('mobygames.com', 'thegamesdb.net', 'gamesdatabase.org', 'coverproject',
              'libretro', 'screenscraper', 'retroachievements.org', 'wikipedia.org', 'gamefaqs')
CONSOLE_WORDS = {'nes', 'snes', 'famicom', 'nintendo', 'genesis', 'mega', 'drive', 'megadrive', 'sega', 'gameboy',
                 'gba', 'gbc', 'boy', 'advance', 'color', 'turbografx', 'pc', 'engine', 'pce', 'master', 'system',
                 'gear', 'atari', 'neo', 'geo', 'pocket', 'wonderswan', 'lynx', 'pico', 'tic'}
MIN_SCORE = 3.0   # below this the name tile is better than a doubtful picture


def _words(text):
    return re.findall(r'[a-z0-9]+', text.lower())


def _title_words(title):
    words = [w for w in _words(title) if w not in ('the', 'of', 'and', 'a', 'an')]
    return words or _words(title)


def names_game(text, title):
    """At least half of the game's name is in the words around the picture."""
    want = _title_words(title)
    words = set(_words(text))
    return bool(want) and sum(1 for w in want if w in words) >= len(want) / 2


# words for each console, to notice a picture that is said to be for another one (a fan-made box, a port)
CONSOLE_NAMES = {
    'nes': {'nes', 'famicom'}, 'snes': {'snes', 'sfc', 'super nintendo', 'super famicom'},
    'gb': {'game boy', 'gameboy', 'dmg'}, 'gba': {'gba', 'game boy advance'}, 'md': {'genesis', 'mega drive', 'megadrive'},
    'sms': {'master system'}, 'gg': {'game gear'}, 'pce': {'pc engine', 'turbografx', 'pce'}, 'n64': {'n64', 'nintendo 64'},
    'psx': {'playstation', 'ps1', 'psx'}, 'switch': {'switch'}, 'pc': {'steam', 'windows'},
}


def other_console(text, console):
    """The words say the picture is for a different console (and not also for this one)."""
    low = ' ' + ' '.join(_words(text)) + ' '
    low = low.replace(' game boy advance ', ' gba ').replace(' game boy color ', ' game boy ')  # one name each
    mine = CONSOLE_NAMES.get(console, set())
    if any(f' {n} ' in low for n in mine):
        return False
    others = set().union(*(v for k, v in CONSOLE_NAMES.items() if k != console))
    return any(f' {n} ' in low for n in others if n not in mine)


def text_score(text, title):
    """How much the words around a picture say "this is this game's box art"."""
    words = set(_words(text))
    want = _title_words(title)
    if not want:
        return 0.0
    found = sum(1 for w in want if w in words) / len(want)
    score = 3.0 * found - (1.0 if found < 0.5 else 0.0)
    if words & GOOD_WORDS:
        score += 1.0
    score -= min(3.0, 1.5 * len((words & BAD_WORDS) - set(want)))
    if words & CONSOLE_WORDS:
        score += 0.5
    return score


def colour_score(im):
    """Box fronts are colourful; cartridge photos, box backs and products on white are mostly grey."""
    from PIL import ImageStat  # noqa: PLC0415
    small = im.convert('RGB')
    small.thumbnail((120, 120))
    sat = ImageStat.Stat(small.convert('HSV')).mean[1] / 255
    return 1.5 if sat >= 0.35 else 0.5 if sat >= 0.2 else -0.5 if sat >= 0.15 else -1.5


def site_score(text):
    return 1.0 if any(site in text.lower() for site in GOOD_SITES) else 0.0


def shape_score(im):
    """Box art: portrait (most), square-ish (Game Boy), or wide up to 1.45 (Japanese boxes)."""
    w, h = im.size
    r = w / h
    score = 2.0 if 0.6 <= r < 0.95 else 1.5 if 0.95 <= r <= 1.1 else 1.0 if 1.2 <= r <= 1.45 else 0.0
    side = max(w, h)
    return score + (1.0 if side >= 400 else -1.0 if side < 200 else 0.0)


def picture_key(im):
    """A tiny fingerprint: the same picture found on two sites gives nearly the same key."""
    small = im.convert('L').resize((16, 16), Image.BILINEAR)
    px = list(small.getdata())
    mean = sum(px) / len(px)
    return [p > mean for p in px]


def _alike(a, b):
    return sum(x != y for x, y in zip(a, b)) <= 40  # of 256


def judge(candidates, title, console=''):
    """[(picture, text)] -> (best picture, its score). Screenshots and banners are never picked; a picture
    that several results agree on scores higher."""
    scored = []
    keys = [picture_key(im) for im, _ in candidates]
    for i, (im, text) in enumerate(candidates):
        if not good_cover_shape(im) or not names_game(text, title):
            continue  # a screenshot, a banner, or a picture that is not said to be this game
        agree = sum(1 for j, k in enumerate(keys) if j != i and _alike(keys[i], k))
        score = (text_score(text, title) + shape_score(im) + colour_score(im) + site_score(text)
                 + min(2.0, float(agree)) - (2.0 if console and other_console(text, console) else 0.0))
        scored.append((score, -i, im))
    if not scored:
        return None, 0.0
    score, _, im = max(scored, key=lambda t: (t[0], t[1]))
    return im, score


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
    # look at the first ten results together and judge them, instead of taking the first that fits
    from concurrent.futures import ThreadPoolExecutor  # noqa: PLC0415
    get = fetch or fetch_image
    candidates = []
    pool = ThreadPoolExecutor(max_workers=10)
    try:
        futures = [(pool.submit(best_picture, h[0], h[1], get), getattr(h, 'text', '')) for h in batch[:10]]
        for future, text in futures:
            while going() and not future.done():  # wait in short steps, so unticking stops at once
                try:
                    future.result(timeout=0.25)
                except Exception:
                    pass
            if not going():
                break
            try:
                im = future.result(timeout=0)
            except Exception:
                im = None
            if im is not None:
                candidates.append((im, text))
    finally:
        pool.shutdown(wait=False, cancel_futures=True)  # a slow download no longer holds the game up
    if not going():  # stopped, or out of time: no half-judged picture
        return None, ''
    im, score = judge(candidates, title, console)
    if im is not None and score >= MIN_SCORE:
        return im, 'image search'
    return None, ''
