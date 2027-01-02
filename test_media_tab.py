"""Checks for the Media tab (the window): pretend cards in a temp folder, generated media, the real add path.
Run: python test_media_tab.py   (needs ffmpeg in ffmpeg\\; a window flashes briefly)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import importlib.util  # noqa: E402

from PIL import Image  # noqa: E402

spec = importlib.util.spec_from_file_location('ga', os.path.join(HERE, 'Game Adder.pyw'))
ga = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ga)
import adder_core  # noqa: E402
import media_core as mc  # noqa: E402
import media_tab  # noqa: E402

checks = 0


def ok(cond, what):
    global checks
    if not cond:
        print('FAILED:', what)
        sys.exit(1)
    checks += 1


FF = mc.find_ffmpeg()[0]
if not FF:
    print('ffmpeg missing: media tab not checked')
    sys.exit(0)
NW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
dialogs = []
quiet = [mock.patch.object(media_tab.messagebox, n, side_effect=(lambda *a, n=n: dialogs.append((n,) + a) or True))
         for n in ('askyesno', 'showinfo', 'showwarning', 'showerror')]
for q in quiet:
    q.start()

root = tempfile.mkdtemp(prefix='mediatab')
app = ga.App()
app.withdraw()
tab = app.media


def wait(cond, secs=300):
    end = time.time() + secs
    while not cond() and time.time() < end:
        app.update()
        time.sleep(0.03)
    ok(cond(), 'timed out waiting')


try:
    media, games, src = (os.path.join(root, n) for n in ('MEDIA', 'GAMES', 'src'))
    for d in (media, os.path.join(games, 'roms'), os.path.join(games, 'frogui'), os.path.join(src, 'Cool Show'),
              os.path.join(src, 'manga'), os.path.join(src, 'Album')):
        os.makedirs(d, exist_ok=True)
    for ep in (1, 2):
        v = os.path.join(src, 'Cool Show', f'[Grp] Cool Show - 0{ep} [1080p].mkv')
        subprocess.run([FF, '-y', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc=size=1280x720:rate=24:duration=4',
                        '-f', 'lavfi', '-i', 'sine=frequency=440:duration=4', '-c:v', 'libx264', '-c:a', 'aac',
                        '-shortest', v], check=True, creationflags=NW)
        with open(os.path.splitext(v)[0] + '.srt', 'w') as f:
            f.write(f'1\n00:00:01,000 --> 00:00:03,000\nHello episode {ep}\n')
    subprocess.run([FF, '-y', '-v', 'error', '-f', 'lavfi', '-i', 'sine=frequency=300:duration=2', '-metadata',
                    'title=Tone', '-metadata', 'artist=Tester', '-metadata', 'album=Test Album',
                    os.path.join(src, 'Album', 'tone.wma')], check=True, creationflags=NW)
    pages = []
    for i in range(3):
        im = Image.new('RGB', (1200, 800) if i == 1 else (600, 850), 'white')
        im.paste((40, 40, 40), (100, 100, 500, 700))
        pages.append(im)
    pages[0].save(os.path.join(src, 'manga', 'Test Manga Volume 2.pdf'), save_all=True, append_images=pages[1:])
    Image.new('RGB', (1920, 1080), (30, 90, 160)).save(os.path.join(src, 'sky.png'))

    # the list
    tab.card, tab.games_card = media, games
    tab.add_paths([src])
    wait(lambda: not tab.busy)
    kinds = sorted(i.kind for i in tab.items)
    ok(kinds == ['background', 'book', 'music', 'video', 'video'], f'sorted by type: {kinds}')
    eps = [i for i in tab.items if i.kind == 'video']
    ok([mc.destination(i) for i in eps] == ['Videos\\Cool Show\\Season 1\\S01E01 - Episode 01.mp4',
                                            'Videos\\Cool Show\\Season 1\\S01E02 - Episode 02.mp4'], 'episode names')
    ok(all(i.subs == -2 for i in eps), 'the .srt beside each episode is chosen')

    # several episodes at once: the series intro
    tab.tree.selection_set([str(tab.items.index(i)) for i in eps])
    app.update()
    tab.show_selected()
    tab.vars['intro_start'].set('0:10')
    tab.vars['intro_len'].set('20')
    ok(tab.series['Cool Show']['intro'] == (10, 20), 'intro typed as m:ss')

    # music: set language and genre in the side panel (typed, not from the list)
    song = next(i for i in tab.items if i.kind == 'music')
    ok((song.language, song.genre) == ('Other', 'Other'), f'unknown song: {song.language} {song.genre}')
    tab.tree.selection_set([str(tab.items.index(song))])
    app.update()
    tab.show_selected()
    tab.vars['language'].set('tamil')
    tab.vars['genre'].set('Kuthu')
    ok(mc.destination(song) == 'Music\\Tamil\\Kuthu\\Test Album\\tone.mp3', f'music path {mc.destination(song)}')

    # add everything
    tab.add_to_card()
    wait(lambda: not tab.busy, 600)
    ok(tab.items == [], 'all added and taken off the list')
    want = ['GAMES/frogui/wallpapers/sky.jpg', 'MEDIA/READ-ME-MEDIA-CARD.txt',
            'MEDIA/Books/Manga/Test Manga/book.json', 'MEDIA/Books/Manga/Test Manga/cover.jpg',
            'MEDIA/Books/Manga/Test Manga/Volume 02/0001.png', 'MEDIA/Books/Manga/Test Manga/Volume 02/0004.png',
            'MEDIA/Music/Tamil/Kuthu/Test Album/tone.mp3',
            'MEDIA/Videos/Cool Show/series.json', 'MEDIA/Videos/Cool Show/cover.jpg',
            'MEDIA/Videos/Cool Show/Season 1/S01E02 - Episode 02.mp4',
            'MEDIA/Videos/Cool Show/Season 1/S01E02 - Episode 02.jpg']
    for w in want:
        ok(os.path.isfile(os.path.join(root, *w.split('/'))), f'written: {w}')
    sj = json.load(open(os.path.join(media, 'Videos', 'Cool Show', 'series.json'), encoding='utf-8'))
    ok(sj['intro'] == {'start': 10, 'length': 20} and sj['kind'] == 'series', 'series.json intro')
    t = mc._tags(mc.probe(os.path.join(media, 'Music', 'Tamil', 'Kuthu', 'Test Album', 'tone.mp3'))['format'])
    ok(t.get('genre') == 'Kuthu' and t.get('language') == 'Tamil', f'song tags on the card {t}')
    ok(not any(n.endswith('.adding') for _, _, fs in os.walk(root) for n in fs), 'no temp files left')

    # adding again: everything is already there
    tab.add_paths([src])
    wait(lambda: not tab.busy)
    tab.refresh()
    ok({i.problem for i in tab.items} == {'already on the card'}, 'second time: already on the card')

    # typing in a box keeps the box (it is not rebuilt per key)
    tab.items = [i for i in tab.items if i.kind == 'book']
    tab.card = os.path.join(root, 'MEDIA2')
    os.makedirs(tab.card)
    tab.refresh(keep=set())
    tab.tree.selection_set(['0'])
    app.update()
    tab.show_selected()
    box = next(w for w in tab.side.winfo_children() if isinstance(w, ga.ttk.Entry))
    box.insert('end', ' X')
    app.update()
    ok(box.winfo_exists() and tab.items[0].title.endswith(' X'), 'typing keeps the box')

    # a book copy that fails half-way leaves nothing, and can be added again
    real, calls = adder_core.copy_checked, {'n': 0}

    def flaky(a, b):
        calls['n'] += 1
        if calls['n'] == 3:
            raise OSError('pretend card pulled out')
        return real(a, b)
    with mock.patch.object(adder_core, 'copy_checked', flaky):
        tab.add_to_card()
        wait(lambda: not tab.busy)
    left = [f for _, _, fs in os.walk(tab.card) for f in fs]
    ok(left == [] and os.listdir(tab.card) == [], f'failed book fully removed: {left}')
    tab.refresh()
    ok(tab.items and tab.items[0].problem == '', 'failed book can be added again')

    # a half-copied book (power cut) is named as such
    dest = media_tab.media_path(tab.card, tab.items[0])
    os.makedirs(dest)
    open(os.path.join(dest, '0002.png'), 'wb').close()
    tab.refresh()
    ok(tab.items[0].problem.startswith('half-copied'), 'half-copied book is named')
    shutil.rmtree(dest)

    # a lost drive does not hang the copy (parent walk stops at the drive root)
    letter = next(d for d in 'QWXYZ' if not os.path.exists(d + ':\\'))
    it = tab.items[0]
    with mock.patch.object(tab, 'stop') as st, mock.patch.object(adder_core, 'free_bytes', return_value=10 ** 12):
        st.is_set.return_value = False
        t0 = time.time()
        try:
            tab._add_one(it, {'media': letter + ':\\', 'games': ''}, tempfile.mkdtemp(dir=root), lambda f: None)
        except OSError:
            pass
        ok(time.time() - t0 < 60, 'lost drive: gives up instead of hanging')

    # Page Printer chapters: one series folder, one cover and book.json, counting up
    printer, card = os.path.join(root, 'printer'), os.path.join(root, 'MEDIA3')
    os.makedirs(printer)
    os.makedirs(card)

    def chapter(number, shade=200):
        path = os.path.join(printer, f'Skyline Runner - Chapter {number}.pdf')
        Image.new('RGB', (1200, 7000), (shade, 40, 40)).save(path, resolution=72)
        return path

    def add(*paths):
        tab.items = []
        tab.add_paths(list(paths))
        wait(lambda: not tab.busy)
        tab.add_to_card()
        wait(lambda: not tab.busy)

    tab.card = card
    series = os.path.join(card, 'Books', 'Manhwa', 'Skyline Runner')

    def info():
        with open(os.path.join(series, 'book.json'), encoding='utf-8') as f:
            return json.load(f)

    add(chapter(0), chapter('0.1'))
    ok(info() == {'title': 'Skyline Runner', 'author': '', 'kind': 'manhwa', 'direction': 'ltr', 'width': 480,
                  'chapters': 2, 'source': 'Page Printer'}, f'book.json {info()}')
    with open(os.path.join(series, 'cover.jpg'), 'rb') as f:
        cover = f.read()
    add(chapter(1, 90), chapter('12.5', 90))
    ok(info()['chapters'] == 4 and tab.items == [], f'four chapters {info()}')
    ok(sorted(os.listdir(series)) == ['Chapter 0000', 'Chapter 0000.1', 'Chapter 0001', 'Chapter 0012.5',
                                      'book.json', 'cover.jpg'], f'series folder {os.listdir(series)}')
    with open(os.path.join(series, 'cover.jpg'), 'rb') as f:
        ok(f.read() == cover, 'the first cover stays')
    ok(os.path.isfile(os.path.join(series, 'Chapter 0000', '0001.jpg'))
       and not os.path.exists(os.path.join(series, 'Chapter 0000', 'book.json')), 'pages only in a chapter')

    # the same chapter: already there, and picked twice before it is there
    tab.items = []
    again = os.path.join(root, 'again')
    os.makedirs(again)
    shutil.copy(chapter(1), again)
    tab.add_paths([chapter(1), os.path.join(again, 'Skyline Runner - Chapter 1.pdf'), chapter(2)])
    wait(lambda: not tab.busy)
    ok([i.problem for i in tab.items] == ['already on the card', 'already on the card', ''], 'on the card')
    tab.card = os.path.join(root, 'MEDIA4')
    os.makedirs(tab.card)
    tab.refresh()
    ok([i.problem for i in tab.items] == ['', 'picked twice', ''], f'{[i.problem for i in tab.items]}')

    # the side panel: chapter 0 shows as 0, and a typed number wins
    tab.items = []
    tab.add_paths([chapter(0)])
    wait(lambda: not tab.busy)
    tab.refresh(keep=set())
    tab.tree.selection_set(['0'])
    app.update()
    tab.show_selected()
    ok(tab.vars['chapter'].get() == '0', f"panel shows {tab.vars['chapter'].get()}")
    tab.vars['chapter'].set('7')
    ok(mc.destination(tab.items[0]).endswith('Chapter 0007'), mc.destination(tab.items[0]))
    tab.vars['chapter'].set('12.5')
    ok(mc.destination(tab.items[0]).endswith('Chapter 0012.5'), 'a part number can be typed')
    tab.vars['chapter'].set('12')
    ok(mc.destination(tab.items[0]).endswith('Chapter 0012'), 'and taken away again')
    tab.vars['chapter'].set('12.')
    ok(mc.destination(tab.items[0]).endswith('Chapter 0012'), 'half-typed: the last good number stays')
    tab.vars['chapter'].set('0')
    ok(mc.destination(tab.items[0]).endswith('Chapter 0000'), mc.destination(tab.items[0]))

    # a book.json made by something else is left alone
    os.makedirs(os.path.join(tab.card, 'Books', 'Manhwa', 'Skyline Runner'))
    foreign = os.path.join(tab.card, 'Books', 'Manhwa', 'Skyline Runner', 'book.json')
    with open(foreign, 'w') as f:
        f.write('{"mine": true}')
    tab.add_to_card()
    wait(lambda: not tab.busy)
    with open(foreign) as f:
        ok(f.read() == '{"mine": true}' and tab.items == [], 'foreign book.json kept')
    ok('something else' in str(dialogs[-1]), f'and said so: {dialogs[-1]}')
    tab.card = os.path.join(root, 'MEDIA2')

    # subtitles for several files: same language and name, not the same track number
    def vid(name, tracks):
        v = mc.Item(kind='video', source=os.path.join(root, name), name=name, series='S', episode=1,
                    duration=60, width=640, height=360)
        v.info = {'streams': [{'codec_type': 'video', 'codec_name': 'h264', 'width': 640, 'height': 360}] +
                  [{'codec_type': 'subtitle', 'codec_name': 'ass', 'tags': {'language': lang, 'title': title}}
                   for lang, title in tracks], 'format': {'duration': '60'}}
        return v
    a = vid('a.mkv', [('eng', 'Signs & Songs'), ('eng', 'Full Subtitles')])
    b = vid('b.mkv', [('eng', 'Full Subtitles'), ('eng', 'Signs & Songs')])
    c = vid('c.mkv', [('jpn', 'Karaoke')])
    tab.items = [a, b, c]
    tab.refresh(keep=set())
    tab.tree.selection_set(['0', '1', '2'])
    app.update()
    tab.show_selected()
    box = [w for w in tab.side.winfo_children() if isinstance(w, ga.ttk.Combobox)][0]
    full = next(n for n in box['values'] if 'Full' in n)
    tab.vars['subs'].set(full)
    ok((a.subs, b.subs, c.subs) == (1, 0, -1), f'subtitles matched by name: {(a.subs, b.subs, c.subs)}')
    # two tracks with the same name (or none): go by place
    a2 = vid('a2.mkv', [('eng', ''), ('eng', '')])
    b2 = vid('b2.mkv', [('eng', ''), ('eng', '')])
    tab.items = [a2, b2]
    tab.refresh(keep=set())
    tab.tree.selection_set(['0', '1'])
    app.update()
    tab.show_selected()
    box = [w for w in tab.side.winfo_children() if isinstance(w, ga.ttk.Combobox)][0]
    tab.vars['subs'].set(box['values'][2])
    ok((a2.subs, b2.subs) == (1, 1), f'same-name tracks by place: {(a2.subs, b2.subs)}')

    # a typo in the series name, fixed after the intro was set, keeps the intro
    tab.series.clear()
    s1 = vid('s1.mkv', [])
    s1.series = 'Show'
    tab.items = [s1]
    tab.series['Show'] = {'intro': None, 'complete': True, 'picture': ''}
    tab.refresh(keep=set())
    tab.tree.selection_set(['0'])
    app.update()
    tab.show_selected()
    tab.vars['series'].set('Narutoo')
    tab.vars['intro_start'].set('0:10')
    tab.vars['intro_len'].set('80')
    tab.vars['series'].set('Naruto')
    ok(s1.series == 'Naruto' and tab.series['Naruto']['intro'] == (10, 80), 'typo fix keeps the intro')

    # a video whose picture size cannot be read does not break the list
    z = vid('z.mkv', [])
    z.width = z.height = 0
    z.info['streams'][0].update(width=0, height=0)
    tab.items = [z, s1]
    tab.refresh(keep=set())
    ok(len(tab.tree.get_children()) == 2 and z.problem == 'the picture size cannot be read', 'zero-size video')
finally:
    app.destroy()
    for q in quiet:
        q.stop()
    shutil.rmtree(root, ignore_errors=True)

print(f'media tab: {checks} checks passed')
