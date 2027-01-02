"""The Media tab of the Game Adder: the person's own videos, books, music and backgrounds, converted for the
R36SX and copied to the MEDIA card (backgrounds to the GAMES card). Layout: ..\\..\\MEDIA-CARD-FORMAT.md."""
import datetime
import json
import os
import queue
import re
import shutil
import tempfile
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageTk

import adder_core as core
import media_core as mc

BG, PANEL, TEXT, MUTED, ACCENT, WARN, BAD = '#0d1220', '#162033', '#f0f3f7', '#b2bac6', '#96d2ff', '#fbbf24', '#ff6b6b'
KIND_NAMES = {'video': 'Video', 'book': 'Book', 'text': 'Text book', 'music': 'Music', 'background': 'Background',
              'skip': 'Not media'}
BOOK_KINDS = {'Book (novel)': 'book', 'Manga': 'manga', 'Manhwa / webtoon': 'manhwa'}
FAT32_MAX = 4 * 1024 ** 3 - 1
DURATIONS = {}  # (path, size, time) -> seconds, for songs already on the card
LOGS = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'logs')


def human(n):
    for unit in ('bytes', 'KB', 'MB', 'GB'):
        if n < 1024 or unit == 'GB':
            return f'{n:.0f} {unit}' if unit == 'bytes' else f'{n:.1f} {unit}'
        n /= 1024


def clock(seconds):
    s = int(seconds or 0)
    return f'{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}' if s >= 3600 else f'{s // 60}:{s % 60:02d}'


def seconds_from(text):
    """'1:30' or '90' -> 90; '' -> None. Raises ValueError for anything else."""
    text = text.strip()
    if not text:
        return None
    parts = [float(p) for p in text.split(':')]
    if len(parts) > 3 or any(p < 0 for p in parts):
        raise ValueError(text)
    total = 0.0
    for p in parts:
        total = total * 60 + p
    return int(total)


def estimate(item):
    """Size on the card; 0 when the file cannot be worked out (its row then shows the problem)."""
    try:
        return mc.estimate_bytes(item)
    except Exception:  # noqa: BLE001
        return 0


def media_path(card, item):
    return os.path.join(card, *mc.destination(item).replace('/', '\\').split('\\'))


class MediaTab(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self.items = []
        self.card = ''         # the MEDIA card
        self.games_card = ''   # backgrounds go here
        self.busy = False
        self.buttons = []
        self.stop = threading.Event()
        self.q = queue.Queue()
        self.series = {}       # series title -> {'intro': (start, length) | None, 'complete': bool, 'picture': path}
        self.vars = {}
        self.loading = False
        self.thumb = None
        self.ffmpeg = mc.find_ffmpeg()[0]
        self._build()
        self.find_cards()
        self.after(200, self._poll)

    # ---- layout ----
    def _build(self):
        top = ttk.Frame(self, padding=(16, 12, 16, 6))
        top.pack(fill='x')
        ttk.Label(top, text='Media Adder', style='Title.TLabel').pack(side='left')
        self.card_label = ttk.Label(top, text='', style='Muted.TLabel', justify='left')
        self.card_label.pack(side='left', padx=16)
        self._btn(ttk.Button(top, text='Choose media card...', command=self.choose_card)).pack(side='right')
        self._btn(ttk.Button(top, text='Find cards', command=self.find_cards)).pack(side='right', padx=6)

        bar = ttk.Frame(self, padding=(16, 4))
        bar.pack(fill='x')
        self._btn(ttk.Button(bar, text='+ Add media files...', command=self.pick_files)).pack(side='left')
        self._btn(ttk.Button(bar, text='+ Add a folder...', command=self.pick_folder)).pack(side='left', padx=6)
        self._btn(ttk.Button(bar, text='Remove from list', command=self.remove_selected)).pack(side='left', padx=6)
        ttk.Label(bar, text='Nothing is copied until you press "Add to media card".',
                  style='Muted.TLabel').pack(side='right')

        mid = ttk.Frame(self, padding=(16, 6))
        mid.pack(fill='both', expand=True)
        cols = ('kind', 'goes', 'size', 'what')
        self.tree = ttk.Treeview(mid, columns=cols, selectmode='extended')
        for c, t, w in (('#0', 'FILE', 220), ('kind', 'TYPE', 90), ('goes', 'GOES TO', 250),
                        ('size', 'SIZE', 80), ('what', 'WHAT HAPPENS', 220)):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, stretch=c in ('#0', 'goes', 'what'))
        self.tree.tag_configure('bad', foreground=BAD)
        self.tree.bind('<<TreeviewSelect>>', lambda e: self.show_selected())

        self.side = ttk.Frame(mid, style='Panel.TFrame', padding=14, width=320)
        self.side.pack(side='right', fill='y', padx=(12, 0))
        self.side.pack_propagate(False)
        self.scroll = ttk.Scrollbar(mid, orient='vertical', command=self.tree.yview, style='List.Vertical.TScrollbar')
        self.tree.configure(yscrollcommand=self.scroll.set)
        self.scroll.pack(side='right', fill='y')
        self.tree.pack(side='left', fill='both', expand=True)

        hints = ttk.Frame(self, padding=(16, 0))
        hints.pack(side='bottom', fill='x', before=mid)
        self.pos = ttk.Label(hints, text='', style='Muted.TLabel')
        self.pos.pack(side='left')
        ttk.Label(hints, text='Keys: Up/Down move   R remove', style='Muted.TLabel').pack(side='right')
        bottom = ttk.Frame(self, padding=(16, 6, 16, 14))
        bottom.pack(side='bottom', fill='x', before=hints)  # the bottom rows keep their room; the list shrinks
        self.summary = ttk.Label(bottom, text='', style='Muted.TLabel')
        self.summary.pack(side='left')
        self.go = ttk.Button(bottom, text='Add to media card', style='Go.TButton', command=self.add_to_card)
        self.go.pack(side='right')
        self.stop_btn = ttk.Button(bottom, text='Stop', command=self.ask_stop)
        self.bar = ttk.Progressbar(bottom, length=220, maximum=1.0)
        self.show_selected()
        self.refresh()

    def _btn(self, b):
        self.buttons.append(b)
        return b

    # ---- cards ----
    def find_cards(self):
        cards = mc.find_media_cards()
        self.card = cards[0] if cards else ''
        games = core.find_cards()
        self.games_card = games[0] if games else ''
        self.show_cards()
        self.refresh()

    def choose_card(self):
        root = filedialog.askdirectory(title='Choose the MEDIA card (the second card, or an empty one)')
        if not root:
            return
        root = os.path.normpath(root)
        if core.is_card(root):
            messagebox.showwarning('That is the games card', 'That card holds the games ("roms" and "frogui"). '
                                   'Choose the second card, the one for music, videos and books.')
            return
        if not mc.is_media_card(root) and os.listdir(root):
            if not messagebox.askyesno('Use this folder?', f'{root} is not empty and has no Music, Videos or '
                                       'Books folder yet.\n\nUse it as the media card? Folders are only made '
                                       'when you press "Add to media card"; nothing there is changed.'):
                return
        self.card = root
        self.show_cards()
        self.refresh()

    def show_cards(self):
        def free(root):
            try:
                return human(core.free_bytes(root)) + ' free'
            except OSError:
                return 'not readable'
        media = f'Media card: {self.card}  ({free(self.card)})' if self.card else \
            'Media card: none found (put it in, then Find cards, or Choose media card)'
        games = f'Games card (backgrounds): {self.games_card}' if self.games_card else \
            'Games card (backgrounds): not in the PC'
        self.card_label.config(text=media + '\n' + games)

    # ---- the list ----
    def pick_files(self):
        self.add_paths(filedialog.askopenfilenames(title='Pick videos, books, music or pictures for backgrounds'))

    def pick_folder(self):
        folder = filedialog.askdirectory(title='Pick a folder (a series, a book folder, an album...)')
        if folder:
            self.add_paths([folder])

    def add_paths(self, paths):
        if not paths or self.busy:
            return
        self.set_busy(True, f'Reading {len(paths)} item(s)...')

        def work():
            try:
                self.q.put(('gathered', mc.gather(list(paths)), ''))
            except Exception as e:  # noqa: BLE001 - reported in the window
                self.q.put(('gathered', [], str(e) or type(e).__name__))
        threading.Thread(target=work, daemon=True).start()

    def got_items(self, new, error):
        self.set_busy(False)
        known = {os.path.normcase(i.source) for i in self.items}
        for it in new:
            if os.path.normcase(it.source) in known:
                continue
            known.add(os.path.normcase(it.source))
            self.items.append(it)
            if it.kind == 'video' and it.series and it.series not in self.series:
                intro = mc.intro_from_chapters(it.info.get('chapters', []))
                self.series[it.series] = {'intro': (intro['start'], intro['length']) if intro else None,
                                          'complete': True, 'picture': ''}
        if error:
            messagebox.showerror('Could not read', error)
        self.refresh()

    def selected(self):
        return [self.items[int(i)] for i in self.tree.selection()]

    def remove_selected(self):
        chosen = self.selected()
        if not chosen:
            return
        at = min(self.items.index(i) for i in chosen)
        sel = set(map(id, chosen))
        self.items = [i for i in self.items if id(i) not in sel]
        # the next line is selected, so R can be pressed again and again
        self.refresh(keep={str(min(at, len(self.items) - 1))} if self.items else set(), show=True)

    def check(self):
        """Problems worked out again: on the card already, twice in the list, too big, missing tools."""
        seen = {}
        for it in self.items:
            if it.problem.startswith('half-copied') or it.problem in ('already on the card', 'picked twice',
                                                                     'the picture size cannot be read', 'no card', 'too big for the card (4 GB a file)',
                              'needs FFmpeg', 'games card not in the PC'):
                it.problem = ''
            if it.kind == 'skip' or it.problem:
                continue
            if it.kind in ('video', 'music') and not self.ffmpeg and (it.kind == 'video' or it.convert):
                it.problem = 'needs FFmpeg'
                continue
            if it.kind == 'video' and (it.width <= 0 or it.height <= 0):
                it.problem = 'the picture size cannot be read'
                continue
            if it.kind == 'video' and estimate(it) > FAT32_MAX:
                it.problem = 'too big for the card (4 GB a file)'
                continue
            root = self.games_card if it.kind == 'background' else self.card
            if not root:
                it.problem = 'games card not in the PC' if it.kind == 'background' else 'no card'
                continue
            dest = os.path.normcase(media_path(root, it))
            there = os.path.exists(dest)
            if it.kind == 'music' and not there:  # the same song filed under another language or genre
                album, song = os.path.split(dest)
                album = os.path.basename(album)
                try:
                    for lang in os.scandir(os.path.join(root, 'Music')):
                        if lang.is_dir() and any(self._same_song(it, os.path.join(g.path, album, song))
                                                 for g in os.scandir(lang.path) if g.is_dir()):
                            there = True
                            break
                except OSError:
                    pass
            if it.kind == 'book' and there:
                try:
                    names = os.listdir(dest)
                    # a book is whole when it has book.json; a chapter or volume when it has its first page
                    marks = ('book.json',) if it.book_kind == 'book' else ('0001.jpg', '0001.png')
                    if names and not any(os.path.exists(os.path.join(dest, m)) for m in marks):
                        it.problem = 'half-copied on the card: delete that folder, then add again'
                        continue
                except OSError:
                    pass
                there = True  # a folder of that name is there (complete, or not readable)
            if there:
                it.problem = 'already on the card'
            elif dest in seen:
                it.problem = 'picked twice'
            else:
                seen[dest] = it

    @staticmethod
    def _same_song(it, path):
        """A song of that name in that album elsewhere on the card, and the same song: same length."""
        if not os.path.isfile(path):
            return False
        try:
            st = os.stat(path)
            if st.st_size == os.path.getsize(it.source):
                return True
        except OSError:
            return False
        key = (path, st.st_size, st.st_mtime)  # probed once, not at every key press
        if key not in DURATIONS:
            try:
                DURATIONS[key] = float(mc.probe(path).get('format', {}).get('duration') or 0)
            except Exception:  # noqa: BLE001
                DURATIONS[key] = -1
        return abs(DURATIONS[key] - it.duration) < 1.5

    def what(self, it):
        if it.problem:
            return it.problem
        if it.kind == 'video':
            try:
                return mc.video_plan(it)['reason']
            except Exception as e:  # noqa: BLE001 - only the text in the list
                return str(e) or 'cannot read this video'
        if it.kind == 'book':
            return f'{it.pages} pages -> pictures ({it.book_kind})'
        if it.kind == 'music':
            how = 'converted to MP3 192k' if it.convert else \
                'copied, tags updated' if mc.needs_retag(it) else 'copied as it is'
            return f'{it.language} / {it.genre}: {how}'
        if it.kind == 'background':
            return f'640x480 ({it.fit})'
        return 'copied as it is'

    def refresh(self, keep=None, rows_only=False, show=False):
        """rows_only: the list itself did not change, so rows are updated in place (the selection, and the
        side panel being typed in, stay as they are)."""
        keep = keep if keep is not None else set(self.tree.selection())
        top = self.tree.yview()[0]
        self.check()
        rows_only = rows_only and len(self.tree.get_children()) == len(self.items)
        if not rows_only:
            self.tree.delete(*self.tree.get_children())
        media_need = games_need = 0
        ready = 0
        for n, it in enumerate(self.items):
            size = estimate(it) if it.kind != 'skip' else 0
            goes = ('games card\\' if it.kind == 'background' else '') + mc.destination(it) \
                if it.kind != 'skip' else ''
            row = dict(text=it.name, values=(KIND_NAMES.get(it.kind, it.kind), goes, human(size) if size else '',
                                             self.what(it)),
                       tags=('bad',) if it.problem or it.kind == 'skip' else ())
            if rows_only:
                self.tree.item(str(n), **row)
            else:
                self.tree.insert('', 'end', iid=str(n), **row)
            if not it.problem and it.kind != 'skip':
                ready += 1
                if it.kind == 'background':
                    games_need += size
                else:
                    media_need += size
        sel = sorted((k for k in keep if self.tree.exists(k)), key=int)
        if sel and not rows_only:
            self.tree.selection_set(sel)
            self.tree.focus(sel[0])
        if not rows_only:
            self.tree.yview_moveto(top)
            if show and sel:
                self.tree.see(sel[0])
        text = f'{len(self.items)} in the list, {ready} ready'
        if ready:
            text += f'  ·  about {human(media_need)} for the media card'
            if self.card:
                try:
                    text += f' ({human(core.free_bytes(self.card))} free)'
                except OSError:
                    pass
            if games_need:
                text += f'  ·  {human(games_need)} of backgrounds'
        if not self.ffmpeg:
            text += '  ·  FFmpeg missing: videos cannot be converted'
        if not self.busy:
            self.summary.config(text=text)
        self.go.config(state='normal' if ready and not self.busy else 'disabled')
        self.show_position()

    # ---- the side panel ----
    def clear_side(self):
        for w in self.side.winfo_children():
            w.destroy()
        self.vars = {}

    def label(self, text, muted=True):
        ttk.Label(self.side, text=text, style='PanelMuted.TLabel' if muted else 'Panel.TLabel',
                  wraplength=290).pack(anchor='w', pady=(6, 0))

    def field(self, key, text, value, attr=None, single=False, width=None):
        """A text box bound to an Item field; an edit goes to every selected item of this kind."""
        self.label(text)
        v = tk.StringVar(value=str(value))
        e = ttk.Entry(self.side, textvariable=v)
        if single and len(self.selected()) > 1:
            e.config(state='disabled')
        e.pack(fill='x')
        self.vars[key] = v
        v.trace_add('write', lambda *a: self.edited(key, attr or key))
        return e

    def choice(self, key, text, values, value, attr=None, typed=False):
        """A list to pick from; typed=True also lets the person type their own (a new genre, say)."""
        self.label(text)
        v = tk.StringVar(value=value)
        c = ttk.Combobox(self.side, textvariable=v, values=values, state='normal' if typed else 'readonly')
        c.pack(fill='x')
        self.vars[key] = v
        v.trace_add('write', lambda *a: self.edited(key, attr or key))
        return c

    def show_position(self):
        rows = self.tree.get_children()
        sel = self.tree.selection()
        if not rows:
            text = ''
        elif len(sel) == 1:
            text = f'{rows.index(sel[0]) + 1} of {len(rows)}'
        elif sel:
            text = f'{len(sel)} picked of {len(rows)}'
        else:
            text = f'{len(rows)} in the list'
        self.pos.config(text=text)

    def show_selected(self):
        self.show_position()
        self.loading = True
        self.clear_side()
        if self.busy:
            ttk.Label(self.side, text='Adding...', style='Panel.TLabel', font=('Segoe UI Semibold', 11)).pack(anchor='w')
            self.label('The list is locked until it is done, so what you confirmed is what gets added.')
            self.loading = False
            return
        items = self.selected()
        self.panel_series = items[0].series if items else ''
        self.series_before = set(self.series) - {self.panel_series}
        if not items:
            ttk.Label(self.side, text='Pick something in the list', style='Panel.TLabel',
                      font=('Segoe UI Semibold', 11)).pack(anchor='w')
            ttk.Label(self.side, text='Videos, PDF books, EPUB/TXT, music and pictures (for backgrounds) can be '
                      'added. Several rows can be picked at once (Ctrl or Shift) to change them together.',
                      style='PanelMuted.TLabel', wraplength=290).pack(anchor='w', pady=(6, 0))
            self.loading = False
            return
        it = items[0]
        kinds = {i.kind for i in items}
        head = it.name if len(items) == 1 else f'{len(items)} picked'
        ttk.Label(self.side, text=head, style='Panel.TLabel', wraplength=290,
                  font=('Segoe UI Semibold', 11)).pack(anchor='w')
        if len(kinds) > 1:
            self.label('Pick rows of one type to change them.')
        elif it.kind == 'video':
            self.video_panel(it, items)
        elif it.kind == 'book':
            self.book_panel(it)
        elif it.kind == 'text':
            self.field('title', 'Title', it.title)
        elif it.kind == 'music':
            self.label(('Converted to MP3 192k, tags kept' if it.convert else 'Copied as it is') +
                       f'\n{it.tags.get("artist", "")} {"-" if it.tags.get("album") else ""} {it.tags.get("album", "")}')
            known = {i.language for i in self.items if i.kind == 'music'}
            self.choice('language', 'Language', sorted(set(mc.MUSIC_LANGUAGES) | known | {mc.OTHER}), it.language,
                        typed=True)
            known = {i.genre for i in self.items if i.kind == 'music'}
            self.choice('genre', 'Genre', sorted(set(mc.MUSIC_GENRES) | known | {mc.OTHER}), it.genre, typed=True)
            self.field('album_dir', 'Album folder', it.album_dir)
            self.label('Goes to Music \\ language \\ genre \\ album. Pick several songs (Ctrl or Shift) to set '
                       'them all at once. The song\'s own tags get the same genre, and the language too (not for M4A, AAC '
                       'or WAV files, which have no language tag).')
        elif it.kind == 'background':
            self.choice('fit', 'Shape', ['fill (crop to the screen)', 'fit (black bars)'],
                        'fill (crop to the screen)' if it.fit == 'fill' else 'fit (black bars)')
            self.background_preview(it)
        elif it.kind == 'skip':
            self.label(it.problem or 'This is not a file the media card can use.')
        self.loading = False

    def video_panel(self, it, items):
        self.label(f'{clock(it.duration)}  ·  {it.width}x{it.height}  ·  about {human(estimate(it))}')
        self.vars['is_series'] = v = tk.BooleanVar(value=bool(it.series))
        ttk.Checkbutton(self.side, text='Part of a series (anime, show)', variable=v, style='Panel.TCheckbutton',
                        command=self.series_toggled).pack(anchor='w', pady=(8, 0))
        if it.series:
            self.field('series', 'Series name', it.series)
            row = ttk.Frame(self.side, style='Panel.TFrame')
            row.pack(fill='x', pady=(6, 0))
            for key, text in (('season', 'Season'), ('episode', 'Episode')):
                box = ttk.Frame(row, style='Panel.TFrame')
                box.pack(side='left', padx=(0, 10))
                ttk.Label(box, text=text, style='PanelMuted.TLabel').pack(anchor='w')
                var = tk.StringVar(value=str(getattr(it, key)))
                sp = ttk.Spinbox(box, from_=0 if key == 'episode' else 1, to=999, width=6, textvariable=var)
                if key == 'episode' and len(items) > 1:
                    sp.config(state='disabled')
                sp.pack()
                self.vars[key] = var
                var.trace_add('write', lambda *a, k=key: self.edited(k, k))
            self.field('ep_title', 'Episode title (optional)', it.ep_title, single=True)
            info = self.series.setdefault(it.series, {'intro': None, 'complete': True, 'picture': ''})
            start, length = info['intro'] or ('', '')
            self.label('Skip intro (the whole series): starts at, lasts seconds')
            row = ttk.Frame(self.side, style='Panel.TFrame')
            row.pack(fill='x')
            for key, val in (('intro_start', clock(start) if start != '' else ''), ('intro_len', length)):
                var = tk.StringVar(value=str(val))
                ttk.Entry(row, textvariable=var, width=8).pack(side='left', padx=(0, 8))
                self.vars[key] = var
                var.trace_add('write', lambda *a: self.intro_edited())
            self.vars['complete'] = c = tk.BooleanVar(value=info['complete'])
            ttk.Checkbutton(self.side, text='Series is complete', variable=c, style='Panel.TCheckbutton',
                            command=self.intro_edited).pack(anchor='w', pady=(6, 0))
            pic = os.path.basename(info['picture']) if info['picture'] else 'a frame from episode 1'
            self.label(f'Series picture: {pic}')
            ttk.Button(self.side, text='Series picture from PC...', style='Small.TButton',
                       command=self.pick_series_picture).pack(anchor='w', pady=(4, 0))
        else:
            self.field('folder', 'Folder on the card (Videos\\...)', it.folder)
        tracks = mc.subtitle_tracks(it.info)
        names = ['None']
        for idx, lang, codec, title in tracks:
            names.append(f'Track {idx + 1}: {lang or "?"} {title or ""} ({codec})'.replace('  ', ' '))
        if it.subs_file:
            names.append(f'File: {os.path.basename(it.subs_file)}')
        current = 'None' if it.subs == -1 else (names[-1] if it.subs == -2 else
                                              next((n for n in names if n.startswith(f'Track {it.subs + 1}:')),
                                                   'None'))
        self.choice('subs', 'Subtitles (burned into the picture)', names, current)
        self.field('description', 'Description (optional)', it.description, single=True)

    def book_panel(self, it):
        self.label(f'{it.pages} pages')
        self.field('title', 'Title', it.title)
        self.field('author', 'Author', it.author)
        kind = next(k for k, v in BOOK_KINDS.items() if v == it.book_kind)
        self.choice('book_kind', 'Kind', list(BOOK_KINDS), kind)
        if it.book_kind == 'manga':
            self.choice('direction', 'Reading direction', ['right to left (Japanese)', 'left to right'],
                        'right to left (Japanese)' if it.direction == 'rtl' else 'left to right')
        if it.book_kind == 'manhwa' or (it.book_kind == 'manga' and it.chapter):
            # text, so a part number can be typed: 12, 12.5, 0.1
            self.field('chapter', 'Chapter number (12, 12.5, 0.1...)', mc.chapter_of(it), single=True)

    def background_preview(self, it):
        try:
            with Image.open(it.source) as im:
                im.thumbnail((290, 218))
                self.thumb = ImageTk.PhotoImage(im.convert('RGB'))
            tk.Label(self.side, image=self.thumb, bg=PANEL).pack(pady=(10, 0))
        except (OSError, ValueError, Image.DecompressionBombError):
            self.label('(no preview)')

    def edited(self, key, attr):
        if self.loading or self.busy:
            return
        raw = self.vars[key].get()
        items = [i for i in self.selected()]
        try:
            if key in ('season', 'episode'):
                value = int(raw)
                if value < 0 or (key == 'season' and value < 1):
                    return
            elif key == 'chapter':
                if not re.fullmatch(r'\s*\d{1,4}(?:\.\d{1,3})?\s*', raw):
                    return  # not a chapter number (yet): wait for the rest of the typing
                value = mc.norm_chapter(raw)
            elif key == 'book_kind':
                value = BOOK_KINDS[raw]
            elif key == 'direction':
                value = 'rtl' if raw.startswith('right') else 'ltr'
            elif key == 'fit':
                value = 'fill' if raw.startswith('fill') else 'fit'
            elif key == 'subs':
                value = -1 if raw == 'None' else -2 if raw.startswith('File:') else int(raw.split(':')[0][6:]) - 1
            else:
                value = raw.strip()
        except (ValueError, KeyError):
            return
        if key in ('language', 'genre'):
            value = ' '.join(value.split())
            if value.islower():
                value = value.title()
        if key in ('series', 'title', 'folder', 'album_dir', 'language', 'genre') and not value:
            return
        lang, title, pos = '', '', 0
        if key == 'subs' and value >= 0 and items:
            first = mc.subtitle_tracks(items[0].info)
            chosen = next((t for t in first if t[0] == value), None)
            if chosen:
                lang, title = chosen[1], (chosen[3] or '').strip().lower()
                same_first = [t for t in first if t[1] == lang and (t[3] or '').strip().lower() == title]
                pos = [t[0] for t in same_first].index(value)
        if key == 'series' and value not in self.series_before:
            # a new name (even one passed through while typing) takes this panel's series settings with it
            base = self.series.get(self.panel_series) or {'intro': None, 'complete': True, 'picture': ''}
            self.series[value] = dict(base)
            self.panel_series = value  # a name that existed before the panel opened is joined as it is
        for n, it in enumerate(items):
            if key == 'subs':
                if value == -2 and not it.subs_file:
                    continue
                if value >= 0 and n:  # other files: the same language, not the same track number
                    tracks = mc.subtitle_tracks(it.info)
                    same = [t for t in tracks if t[1] == lang] if lang else []
                    by_title = [t for t in same if (t[3] or '').strip().lower() == title]
                    if len(by_title) == 1:
                        it.subs = by_title[0][0]
                    elif len(by_title) > 1:  # same name twice (or no names): go by place among them
                        it.subs = by_title[min(pos, len(by_title) - 1)][0]
                    elif same:  # same language, no matching name: the same place among that language's tracks
                        it.subs = same[min(pos, len(same) - 1)][0]
                    else:
                        it.subs = value if not lang and any(t[0] == value for t in tracks) else -1
                    continue
            setattr(it, attr, value)
            if key == 'chapter':
                it.episode = int(value.split('.')[0])
            if key == 'book_kind':
                it.direction = 'rtl' if value == 'manga' else 'ltr'
        self.refresh(rows_only=True)
        if key == 'book_kind':
            self.show_selected()

    def series_toggled(self):
        on = self.vars['is_series'].get()
        for it in self.selected():
            if on and not it.series:
                it.series = mc.guess_series(it.source) or os.path.splitext(it.name)[0]
                if not it.episode:
                    it.episode = 1
                self.series.setdefault(it.series, {'intro': None, 'complete': True, 'picture': ''})
            elif not on:
                it.series = ''
        self.refresh()
        self.show_selected()

    def intro_edited(self):
        if self.loading or self.busy:
            return
        it = self.selected()[0]
        info = self.series.setdefault(it.series, {'intro': None, 'complete': True, 'picture': ''})
        info['complete'] = self.vars['complete'].get()
        try:
            start = seconds_from(self.vars['intro_start'].get())
            length = seconds_from(self.vars['intro_len'].get())
        except ValueError:
            return
        info['intro'] = (start, length) if start is not None and length else None

    def pick_series_picture(self):
        it = self.selected()[0]
        path = filedialog.askopenfilename(title='Picture for the series (wide pictures look best)',
                                          filetypes=[('Pictures', '*.png *.jpg *.jpeg *.webp *.bmp')])
        if path:
            self.series.setdefault(it.series, {'intro': None, 'complete': True, 'picture': ''})['picture'] = path
            self.show_selected()

    # ---- adding ----
    def add_to_card(self):
        if self.busy:
            return
        self.refresh()
        ready = [i for i in self.items if not i.problem and i.kind != 'skip']
        if not ready:
            return
        media = [i for i in ready if i.kind != 'background']
        backs = [i for i in ready if i.kind == 'background']
        try:
            if media and not (os.path.isdir(self.card) and not core.is_card(self.card)):
                raise OSError('The media card is not there any more. Put it back and press Find cards.')
            if backs and not (self.games_card and core.is_card(self.games_card)):
                raise OSError('The games card (for backgrounds) is not there. Put it in and press Find cards.')
            need = int(sum(estimate(i) for i in media) * 1.05)
            if media and need > core.free_bytes(self.card):
                raise OSError(f'These need about {human(need)}, but the media card has '
                              f'{human(core.free_bytes(self.card))} free.')
            gneed = sum(estimate(i) for i in backs)
            if backs and gneed > core.free_bytes(self.games_card):
                raise OSError('The games card is too full for these backgrounds.')
            biggest = max((estimate(i) for i in ready), default=0)
            if biggest * 2 > shutil.disk_usage(self.app.work).free:
                raise OSError('The PC needs more free space to convert these (it works on the PC first).')
        except OSError as e:
            messagebox.showerror('Cannot add', str(e))
            return
        videos = [i for i in ready if i.kind == 'video']
        lines = [f'  {i.name}  ->  {mc.destination(i)}' for i in ready[:12]]
        if len(ready) > 12:
            lines.append(f'  ... and {len(ready) - 12} more')
        note = ''
        if videos:
            hours = sum(i.duration for i in videos) / 3600
            note = (f'\n\n{len(videos)} video(s), {hours:.1f} hours of video: converting takes a while '
                    '(roughly a tenth of the playing time). You can press Stop; what is done stays done.')
        where = []
        if media:
            where.append(f'about {human(sum(estimate(i) for i in media))} to the media card {self.card}')
        if backs:
            where.append(f'{len(backs)} background(s) to the games card {self.games_card}')
        if not messagebox.askyesno('Add to card?', f'Add {len(ready)} item(s): ' + ' and '.join(where) + '?\n\n' +
                                   '\n'.join(lines) + note + '\n\nOnly new files are written; the one '
                                   'exception is the book.json list of a series you add chapters to, which is '
                                   'updated. Nothing else on the cards is replaced or deleted.'):
            return
        plan = {'media': self.card, 'games': self.games_card, 'series': {k: dict(v) for k, v in self.series.items()}}
        self.stop.clear()
        self.set_busy(True, 'Starting...')
        threading.Thread(target=self._add_all, args=(ready, plan), daemon=True).start()

    def _add_all(self, ready, plan):
        """Worker thread: convert on the PC, copy to the card, read back. Talks to the window by the queue."""
        done, failed, warned, log = [], [], [], []
        total = sum(max(estimate(i), 1) for i in ready)
        finished = 0
        for n, it in enumerate(ready, 1):
            if self.stop.is_set():
                break
            weight = max(estimate(it), 1)

            def progress(frac, it=it, n=n, base=finished, weight=weight):
                self.q.put(('progress', (base + weight * min(max(frac, 0), 1)) / total,
                            f'{n} of {len(ready)}: {it.name}  {int(frac * 100)}%'))
            progress(0)
            work = None
            try:
                work = tempfile.mkdtemp(prefix='media', dir=self.app.work)
                written, notes = self._add_one(it, plan, work, progress)
                done.append(it)
                log += [f'added  {p}' for p in written] + [f'note   {it.name}: {w}' for w in notes]
                warned += [(it, w) for w in notes]
            except mc.Stopped:
                log.append(f'stopped {it.name}')
                break
            except Exception as e:  # noqa: BLE001 - one bad file must not stop the rest
                failed.append((it, str(e).strip().splitlines()[-1] if str(e).strip() else type(e).__name__))
                log.append(f'FAILED {it.name}: {e}')
            finally:
                if work:
                    shutil.rmtree(work, ignore_errors=True)
            finished += weight
        self.q.put(('finished', (done, failed, warned, log, self.stop.is_set()), ''))

    def _add_one(self, it, plan, work, progress):
        """Convert on the PC, then copy. The main file(s) are all-or-nothing: if their copy fails, what this
        attempt wrote is removed again (only files it made itself). Extras (poster, covers, series.json, lyrics)
        that fail become notes, because the main file is then already safely on the card.
        Returns (paths written, notes)."""
        card = plan['games'] if it.kind == 'background' else plan['media']
        dest = media_path(card, it)
        written, notes, made_dirs = [], [], []

        def put(src, dst):
            parent = os.path.dirname(dst)
            missing = []
            while parent and not os.path.isdir(parent) and os.path.dirname(parent) != parent:  # stops at a lost drive
                missing.append(parent)
                parent = os.path.dirname(parent)
            made_dirs.extend(missing)  # before the copy: a failed first copy still takes its new folders away
            core.copy_checked(src, dst)
            written.append(dst)

        def extra(what, fn):
            try:
                fn()
            except mc.Stopped:
                raise
            except Exception as e:  # noqa: BLE001 - the main file is on the card; say what is missing
                notes.append(f'{what} not added ({str(e).strip().splitlines()[-1] if str(e).strip() else type(e).__name__})')

        def room_for(paths):
            need = sum(os.path.getsize(p) for p in paths) + 1024 * 1024
            if need > core.free_bytes(card):
                raise OSError(f'the card is full (needs {human(need)}, has {human(core.free_bytes(card))})')

        # 1. make everything on the PC
        main = []   # (source on the PC, place on the card)
        if it.kind == 'video':
            out = os.path.join(work, 'video.mp4')
            try:
                mc.convert_video(it, out, work, progress, self.stop)
            except mc.ConvertError:
                if mc.video_plan(it)['mode'] != 'remux':
                    raise
                it.info['force_convert'] = True  # FFmpeg would not repackage this file: convert it instead
                mc.convert_video(it, out, work, progress, self.stop)
            main = [(out, dest)]
        elif it.kind == 'book':
            out = os.path.join(work, 'book')
            os.makedirs(out)
            mc.render_book(it, out, progress, self.stop)
            names = sorted(n for n in os.listdir(out) if n != 'cover.jpg')
            names = names[1:] + names[:1]  # 0001 goes last: a chapter that has it is whole
            if it.book_kind == 'book':  # one folder holds it all; book.json goes last
                self._write_info(it, 1, os.path.join(out, 'book.json'))
                names += ['cover.jpg', 'book.json']
            main = [(os.path.join(out, n), os.path.join(dest, n)) for n in names]
        elif it.kind == 'music':
            src = it.source
            if it.convert:
                src = os.path.join(work, 'song.mp3')
                mc.run_music(it, src, self.stop)
            elif mc.needs_retag(it):
                tagged = os.path.join(work, 'song' + os.path.splitext(it.source)[1].lower())
                try:
                    mc.run_retag(it, tagged, self.stop)
                    src = tagged
                except mc.ConvertError:
                    notes.append('the new language/genre tags could not be written; copied with its own tags')
            main = [(src, dest)]
        elif it.kind == 'background':
            tmp = os.path.join(work, 'back.jpg')
            mc.make_background(it.source, tmp, it.fit)
            main = [(tmp, dest)]
        else:  # text books
            main = [(it.source, dest)]
        if self.stop.is_set():
            raise mc.Stopped()
        room_for([p for p, _ in main])

        # 2. the main file(s): all or nothing
        try:
            for src, dst in main:
                put(src, dst)
        except BaseException:
            for p in reversed(written):
                try:
                    os.remove(p)
                except OSError:
                    pass
            for d in made_dirs:  # deepest first; only folders this attempt made, and only if empty
                try:
                    os.rmdir(d)
                except OSError:
                    pass
            raise

        if it.kind == 'book' and it.info.get('webtoon_dropped'):
            notes.append(f'{it.info["webtoon_dropped"]} printed web-page page(s) without artwork at the start or '
                         'end were left out')

        # 3. extras
        if plan['media'] and it.kind != 'background':
            readme = os.path.join(plan['media'], 'READ-ME-MEDIA-CARD.txt')
            if not os.path.exists(readme):
                def write_readme():
                    tmp = os.path.join(work, 'readme.txt')
                    with open(tmp, 'w', encoding='utf-8') as f:
                        f.write(mc.readme_text())
                    put(tmp, readme)
                extra('the card read-me', write_readme)
        stem = os.path.splitext(dest)[0]
        if it.kind == 'video':
            def poster():
                if not os.path.exists(stem + '.jpg'):
                    tmp = os.path.join(work, 'poster.jpg')
                    mc.make_poster(main[0][0], tmp, it.duration)
                    put(tmp, stem + '.jpg')
            extra('the poster', poster)
            if it.description and not os.path.exists(stem + '.txt'):
                def about():
                    tmp = os.path.join(work, 'about.txt')
                    with open(tmp, 'w', encoding='utf-8') as f:
                        f.write(it.description.strip() + '\n')
                    put(tmp, stem + '.txt')
                extra('the description', about)
            if it.series:
                self._series_files(it, plan, work, main[0][0], put, extra)
        elif it.kind == 'book' and it.book_kind != 'book':
            self._book_series_files(os.path.dirname(dest), it, work, written, notes, put, extra)
        elif it.kind == 'music':
            lrc = os.path.splitext(it.source)[0] + '.lrc'
            if os.path.isfile(lrc) and not os.path.exists(stem + '.lrc'):
                extra('the lyrics', lambda: put(lrc, stem + '.lrc'))
            cover = os.path.join(os.path.dirname(dest), 'cover.jpg')
            if not os.path.exists(cover):
                def album():
                    tmp = os.path.join(work, 'cover.jpg')
                    if mc.album_cover(it.source, tmp):
                        put(tmp, cover)
                extra('the album cover', album)
        progress(1)
        return written, notes

    @staticmethod
    def _write_info(it, chapters, path):
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(mc.book_info(it, chapters), f, ensure_ascii=False, indent=1)

    def _book_series_files(self, folder, it, work, written, notes, put, extra):
        """The series folder's own cover (if it has none) and its book.json, after a chapter is on the card."""
        cover = os.path.join(folder, 'cover.jpg')
        if not os.path.exists(cover):
            extra('the series cover', lambda: put(os.path.join(work, 'book', 'cover.jpg'), cover))

        def info():
            tmp = os.path.join(work, 'book.json')
            self._write_info(it, mc.count_chapters(folder), tmp)
            target = os.path.join(folder, 'book.json')
            if mc.put_book_json(tmp, target):
                written.append(target)
            else:
                notes.append('the series folder has a book.json made by something else: it was left as it is')
        extra('book.json', info)

    def _series_files(self, it, plan, work, video, put, extra):
        folder = os.path.join(plan['media'], 'Videos', mc.safe_name(it.series))
        info = plan['series'].get(it.series, {'intro': None, 'complete': True, 'picture': ''})
        sj = os.path.join(folder, 'series.json')
        if not os.path.exists(sj):
            def write_json():
                intro = {'start': info['intro'][0], 'length': info['intro'][1]} if info['intro'] else None
                subs = mc.subs_language(it) if it.subs != -1 else ''
                data = mc.series_json(it.series, info['complete'], mc.audio_language(it.info), subs, intro)
                tmp = os.path.join(work, 'series.json')
                with open(tmp, 'w', encoding='utf-8') as f:
                    json.dump(data, f, ensure_ascii=False, indent=1)
                put(tmp, sj)
            extra('series.json', write_json)
        cover = os.path.join(folder, 'cover.jpg')
        if not os.path.exists(cover):
            def key_art():
                tmp = os.path.join(work, 'key.jpg')
                if info['picture']:
                    mc.series_cover_from_picture(info['picture'], tmp)
                else:
                    mc.series_cover(video, tmp, it.duration)
                put(tmp, cover)
            extra('the series picture', key_art)

    def ask_stop(self):
        if self.busy and messagebox.askyesno('Stop?', 'Stop after cleaning up the file being converted now? '
                                             'Everything already added stays on the card.'):
            self.stop.set()
            self.summary.config(text='Stopping...')

    def finished(self, done, failed, warned, log, stopped):
        self.set_busy(False)
        try:
            os.makedirs(LOGS, exist_ok=True)
            stamp = datetime.datetime.now()
            with open(os.path.join(LOGS, f'media-{stamp:%Y-%m-%d}.txt'), 'a', encoding='utf-8') as f:
                f.write(f'--- {stamp:%H:%M:%S}  media card {self.card}\n')
                f.writelines(line + '\n' for line in log)
        except OSError:
            pass
        ids = set(map(id, done))
        self.items = [i for i in self.items if id(i) not in ids]
        self.show_cards()
        self.refresh(keep=set())
        self.show_selected()
        text = f'{len(done)} item(s) added and checked (every file read back).'
        if stopped:
            text += '\n\nStopped: the rest are still in the list.'
        if warned:
            text += '\n\nNotes:\n' + '\n'.join(f'  {i.name}: {w}' for i, w in warned[:10])
        if failed:
            text += '\n\nNot added:\n' + '\n'.join(f'  {i.name}: {why}' for i, why in failed[:10])
        text += '\n\nEject the card safely in Windows before taking it out.'
        (messagebox.showwarning if failed else messagebox.showinfo)('Done', text)

    # ---- busy and the queue ----
    def set_busy(self, busy, text=''):
        self.busy = busy
        for b in self.buttons:
            b.config(state='disabled' if busy else 'normal')
        self.app.media_busy_changed(busy)
        if busy:
            self.bar['value'] = 0
            self.stop_btn.pack(side='right', padx=(0, 8))
            self.bar.pack(side='right', padx=8)
            self.summary.config(text=text)
        else:
            self.stop_btn.pack_forget()
            self.bar.pack_forget()
        self.refresh()
        self.show_selected()

    def _poll(self):
        try:
            while True:
                what, a, b = self.q.get_nowait()
                if what == 'gathered':
                    self.got_items(a, b)
                elif what == 'progress':
                    self.bar['value'] = a
                    self.summary.config(text=b)
                elif what == 'finished':
                    self.finished(*a)
        except queue.Empty:
            pass
        self.after(200, self._poll)
