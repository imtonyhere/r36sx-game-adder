"""Checks for the Media Adder logic, in a temporary folder.  python test_media.py"""
import json
import os
import subprocess
import shutil
import struct
import sys
import tempfile
import threading
import zlib

from PIL import Image, ImageChops, ImageDraw, ImageStat

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import media_core as core  # noqa: E402

checks = 0


def ok(cond, what):
    global checks
    checks += 1
    if not cond:
        raise AssertionError(what)


def write(path, data=b'x'):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, 'wb').write(data)
    return path


def name_checks(tmp):
    cases = [
        ('Show.Name.S01E05.1080p.x265.mkv', (1, 5, '')),
        ('show s1e5.mp4', (1, 5, '')),
        ('Show 1x05 Pilot.avi', (1, 5, 'Pilot')),
        ('[SubsPlease] Show - 05 (1080p) [ABCD1234].mkv', (None, 5, '')),
        ('[Grp] Show - 05v2 [720p].mkv', (None, 5, '')),
        ('Show Episode 5.mp4', (None, 5, '')),
        ('Show Ep 05.mkv', (None, 5, '')),
        ('Show_E05_HEVC_10bit.mkv', (None, 5, '')),
        ('[Grp] Show [05] [1080p].mkv', (None, 5, '')),
        ('Show 05 [1080p].mkv', (None, 5, '')),
        ('Attack on Titan S2 - 07.mkv', (2, 7, '')),
        ('Show - S02E10 - The Last Day [WEB-DL 1080p AAC2.0].mkv', (2, 10, 'The Last Day')),
        ('Episode 1 _ The Advanced Player of the Tutorial Tower.pdf',
         (None, 1, 'The Advanced Player of the Tutorial Tower')),
        ('One Piece - 1071.mkv', (None, 1071, '')),
        ('The Matrix (1999).mkv', (None, None, '')),
        ('Blade Runner 2049.mkv', (None, None, '')),
        ('Dune - 2021.mkv', (None, None, '')),
        ('Clip 1920x1080.mp4', (None, None, '')),
        ('Film.2019.2160p.BluRay.DDP5.1.H.264.mkv', (None, None, '')),
        ('Apollo 13.mkv', (None, None, '')),
        ('Toy Story 3.mp4', (None, None, '')),
        ('Apollo 13 (1995) [1080p] [YTS.MX].mp4', (None, None, '')),
        ('Sidney Lumet - 12 Angry Men (1957).mkv', (None, None, '')),
        ('Naruto 09.mkv', (None, None, '')),
        ('Naruto 10.mkv', (None, None, '')),
        ('Naruto 9 [720p].mkv', (None, 9, '')),
        ('Naruto 10 [720p].mkv', (None, 10, '')),
        ('Show - 05 - The Title.mkv', (None, 5, 'The Title')),
        ('Chapter 12.pdf', (None, 12, '')),
        ('Naruto - 001 Enter Naruto Uzumaki.mkv', (None, 1, 'Enter Naruto Uzumaki')),
        ('Show - 05 The Title.mkv', (None, 5, 'The Title')),
        ('[Grp] Show - 24 END [1080p].mkv', (None, 24, '')),
        ('[Grp] Show - 12 FINAL (1080p).mkv', (None, 12, '')),
        ('Show (2019) - 05.mkv', (None, 5, '')),
        ('Tower 12.5.pdf', (None, 12, '12.5')),
        ('Chapter 12.5.pdf', (None, 12, '12.5')),
        ('Chapter.12.5.pdf', (None, 12, '12.5')),
        ('Ch. 12.5.pdf', (None, 12, '12.5')),
        ('Ch. 5.pdf', (None, 5, '')),
        ('Ch 5', (None, 5, '')),
        ('John Wick Chapter 4.mkv', (None, None, '')),
    ]
    for name, want in cases:
        got = core.parse_episode(name)
        ok(got == want, f'parse_episode({name}) = {got}, not {want}')
    j = os.path.join
    ok(core.guess_series(j(tmp, 'x', '[G] My Show - 05 [1080p].mkv')) == 'My Show', 'series from the file')
    ok(core.guess_series(j(tmp, 'My Show', 'Season 2', 'Episode 3.mkv')) == 'My Show', 'series from above Season')
    ok(core.guess_series(j(tmp, 'Other Show', 'S01E02.mkv')) == 'Other Show', 'series from the folder')
    ok(core.guess_series(j(tmp, 'x', 'Frieren Season 2 - 05.mkv')) == 'Frieren', 'Season left out of the name')
    ok(core.clean_title('Death Note Volume 1 - PDF Room_text') == 'Death Note Vol 1', 'Death Note')
    ok(core.clean_title('Berserk_Vol.3_scan') == 'Berserk Vol 3', 'Vol. 3')
    ok(core.clean_title('My_Great.Book [retail] (2019)') == 'My Great Book', 'underscores and brackets')
    ok(core.clean_title('Dune - z-lib.org') == 'Dune', 'junk suffix')
    ok(core.clean_title('Dune - Messiah') == 'Dune - Messiah', 'a real subtitle stays')
    for folder, kind in (('manga', 'manga'), ('ManWah', 'manhwa'), ('Webtoons', 'manhwa'), ('books', 'book')):
        ok(core.guess_book_kind(j(tmp, folder, 'tower', 'a.pdf')) == kind, f'kind of {folder}')
    ok(core.safe_name('a<b>:"c/\\d|?*\x01. ') == 'a b c d', 'safe_name removes')
    ok(core.safe_name(' .. ') == 'Untitled' and core.safe_name('') == 'Untitled', 'never empty')
    ok(len(core.safe_name('x' * 300)) == 120, 'capped')
    ok(core.safe_name('CON') == '_CON', 'reserved name')
    ok(core.safe_name('பொன்னியின் செல்வன்') == 'பொன்னியின் செல்வன்', 'Tamil kept')


def plan_checks(tmp):
    for args, sar, want in (((1920, 1080), 1, (640, 360)), ((1440, 1080), 1, (640, 480)),
                            ((320, 240), 1, (320, 240)), ((1920, 800), 1, (640, 266)),
                            ((720, 480), 32 / 27, (640, 360))):
        ok(core.fit_size(*args, sar=sar) == want, f'fit_size{args} {core.fit_size(*args, sar=sar)}')
    j = os.path.join
    item = lambda kind, name, **kw: core.Item(kind, j(tmp, 'src', name), name, **kw)
    for it, want in (
            (item('video', 'a.mkv', series='Show: X', season=2, episode=5), j('Videos', 'Show X', 'Season 2', 'S02E05 - Episode 05.mp4')),
            (item('video', 'a.mkv', series='S', episode=1, ep_title='Why?'), j('Videos', 'S', 'Season 1', 'S01E01 - Why.mp4')),
            (item('video', 'Film.mkv'), j('Videos', 'Movies', 'Film.mp4')),
            (item('book', 'a.pdf', title='T'), j('Books', 'Books', 'T')),
            (item('book', 'a.pdf', title='T Vol 1', book_kind='manga', info={'volume': 1}), j('Books', 'Manga', 'T', 'Volume 01')),
            (item('book', 'a.pdf', title='T', book_kind='manga', chapter='7', episode=7), j('Books', 'Manga', 'T', 'Chapter 0007')),
            (item('book', 'a.pdf', title='T', book_kind='manga'), j('Books', 'Manga', 'T', 'Volume 01')),
            (item('book', 'Episode 9.pdf', title='T', book_kind='manhwa', episode=3), j('Books', 'Manhwa', 'T', 'Chapter 0003')),
            (item('book', 'a.pdf', title='T', book_kind='manhwa'), j('Books', 'Manhwa', 'T', 'Chapter 0001')),
            (item('text', 'a.epub', title='T'), j('Books', 'T.epub')),
            (item('music', 'song.wma', album_dir='A/B', convert=True), j('Music', 'Other', 'Other', 'A B', 'song.mp3')),
            (item('music', 'song.flac', album_dir='A'), j('Music', 'Other', 'Other', 'A', 'song.flac')),
            (item('background', 'pic.png'), j('frogui', 'wallpapers', 'pic.jpg'))):
        ok(core.destination(it) == want, f'destination {core.destination(it)} != {want}')
    ok(core.estimate_bytes(item('video', 'a.mkv', duration=100)) == int(100 * 564000 / 8 * 1.03), 'video size')
    ok(core.estimate_bytes(item('music', 'a.wma', duration=10, convert=True)) == 240000, 'mp3 size')
    ok(core.estimate_bytes(item('book', 'a.pdf', pages=10, book_kind='manga')) == 10 * 110 * 1024, 'manga size')
    ok(core.estimate_bytes(item('background', 'a.png')) == 150 * 1024, 'background size')
    real = write(j(tmp, 'src', 'k.mp3'), b'12345')
    ok(core.estimate_bytes(core.Item('music', real, 'k.mp3')) == 5, 'kept music size')
    s = core.series_json('T', language='Japanese', subtitles='English', intro={'start': 0, 'length': 90})
    ok(s == {'title': 'T', 'kind': 'series', 'complete': True, 'language': 'Japanese', 'subtitles': 'English',
             'intro': {'start': 0, 'length': 90}, 'cover': 'cover.jpg'}, f'series_json {s}')
    ok('intro' not in core.series_json('T'), 'no intro')
    b = core.book_json('T', 'A', 'manga', 'rtl', 3, j(tmp, 'x.pdf'))
    ok(b == {'title': 'T', 'author': 'A', 'kind': 'manga', 'direction': 'rtl', 'width': 480,
             'chapters': 3, 'source': 'x.pdf'}, f'book_json {b}')
    chap = lambda title, a, z: {'start_time': a, 'end_time': z, 'tags': {'title': title}}
    ok(core.intro_from_chapters([chap('Recap', '0', '20'), chap('OP', '20.0', '110.0')]) == {'start': 20, 'length': 90}, 'OP')
    ok(core.intro_from_chapters([chap('Opening', '0', '90')]) == {'start': 0, 'length': 90}, 'Opening')
    ok(core.intro_from_chapters([chap('Operation', '0', '90'), chap('Introduction', '0', '9')]) is None, 'whole words')
    info = {'streams': [{'codec_type': 'subtitle', 'codec_name': 'ass', 'tags': {'language': 'fre'}},
                        {'codec_type': 'subtitle', 'codec_name': 'ass', 'tags': {'language': 'eng', 'title': 'Signs'}},
                        {'codec_type': 'subtitle', 'codec_name': 'ass', 'tags': {'language': 'eng'}},
                        {'codec_type': 'audio', 'tags': {'language': 'jpn'}}]}
    ok(core.pick_subs(info) == 2, 'full English track')
    ok(core.pick_subs(info, 'tam') == 0 and core.pick_subs({}) == -1, 'first, or none')
    ok(core.audio_language(info) == 'Japanese', 'audio language')
    ok(core.language_name('eng') == 'English' and core.language_name('xx') == 'xx', 'language name')
    folder = j(tmp, 'walk')
    for n in ('b.mkv', 'b.srt', 'a.exe', '.hidden.mp4'):
        write(j(folder, n))
    write(j(folder, 'al', 's.mp3'))
    write(j(folder, 'al', 'cover.jpg'))
    got = [i.name for i in core.gather([folder])]
    ok(got == ['a.exe', 's.mp3', 'b.mkv'], f'gather {got}')
    ok(all(i.problem for i in core.gather([folder, j(tmp, 'nothing.pdf')])), 'broken files become problems')
    ok(core.classify(j(folder, 'a.exe')).kind == 'skip', 'skip')


def names_on_disk_checks(tmp):
    j = os.path.join
    for name, episode in (('Chapter 12.pdf', 12), ('Ch. 5.pdf', 5), ('Ch 5.pdf', 5), ('Tower 12.pdf', 12),
                          ('12.pdf', 12)):
        it = core.classify(pdf(j(tmp, 'manhwa', 'Tower', name), [page(400, 600)]))
        ok((it.title, it.episode) == ('Tower', episode), f'{name}: {it.title} {it.episode}')
        ok(core.destination(it) == j('Books', 'Manhwa', 'Tower', f'Chapter {episode:04d}'), core.destination(it))
    for n in (9, 10):
        write(j(tmp, 'set', f'Naruto {n:02d}.mkv'))
    for n in (2, 3):
        write(j(tmp, 'films', f'Toy Story {n}.mp4'))
    ok(core._numbered_set(j(tmp, 'set', 'Naruto 09.mkv')) == ('Naruto', 9), 'padded set')
    ok(core._numbered_set(j(tmp, 'set', 'Naruto 10.mkv')) == ('Naruto', 10), 'padded set, two digits')
    ok(core._numbered_set(j(tmp, 'films', 'Toy Story 3.mp4')) is None, 'film set')

    for name in ('Tower 12.5.pdf', 'Chapter 12.5.pdf'):
        it = core.classify(pdf(j(tmp, 'manhwa', 'Tower', name), [page(400, 600)]))
        ok((it.title, it.episode, it.ep_title) == ('Tower', 12, '12.5'), f'{name}: {it.title} {it.episode} {it.ep_title}')
        ok(core.destination(it) == j('Books', 'Manhwa', 'Tower', 'Chapter 0012.5'), core.destination(it))
    it.chapter, it.episode = '13', 13  # typed in the side panel's Chapter number box
    ok(core.destination(it) == j('Books', 'Manhwa', 'Tower', 'Chapter 0013'), 'edited number wins')

    real = core.probe
    core.probe = lambda p: {'streams': [{'codec_type': 'video'}], 'format': {}}
    try:
        def series_of(folder, *names):
            for n in names:
                write(j(tmp, folder, n))
            it = core.classify(j(tmp, folder, names[0]))
            return it.series, it.episode

        got = series_of('lone', 'Apollo 13 [1080p].mkv')
        ok(got == ('', 0), f'lone tagged number is a film {got}')
        got = series_of('lone2', 'Apollo 13 [1080p].mkv', 'Toy Story 3 [1080p].mkv')
        ok(got == ('', 0), f'different names are not a set {got}')
        got = series_of('pair', 'Show 12 [1080p].mkv', 'Show 13 [720p].mkv')
        ok(got == ('Show', 12), f'tagged pair {got}')
        got = series_of('naruto', 'Naruto - 001 Enter Naruto Uzumaki.mkv')
        ok(got == ('Naruto', 1), f'dash episode {got}')
        got = series_of('film', 'Sidney Lumet - 12 Angry Men (1957).mkv')
        ok(got == ('', 0), f'film {got}')
    finally:
        core.probe = real

    tall = core.classify(pdf(j(tmp, 'manhwa', 'Long', 'a.pdf'), [page(400, 12000)]))
    ok(tall.info['strip_pieces'] == 12 and core.estimate_bytes(tall) == 12 * 200 * 1024, f'tall estimate {tall.info}')

    folder = j(tmp, 'scan')
    for n in ('film.mkv', 'film.en.srt', 'poster.JPG', 'Fanart.png', 'logo.webp', 'README.txt', 'info.txt',
              'release.nfo.txt', 'History of India.txt', 'holiday.jpg'):
        write(j(folder, n))
    got = sorted(os.path.basename(p) for p in core._walk(folder))
    ok(got == ['History of India.txt', 'film.mkv', 'holiday.jpg'], f'scan {got}')
    write(j(tmp, 'plain', 'logo.png'))
    ok(len(list(core._walk(j(tmp, 'plain')))) == 1, 'art names are kept when there is no video or song')


def subtitle_name_checks(tmp):
    j = os.path.join
    video = write(j(tmp, 'lang', 'x.mkv'))
    for name, want in (('x.en.srt', 'English'), ('x.eng.ass', 'English'), ('x.ta.srt', 'Tamil'), ('x.srt', ''),
                       ('x.forced.srt', '')):
        it = core.Item('video', video, 'x.mkv', subs=-2, subs_file=j(tmp, 'lang', name))
        ok(core.subs_language(it) == want, f'{name}: {core.subs_language(it)}')
    write(j(tmp, 'lang', 'x.fr.srt'))
    write(j(tmp, 'lang', 'x.en.srt'))
    ok(core._external_subs(video).endswith('x.en.srt'), 'English file found first')
    it = core.Item('video', video, 'x.mkv', subs=0,
                   info={'streams': [{'codec_type': 'subtitle', 'tags': {'language': 'jpn'}}]})
    ok(core.subs_language(it) == 'Japanese', 'embedded track language')
    it.subs = -1
    ok(core.subs_language(it) == '', 'no subtitles')


def plan_video_checks(tmp):
    j = os.path.join
    folder = j(tmp, 'plan')
    os.makedirs(folder)

    def source(name, size='640x360', codec=('-c:v', 'libx264', '-profile:v', 'main', '-level', '3.0', '-b:v', '300k'),
               sound=('-c:a', 'aac', '-b:a', '64k'), noise=False):
        path = j(folder, name)
        ff('-f', 'lavfi', '-i', f'testsrc=size={size}:rate=24:duration=4', '-f', 'lavfi', '-i',
           'sine=frequency=440:duration=4', *(('-vf', 'noise=alls=40:allf=t') if noise else ()),
           '-pix_fmt', 'yuv420p', *codec, *sound, '-shortest', path)
        return core.classify(path)

    def run(item, name):
        out = j(folder, 'out', name)
        seen = []
        core.convert_video(item, out, j(tmp, 'w9'), progress=seen.append)
        return out, seen

    def packets(path, kind):
        _, out, _ = core._run([core.find_ffmpeg()[0], '-v', 'error', '-i', path, '-map', f'0:{kind}', '-c', 'copy',
                               '-f', 'md5', 'pipe:1'])
        return out

    ready = source('ready.mp4')
    plan = core.video_plan(ready)
    ok(plan['mode'] == 'copy' and plan['size'] == (640, 360), f'copy {plan}')
    ok(plan['reason'] == 'already fits the console: copied as it is', plan['reason'])
    out, seen = run(ready, 'ready.mp4')
    ok(open(out, 'rb').read() == open(ready.source, 'rb').read() and seen == [1.0], f'byte identical {seen}')
    ok(core.estimate_bytes(ready) == os.path.getsize(ready.source), 'copy size is the file size')
    stop = threading.Event()
    stop.set()
    try:
        core.convert_video(ready, j(folder, 'out', 'no.mp4'), j(tmp, 'w9'), stop=stop)
        ok(False, 'should have stopped')
    except core.Stopped:
        ok(sorted(os.listdir(j(folder, 'out'))) == ['ready.mp4'], 'nothing left')

    boxed = source('boxed.mkv')
    plan = core.video_plan(boxed)
    ok(plan['mode'] == 'remux' and 'repackaged' in plan['reason'], f'remux {plan}')
    out, _ = run(boxed, 'boxed.mp4')
    info = core.probe(out)
    ok('mp4' in info['format']['format_name'] and stream(info, 'video')['codec_name'] == 'h264', 'mp4 out')
    ok(packets(out, 'v') == packets(boxed.source, 'v') and packets(out, 'a') == packets(boxed.source, 'a'),
       'nothing re-encoded')
    ok(core.estimate_bytes(boxed) == os.path.getsize(boxed.source), 'remux size is the file size')

    mp3 = source('mp3.mkv', sound=('-c:a', 'libmp3lame', '-b:a', '128k'))
    ok(core.video_plan(mp3)['mode'] == 'remux', f'sound only {core.video_plan(mp3)}')
    out, _ = run(mp3, 'mp3.mp4')
    ok(stream(core.probe(out), 'audio')['codec_name'] == 'aac' and packets(out, 'v') == packets(mp3.source, 'v'),
       'picture kept, sound converted')

    big = source('big.mp4', '1280x720', ('-c:v', 'libx264', '-b:v', '3000k'), noise=True)
    plan = core.video_plan(big)
    ok((plan['mode'], plan['video_kbps'], plan['audio_kbps'], plan['size']) == ('convert', 500, 64, (640, 360)), f'{plan}')
    ok(plan['reason'] == '1280x720 H.264 -> 640x360 H.264, 500 kbps', plan['reason'])
    ok(core.estimate_bytes(big) == int(big.duration * 564_000 / 8 * 1.03), 'convert size from the plan')
    args, _ = core.video_command(big, j(folder, 'x.mp4'), folder)
    ok(args[args.index('-b:v') + 1] == '500k' and args[args.index('-b:a') + 1] == '64k', 'rates used')

    small = source('small.avi', '320x240', ('-c:v', 'mpeg4', '-b:v', '900k'), ('-c:a', 'libmp3lame', '-b:a', '40k'),
                   noise=True)
    plan = core.video_plan(small)
    ok(plan['mode'] == 'convert' and plan['size'] == (320, 240) and plan['video_kbps'] == 200, f'small {plan}')
    ok(32 <= plan['audio_kbps'] <= 45, f'quiet source stays small {plan}')
    out, _ = run(small, 'small.mp4')
    ok(stream(core.probe(out), 'video')['width'] == 320, 'converted')

    low = source('low.mp4', codec=('-c:v', 'mpeg4', '-b:v', '150k', '-r', '8', '-g', '200'))
    had = core._stream_kbps(stream(low.info, 'video'))
    plan = core.video_plan(low)
    ok(0 < had <= 210, f'the test source really is low: {had}')
    ok(plan['mode'] == 'convert' and plan['video_kbps'] == round(had), f'low source does not grow {had} {plan}')
    run(low, 'low.mp4')

    ready.subs, ready.subs_file = -2, write(j(folder, 'words.srt'), b'1\n00:00:01,000 --> 00:00:02,000\nHi\n')
    plan = core.video_plan(ready)
    ok(plan['mode'] == 'convert' and plan['reason'].endswith('subtitles burned in'), f'subs force convert {plan}')
    high = source('high.mp4', codec=('-c:v', 'libx264', '-profile:v', 'high'))
    ok(core.video_plan(high)['mode'] == 'convert', 'High profile is converted')


def security_checks(tmp):
    j = os.path.join
    folder = j(tmp, 'trap')
    os.makedirs(folder)
    make_video(j(folder, 'secret.mp4'), '320x240')
    ff('-i', j(folder, 'secret.mp4'), '-c', 'copy', j(folder, 'secret.ts'))
    traps = {'concat.mp4': b"ffconcat version 1.0\nfile 'secret.mp4'\n",
             'list.mp4': b'#EXTM3U\n#EXT-X-TARGETDURATION:6\n#EXTINF:6,\nsecret.ts\n#EXT-X-ENDLIST\n'}
    for name, body in traps.items():
        item = core.classify(write(j(folder, name), body))
        ok(item.problem and not item.duration, f'{name} opened another file: {item.duration}')
    item = core.classify(j(folder, 'secret.mp4'))
    item.subs, item.subs_file = -2, write(j(folder, 'bad.srt'), traps['list.mp4'])
    try:
        core.convert_video(item, j(folder, 'out.mp4'), j(tmp, 'w7'))
        ok(False, 'a playlist posing as subtitles was read')
    except core.ConvertError:
        ok(not os.path.exists(j(folder, 'out.mp4')), 'no output')


def ff(*args):
    core._run([core.find_ffmpeg()[0], '-y', '-v', 'error', *args])


def make_video(path, size, extra=()):
    ff('-f', 'lavfi', '-i', f'testsrc=size={size}:rate=24:duration=6', '-f', 'lavfi', '-i',
       'sine=frequency=440:duration=6', *extra, '-pix_fmt', 'yuv420p', '-c:v', 'libx264', '-g', '200',
       '-c:a', 'aac', '-shortest', path)


def stream(info, kind):
    return next(s for s in info['streams'] if s['codec_type'] == kind)


def video_checks(tmp):
    j = os.path.join
    pc = j(tmp, "My Anime's [x], ok", 'Season 2')
    os.makedirs(pc)
    srt_text = '1\n00:00:00,500 --> 00:00:05,500\nHELLO SUBTITLE\n'
    src = j(pc, 'Test Show - 03.mp4')
    make_video(src, '1280x720')
    write(j(pc, 'Test Show - 03.srt'), srt_text.encode())
    item = core.classify(src)
    ok(not item.problem and (item.series, item.season, item.episode) == ('Test Show', 2, 3), f'classified {item}')
    ok(item.subs == -2 and item.subs_file.endswith('.srt'), 'external subtitles found')
    out, work, seen = j(tmp, 'out', 'a.mp4'), j(tmp, 'w1'), []
    core.convert_video(item, out, work, progress=seen.append)
    info = core.probe(out)
    v, a = stream(info, 'video'), stream(info, 'audio')
    ok((v['codec_name'], v['profile'], v['width'], v['height'], v['pix_fmt']) == ('h264', 'Main', 640, 360, 'yuv420p'), f'video {v}')
    ok(v['level'] == 30, 'level 3.0')
    ok((a['codec_name'], a['channels'], a['sample_rate']) == ('aac', 2, '44100'), 'audio')
    ok(abs(float(info['format']['duration']) - 6) < 0.3, 'duration')
    ok(seen and seen[-1] == 1.0 and all(0 <= x <= 1 for x in seen), f'progress {seen}')
    _, csv, _ = core._run([core.find_ffmpeg()[1], '-v', 'error', '-select_streams', 'v', '-show_entries',
                           'packet=pts_time,flags', '-of', 'csv=p=0', out])
    keys = [float(line.split(',')[0]) for line in csv.decode().split() if 'K' in line]
    ok(max(y - x for x, y in zip(keys, keys[1:] + [6.0])) <= 2.05, f'keyframes {keys}')
    ok(not [f for f in os.listdir(j(tmp, 'out')) if '.part' in f], 'no temporary file left')

    # the subtitle really is on the picture: compare with a run without it
    item.subs = -1
    plain = j(tmp, 'out', 'plain.mp4')
    core.convert_video(item, plain, work)
    bright = lambda p: sum(core._frame(p, 3).crop((0, 300, 640, 360)).convert('L').histogram()[235:])
    burned_diff = core.ImageChops.difference(core._frame(out, 3), core._frame(plain, 3)).crop((0, 300, 640, 360))
    ok(max(burned_diff.convert('L').getextrema()) > 100, f'subtitles burned in ({bright(out)} {bright(plain)})')

    core.make_poster(out, j(tmp, 'out', 'a.jpg'), 6)
    ok(Image.open(j(tmp, 'out', 'a.jpg')).size == (320, 180), 'poster')
    core.series_cover(out, j(tmp, 'out', 'cover.jpg'), 6)
    ok(Image.open(j(tmp, 'out', 'cover.jpg')).size == (640, 360), 'series cover')
    Image.new('RGB', (300, 900), 'red').save(j(tmp, 'p.png'))
    core.series_cover_from_picture(j(tmp, 'p.png'), j(tmp, 'out', 'cover2.jpg'))
    ok(Image.open(j(tmp, 'out', 'cover2.jpg')).size == (640, 360), 'series cover from a picture')

    four = j(pc, 'four.mp4')
    make_video(four, '960x720')
    core.convert_video(core.classify(four), j(tmp, 'out', 'four.mp4'), j(tmp, 'w2'))
    v = stream(core.probe(j(tmp, 'out', 'four.mp4')), 'video')
    ok((v['width'], v['height']) == (640, 480), '4:3')

    srt = write(j(tmp, 'in.srt'), srt_text.encode())
    mkv = j(pc, 'inside.mkv')
    font = write(j(tmp, 'a font.ttf'), b'not a real font')
    ff('-f', 'lavfi', '-i', 'testsrc=size=640x360:rate=60:duration=2', '-i', srt, '-map', '0', '-map', '1',
       '-c:v', 'libx264', '-c:s', 'srt', '-metadata:s:s:0', 'language=eng', '-attach', font,
       '-metadata:s:t:0', 'mimetype=application/x-truetype-font', '-metadata:s:t:0',
       'filename=../../escape.ttf', mkv)
    item = core.classify(mkv)
    ok(item.subs == 0 and not item.subs_file, f'embedded track picked {item.subs}')
    work = j(tmp, 'deep', 'er', 'w3')
    core.convert_video(item, j(tmp, 'out', 'inside.mp4'), work)
    ok(os.path.getsize(j(tmp, 'out', 'inside.mp4')) > 1000, 'embedded subtitles burned')
    fonts = os.listdir(j(work, 'fonts'))
    escaped = [root for root, _, files in os.walk(tmp) if 'escape.ttf' in files]
    above = work
    while above != os.path.dirname(tmp):  # every parent up to the temp root
        above = os.path.dirname(above)
        ok(not os.path.exists(j(above, 'escape.ttf')), f'font escaped into {above}')
    ok(len(fonts) == 1 and fonts[0].startswith('font') and not escaped,
       f'fonts kept inside the work folder {fonts}')
    ok(stream(core.probe(j(tmp, 'out', 'inside.mp4')), 'video')['avg_frame_rate'] == '30/1', '60 fps capped')

    stop = threading.Event()
    stopped = j(tmp, 'stopped')
    long = j(pc, 'long.mp4')
    ff('-f', 'lavfi', '-i', 'testsrc=size=1280x720:rate=30:duration=120', '-c:v', 'libx264', '-preset', 'ultrafast', long)
    item = core.classify(long)
    threading.Timer(1.0, stop.set).start()
    try:
        core.convert_video(item, j(stopped, 'x.mp4'), j(tmp, 'w4'), stop=stop)
        ok(False, 'should have stopped')
    except core.Stopped:
        ok(os.listdir(stopped) == [], f'nothing left after stop {os.listdir(stopped)}')
    bad = core.Item('video', write(j(pc, 'bad.mp4'), b'not a video'), 'bad.mp4')
    ok(core.classify(bad.source).problem, 'broken video is a problem')
    try:
        core.convert_video(bad, j(stopped, 'y.mp4'), j(tmp, 'w5'))
        ok(False, 'should have failed')
    except core.ConvertError as e:
        ok(str(e) and os.listdir(stopped) == [], 'error text, nothing left')


def pgs_file(path, canvas=(640, 360), at=(220, 300), size=(200, 40)):
    """The smallest picture-subtitle (.sup) file: a white bar on the canvas from 0.5 s."""
    def seg(kind, body, ms):
        return b'PG' + struct.pack('>IIBH', ms * 90, 0, kind, len(body)) + body

    (cw, ch), (x, y), (w, h) = canvas, at, size
    run = struct.pack('>BHB', 0, 0xc000 | w, 1)  # "w pixels of colour 1"
    rows = b''.join(run + b'\x00\x00' for _ in range(h))
    data = (seg(0x16, struct.pack('>HHBHBBBB', cw, ch, 0x10, 0, 0x80, 0, 0, 1) + struct.pack('>HBBHH', 0, 0, 0, x, y), 500)
            + seg(0x17, struct.pack('>BBHHHH', 1, 0, x, y, w, h), 500)
            + seg(0x14, bytes([0, 0, 1, 235, 128, 128, 255]), 500)
            + seg(0x15, struct.pack('>HBB', 0, 0, 0xc0) + (len(rows) + 4).to_bytes(3, 'big')
                  + struct.pack('>HH', w, h) + rows, 500)
            + seg(0x80, b'', 500))
    return write(path, data)


def picture_sub_checks(tmp):
    j = os.path.join
    mkv = j(tmp, 'pgs', 'film.mkv')
    sup = pgs_file(j(tmp, 'pgs', 'in.sup'))
    ff('-f', 'lavfi', '-i', 'color=black:size=640x360:rate=24:duration=3', '-i', sup, '-map', '0', '-map', '1',
       '-c:v', 'libx264', '-c:s', 'copy', mkv)
    item = core.classify(mkv)
    ok(item.subs == 0 and core._burn_kind(item) == 'picture', f'picture subtitles {core.subtitle_tracks(item.info)}')
    out = j(tmp, 'pgs', 'out.mp4')
    core.convert_video(item, out, j(tmp, 'w6'))
    ok(core._frame(out, 1.5).convert('L').getpixel((320, 320)) > 200, 'picture subtitles on the picture')
    ok(abs(float(core.probe(out)['format']['duration']) - 3) < 0.3, 'length kept')
    big = j(tmp, 'pgs', 'big.mkv')  # a 1280x720 subtitle canvas over a 640x360 picture
    sup = pgs_file(j(tmp, 'pgs', 'big.sup'), canvas=(1280, 720), at=(440, 600), size=(400, 80))
    ff('-f', 'lavfi', '-i', 'color=black:size=640x360:rate=24:duration=3', '-i', sup, '-map', '0', '-map', '1',
       '-c:v', 'libx264', '-c:s', 'copy', big)
    out = j(tmp, 'pgs', 'big_out.mp4')
    core.convert_video(core.classify(big), out, j(tmp, 'w8'))
    frame = core._frame(out, 1.5).convert('L')
    ok(frame.getpixel((320, 320)) > 200 and frame.getpixel((100, 320)) < 60, 'larger subtitle canvas fitted')
    # a "video" that is really a playlist pointing at the internet must not be followed
    trap = write(j(tmp, 'pgs', 'trap.mp4'), b'#EXTM3U\n#EXTINF:5,\nhttp://127.0.0.1:9/a.ts\n#EXT-X-ENDLIST\n')
    ok(core.classify(trap).problem, 'web addresses inside a file are not opened')


def fitz_checks(tmp):
    try:
        import fitz  # noqa: F401
    except ImportError:
        print('  (PyMuPDF not installed: the backup PDF reader is not checked)')
        return
    real = sys.modules.get('pypdfium2')
    sys.modules['pypdfium2'] = None  # makes "import pypdfium2" fail
    try:
        doc = core.open_pdf(os.path.join(tmp, 'books', 'Box Book.pdf'))
        ok(isinstance(doc, core._Fitz) and doc.pages == 3 and doc.render(0, width=300).width == 300, 'PyMuPDF backup')
        doc.close()
    finally:
        if real:
            sys.modules['pypdfium2'] = real
        else:
            del sys.modules['pypdfium2']


def music_checks(tmp):
    j = os.path.join
    src = j(tmp, 'music', 'tune.wma')
    os.makedirs(os.path.dirname(src))
    ff('-f', 'lavfi', '-i', 'sine=frequency=300:duration=3', '-metadata', 'title=My Tune', '-metadata',
       'artist=Somebody', '-c:a', 'wmav2', src)
    item = core.classify(src)
    ok(item.convert and core.needs_convert(src, item.info), 'wma converts')
    ok(item.tags.get('title') == 'My Tune' and item.album_dir == 'Somebody', f'tags {item.tags}')
    out = j(tmp, 'out', 'tune.mp3')
    core.run_music(item, out)
    info = core.probe(out)
    tags = core._tags(info['format'])
    ok(stream(info, 'audio')['codec_name'] == 'mp3' and tags['title'] == 'My Tune' and tags['artist'] == 'Somebody', f'mp3 {tags}')
    ok(not core.needs_convert(out, info), 'mp3 is kept')
    alac = j(tmp, 'music', 'a.m4a')
    ff('-f', 'lavfi', '-i', 'sine=duration=1', '-c:a', 'alac', alac)
    ok(core.classify(alac).convert, 'ALAC converts')
    ok(not core.album_cover(src, j(tmp, 'out', 'c.jpg')), 'no cover')
    Image.new('RGB', (500, 400), 'blue').save(j(tmp, 'music', 'folder.jpg'))
    ok(core.album_cover(src, j(tmp, 'out', 'c.jpg')) and Image.open(j(tmp, 'out', 'c.jpg')).size == (300, 300), 'folder cover')
    limit, Image.MAX_IMAGE_PIXELS = Image.MAX_IMAGE_PIXELS, 1000
    try:
        ok(core.album_cover(src, j(tmp, 'out', 'bomb.jpg')) is False, 'oversized picture gives no cover')
    finally:
        Image.MAX_IMAGE_PIXELS = limit
    with_art = j(tmp, 'music2', 'art.mp3')
    os.makedirs(os.path.dirname(with_art))
    ff('-i', out, '-i', j(tmp, 'music', 'folder.jpg'), '-map', '0:a', '-map', '1:v', '-c', 'copy',
       '-disposition:v', 'attached_pic', with_art)
    ok(core.album_cover(with_art, j(tmp, 'out', 'c2.jpg')), 'embedded cover')


def pdf(path, pages):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    pages[0].save(path, 'PDF', save_all=True, append_images=pages[1:], resolution=72)
    return path


def page(w, h, boxes=()):
    im = Image.new('RGB', (w, h), 'white')
    d = ImageDraw.Draw(im)
    for box, colour in boxes:
        d.rectangle(box, fill=colour)
    return im


def render(tmp, path, name, **kw):
    item = core.classify(path)
    ok(not item.problem, item.problem)
    out = os.path.join(tmp, name)
    pages = core.render_book(item, out, **kw)
    ok(Image.open(os.path.join(out, 'cover.jpg')).size == (200, 280), 'cover')
    ok(not os.path.exists(os.path.join(out, 'book.json')), 'book.json is written when copying')
    files = sorted(f for f in os.listdir(out) if f[0].isdigit())
    ok(len(files) == pages and files[0].startswith('0001.'), f'files {files}')
    images = [Image.open(os.path.join(out, f)) for f in files]
    ok(all(im.width == 480 and im.height <= 1600 for im in images), f'480 wide {[i.size for i in images]}')
    ok(all(os.path.getsize(os.path.join(out, f)) <= 400 * 1024 for f in files), 'at most 400 KB')
    return item, images, files


def book_checks(tmp):
    j = os.path.join
    # review of 3 Jan: naming
    one = lambda folder, name, size=(600, 800): core.classify(pdf(j(tmp, folder, name), [page(*size)]))  # noqa: E731
    a, b = one('manga', 'Naruto Vol 5 Chapter 40.pdf'), one('manga', 'Naruto Vol 5 Chapter 41.pdf')
    ok(core.destination(a) != core.destination(b) and core.destination(a).endswith('Chapter 0040'),
       f'chapters of one volume get their own folders {core.destination(a)}')
    it = one('manga', 'Naruto 05.pdf')
    it.title = 'Naruto Shippuden'
    ok(core.destination(it) == j('Books', 'Manga', 'Naruto Shippuden', 'Volume 05'), f'typed title kept {core.destination(it)}')
    it = one('manga', 'Naruto 06.pdf')
    it.book_kind = 'manhwa'
    ok(core.destination(it) == j('Books', 'Manhwa', 'Naruto', 'Chapter 0006'), f'kind changed keeps the number {core.destination(it)}')
    it = one('loose', 'Tower 12.pdf')
    it.book_kind = 'manhwa'
    ok(core.destination(it) == j('Books', 'Manhwa', 'Tower', 'Chapter 0012'), f'plain "Tower 12" as manhwa {core.destination(it)}')
    it = one('loose', 'Skyline Runner - Chapter 3.pdf', (720, 1800))
    ok(it.book_kind == 'manhwa' and core.destination(it) == j('Books', 'Manhwa', 'Skyline Runner', 'Chapter 0003'),
       f'a short Page Printer chapter stays with its series {core.destination(it)}')
    a, b = one('manhwa', 'Tower Chapter 12.25.pdf'), one('manhwa', 'Tower Chapter 12.pdf')
    ok(core.destination(a).endswith('Chapter 0012.25') and core.destination(b).endswith('Chapter 0012'),
       f'two-digit part kept {core.destination(a)}')
    a, b = one('loose', 'Sky - Chapter 12.50.pdf', (720, 3000)), one('loose', 'Sky - Chapter 12.5.pdf', (720, 3000))
    ok(core.destination(a) == core.destination(b), '12.50 and 12.5 are the same chapter')
    ok(core.book_name('Con') == 'Con Book' and core.book_name('.hack') == 'hack' and '_' not in core.book_name('Nul'),
       f'book names: {core.book_name("Con")} {core.book_name(".hack")}')
    ok(core.norm_chapter('007') == '7' and core.norm_chapter('0.10') == '0.1' and core.norm_chapter('12.0') == '12', 'chapter spelling')
    for name, series, vol in (('Naruto 05.pdf', 'Naruto', 5), ('One Piece_12.pdf', 'One Piece', 12)):
        it = core.classify(pdf(j(tmp, 'manga', name), [page(600, 800)]))
        ok(core.destination(it) == j('Books', 'Manga', series, f'Volume {vol:02d}'), f'bare number volume {core.destination(it)}')
    it = core.classify(pdf(j(tmp, 'manga', 'Akira 1988.pdf'), [page(600, 800)]))
    ok(core.destination(it).endswith('Volume 01'), f'a year is not a volume {core.destination(it)}')
    black = page(600, 800, [((200, 300, 400, 500), 'black')])
    path = pdf(j(tmp, 'books', 'Box Book.pdf'), [black, page(600, 800), page(600, 800, [((100, 100, 500, 700), 'red')])])
    item, images, files = render(tmp, path, 'b1')
    ok((item.book_kind, item.direction, item.pages) == ('book', 'ltr', 3), 'plain book')
    ok(files == ['0001.png', '0002.png', '0003.jpg'], f'grey png, colour jpg {files}')
    ok(images[0].mode == 'L', 'grey')
    # the crop stops at half of the 1280 render (the floor), so the 427 px box is 320 of 480
    row = images[0].crop((0, images[0].height // 2, 480, images[0].height // 2 + 1))
    ok(abs(sum(row.histogram()[:128]) - 320) < 8, f'margins trimmed {sum(row.histogram()[:128])}')
    ok(images[0].height < 375, f'top and bottom trimmed {images[0].height}')
    ok(abs(images[1].height - 640) <= 2, 'blank page stays whole')
    _, _, files = render(tmp, path, 'b2', max_pages=2)
    ok(len(files) == 2, 'max_pages')

    spread = page(1000, 700, [((50, 50, 450, 650), (60, 60, 60)), ((550, 50, 950, 650), (180, 180, 180))])
    path = pdf(j(tmp, 'manga', 'Spread Vol 1.pdf'), [spread])
    item, images, _ = render(tmp, path, 'm1')
    shade = [im.getpixel((im.width // 2, im.height // 2)) for im in images]
    ok(item.direction == 'rtl' and len(images) == 2 and shade[0] > 150 and shade[1] < 90, f'right half first {shade}')
    ok(all(im.mode == 'L' and abs(im.height - 672) <= 2 for im in images), f'grey {[i.size for i in images]}')
    item.direction = 'ltr'
    core.render_book(item, j(tmp, 'm2'))
    ok(Image.open(j(tmp, 'm2', '0001.png')).getpixel((100, 336)) < 90, 'left first when ltr')

    # a webtoon: panels 450 tall with 60 white between, split over pages of 1000
    strip = page(480, 8000)
    d = ImageDraw.Draw(strip)
    panels = [(y, y + 450) for y in range(30, 7500, 510)]
    for a, z in panels:
        for y in range(a, z):  # no row inside a panel is one colour
            d.line((20, y, 240, y), fill=(0, 0, 0))
            d.line((241, y, 460, y), fill=(120, 40, 40))
    path = pdf(j(tmp, 'webtoon', 'Tower', 'Episode 2.pdf'), [strip.crop((0, y, 480, y + 1000)) for y in range(0, 8000, 1000)])
    item, images, files = render(tmp, path, 'w1')
    ok((item.book_kind, item.title, item.episode) == ('manhwa', 'Tower', 2), f'manhwa {item.title} {item.episode}')
    ok(all(f.endswith('.jpg') for f in files), 'jpg')
    ok(all(800 <= im.height <= 1600 for im in images), f'heights {[i.height for i in images]}')
    ok(abs(sum(im.height for im in images) - 8000) <= 8, 'nothing lost')
    y = 0
    for im in images[:-1]:
        y += im.height
        ok(not any(a + 2 < y < z - 2 for a, z in panels), f'cut at {y} is through a panel')
    for total in (1000, 1700, 2100, 2300, 3100):  # endings of every length, no gaps to cut at
        noisy = Image.effect_noise((480, total), 30).convert('RGB')
        path = pdf(j(tmp, 'webtoon', f'T{total}', 'a.pdf'), [noisy])
        _, images, _ = render(tmp, path, f'n{total}')
        heights = [i.height for i in images]
        ok(all(800 <= h <= 1600 for h in heights) and abs(sum(heights) - total) <= 2, f'{total}: {heights}')

    stop = threading.Event()
    item = core.classify(j(tmp, 'books', 'Box Book.pdf'))
    try:
        core.render_book(item, j(tmp, 'bs'), progress=lambda f: stop.set(), stop=stop)
        ok(False, 'should have stopped')
    except core.Stopped:
        ok(os.listdir(j(tmp, 'bs')) == [], 'nothing left after stop')


def raw_pdf(path, pages):
    """A 600x800 pt PDF by hand. pages: [(pictures, drawing)], pictures: [(image, x, y, width, height)]
    in points from the bottom left; the same image object is stored once. Every page has header text."""
    objects = [b'', b'', b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>']
    stored, kids = {}, []

    def add(body):
        objects.append(body)
        return len(objects)

    def stream(head, data):
        data = zlib.compress(data)
        return add(b'<< %s /Filter /FlateDecode /Length %d >>\nstream\n%s\nendstream' % (head, len(data), data))

    for pictures, drawing in pages:
        names, ops = [], [drawing, '0 g BT /F 14 Tf 20 780 Td (01/01/2027 PRINTED PAGE HEADER) Tj ET']
        for image, x, y, w, h in pictures:
            if id(image) not in stored:
                head = b'/Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /DeviceRGB /BitsPerComponent 8'
                stored[id(image)] = stream(head % image.size, image.tobytes())
            n = stored[id(image)]
            names.append(f'/I{n} {n} 0 R')
            ops.append(f'q {w} 0 0 {h} {x} {y} cm /I{n} Do Q')
        content = stream(b'', '\n'.join(ops).encode())
        kids.append(add(f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 600 800] /Contents {content} 0 R /Resources '
                        f'<< /Font << /F 3 0 R >> /XObject << {" ".join(names)} >> >> >>'.encode()))
    objects[0] = b'<< /Type /Catalog /Pages 2 0 R >>'
    objects[1] = f'<< /Type /Pages /Count {len(kids)} /Kids [{" ".join(f"{k} 0 R" for k in kids)}] >>'.encode()
    out, offsets = bytearray(b'%PDF-1.5\n'), []
    for n, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b'%d 0 obj\n%s\nendobj\n' % (n, body)
    start = len(out)
    out += b'xref\n0 %d\n0000000000 65535 f \n' % (len(objects) + 1)
    out += b''.join(b'%010d 00000 n \n' % o for o in offsets)
    out += b'trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF' % (len(objects) + 1, start)
    return write(path, bytes(out))


def printed_webtoon_checks(tmp):
    j = os.path.join
    # like a printed web page: each page shows one picture at the top and a sliver of the next one
    shades = [(200, 30, 30), (30, 160, 30), (30, 30, 200), (180, 120, 0)]
    art = [Image.new('RGB', (800, 1000), c) for c in shades]
    thin = Image.new('RGB', (800, 40), (90, 0, 90))
    icon = Image.new('RGB', (90, 90), (0, 0, 0))
    pages = []
    for n, image in enumerate(art):
        pictures = [(image, 100, 260, 400, 500), (icon, 10, 10, 30, 30)]
        after = art[n + 1] if n + 1 < len(art) else thin
        pictures.insert(0, (after, 100, -472, 400, after.height // 2))  # drawn first, sits lower
        pages.append((pictures, ''))
    path = raw_pdf(j(tmp, 'webtoon', 'Printed', 'Episode 1.pdf'), pages)
    item, images, _ = render(tmp, path, 'printed')
    strip = Image.new('RGB', (480, sum(i.height for i in images)))
    for n, im in enumerate(images):
        strip.paste(im, (0, sum(i.height for i in images[:n])))
    ok(strip.size == (480, 4 * 600 + 24), f'only the pictures, each once {strip.size}')
    for y, want in ((5, shades[0]), (900, shades[1]), (1500, shades[2]), (2100, shades[3]), (2412, (90, 0, 90))):
        got = strip.getpixel((240, y))
        ok(max(abs(a - b) for a, b in zip(got, want)) < 12, f'order at {y}: {got}')
    ok(all(max(lo for lo, _ in [c.getextrema() for c in im.split()]) < 100 for im in images), 'no white paper')

    ok(item.info['webtoon_mode'] == 'pictures', 'mode recorded')
    near = [Image.new('RGB', (w, 1000), c) for w, c in ((800, shades[0]), (800, shades[1]), (700, shades[2]),
                                                          (900, shades[3]), (800, (90, 0, 90)))]
    pages = [([(im, 100, 260, 400, 500)], '') for im in near]
    pages.insert(2, ([], '0.5 g 100 100 400 600 re f'))  # a page with no picture must not vanish
    path = raw_pdf(j(tmp, 'webtoon', 'Near', 'Episode 1.pdf'), pages)
    item, images, _ = render(tmp, path, 'near')
    want = sum(round(1000 * 480 / im.width) for im in near) + 640
    ok(item.info['webtoon_mode'] == 'pictures' and abs(sum(i.height for i in images) - want) <= 2,
       f'near widths and a plain page {sum(i.height for i in images)} {want}')
    limit, core.MAX_PIXELS = core.MAX_PIXELS, 850_000  # the 900 px picture is now "too big"
    try:
        doc = core.open_pdf(path)
        ok(core._art_width(doc, 6) == 0 or not doc.pictures(4, 800), 'oversized picture not decoded')
        ok(len(doc.pictures(0, 800)) == 1, 'normal picture still taken')
        doc.close()
    finally:
        core.MAX_PIXELS = limit

    # web page before and after the artwork is left out; a plain page between two pictures stays
    plain = ([], '0.5 g 100 100 400 600 re f')
    # 12 artwork pages of 15: picture mode needs 80% of all pages
    art = [([(Image.new('RGB', (800, 1000), (200 - 12 * n, 30, 30)), 100, 260, 400, 500)], '') for n in range(12)]
    path = raw_pdf(j(tmp, 'webtoon', 'Ends', 'Episode 1.pdf'), [plain, *art[:6], plain, *art[6:], plain])
    item, images, _ = render(tmp, path, 'ends')
    total = sum(i.height for i in images)
    ok(item.info['webtoon_dropped'] == 2 and abs(total - (12 * 600 + 640)) <= 2, f'ends dropped {item.info} {total}')
    ok(max(abs(a - b) for a, b in zip(images[0].getpixel((240, 5)), (200, 30, 30))) < 12, 'starts at the artwork')

    # drawings only, no stored pictures: the printed page itself is used, header and all
    path = raw_pdf(j(tmp, 'webtoon', 'Drawn', 'Episode 1.pdf'), [([], '0.2 0.4 0.6 rg 100 100 400 600 re f')] * 2)
    _, images, _ = render(tmp, path, 'drawn')
    ok(abs(sum(i.height for i in images) - 2 * 640) <= 3, f'pages rendered {[i.height for i in images]}')
    ok(core.classify(path).info['strip_pieces'] == 2, 'estimate pieces')
    item = core.classify(path)
    core.render_book(item, j(tmp, 'drawn2'))
    ok(item.info['webtoon_mode'] == 'pages' and item.info['webtoon_dropped'] == 0, 'page mode recorded')
    ok(images[0].crop((0, 0, 480, 36)).convert('L').getextrema()[0] < 100, 'header text is there')


def panels_picture(w, h, step=600, gap=80):
    """A strip of drawn panels with white gaps, like a webtoon."""
    im = page(w, h)
    d = ImageDraw.Draw(im)
    for y in range(gap, h - step, step):
        d.rectangle((w // 20, y, w - w // 20, y + step - gap), fill=(60, 90, 160), outline=(0, 0, 0), width=6)
        d.ellipse((w // 4, y + 40, w * 3 // 4, y + step - gap - 40), fill=(220, 180, 120))
    return im


def page_printer_checks(tmp):
    j = os.path.join
    folder = j(tmp, 'printer')  # no folder says manhwa: the shape does
    want = {'0': 'Chapter 0000', '0.1': 'Chapter 0000.1', '1': 'Chapter 0001', '12.5': 'Chapter 0012.5'}
    made = []
    for number, chapter in want.items():
        path = pdf(j(folder, f'Skyline Runner - Chapter {number}.pdf'), [panels_picture(720, 4000)])
        it = core.classify(path)
        ok((it.book_kind, it.title, it.chapter) == ('manhwa', 'Skyline Runner', number), f'{number}: {it}')
        ok(it.info['page_printer'], 'from Page Printer')
        ok(core.destination(it) == j('Books', 'Manhwa', 'Skyline Runner', chapter),
           f'{number}: {core.destination(it)}')
        made.append(core.destination(it))
    ok(len(set(made)) == 4, f'four different folders {made}')
    info = core.book_info(it, 4)
    ok(info['source'] == 'Page Printer' and info['title'] == 'Skyline Runner' and info['chapters'] == 4, f'{info}')
    # the same name in a manga folder is manga by chapter
    it = core.classify(pdf(j(tmp, 'manga', 'Skyline Runner - Chapter 12.pdf'), [page(600, 850)]))
    ok(core.destination(it) == j('Books', 'Manga', 'Skyline Runner', 'Chapter 0012'), core.destination(it))
    for name, series, tail in (('Death Note Volume 1 - PDF Room.pdf', 'Death Note', 'Volume 01'),
                               ('Naruto Chapter 5.5 - The Test.pdf', 'Naruto', 'Chapter 0005.5'),
                               ('Vol 2.pdf', 'Bleach', 'Volume 02'), ('Bleach.pdf', 'Bleach', 'Volume 01')):
        it = core.classify(pdf(j(tmp, 'manga', 'Bleach', name), [page(600, 850)]))
        ok(core.destination(it) == j('Books', 'Manga', series, tail), f'{name}: {core.destination(it)}')
    # a book read by its numbers keeps them when the person says it is manga
    it = core.classify(pdf(j(tmp, 'plain', 'Death Note Volume 3.pdf'), [page(600, 850)]))
    it.book_kind = 'manga'
    ok(core.destination(it) == j('Books', 'Manga', 'Death Note', 'Volume 03'), core.destination(it))
    # several ordinary pages are not a webtoon
    it = core.classify(pdf(j(tmp, 'plain', 'Novel.pdf'), [page(600, 850)] * 12))
    ok(it.book_kind == 'book', 'a novel is not a webtoon')

    ok(core.book_name('Re:Zero (Part_2) & "Co"!') == 'Re Zero Part 2 Co', core.book_name('Re:Zero (Part_2) & "Co"!'))
    ok(core.book_name("Frieren - Beyond Journey's End No. 8") == "Frieren - Beyond Journey's End No. 8", 'kept marks')
    ok(core.book_name('பொன்னியின் செல்வன்') == 'பொன்னியின் செல்வன்', 'Tamil letters and vowel signs kept')
    ok(core.book_name('???') == 'Untitled', 'never empty')


def tall_page_checks(tmp):
    j = os.path.join
    # one very tall page at full site width: at 480 it is 19500 tall, so it is rendered in bands
    source = panels_picture(1600, 65000)
    path = pdf(j(tmp, 'tall', 'Sky - Chapter 3.pdf'), [source])
    item = core.classify(path)
    w, h = core.open_pdf(path).page_shape(0)
    ok(core._very_tall(w, h), 'very tall')
    small = source.resize((480, 19500), Image.LANCZOS)
    docs = [('pdfium', core.open_pdf(path))]
    try:
        import fitz  # the backup PDF reader cuts bands its own way
        docs.append(('PyMuPDF', core._Fitz(fitz, path)))
    except ImportError:
        pass
    for name, doc in docs:
        bands = [doc.render_band(0, 480, k / 5, (k + 1) / 5) for k in range(5)]
        ok(all(b.width == 480 for b in bands) and sum(b.height for b in bands) in (19500, 19501),
           f'{name} bands {[b.size for b in bands]}')
        y = 0
        for b in bands:
            b = b.crop((0, 0, 480, min(b.height, 19500 - y)))
            diff = ImageStat.Stat(ImageChops.difference(b, small.crop((0, y, 480, y + b.height)))).mean
            ok(max(diff) < 4, f'{name} band at {y} shows its own part {diff}')
            y += b.height
        doc.close()
    _, images, _ = render(tmp, path, 'tall1')  # its stored picture is too big to open: rendered
    ok(abs(sum(i.height for i in images) - 19500) <= 4, f'nothing lost {sum(i.height for i in images)}')
    # a normal sized stored picture, but the page at 480 wide is over the limit
    path = pdf(j(tmp, 'tall', 'Sky - Chapter 4.pdf'), [panels_picture(720, 6000)])
    limit, core.MAX_PIXELS = core.MAX_PIXELS, 1_000_000
    try:
        item, images, _ = render(tmp, path, 'tall2')
        ok(abs(sum(i.height for i in images) - 4000) <= 3, f'not shrunk below 480 {[i.size for i in images]}')
        # the same tall page in a manga folder is cut into pages, not shrunk
        path = pdf(j(tmp, 'manga', 'Long Vol 1.pdf'), [panels_picture(720, 6000)])
        _, images, _ = render(tmp, path, 'tall3')
        ok(abs(sum(i.height for i in images) - 4000) <= 3, f'manga strip {[i.size for i in images]}')
    finally:
        core.MAX_PIXELS = limit


def limit_checks(tmp):
    j = os.path.join
    # a page taller than 1600 after resizing is cut
    path = pdf(j(tmp, 'manga', 'Narrow Vol 1.pdf'), [panels_picture(480, 2500, step=400)])
    item, images, _ = render(tmp, path, 'cut')
    ok(len(images) == 2 and abs(sum(i.height for i in images) - 2500) <= 2, f'cut {[i.size for i in images]}')
    # noise does not compress: PNG becomes JPG and the quality drops until it fits
    noise = Image.effect_noise((480, 1500), 100).convert('RGB')
    stem = j(tmp, 'noise')
    core._save_picture(noise, stem, False)
    ok(os.path.isfile(stem + '.jpg') and not os.path.exists(stem + '.png'), 'big grey PNG saved as JPG')
    colour = Image.merge('RGB', [Image.effect_noise((480, 1600), 100) for _ in range(3)])
    core._save_picture(colour, j(tmp, 'noisec'), True)
    first = j(tmp, 'q85.jpg')
    colour.save(first, quality=85)
    ok(os.path.getsize(j(tmp, 'noisec.jpg')) < os.path.getsize(first), 'quality lowered')
    limit, core.MAX_PAGES = core.MAX_PAGES, 2
    try:
        item = core.classify(pdf(j(tmp, 'manga', 'Many Vol 1.pdf'), [page(600, 850)] * 3))
        try:
            core.render_book(item, j(tmp, 'many'))
            ok(False, 'too many pictures were written')
        except core.ConvertError as e:
            ok('more than 2 pictures' in str(e) and os.listdir(j(tmp, 'many')) == [], f'{e}')
    finally:
        core.MAX_PAGES = limit

    # book.json: ours is replaced, someone else's is kept
    new = write(j(tmp, 'new.json'), b'{"width": 480, "kind": "manhwa", "chapters": 2}')
    ours = write(j(tmp, 'ours', 'book.json'), b'{"width": 480, "kind": "manhwa", "chapters": 1}')
    ok(core.put_book_json(new, ours) and json.load(open(ours))['chapters'] == 2, 'ours updated')
    ok(os.listdir(j(tmp, 'ours')) == ['book.json'], 'no temp file left')
    for n, foreign in enumerate((b'{"kind": "manhwa", "pages": 3}', b'not json', b'[1]')):
        path = write(j(tmp, f'foreign{n}', 'book.json'), foreign)
        ok(not core.put_book_json(new, path) and open(path, 'rb').read() == foreign, f'foreign kept {foreign}')
    series = j(tmp, 'series')
    for name in ('Chapter 0001', 'Chapter 0012.5', 'Volume 02'):
        write(j(series, name, '0001.jpg'))
    write(j(series, 'Chapter 0003', '0002.jpg'))  # half-copied
    write(j(series, 'Other', '0001.jpg'))
    ok(core.count_chapters(series) == 3, f'chapters {core.count_chapters(series)}')


def card_search_checks(tmp):
    j = os.path.join
    marked, music, stick, games, empty = (j(tmp, 'drives', n) for n in ('marked', 'internal', 'stick', 'games', 'empty'))
    write(j(marked, 'READ-ME-MEDIA-CARD.txt'))
    for d in (j(music, 'Music'), j(stick, 'Videos'), j(games, 'roms'), j(games, 'frogui'), empty):
        os.makedirs(d)
    write(j(games, 'READ-ME-MEDIA-CARD.txt'))
    real = core._drive_roots, core._removable
    core._drive_roots = lambda: [marked, music, stick, games, empty]
    core._removable = lambda root: root in (stick, games, empty)
    try:
        ok(core.find_media_cards() == [marked, stick], f'cards {core.find_media_cards()}')
    finally:
        core._drive_roots, core._removable = real
    ok(core._removable(os.path.splitdrive(os.path.abspath(tmp))[0] + '\\') is False, 'the system disk is not removable')


def picture_checks(tmp):
    j = os.path.join
    Image.new('RGB', (1000, 400), 'white').save(j(tmp, 'wide.png'))
    for fit, corner in (('fill', 255), ('fit', 0)):
        out = j(tmp, f'{fit}.jpg')
        core.make_background(j(tmp, 'wide.png'), out, fit)
        im = Image.open(out)
        ok(im.size == (640, 480) and abs(im.convert('L').getpixel((2, 2)) - corner) < 5, fit)
    os.makedirs(j(tmp, 'empty'))
    ok(core.is_media_card(j(tmp, 'empty')) is False, 'empty folder is no media card')
    write(j(tmp, 'card', 'READ-ME-MEDIA-CARD.txt'), core.readme_text().encode())
    ok(core.is_media_card(j(tmp, 'card')), 'media card by its read-me')
    os.makedirs(j(tmp, 'card', 'roms'))
    os.makedirs(j(tmp, 'card', 'frogui'))
    ok(not core.is_media_card(j(tmp, 'card')), 'never the games card')


def music_sort_checks(tmp):
    """Music\\<language>\\<genre>\\<album>: from tags, letters, folder names; Other when unknown."""
    def m(name, folder='x', **tags):
        it = core.Item(kind='music', source=os.path.join(tmp, folder, name), name=name, tags=tags, album_dir='A')
        return it
    ok(core.music_language(m('a.mp3', language='tam')) == 'Tamil', 'language tag code')
    ok(core.music_language(m('a.mp3', language='tamil')) == 'Tamil', 'language tag word')
    ok(core.music_language(m('a.mp3', title='\u0b95\u0ba3\u0bcd\u0ba3\u0bbe\u0ba9 \u0b95\u0ba3\u0bcd\u0ba3\u0bc7')) == 'Tamil', 'Tamil letters')
    ok(core.music_language(m('a.mp3', title='\u0924\u0941\u092e \u0939\u0940 \u0939\u094b')) == 'Hindi', 'Devanagari')
    ok(core.music_language(m('a.mp3', artist='\ubc29\ud0c4\uc18c\ub144\ub2e8')) == 'Korean', 'Hangul')
    ok(core.music_language(m('a.mp3', title='\u5922\u306e\u4e2d\u3078')) == 'Japanese', 'kanji with kana is Japanese')
    ok(core.music_language(m('a.mp3', title='\u6708\u4eae\u4ee3\u8868\u6211\u7684\u5fc3')) == 'Chinese', 'Chinese')
    ok(core.music_language(m('Kannaana Kanne.mp3', os.path.join('Songs', 'Tamil hits'), title='Kannaana Kanne')) == 'Tamil',
       'Latin title, Tamil folder')
    ok(core.music_language(m('x.mp3', 'BOLLYWOOD 2020')) == 'Hindi', 'bollywood folder')
    ok(core.music_language(m('x.mp3', 'My Music', title='Hello')) == 'Other', 'unknown language is Other')
    ok(core.music_genre(m('a.mp3', genre='pop')) == 'Pop', 'genre tag tidied')
    ok(core.music_genre(m('a.mp3', genre='Soundtrack; Tamil')) == 'Soundtrack', 'first of several genres')
    ok(core.music_genre(m('a.mp3', genre='(13) Pop')) == 'Pop', 'ID3v1 number removed')
    ok(core.music_genre(m('a.mp3', 'melody songs')) == 'Melody', 'genre from the folder')
    ok(core.music_genre(m('a.mp3', 'stuff')) == 'Other', 'unknown genre is Other')
    it = m('song.mp3', title='Hi')
    it.language, it.genre = 'Tamil', 'Melody'
    ok(core.destination(it) == 'Music\\Tamil\\Melody\\A\\song.mp3', f'music path {core.destination(it)}')
    it.tags = {'genre': 'melody', 'language': 'tam'}
    ok(core._tag_changes(it) == [], 'same genre/language: tags left alone')
    it.genre = 'Kuthu'
    ok(core._tag_changes(it) == ['-metadata', 'genre=Kuthu'], 'changed genre is written')
    it.genre, it.language = 'Other', 'Other'
    ok(core._tag_changes(it) == [], 'Other is never written into a file')
    for code, name in (('tel', 'Telugu'), ('mal', 'Malayalam'), ('kan', 'Kannada'), ('ben', 'Bengali'), ('ara', 'Arabic')):
        ok(core.music_language(m('a.mp3', language=code)) == name, f'language code {code}')
    for junk in ('und', 'zxx', 'mul', 'XXX'):
        ok(core.music_language(m('a.mp3', 'Tamil songs', language=junk)) == 'Tamil', f'{junk} is not a language')
    ok(core.music_language(m('a.mp3', 'Tamil-songs')) == 'Tamil', 'hyphenated folder')
    ok(core.music_genre(m('a.mp3', 'Hip-Hop')) == 'Hip Hop', 'hyphenated genre folder')
    ok(core.music_genre(m('a.mp3', genre='Hip-Hop/Rap')) == 'Hip Hop', 'Hip-Hop tag joins Hip Hop')


def music_retag_checks(tmp):
    """A kept song with a new genre/language: same sound bytes, new tags."""
    j = os.path.join
    src = j(tmp, 'retag', 'Tamil songs', 'kept.mp3')
    os.makedirs(os.path.dirname(src))
    ff('-f', 'lavfi', '-i', 'sine=frequency=500:duration=2', '-metadata', 'title=Kept', '-metadata', 'genre=melody',
       '-c:a', 'libmp3lame', '-b:a', '128k', src)
    it = core.classify(src)
    ok((it.language, it.genre, it.convert) == ('Tamil', 'Melody', False), f'classified {it.language} {it.genre}')
    ok(core.needs_retag(it), 'Tamil from the folder is written into the tags')
    it.genre = 'Kuthu'
    out = j(tmp, 'retag', 'out.mp3')
    core.run_retag(it, out)
    tags = core._tags(core.probe(out)['format'])
    ok(tags.get('genre') == 'Kuthu' and tags.get('language') == 'Tamil' and tags.get('title') == 'Kept', f'retagged {tags}')

    def sound(path):
        r = subprocess.run([core.find_ffmpeg()[0], '-v', 'error', '-i', path, '-map', '0:a', '-c', 'copy', '-f', 'md5', '-'],
                           capture_output=True, text=True, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        return r.stdout.strip()
    ok(sound(src) and sound(src) == sound(out), 'retag keeps the sound byte for byte')
    wma = j(tmp, 'retag', 'Tamil songs', 'conv.wma')
    ff('-f', 'lavfi', '-i', 'sine=duration=1', '-metadata', 'title=C', '-c:a', 'wmav2', wma)
    w = core.classify(wma)
    w.genre = 'Folk'
    core.run_music(w, j(tmp, 'retag', 'conv.mp3'))
    tags = core._tags(core.probe(j(tmp, 'retag', 'conv.mp3'))['format'])
    ok(tags.get('genre') == 'Folk' and tags.get('language') == 'Tamil', f'converted song gets the tags {tags}')
    # M4A: the track's 'und' is not a language; genre rewritten in the normal iTunes tag, title kept
    m4a = j(tmp, 'retag', 'Tamil songs', 'plain.m4a')
    ff('-f', 'lavfi', '-i', 'sine=duration=2', '-metadata', 'title=Plain', '-metadata', 'artist=Someone',
       '-metadata', 'genre=melody', '-c:a', 'aac', m4a)
    a4 = core.classify(m4a)
    ok(a4.language == 'Tamil', f'm4a und skipped: {a4.language}')
    a4.genre = 'Kuthu'
    core.run_retag(a4, j(tmp, 'retag', 'plain_out.m4a'))
    raw = open(j(tmp, 'retag', 'plain_out.m4a'), 'rb').read()
    ok(b'\xa9nam' in raw and b'\xa9gen' in raw and b'mdta' not in raw and b'Kuthu' in raw, 'm4a keeps iTunes-style tags')
    # OGG and Opus: comments on the sound stream really change
    for ext, codec in (('.ogg', 'libvorbis'), ('.opus', 'libopus')):
        src2 = j(tmp, 'retag', 'Tamil songs', 'v' + ext)
        try:
            ff('-f', 'lavfi', '-i', 'sine=duration=2:sample_rate=48000', '-metadata:s:a:0', 'title=V',
               '-metadata:s:a:0', 'genre=melody', '-metadata:s:a:0', 'language=tam', '-c:a', codec, src2)
        except core.ConvertError:
            continue  # this FFmpeg build has no such encoder
        v = core.classify(src2)
        ok(v.language == 'Tamil', f'{ext} stream language tag read: {v.language}')
        v.genre = 'Kuthu'
        out2 = j(tmp, 'retag', 'v_out' + ext)
        core.run_retag(v, out2)
        got = core._written_tags(out2)
        ok(got.get('genre') == 'Kuthu' and got.get('title') == 'V' and core.language_name(got.get('language', '')) == 'Tamil', f'{ext} retag {got}')


def main():
    tmp = tempfile.mkdtemp()
    try:
        name_checks(tmp)
        plan_checks(tmp)
        music_sort_checks(tmp)
        if all(core.find_ffmpeg()):
            video_checks(tmp)
            plan_video_checks(tmp)
            security_checks(tmp)
            picture_sub_checks(tmp)
            music_checks(tmp)
            music_retag_checks(tmp)
        else:
            print('  (FFmpeg not found: video and music runs skipped)')
        book_checks(tmp)
        fitz_checks(tmp)
        names_on_disk_checks(tmp)
        subtitle_name_checks(tmp)
        printed_webtoon_checks(tmp)
        page_printer_checks(tmp)
        tall_page_checks(tmp)
        limit_checks(tmp)
        picture_checks(tmp)
        card_search_checks(tmp)
        print(f'media adder: {checks} checks passed')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    main()
