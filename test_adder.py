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
        print(f'game adder: {checks} checks passed')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    main()
