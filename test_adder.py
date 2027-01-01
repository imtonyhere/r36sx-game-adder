"""Checks for the Game Adder logic, on a fake card in a temporary folder.  python test_adder.py"""
import os
import shutil
import sys
import tempfile
import zipfile

from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import adder_core as core  # noqa: E402

# Optional: a Fennel TIC-80 cart to translate, and the Lua cart it should become (byte for byte).
FENNEL_CART = os.environ.get('ADDER_TEST_FENNEL_CART', '')
GOOD_LUA_CART = os.environ.get('ADDER_TEST_LUA_CART', '')
checks = 0


def ok(cond, what):
    global checks
    checks += 1
    if not cond:
        raise AssertionError(what)


def write(path, data=b'\x00game'):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, 'wb').write(data)
    return path


def review_checks(tmp, card, work):
    """The problems the 25 Dec review found."""
    pc = os.path.join(tmp, 'pc2')
    os.makedirs(pc)
    # zip names that try to leave the work folder or hit a drive; same name twice in one zip
    z = os.path.join(pc, 'tricky.zip')
    with zipfile.ZipFile(z, 'w') as zf:
        zf.writestr('sub/E:Tuff.gb', b'\x00drive')
        zf.writestr('..\\..\\back.gb', b'\x00back')
        zf.writestr('a/Same.gb', b'\x00first')
        zf.writestr('b/Same.gb', b'\x00second')
        zf.writestr('README.md', b'# Read me\nThis is text.')
        zf.writestr('b/Same.PNG', b'not really a picture')
    before = set(os.listdir(tmp))
    games = core.gather([z], work)
    by = {}
    for g in games:
        by.setdefault(g.name, []).append(g)
    ok(set(os.listdir(tmp)) == before, 'nothing written outside the work folder')
    ok('characters' in by['E:Tuff.gb'][0].problem, 'drive name refused')
    ok(by['back.gb'][0].source.startswith(work), 'backslash path stays inside')
    same = by['Same.gb']
    ok(len(same) == 2 and open(same[0].source, 'rb').read() == b'\x00first'
       and open(same[1].source, 'rb').read() == b'\x00second', 'same name twice keeps both contents')
    ok(same[0].cover == '' or same[0].cover.lower().endswith('.png'), 'case-insensitive cover in zip')
    ok(by['README.md'][0].problem == 'a text document, not a game', 'README.md is not a game')
    core.check_against_card(card, games)
    ok(same[1].problem == 'picked twice', 'second Same.gb marked')
    # a broken zip is one red line, not a crash
    bad = write(os.path.join(pc, 'broken.zip'), b'PK\x03\x04nonsense')
    ok(core.gather([bad], work)[0].problem == 'this .zip could not be opened', 'broken zip')
    # documents with a game's file type
    ok(core.classify(write(os.path.join(pc, 'notes.md'), b'hello there')).problem == 'a text document, not a game',
       'text .md refused')
    ok(core.classify(write(os.path.join(pc, 'x.p8'), b'pico-8 cartridge')).console == 'pico8', '.p8 text cart ok')
    ok(core.classify(write(os.path.join(pc, 'demo.nx'), b'\x00nx')).console == 'lowresnx', '.nx')
    # a game already in another folder of its console (FC vs nes)
    os.makedirs(os.path.join(card, 'roms', 'FC'))
    write(os.path.join(card, 'roms', 'FC', 'Owlia.nes'), b'\x00')
    g = core.classify(write(os.path.join(pc, 'owlia.NES'), b'\x00'))
    g.name = 'Owlia.nes'
    core.check_against_card(card, [g])
    ok(g.problem == 'already on the card', 'found in the other NES folder')
    # a listed file that went away
    gone = core.classify(write(os.path.join(pc, 'gone.gb'), b'\x00'))
    os.remove(gone.source)
    core.recheck_sources([gone])
    ok(gone.problem == 'the file is no longer there', 'missing source')
    ok(core.bytes_needed([core.Game(source=gone.source, name='gone.gb', console='gb')]) == 0, 'size of a missing file')
    # a copy that does not match leaves nothing behind
    real = core.sha1
    calls = []
    core.sha1 = lambda p: calls.append(p) or ('a' if len(calls) % 2 else 'b')
    try:
        g = core.classify(write(os.path.join(pc, 'Bad Copy.gb'), b'\x00'))
        try:
            core.add_game(card, g, work)
            ok(False, 'mismatch must fail')
        except OSError:
            pass
    finally:
        core.sha1 = real
    folder = os.path.join(card, 'roms', 'gb')
    ok(not os.path.exists(os.path.join(folder, 'Bad Copy.gb')), 'no game after a bad copy')
    ok(not [f for f in os.listdir(folder) if '.adding' in f], 'no half copy left')
    # copy never replaces a file that appears meanwhile
    src = write(os.path.join(pc, 'race.gb'), b'\x00new')
    dst = write(os.path.join(folder, 'race.gb'), b'\x00old')
    try:
        core.copy_checked(src, dst)
        ok(False, 'must not replace')
    except OSError:
        ok(open(dst, 'rb').read() == b'\x00old', 'existing file untouched')
    # Fennel header: a blank line does not lose saveid
    hdr = core.lua_header(b';; title: X\n\n;; script: fennel\n;; input: keyboard\n;; saveid: XS\n(print 1)')
    ok(b'-- saveid: XS' in hdr and b'keyboard' not in hdr and b'-- script: lua' in hdr, 'header with blank line')


def cover_checks():
    """Online covers, with a pretend internet (no real network is used here)."""
    import io
    import cover_search as cs

    def png(w, h):
        b = io.BytesIO()
        Image.new('RGB', (w, h), (10, 120, 200)).save(b, 'PNG')
        return b.getvalue()
    ok(cs.load_image(png(200, 200)) is not None, 'a picture loads')
    ok(cs.load_image(png(40, 40)) is None, 'a tiny picture is refused')
    ok(cs.load_image(b'<html>not a picture</html>') is None, 'a web page is refused')
    for bad in ('file:///C:/Windows/win.ini', 'ftp://x/y.png', 'C:/secret.png'):
        try:
            cs._get(bad)
            ok(False, 'must refuse ' + bad)
        except ValueError:
            ok(True, 'only web addresses')
    ok(cs.query_for('Tobu Tobu Girl', 'gb') == 'Tobu Tobu Girl Game Boy box art', 'query')
    ok(cs.query_for('Celeste', 'pico8') == 'Celeste PICO-8 cover', 'homebrew query')

    pages = []
    def fake_page(q, first):  # 23 results, one repeated, then nothing
        pages.append(first)
        if first == 0:
            return [(f'http://img/{i}.png', f'http://t/{i}.png') for i in range(20)]
        if first == 35:
            return [('http://img/3.png', 'x'), ('http://img/20.png', 'a'), ('http://img/21.png', 'b'),
                    ('http://img/22.png', 'c')]
        return []
    sg = cs.Suggestions('X', 'gb', page=fake_page)
    a, b, c = sg.next_ten(), sg.next_ten(), sg.next_ten()
    ok(len(a) == 10 and len(b) == 10 and len(c) == 3, f'ten, ten, then the last {len(c)}')
    ok(len({f for f, _ in a + b + c}) == 23, 'no picture twice')
    ok(sg.next_ten()[0][0] == 'http://img/0.png', 'past the end: back to the first ten')
    ok(pages == [0, 35, 70], 'asks for more only when needed')

    names = cs.libretro_names('Tobu Tobu Girl.gb', 'Tobu Tobu Girl')
    ok(names[0] == 'Tobu Tobu Girl' and 'Tobu Tobu Girl (World)' in names, 'libretro names')
    ok(cs.libretro_names('A: B?.gb', 'A: B?')[0] == 'A_ B_', 'libretro name characters')
    asked = []
    def fetch_only(url):
        asked.append(url)
        return Image.new('RGBA', (200, 180)) if 'Game_Boy_Color' in url and 'World' in url else None
    im = cs.libretro_cover('Dangan.gbc', 'Dangan', 'gb', fetch_only)
    ok(im is not None and all('Game_Boy_Color' in u for u in asked), '.gbc looks in the Color set')
    ok(cs.libretro_cover('x.p8.png', 'x', 'pico8', fetch_only) is None, 'no libretro set for PICO-8')

    shapes = {'http://img/0.png': (800, 200), 'http://img/1.png': (300, 300)}
    def fetch_web(url):
        if 'libretro' in url or 'raw.githubusercontent' in url:
            return None
        size = shapes.get(url)
        return Image.new('RGBA', size) if size else None
    sg = cs.Suggestions('X', 'gb', page=fake_page)
    im, src = cs.auto_cover('X.gb', 'X', 'gb', sg, fetch_web)
    ok(im is not None and im.size == (300, 300) and src == 'image search', 'skips a banner, takes the box shape')
    ok(sg.next_ten()[0][0] == 'http://img/0.png', 'Change cover starts from the first ten')
    none, src = cs.auto_cover('X.gb', 'X', 'gb', cs.Suggestions('X', 'gb', page=lambda q, f: []), fetch_web)
    ok(none is None and src == '', 'nothing found')
    def offline(q, f):
        raise OSError('no internet')
    try:
        cs.auto_cover('X.gb', 'X', 'gb', cs.Suggestions('X', 'gb', page=offline), lambda u: None)
        ok(False, 'offline must raise for the window to catch')
    except OSError:
        ok(True, 'offline reaches the window as an error')

    # review of 1 Jan
    for bad in ('http://localhost/x.png', 'http://127.0.0.1/x.png', 'http://192.168.1.1/x.png',
                'http://10.0.0.5/x.png', 'http://[::1]/x.png', 'http://router.local/x.png'):
        try:
            cs.check_url(bad)
            ok(False, 'must refuse ' + bad)
        except ValueError:
            ok(True, 'home-network addresses refused')
    cs.check_url('https://th.bing.com/th?id=1')
    ok(cs.fast_preview('https://ts1.mm.bing.net/th?id=AB&pid=15.1') == 'https://th.bing.com/th?id=AB&pid=15.1',
       'previews from the quick server')
    page = (' m="{&quot;murl&quot;:&quot;https://a/1.png&quot;,&quot;turl&quot;:&quot;https://ts2.mm.bing.net/th?id=1&quot;}"'
            ' m="[1,2]" m="{&quot;murl&quot;:5}" m="not json"'
            ' m="{&quot;murl&quot;:&quot;file:///C:/x&quot;}" m="{&quot;murl&quot;:&quot;https://a/2.png&quot;,&quot;turl&quot;:7}"')
    ok(cs.parse_bing(page) == [('https://a/1.png', 'https://th.bing.com/th?id=1'),
                               ('https://a/2.png', 'https://a/2.png')], 'odd results skipped, good ones kept')
    eps = b'%!PS-Adobe-3.0 EPSF-3.0\n%%BoundingBox: 0 0 200 200\nshowpage\n'
    ok(cs.load_image(eps) is None, 'only plain picture formats are opened')
    big = cs.load_image(png(1200, 900))
    ok(big is not None and max(big.size) == cs.KEEP_SIDE, 'big pictures kept at a smaller size')
    answers = [[], [('http://img/a.png', 's')]]
    sg = cs.Suggestions('X', 'gb', page=lambda q, f: answers.pop(0) if answers else [])
    ok(sg.next_ten() == [] and not sg.ended, 'an empty first answer is not remembered')
    ok(sg.next_ten() == [('http://img/a.png', 's')], 'the next try asks again')
    def down(url):
        raise cs.Offline('no internet')
    try:
        cs.auto_cover('X.gb', 'X', 'gb', cs.Suggestions('X', 'gb', page=fake_page), down)
        ok(False, 'offline must raise')
    except cs.Offline:
        ok(True, 'no internet stops at the first try')
    asked.clear()
    cs.libretro_cover('Y.gb', 'Y', 'gb', fetch_only, keep_going=lambda: False)
    ok(asked == [], 'unticked: nothing more is asked')
    stop = iter([True, True, False])
    im, src = cs.auto_cover('Z.gb', 'Z', 'gb', cs.Suggestions('Z', 'gb', page=fake_page), fetch_web,
                            keep_going=lambda: next(stop, False))
    ok(im is None, 'a search that is stopped gives no cover')
    im, src = cs.auto_cover('Z.gb', 'Z', 'gb', cs.Suggestions('Z', 'gb', page=fake_page), fetch_web, seconds=0)
    ok(im is None, 'a search out of time gives no cover')


def main():
    tmp = tempfile.mkdtemp(prefix='adder_test_')
    try:
        card = os.path.join(tmp, 'card')
        for f in ('gb', 'nes', 'MD', 'gg', 'pico8', 'tic80'):
            os.makedirs(os.path.join(card, 'roms', f))
        os.makedirs(os.path.join(card, 'frogui'))
        write(os.path.join(card, 'roms', 'gb', 'Tuff.gb'))
        pc, work = os.path.join(tmp, 'pc'), os.path.join(tmp, 'work')
        os.makedirs(work)
        ok(core.is_card(card) and not core.is_card(pc), 'card detection')

        # file types
        ok(core.classify(write(os.path.join(pc, 'a.gbc'))).console == 'gb', '.gbc -> gb')
        ok(core.classify(write(os.path.join(pc, 'b.sms'))).console == 'sms', '.sms')
        ok(core.destination(card, core.classify(os.path.join(pc, 'b.sms')))[0].endswith(
            os.path.join('roms', 'gg', 'b.sms')), '.sms goes to the gg folder')
        p8 = core.classify(write(os.path.join(pc, 'Celeste.p8.png')))
        ok(p8.console == 'pico8' and p8.stem == 'Celeste.p8' and p8.title == 'Celeste', '.p8.png')
        nes = core.classify(write(os.path.join(pc, 'Alter Ego (v1.1) [!].nes')))
        ok(nes.title == 'Alter Ego', 'title drops (tags) and [tags]')
        ok(core.destination(card, nes)[0].endswith(os.path.join('roms', 'nes', 'Alter Ego (v1.1) [!].nes')),
           'file name kept as it is')
        amb = core.classify(write(os.path.join(pc, 'x.bin')))
        ok(amb.console == 'md' and amb.choices == ['md', 'a26'] and not amb.problem, '.bin asks')
        for name, word in (('setup.exe', 'Windows program'), ('fix.ips', 'patch'), ('big.7z', 'unpack'),
                           ('disc.iso', 'disc'), ('notes.txt', 'not a console game')):
            g = core.classify(write(os.path.join(pc, name)))
            ok(word in g.problem and not g.console, f'{name} refused')
        nofolder = core.classify(write(os.path.join(pc, 'x.pce')))
        ok(core.destination(card, nofolder)[0].endswith(os.path.join('roms', 'pce', 'x.pce')),
           'a console without a folder yet gets its standard folder')

        # gather: folder with a picture beside, zip with a cover inside, zip with nothing
        shutil.rmtree(pc)
        write(os.path.join(pc, 'Dangan.gb'))
        Image.new('RGB', (500, 300), (200, 30, 30)).save(os.path.join(pc, 'Dangan.png'))
        z = os.path.join(pc, 'pack.zip')
        Image.new('RGB', (100, 100), (0, 200, 0)).save(os.path.join(tmp, 'cov.png'))
        with zipfile.ZipFile(z, 'w') as zf:
            zf.writestr('sub/Old Towers.md', b'\x00md game')
            zf.write(os.path.join(tmp, 'cov.png'), 'sub/Old Towers.png')
            zf.writestr('readme.txt', b'hi')
            zf.writestr('../../evil.gb', b'\x00escape')
        with zipfile.ZipFile(os.path.join(pc, 'arcade.zip'), 'w') as zf:
            zf.writestr('rom.010', b'x')
        games = core.gather([pc], work)
        by = {g.name: g for g in games}
        ok(set(by) == {'Dangan.gb', 'Old Towers.md', 'evil.gb', 'arcade.zip'}, f'gathered {sorted(by)}')
        ok(by['Dangan.gb'].cover.endswith('Dangan.png'), 'picture beside the game is its cover')
        ok(by['Old Towers.md'].cover and by['Old Towers.md'].origin == 'pack.zip', 'cover inside the zip')
        ok(os.path.dirname(by['evil.gb'].source).startswith(work), 'zip paths cannot escape the work folder')
        ok('arcade' in by['arcade.zip'].problem, 'zip without a console game')

        # duplicates
        games.append(core.classify(write(os.path.join(tmp, 'other', 'Tuff.gb'))))
        games.append(core.classify(write(os.path.join(tmp, 'other2', 'Dangan.gb'))))
        core.check_against_card(card, games)
        ok(games[-2].problem == 'already on the card', 'already on the card')
        ok(games[-1].problem == 'picked twice' and not by['Dangan.gb'].problem, 'picked twice')

        # covers
        big = core.make_cover(by['Dangan.gb'])
        ok(big.size == (250, 150), f'cover shrunk to fit 250 px: {big.size}')
        small = core.make_cover(by['Old Towers.md'])
        ok(small.size == (100, 100), 'a small cover is not blown up')
        tile = core.make_cover(core.Game(source='', name='A Very Long Game Name That Wraps Around.gb', console='gb'))
        ok(tile.size == (250, 250), 'name tile')
        bad = core.Game(source='', name='x.gb', console='gb', cover=write(os.path.join(tmp, 'broken.png'), b'nope'))
        ok(core.make_cover(bad).size == (250, 250), 'unreadable picture falls back to the tile')

        # adding
        written, warning = core.add_game(card, by['Dangan.gb'], work)
        ok(warning == '', 'no warning')
        rom = os.path.join(card, 'roms', 'gb', 'Dangan.gb')
        cov = os.path.join(card, 'roms', 'gb', 'Imgs', 'Dangan.png')
        ok(written == [rom, cov] and open(rom, 'rb').read() == b'\x00game', 'game copied')
        ok(Image.open(cov).size == (250, 150), 'cover on the card')
        ok(not [f for f in os.listdir(os.path.dirname(rom)) if f.endswith('.adding')], 'no half copies left')
        try:
            core.add_game(card, by['Dangan.gb'], work)
            ok(False, 'second add must fail')
        except OSError:
            ok(True, 'never overwrites a game')
        write(os.path.join(card, 'roms', 'MD', 'Imgs', 'Old Towers.png'), b'\x00owner cover')
        written, warning = core.add_game(card, by['Old Towers.md'], work)
        ok(warning == 'kept the cover already on the card' and len(written) == 1, 'existing cover reported')
        ok(open(os.path.join(card, 'roms', 'MD', 'Imgs', 'Old Towers.png'), 'rb').read() == b'\x00owner cover',
           'never replaces a cover already there')

        # Fennel TIC-80 cart -> the same Lua cart that was checked on 25 Dec
        if FENNEL_CART and os.path.exists(FENNEL_CART) and core.find_fennel():
            src = shutil.copy(FENNEL_CART, os.path.join(tmp, 'amethyst_waters.tic'))
            g = core.classify(src)
            ok(g.console == 'tic80' and g.fennel, 'Fennel cart found')
            out = os.path.join(tmp, 'aw_lua.tic')
            core.fennel_to_lua(src, out)
            new = open(out, 'rb').read()
            code = core.tic_code(new)
            ok(b'-- script: lua' in code[:400] and b'-- saveid: AmethystWaters' in code[:400], 'Lua header keeps saveid')
            ok(b'input: keyboard' not in code[:400], 'no keyboard input line')
            ok(not core.is_fennel_cart(out), 'result is not Fennel')
            def others(d):
                res, i = [], 0
                while i + 4 <= len(d):
                    k, size = d[i] & 31, d[i + 1] | d[i + 2] << 8
                    if k != 5:
                        res.append(d[i:i + 4 + size])
                    i += 4 + size
                return res
            ok(others(new) == others(open(src, 'rb').read()), 'art, sound and music unchanged')
            if GOOD_LUA_CART and os.path.exists(GOOD_LUA_CART):
                ok(new == open(GOOD_LUA_CART, 'rb').read(), 'same bytes as the Lua cart checked on 25 Dec')
            lua = core.classify(GOOD_LUA_CART) if GOOD_LUA_CART and os.path.exists(GOOD_LUA_CART) else None
            ok(lua is None or not lua.fennel, 'a Lua cart is left alone')
        else:
            print('  (no Fennel cart or translator given: conversion not checked; see the README)')
        review_checks(tmp, card, work)
        cover_checks()
        print(f'game adder: {checks} checks passed')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    main()
