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

    # libretro's list of names: only the right picture is asked for
    idx = {}
    for n in ['Tetris (World) (Rev 1)', 'Tetris (Japan) (En)', 'Tetris (Bulletproof) (Japan)', 'Tetris (Europe) (Beta)',
              'Deadeus (World) (v1.1.0)', 'Deadeus (World) (v1.3.8)', 'A_ B_ (USA)']:
        idx.setdefault(cs._plain(n.split(' (')[0]), []).append(n)
    ok(cs._index_pick(idx, 'Tetris.gb', 'Tetris') == 'Tetris (World) (Rev 1)', 'list: best region, not another game or a beta')
    ok(cs._index_pick(idx, 'Tetris (Japan) (En).gb', 'Tetris') == 'Tetris (Japan) (En)', 'list: the exact file name first')
    ok(cs._index_pick(idx, 'Deadeus.gb', 'Deadeus') == 'Deadeus (World) (v1.3.8)', 'list: the newest version')
    ok(cs._index_pick(idx, 'A: B.gb', 'A: B') == 'A_ B_ (USA)', 'list: odd characters')
    ok(cs._index_pick(idx, 'Nope.gb', 'Nope') is None, 'list: not there')
    asked.clear()
    im = cs.libretro_cover('Tetris.gb', 'Tetris', 'gb', lambda u: asked.append(u) or Image.new('RGBA', (200, 180)),
                           index=lambda r: idx)
    ok(im is not None and len(asked) == 1 and 'Tetris%20%28World%29%20%28Rev%201%29.png' in asked[0], 'list: one request')
    ok(cs._index_pick({'foo': ['Foo (USA) (Rev 9)', 'Foo (USA) (Rev 10)']}, 'Foo.gb', 'Foo') == 'Foo (USA) (Rev 10)',
       'list: Rev 10 is newer than Rev 9')
    ok(cs._index_pick({'foo': ['Foo (USA) [b]', 'Foo (USA)']}, 'Foo.gb', 'Foo') == 'Foo (USA)', 'list: no bad dumps')
    ok(cs._index_pick({'foo': ['Foo (World)', 'Foo (Japan)']}, 'foo (japan).gb', 'Foo') == 'Foo (Japan)',
       'list: exact file name in any case')
    import json as _json
    tree = {'truncated': False, 'tree': [{'path': 'Foo (World).png', 'mode': '120000'},
                                         {'path': 'Foo (USA).png', 'mode': '100644'}, {'path': 'x.txt', 'mode': '100644'}]}
    ok(cs.parse_index(_json.dumps(tree).encode()) == {'foo': ['Foo (USA)']}, 'list: links and other files left out')
    ok(cs.parse_index(_json.dumps(dict(tree, truncated=True)).encode()) is None, 'list: a cut-short list is not used')
    ok(cs.parse_index(b'{"tree": []}') is None, 'list: an empty list is not used')
    cs._INDEX['Fail_Set'] = (0, None); cs.forget_failed_lists()
    ok('Fail_Set' not in cs._INDEX, 'a failed list is asked again when the internet is back')
    asked.clear()
    ok(cs.libretro_cover('Nope.gb', 'Nope', 'gb', fetch_only, index=lambda r: idx) is None and asked == [],
       'list: nothing asked for a game that is not in it')

    shapes = {'http://img/0.png': (800, 200), 'http://img/1.png': (300, 300)}
    def fetch_web(url):
        if 'libretro' in url or 'raw.githubusercontent' in url:
            return None
        size = shapes.get(url)
        return Image.new('RGBA', size) if size else None
    def worded_page(q, first):  # the same results, with the words Bing shows next to them
        return [cs.Hit(f, t, 'X Game Boy box art') for f, t in fake_page(q, first)]
    sg = cs.Suggestions('X', 'gb', page=worded_page)
    im, src = cs.auto_cover('X.gb', 'X', 'gb', sg, fetch_web)
    ok(im is not None and im.size == (300, 300) and src == 'image search', 'skips a banner, takes the box shape')
    im, src = cs.auto_cover('X.gb', 'X', 'gb', cs.Suggestions('X', 'gb', page=fake_page), fetch_web)
    ok(im is None, 'a box-shaped picture with nothing saying it is this game is not used')

    # judging: the best of the first ten, not the first that fits
    def pic(w, h, seed):
        import random
        rnd = random.Random(seed)
        im = Image.new('RGB', (w, h))
        im.putdata([(rnd.randrange(256), rnd.randrange(256), rnd.randrange(256)) for _ in range(w * h)])
        return im
    box = pic(420, 600, 1)
    shot_text = 'Star Runner NES gameplay screenshot youtube'
    box_text = 'Star Runner (USA) NES box art front cover'
    cands = [(pic(300, 300, 2), shot_text), (pic(440, 620, 3), 'Star Runner cartridge label ebay lot'),
             (box, box_text)]
    best, score = cs.judge(cands, 'Star Runner')
    ok(best is box and score >= cs.MIN_SCORE, f'box art chosen over gameplay and cartridge pictures ({score:.1f})')
    best, score = cs.judge([(pic(420, 600, 4), 'Other Game SNES box art')], 'Star Runner')
    ok(score < cs.MIN_SCORE, f'another game\'s box art is not good enough ({score:.1f})')
    same = box.resize((300, 430))
    best, score = cs.judge([(pic(420, 600, 5), 'Star Runner'), (box, 'Star Runner'), (same, 'Star Runner')], 'Star Runner')
    ok(best is box, 'a picture that two results agree on wins')
    ok(cs.judge([(Image.new('RGB', (320, 240)), box_text)], 'Star Runner')[0] is None, 'a screenshot is never judged a cover')
    snes = pic(420, 600, 6)
    best, _ = cs.judge([(snes, 'Star Runner Super Nintendo box art'), (box, 'Star Runner box art')], 'Star Runner', 'nes')
    ok(best is box, 'a box said to be for another console loses')
    ok(not cs.other_console('Star Runner NES and SNES box', 'nes') and cs.other_console('Star Runner Genesis box', 'nes'),
       'other console: only when this console is not named too')
    ok(not cs.other_console('Deadeus Game Boy cover', 'gb') and cs.other_console('Deadeus Game Boy Advance cover', 'gb'),
       'Game Boy is not Game Boy Advance')
    ok(cs.text_score('Kaiju No 8 Game Boy Advance cover', 'Kaiju No. 8') > cs.text_score('Kaiju No 8 gameplay screenshot', 'Kaiju No. 8'),
       'words: cover beats gameplay screenshot')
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
    im, src = cs.auto_cover('Z.gb', 'Z', 'gb', cs.Suggestions('Z', 'gb', page=worded_page), fetch_web,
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
                           ('notes.txt', 'not a console game')):
            g = core.classify(write(os.path.join(pc, name)))
            ok(word in g.problem and not g.console, f'{name} refused')

        # PlayStation discs
        psdir = os.path.join(tmp, 'ps')
        for name in ('Pool.PBP', 'Racer.iso', 'Fighter.img', 'Quake.chd'):
            g = core.classify(write(os.path.join(psdir, name)))
            ok(g.console == 'psx' and not g.problem, f'{name} is a PlayStation game')
        ok(core.destination(card, g)[0].endswith(os.path.join('roms', 'ps1r', 'Quake.chd')), 'PlayStation goes to roms/ps1r')
        write(os.path.join(psdir, 'Crash (Track 1).bin')); write(os.path.join(psdir, 'Crash (Track 2).bin'))
        with open(os.path.join(psdir, 'Crash.cue'), 'w') as f:
            f.write('FILE "Crash (Track 1).bin" BINARY\n  TRACK 01 MODE2/2352\nFILE "Crash (Track 2).bin" BINARY\n')
        with open(os.path.join(psdir, 'Broken.cue'), 'w') as f:
            f.write('FILE "Gone.bin" BINARY\n')
        with open(os.path.join(psdir, 'Sneaky.cue'), 'w') as f:
            f.write('FILE "..\\secret.bin" BINARY\n')
        cue = core.classify(os.path.join(psdir, 'Crash.cue'))
        ok(cue.console == 'psx' and not cue.problem and len(cue.parts) == 2, 'a .cue brings its two tracks')
        ok('missing' in core.classify(os.path.join(psdir, 'Broken.cue')).problem, 'a .cue with a missing track is a red line')
        ok('not in the same folder' in core.classify(os.path.join(psdir, 'Sneaky.cue')).problem, 'a .cue cannot reach outside its folder')
        listed = core.gather([psdir], tmp)
        ok(not any(x.name.endswith('.bin') for x in listed), 'tracks of a .cue are not listed as games of their own')
        with open(os.path.join(psdir, 'Big.bin'), 'wb') as f:
            f.truncate(core.MAX_GAME + 1)
        ok(core.classify(os.path.join(psdir, 'Big.bin')).console == 'psx', 'a huge .bin is a PlayStation disc, not Mega Drive')
        os.remove(os.path.join(psdir, 'Big.bin'))
        card2 = tempfile.mkdtemp(); os.makedirs(os.path.join(card2, 'roms', 'ps1r')); os.makedirs(os.path.join(card2, 'frogui'))
        written, warn = core.add_game(card2, cue, tmp)
        got = sorted(os.listdir(os.path.join(card2, 'roms', 'ps1r')))
        ok(got == ['Crash (Track 1).bin', 'Crash (Track 2).bin', 'Crash.cue', 'Imgs'] and len(written) == 4,
           f'adding a .cue copies its tracks and a cover ({got})')
        ok(core.bytes_needed([cue]) > 2 * len(b'\x00game'), 'space needed counts the tracks')
        shutil.rmtree(card2, ignore_errors=True)

        # review of 2 Jan: PlayStation lists
        rv = os.path.join(tmp, 'psrev'); os.makedirs(rv)
        def put(name, data):
            with open(os.path.join(rv, name), 'wb') as f:
                f.write(data)
            return os.path.join(rv, name)
        put('e1.bin', b'\x00one'); put('e2.bin', b'\x00two')
        bom = core.classify(put('E.cue', b'\xef\xbb\xbfFILE "e1.bin" BINARY\r\nFILE "e2.bin" BINARY\r\n'))
        ok(not bom.problem and len(bom.parts) == 2, 'a .cue with the UTF-8 marker keeps its first track')
        put('Pok\xe9mon.bin', b'\x00p')
        old = core.classify(put('P.cue', b'FILE "Pok\xe9mon.bin" BINARY\n'))
        ok(not old.problem, 'a .cue in the older Windows encoding works')
        music = core.classify(put('album.m3u', b'song1.mp3\nsong2.mp3\n'))
        ok('not part of a game disc' in music.problem, 'a music playlist is not a PlayStation game')
        ok('not part of a game disc' in core.classify(put('D.cue', b'FILE "notes.txt" BINARY\n')).problem,
           'a .cue cannot bring other kinds of files')
        ok('names itself' in core.classify(put('Self.m3u', b'Self.m3u\n')).problem, 'a list naming itself is a red line')
        for i in (1, 2, 3):
            with open(os.path.join(rv, f'disc{i}.chd'), 'wb') as f:
                f.truncate(core.MAX_DISC // 2)
        multi = core.classify(put('Big.m3u', b'disc1.chd\ndisc2.chd\ndisc3.chd\n'))
        ok(not multi.problem, 'three discs together over 1 GB are fine when each disc is not')
        put('h1.bin', b'\x00h1'); put('h2.bin', b'\x00h2'); put('H.cue', b'FILE "h1.bin" BINARY\nFILE "h2.bin" BINARY\nFILE "h3.bin" BINARY\n')
        listed = {x.name: x for x in core.gather([rv], tmp)}
        ok('H.cue' in listed and listed['H.cue'].problem and 'h1.bin' not in listed and 'h2.bin' not in listed,
           'a broken .cue: its tracks are not offered as games')
        ok('e1.bin' not in listed and 'Self.m3u' in listed, 'tracks hidden; a list naming itself still shows (red)')
        for name in ('disc1.chd', 'disc2.chd', 'disc3.chd'):
            os.remove(os.path.join(rv, name))
        # two games with a track of the same name
        a1 = os.path.join(rv, 'A'); b1 = os.path.join(rv, 'B'); os.makedirs(a1); os.makedirs(b1)
        for d, data in ((a1, b'\x00AAAA'), (b1, b'\x00BBBB')):
            open(os.path.join(d, 'track01.bin'), 'wb').write(data)
            open(os.path.join(d, os.path.basename(d) + '.cue'), 'w').write('FILE "track01.bin" BINARY\n')
        ga_, gb_ = core.classify(os.path.join(a1, 'A.cue')), core.classify(os.path.join(b1, 'B.cue'))
        card3 = tempfile.mkdtemp(); os.makedirs(os.path.join(card3, 'roms', 'ps1r')); os.makedirs(os.path.join(card3, 'frogui'))
        core.check_against_card(card3, [ga_, gb_])
        ok(not ga_.problem and 'shares a track name' in gb_.problem, 'two picked discs with the same track name: the second is red')
        core.add_game(card3, ga_, tmp)
        gb_.problem = ''
        core.check_against_card(card3, [gb_])
        ok('different "track01.bin"' in gb_.problem, 'a different track already on the card: red line')
        try:
            gb_.problem = ''
            core.add_game(card3, gb_, tmp)
            ok(False, 'must refuse a different track')
        except OSError:
            ok(not os.path.exists(os.path.join(card3, 'roms', 'ps1r', 'B.cue')), 'refused: nothing of B written')
        # a failed add removes the tracks it copied
        c1 = os.path.join(rv, 'C'); os.makedirs(c1)
        open(os.path.join(c1, 'c1.bin'), 'wb').write(b'\x00c1'); open(os.path.join(c1, 'track01.bin'), 'wb').write(b'\x00CCCC')
        open(os.path.join(c1, 'C.cue'), 'w').write('FILE "c1.bin" BINARY\nFILE "track01.bin" BINARY\n')
        gc_ = core.classify(os.path.join(c1, 'C.cue'))
        try:
            core.add_game(card3, gc_, tmp)
            ok(False, 'must fail on the clashing track')
        except OSError:
            ok(not os.path.exists(os.path.join(card3, 'roms', 'ps1r', 'c1.bin')), 'a failed add leaves no half-copied tracks')
        os.remove(os.path.join(c1, 'c1.bin'))
        gc_.problem = ''
        core.recheck_sources([gc_])
        ok('no longer there' in gc_.problem, 'a deleted track is noticed before adding')
        shutil.rmtree(card3, ignore_errors=True)
        # zips: Mega Drive games next to a playlist are kept; a big zipped .bin is a disc
        zp = os.path.join(rv, 'mixed.zip')
        with zipfile.ZipFile(zp, 'w') as z:
            z.writestr('Sonic.bin', b'\x00s' * 100); z.writestr('Streets.bin', b'\x00t' * 100)
            z.writestr('soundtrack/ost.m3u', 'a.mp3\n')
        found, bad = core.unpack_zip(zp, tmp)
        ok(sorted(g.name for g in found) == ['Sonic.bin', 'Streets.bin'], 'a playlist in a zip does not hide its games')
        # arcade sets (MAME): the whole .zip is the game
        ar = os.path.join(rv, 'MAME'); os.makedirs(ar)
        with open(os.path.join(ar, 'FILELIST.CSV'), 'w', encoding='utf-8-sig') as f:
            f.write('sf2.zip,Street Fighter II(World 910522),x\nclone1.zip,Clone Game(Japan),y\n')
        def arc(name, files):
            with zipfile.ZipFile(os.path.join(ar, name), 'w') as z:
                for n in files:
                    z.writestr(n, b'\x00chip')
        arc('SF2.ZIP', ['sf2e.30g', 'sf2e.37g', 'sf2-5m.4a', 'b02_17.p8'])
        arc('clone1.zip', ['dk3cj.7e'])
        arc('lonebin.zip', ['prg7.bin'])
        from PIL import Image as _Im
        _Im.new('RGB', (300, 400), (10, 120, 200)).save(os.path.join(ar, 'SF2.png'))
        got = {x.name: x for x in core.gather([ar], tmp)}
        sf2 = got.get('sf2.zip')
        ok(sf2 is not None and sf2.console == 'arcade' and sf2.source.endswith('SF2.ZIP'), 'an arcade set is one game: the whole zip')
        ok(sf2 is not None and sf2.title == 'Street Fighter II' and sf2.cover, 'its full name from FILELIST.CSV, and its picture')
        ok(got.get('clone1.zip') is not None and got['clone1.zip'].console == 'arcade', 'a clone set with one chip is arcade')
        ok(got.get('lonebin.zip') is not None and got['lonebin.zip'].console == 'arcade', 'a lone .bin in a MAME folder is arcade')
        ok(not any(n.lower() == 'filelist.csv' for n in got), 'the pack\'s FILELIST.CSV is not listed')
        ok(core.destination(card, sf2)[0].endswith(os.path.join('roms', 'arcade', 'sf2.zip')), 'arcade goes to roms/arcade in small letters')
        ok(core.classify(write(os.path.join(rv, 'x.fba'))).problem.startswith('a game packed for the factory'), '.fba refused')
        # review of 2 Jan: console games with extras are never taken as arcade (outside a MAME folder)
        other = os.path.join(rv, 'downloads'); os.makedirs(other)
        cases = {'celeste.zip': ['Celeste.gb', 'Celeste.sym', 'Celeste.map'], 'tobu.zip': ['tobu.gb', 'LICENSE', 'AUTHORS'],
                 'tetris.zip': ['tetris.gb', 'tetris.sav', 'tetris.srm'], 'sonic.zip': ['Sonic.bin', 'Sonic.srm'],
                 'xeno.zip': ['xeno.bin', 'README'], 'game.zip': ['game.nes', 'Thumbs.db', '.DS_Store'],
                 'porklike.zip': ['porklike.p8', 'a.lua', 'b.lua'], 'win.zip': ['Celeste.exe', 'x.dll', 'data.pak'],
                 'games.zip': ['sf2.zip', 'kof97.zip', '1942.zip'], 'ff7.zip': ['ff7.mdf', 'ff7.mds'],
                 'doom.zip': ['doom.wad'], 'music.zip': ['a.mp3', 'b.mp3'], 'lone.zip': ['prg7.bin']}
        for name, files in cases.items():
            zinfos = []
            with zipfile.ZipFile(os.path.join(other, name), 'w') as z:
                for n in files:
                    z.writestr(n, b'\x00x')
            zinfos = zipfile.ZipFile(os.path.join(other, name)).infolist()
            ok(not core.is_arcade_zip(name, zinfos, other), f'{name} is not an arcade set')
        arc2 = os.path.join(other, 'sf2j.zip')
        with zipfile.ZipFile(arc2, 'w') as z:
            for n in ('sf2j.30g', 'sf2j.37g', 'sf2-5m.4a', 'sf2-7m.6a'):
                z.writestr(n, b'\x00c')
        ok(core.is_arcade_zip('sf2j.zip', zipfile.ZipFile(arc2).infolist(), other), 'a real set outside a MAME folder is still found')
        cps = os.path.join(rv, 'CPS2'); os.makedirs(cps)
        with zipfile.ZipFile(os.path.join(cps, 'ssf2.zip'), 'w') as z:
            z.writestr('ssfe.03', b'\x00c'); z.writestr('ssf.13m', b'\x00c')
        g2 = core.gather([cps], tmp)
        ok(len(g2) == 1 and g2[0].console == 'cps2', 'a set from a CPS2 folder goes to the CPS-2 folder')
        sub = os.path.join(rv, 'MAME', 'A'); os.makedirs(sub)
        with zipfile.ZipFile(os.path.join(sub, 'bins.zip'), 'w') as z:
            z.writestr('a1.bin', b'\x00c'); z.writestr('a2.bin', b'\x00c')
        ok(core.gather([sub], tmp)[0].console == 'arcade', 'a folder inside MAME counts as MAME')
        with open(os.path.join(ar, 'FILELIST.CSV'), 'w', encoding='utf-8') as f:
            f.write('"broken,row\nsf2.zip,Street Fighter II,x\n')
        ok(all(x.console == 'arcade' for x in core.gather([ar], tmp) if x.name.endswith('.zip')), 'a broken FILELIST does not turn sets red')
        zp2 = os.path.join(rv, 'cd.zip')
        with zipfile.ZipFile(zp2, 'w') as z:
            z.writestr('Game.cue', 'FILE "Game.bin" BINARY\n'); z.writestr('Game.bin', b'\x00g')
        found, bad = core.unpack_zip(zp2, tmp)
        ok(not found and len(bad) == 1 and 'unpack' in bad[0].problem, 'a .cue disc in a zip: one red line, no loose track')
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
        ok(by['arcade.zip'].problem, 'one chip outside a MAME folder, not in a FILELIST: not taken as an arcade set')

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
