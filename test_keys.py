"""Checks for the 2 Jan changes: new name, scroll bars, keys (Up/Down, R, P, N) and covers that come
with the games.  python test_keys.py"""
import importlib.util
import os
import shutil
import sys
import tempfile
import io
import zipfile

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import adder_core as core  # noqa: E402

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


def picture(path, colour=(200, 30, 30)):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    Image.new('RGB', (40, 40), colour).save(path)
    return path


tmp = tempfile.mkdtemp(prefix='keys_test_')
work = os.path.join(tmp, 'work')
os.makedirs(work)
try:
    # ---- covers that come with the games ----
    pc = os.path.join(tmp, 'pack')
    write(os.path.join(pc, 'Beside.gb'))
    beside = picture(os.path.join(pc, 'Beside.png'))
    write(os.path.join(pc, 'InImages.gb'))
    in_images = picture(os.path.join(pc, 'IMAGES', 'InImages.png'))
    write(os.path.join(pc, 'EsStyle.gb'))
    es = picture(os.path.join(pc, 'media', 'images', 'EsStyle-image.jpg'))
    write(os.path.join(pc, 'NoCover.gb'))
    # a zipped game whose cover sits in IMAGES under the zip's name (like the factory card's packs)
    with zipfile.ZipFile(os.path.join(pc, 'Zipped Game.zip'), 'w') as z:
        z.writestr('rom inside.gb', b'\x00zipped')
    zip_cover = picture(os.path.join(pc, 'IMAGES', 'Zipped Game.png'))
    # a zip with its own picture inside: that one wins over the one outside
    with zipfile.ZipFile(os.path.join(pc, 'Own.zip'), 'w') as z:
        z.writestr('Own.gb', b'\x00own')
        import io
        b = io.BytesIO(); Image.new('RGB', (40, 40), (0, 200, 0)).save(b, 'PNG'); z.writestr('Own.png', b.getvalue())
    picture(os.path.join(pc, 'Own.png'), (0, 0, 200))
    # a huge "picture" is not used
    write(os.path.join(pc, 'Huge.gb'))
    write(os.path.join(pc, 'IMAGES', 'Huge.png'), b'\x00' * (core.MAX_PICTURE + 1))

    games = {g.name: g for g in core.gather([pc], work)}
    ok(games['Beside.gb'].cover == beside and games['Beside.gb'].cover_from == 'pack', 'cover beside the game')
    ok(games['InImages.gb'].cover == in_images and games['InImages.gb'].cover_from == 'pack', 'cover in IMAGES')
    ok(games['EsStyle.gb'].cover == es, 'cover in media/images with -image ending')
    ok(games['NoCover.gb'].cover == '' and games['NoCover.gb'].cover_from == '', 'no cover: nothing made up')
    ok(games['rom inside.gb'].cover == zip_cover and games['rom inside.gb'].cover_from == 'pack',
       'zipped game uses the cover named after its zip')
    own = games['Own.gb']
    ok(own.cover.startswith(work) and Image.open(own.cover).getpixel((5, 5))[1] == 200,
       'a picture inside the zip wins over one outside')
    ok(games['Huge.gb'].cover == '', 'a picture over the size limit is not used')
    ok(not any(g.name.lower().endswith('.png') for g in games.values()), 'pictures are not listed as games')
    # picking single files (not the folder) still finds the IMAGES cover
    one = core.gather([os.path.join(pc, 'InImages.gb')], work)[0]
    ok(one.cover == in_images, 'single picked file finds its IMAGES cover')
    ok(core.make_cover(games['InImages.gb']).size[0] <= 250, 'the found cover is made card-sized')

    # ---- the review's cover cases ----
    rv = os.path.join(tmp, 'review')
    write(os.path.join(rv, 'Super Mario Bros. 3.nes'), b'NES\x1a' + b'\x00' * 40)
    picture(os.path.join(rv, 'Super Mario Bros.png'), (1, 1, 1))
    smb3 = picture(os.path.join(rv, 'images', 'Super Mario Bros. 3.png'), (3, 3, 3))
    write(os.path.join(rv, 'Dr. Mario.gb'))
    picture(os.path.join(rv, 'covers', 'Dr.png'))
    with zipfile.ZipFile(os.path.join(rv, 'Pack.zip'), 'w') as z:
        z.writestr('Alpha.gb', b'\x00a'); z.writestr('Beta.gb', b'\x00b')
    picture(os.path.join(rv, 'Pack.png'))
    alpha = picture(os.path.join(rv, 'images', 'Alpha.png'), (10, 10, 10))
    with zipfile.ZipFile(os.path.join(rv, 'Es.zip'), 'w') as z:
        z.writestr('Contra.gb', b'\x00c')
        b = io.BytesIO(); Image.new('RGB', (40, 40), (0, 0, 250)).save(b, 'PNG'); z.writestr('Contra-image.png', b.getvalue())
    write(os.path.join(rv, 'Bad.gb'))
    write(os.path.join(rv, 'IMAGES', 'Bad.png'), b'')
    write(os.path.join(rv, 'Broken.gb'))
    write(os.path.join(rv, 'IMAGES', 'Broken.png'), b'not a picture at all')
    got = {g.name: g for g in core.gather([rv], work)}
    ok(got['Super Mario Bros. 3.nes'].cover == smb3, 'SMB3 gets its own cover, not Super Mario Bros.png')
    ok(got['Dr. Mario.gb'].cover == '', 'Dr. Mario does not take covers/Dr.png')
    ok(got['Alpha.gb'].cover == alpha, 'a game in a many-game zip uses its own name')
    ok(got['Beta.gb'].cover == '', 'the zip name picture is not given to every game in a many-game zip')
    ok(got['Contra.gb'].cover != '', '-image name works inside a zip')
    ok(got['Bad.gb'].cover == '' and got['Broken.gb'].cover == '', 'empty or broken pictures are not covers')
    # screenshots (the factory packs' 320x240 title screens) are not covers; real box art is
    sh = os.path.join(tmp, 'shots')
    write(os.path.join(sh, 'Snap Only.gb'))
    os.makedirs(os.path.join(sh, 'IMAGES'), exist_ok=True)
    Image.new('RGB', (320, 240), (9, 9, 9)).save(os.path.join(sh, 'IMAGES', 'Snap Only.png'))
    write(os.path.join(sh, 'Both.gb'))
    Image.new('RGB', (320, 240)).save(os.path.join(sh, 'IMAGES', 'Both.png'))
    os.makedirs(os.path.join(sh, 'boxart'))
    box = os.path.join(sh, 'boxart', 'Both.png'); Image.new('RGB', (500, 700)).save(box)
    write(os.path.join(sh, 'Famicom Box.nes'), b'NES\x1a' + b'\x00' * 40)
    wide = os.path.join(sh, 'IMAGES', 'Famicom Box.png'); Image.new('RGB', (700, 500)).save(wide)
    write(os.path.join(sh, 'Small Snap.gb'))
    Image.new('RGB', (400, 300)).save(os.path.join(sh, 'IMAGES', 'Small Snap.png'))
    gs = {g.name: g for g in core.gather([sh], work)}
    ok(gs['Snap Only.gb'].cover == '' and gs['Snap Only.gb'].cover_from == '', 'a 320x240 screenshot is not used as a cover')
    ok(gs['Both.gb'].cover == box, 'real box art in boxart wins over a screenshot in IMAGES')
    ok(gs['Famicom Box.nes'].cover == wide, 'wide (Japanese) box art is still a cover')
    ok(gs['Small Snap.gb'].cover == '', 'a small 4:3 picture counts as a screenshot')
    ok(gs['Snap Only.gb'].came_with.endswith('Snap Only.png'), 'the screenshot is remembered as what it came with')
    ok(gs['Both.gb'].came_with == box, 'came with = the real box art when there is one')
    ok(gs['NoCover.gb' if 'NoCover.gb' in gs else 'Small Snap.gb'].came_with != '' , 'small screenshot remembered too')
    with zipfile.ZipFile(os.path.join(sh, 'Zsnap.zip'), 'w') as z:
        z.writestr('Zsnap.gb', b'\x00z')
        b2 = io.BytesIO(); Image.new('RGB', (320, 240)).save(b2, 'PNG'); z.writestr('Zsnap.png', b2.getvalue())
    zs = [g for g in core.gather([os.path.join(sh, 'Zsnap.zip')], work) if g.name == 'Zsnap.gb'][0]
    ok(zs.cover == '' and zs.came_with.startswith(work), 'a screenshot inside a zip is remembered, not used')
    import cover_search as cs
    shape = lambda w, h: cs.good_cover_shape(Image.new('RGB', (w, h)))  # noqa: E731
    ok(not shape(320, 240) and not shape(640, 480) and not shape(256, 224), 'online: screen-sized pictures are refused')
    ok(not shape(512, 448) and not shape(768, 720) and not shape(960, 720), 'online: screen grabs scaled up 2x-3x are refused')
    ok(shape(1000, 1400) and shape(800, 560), 'online: large box-art scans are kept')
    ok(shape(500, 700) and shape(700, 500) and shape(600, 600), 'online: portrait, square and wide box art are kept')

    # speed: 2000 games in one folder with a covers folder
    big = os.path.join(tmp, 'big')
    for i in range(2000):
        write(os.path.join(big, f'G{i:04}.gb'), b'\x00%d' % i)
    for i in range(0, 2000, 4):
        picture(os.path.join(big, 'IMAGES', f'G{i:04}.png'))
    import time
    t = time.time()
    bg = core.gather([big], work)
    took = time.time() - t
    ok(len(bg) == 2000 and sum(1 for g in bg if g.cover) == 500, 'all 2000 listed, 500 with covers')
    ok(took < 15, f'2000 games gathered in {took:.1f} s')
    print(f'  (2000 games with 500 covers gathered in {took:.1f} s)')

    # ---- the window ----
    spec = importlib.util.spec_from_file_location('ga', os.path.join(HERE, 'Game Adder.pyw'))
    ga = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ga)
    ga.App.find_card = lambda self: self.set_card('')   # no real card in the test
    app = ga.App()
    app.online.set(False)
    app.online_changed()
    app.update()
    ok(app.title().startswith('Console Game and Media Adder'), 'window title renamed')
    ok(str(app.tree.cget('yscrollcommand')) != '', 'games list is tied to a scroll bar')
    ok(str(app.media.tree.cget('yscrollcommand')) != '', 'media list is tied to a scroll bar')

    many = os.path.join(tmp, 'many')
    for i in range(150):
        write(os.path.join(many, f'Game {i:03}.gb'), b'\x00g%d' % i)
    app.add_paths([many])
    app.deiconify()
    app.update()
    ok(len(app.games) == 150, '150 games listed')
    first, last = app.scroll.get()
    ok(first == 0.0 and last < 0.5, f'scroll bar shows only part of a long list ({first:.2f}-{last:.2f})')

    def key(k, where=None):
        (where or app.go).focus_force()
        app.update()
        ev = type('E', (), {'keysym': k, 'state': 0})()
        out = app.on_key(ev)
        app.update()  # the list tells the window about a new pick a moment later
        return out

    # real key presses through Tk (bind_all + the list's own keys): one step each, never two
    app.tree.selection_set('0'); app.tree.focus('0'); app.tree.focus_set(); app.update()
    for _ in range(3):
        app.tree.event_generate('<KeyPress-Down>'); app.update()
    ok(app.selected() is app.games[3], 'real Down presses on the list move one line each')
    app.go.focus_set(); app.update()
    app.go.event_generate('<KeyPress-Down>'); app.update()
    ok(app.selected() is app.games[4], 'real Down press with a button focused moves one line')
    # after a rebuild that loses the list's line, Up/Down still work
    app.tree.focus_set(); app.update()
    app.tree.selection_remove(app.tree.selection()); app.tree.focus(''); app.update()
    app.tree.event_generate('<KeyPress-Down>'); app.update()
    ok(app.selected() is not None, 'Down still works when the list has the focus but no line')
    app.tree.selection_set(()); app.update()
    key('Down')
    ok(app.selected() is app.games[0], 'Down with nothing picked picks the first game')
    for _ in range(5):
        key('Down')
    ok(app.selected() is app.games[5], 'Down moves one line each time')
    key('Up')
    ok(app.selected() is app.games[4], 'Up moves back one line')
    ok(app.pos.cget('text') == '5 of 150', f'position shown ({app.pos.cget("text")})')
    for _ in range(120):
        key('Down')
    app.update()
    first, last = app.scroll.get()
    ok(app.selected() is app.games[124] and first > 0.5, 'a line far down is scrolled into view')
    key('Up', app.tree)  # the list has the focus: Tk moves it itself, the handler does not move it again
    ok(app.selected() is app.games[124], 'no double move when the list has the focus')

    # R removes and moves to the next line
    name = app.selected().name
    key('r')
    ok(len(app.games) == 149 and name not in [g.name for g in app.games], 'R removes the picked game')
    ok(app.selected() is app.games[124], 'after R the next game is picked, so R can be pressed again')
    key('R')
    ok(len(app.games) == 148, 'capital R works too')

    # N: name tile; P: picture (From PC when searching online is off)
    g = app.selected()
    key('n')
    ok(g.cover == '' and g.cover_from == 'tile', 'N sets the name tile')
    pic = picture(os.path.join(tmp, 'mine.png'))
    ga.filedialog.askopenfilename = lambda **kw: pic
    key('p')
    ok(g.cover == pic and g.cover_from == 'pc', 'P picks a picture from the PC when online is off')
    # the real Change cover window (its online search switched off for the test): keys stay away from the list
    ga.CoverPicker.load = lambda self: None
    app.online.set(True)
    key('p')
    ok(app.picker is not None and app.picker.winfo_exists(), 'P opens the Change cover window when online is on')
    n_before = len(app.games)
    app.tree.focus_set(); app.update()
    app.on_key(type('E', (), {'keysym': 'r', 'state': 0})())
    app.on_key(type('E', (), {'keysym': 'p', 'state': 0})())
    app.update()
    ok(len(app.games) == n_before, 'R does nothing while the Change cover window is open')
    ok(len([w for w in app.winfo_children() if isinstance(w, ga.CoverPicker)]) == 1, 'P does not open a second window')
    app.picker.close(); app.update()
    ok(app.picker is None, 'closing the window lets the keys work again')
    app.online.set(False)

    # keys are ignored while typing in a box, with Ctrl held, and while adding
    before = len(app.games)
    box = ga.ttk.Entry(app)
    box.pack()
    key('r', box)
    ok(len(app.games) == before, 'R while typing in a box does nothing')
    app.go.focus_force(); app.update()
    ok(app.on_key(type('E', (), {'keysym': 'r', 'state': 0x4})()) is None and len(app.games) == before,
       'Ctrl+R is left alone')
    app.busy = True
    key('r')
    ok(len(app.games) == before, 'R does nothing while adding to the card')
    app.busy = False

    # scrolling is not undone when the list is rebuilt (an online cover arriving does this)
    app.tree.selection_set('0'); app.update()
    app.tree.yview_moveto(0.6); app.update()
    app.refresh(keep=0); app.update()
    ok(abs(app.tree.yview()[0] - 0.6) < 0.05, f'view stays where it was after a rebuild ({app.tree.yview()[0]:.2f})')
    # two identical lines: R removes the picked one, the position is right
    app.games = []
    app.refresh()
    same = os.path.join(tmp, 'same')
    for n in ('A', 'B', 'C'):
        write(os.path.join(same, n + '.gb'), n.encode())
    app.add_paths([os.path.join(same, 'A.gb'), os.path.join(same, 'B.gb'), os.path.join(same, 'C.gb')])
    app.add_paths([os.path.join(same, 'A.gb')])
    app.tree.selection_set('3'); app.update()
    ok(app.pos.cget('text') == '4 of 4', f'position of an identical line ({app.pos.cget("text")})')
    fourth = app.games[3]
    key('r')
    ok(len(app.games) == 3 and all(x is not fourth for x in app.games) and app.games[1].name == 'B.gb',
       'R removes the picked line, not an equal one above it')
    # N does nothing on a red (skipped) line
    red = app.games[0]
    red.problem = 'picked twice'
    red.cover, red.cover_from = pic, 'pack'
    app.refresh(keep=0); app.update()
    key('n')
    ok(red.cover == pic and red.cover_from == 'pack', 'N does nothing on a red line')
    red.problem = ''

    # a game that came with a cover shows it, and keeps it when the console is changed
    app.add_paths([os.path.join(pc, 'InImages.gb')])
    g = app.games[-1]
    ok(app.tree.item(str(len(app.games) - 1), 'values')[1] == 'came with the game', 'list says the cover came with the game')
    app.tree.selection_set(str(len(app.games) - 1)); app.update()
    app.console_box.set('Game Boy Advance'); app.change_console()
    ok(g.cover == in_images, 'changing the console keeps the cover that came with the game')

    # going back to the picture it came with (button and key C)
    g.cover, g.cover_from = '', 'tile'
    app.refresh(keep=app.at(g)); app.update()
    ok(str(app.came_btn.cget('state')) == 'normal', 'Picture it came with is on after a change')
    key('c')
    ok(g.cover == in_images and g.cover_from == 'pack', 'C goes back to the picture it came with')
    ok(str(app.came_btn.cget('state')) == 'disabled', 'the button is off when that picture is already the cover')
    app.add_paths([os.path.join(sh, 'Snap Only.gb')])
    snap = app.games[-1]
    app.refresh(keep=len(app.games) - 1); app.update()
    ok(snap.cover == '' and str(app.came_btn.cget('state')) == 'normal', 'a screenshot-only game can still choose its screenshot')
    app.came_btn.invoke(); app.update()
    ok(snap.cover.endswith('Snap Only.png') and snap.cover_from == 'pack', 'the button uses the screenshot when asked')
    app.add_paths([os.path.join(pc, 'NoCover.gb')])
    app.refresh(keep=len(app.games) - 1); app.update()
    ok(str(app.came_btn.cget('state')) == 'disabled', 'no picture came with it: the button is off')
    key('c')
    ok(app.games[-1].cover == '', 'C does nothing when no picture came with it')
    ga.CoverPicker.load = lambda self: None
    app.refresh(keep=app.at(snap)); snap.cover, snap.cover_from = '', 'tile'; app.online.set(True)
    app.refresh(keep=app.at(snap)); app.update()
    key('p')
    btns = [w.cget('text') for w in app.picker.winfo_children()[-1].winfo_children()] if app.picker else []
    ok('Picture it came with' in btns, 'the Change cover window offers Picture it came with')
    app.picker.came_with(); app.update(); app.online.set(False)
    ok(snap.cover.endswith('Snap Only.png'), 'choosing it in the Change cover window works')

    # no cover found online: the picture it came with is used instead of the name tile
    for state in ('none', 'failed'):
        snap.cover, snap.cover_from, snap.search_seq = '', 'searching', 7
        app.results.put((snap, 7, None, '', None, state)); app._poll(); app.update()
        ok(snap.cover.endswith('Snap Only.png') and snap.cover_from == ('nonenet' if state == 'failed' else 'nonefound'),
           f'search gave nothing ({state}): uses the picture it came with')
    # ... and it is still searched again: internet back (after a failure) or another console
    app.online_on.set(); app.online.set(True)
    real_put = app.jobs.put; queued = []
    app.jobs.put = lambda job: queued.append(job)
    app.online_changed()
    ok(snap in [j[0] for j in queued] and snap.cover == '', 'internet back: a failed game is searched again')
    snap.cover, snap.cover_from = snap.came_with, 'nonefound'; queued.clear()
    app.refresh(keep=app.at(snap)); app.update()
    app.console_box.set('Game Boy Advance'); app.change_console()
    ok(snap in [j[0] for j in queued], 'another console: searched again')
    app.jobs.put = real_put; app.online.set(False); app.online_changed()
    nc = app.games[app.at(next(x for x in app.games if x.name.startswith('NoCover')))]
    nc.cover, nc.cover_from, nc.search_seq = '', 'searching', 3
    app.results.put((nc, 3, None, '', None, 'none')); app._poll(); app.update()
    ok(nc.cover == '' and nc.cover_from == 'none', 'nothing came with it either: name tile')

    # ---- Media tab: Up/Down and R ----
    app.book.select(1); app.update()
    m = app.media
    from media_core import Item
    m.items = [Item(kind='skip', source=os.path.join(tmp, f'm{i}.txt'), name=f'm{i}.txt', problem='test') for i in range(60)]
    m.refresh(); app.update()
    key('Down'); key('Down')
    ok(m.tree.selection() == ('1',), 'Down works in the Media list')
    ok(m.pos.cget('text') == '2 of 60', f'media position shown ({m.pos.cget("text")})')
    key('r')
    ok(len(m.items) == 59 and m.tree.selection() == ('1',), 'R removes in Media and picks the next line')
    n_games = len(app.games)
    key('n'); key('p')
    ok(len(app.games) == n_games, 'P and N do nothing on the Media tab')
    m.busy = True
    key('r')
    ok(len(m.items) == 59, 'R does nothing while media is being added')
    m.busy = False
    shutil.rmtree(app.work, ignore_errors=True)  # what quit_app would do
    app.destroy()
finally:
    shutil.rmtree(tmp, ignore_errors=True)
print(f'keys and covers: {checks} checks passed')
