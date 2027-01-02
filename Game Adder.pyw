"""Console Game and Media Adder for the R36SX card: pick games, check the list, press Add to card.
Keys in the lists: Up/Down move, R removes; on the Games tab P changes the picture, N uses the name tile,
C goes back to the picture the game came with.
Works offline; with "Find covers online" ticked it also looks for covers on the internet."""
import datetime
import os
import queue
import shutil
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from PIL import ImageTk

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import adder_core as core  # noqa: E402
import cover_search as cs  # noqa: E402

BG, PANEL, TEXT, MUTED, ACCENT, WARN, BAD = '#0d1220', '#162033', '#f0f3f7', '#b2bac6', '#96d2ff', '#fbbf24', '#ff6b6b'
SEARCHERS = 4  # games searched online at the same time (more would risk Bing refusing)
LOGS = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'logs')
CONSOLE_NAMES = {v[0]: k for k, v in core.CONSOLES.items()}


def human(n):
    for unit in ('bytes', 'KB', 'MB', 'GB'):
        if n < 1024 or unit == 'GB':
            return f'{n:.0f} {unit}' if unit == 'bytes' else f'{n:.1f} {unit}'
        n /= 1024


def step_list(tree, step):
    """Move the selection one line up or down and keep it in view (both tabs use this)."""
    rows = tree.get_children()
    if not rows:
        return
    sel = tree.selection()
    if sel:
        at = rows.index(sel[-1] if step > 0 else sel[0]) + step
    else:
        at = 0 if step > 0 else len(rows) - 1
    at = max(0, min(len(rows) - 1, at))
    tree.selection_set(rows[at])
    tree.focus(rows[at])
    tree.see(rows[at])


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title('Console Game and Media Adder - R36SX')
        self.geometry('1180x680')
        self.minsize(820, 480)
        self.configure(bg=BG)
        self.work = tempfile.mkdtemp(prefix='gameadder_')
        self.games = []
        self.card = ''
        self.preview = None
        self.picker = None      # the Change cover window while it is open
        self.busy = False
        self.buttons = []
        self.online = tk.BooleanVar(value=True)
        self.online_on = threading.Event()  # what the search thread reads (Tk is main-thread only)
        self.online_on.set()
        self.jobs, self.results = queue.Queue(), queue.Queue()
        for _ in range(SEARCHERS):  # several games are searched at the same time
            threading.Thread(target=self._search_worker, daemon=True).start()
        self._style()
        self._build()
        self.find_card()
        self.protocol('WM_DELETE_WINDOW', self.quit_app)
        self.after(150, self._poll)

    # ---- look ----
    def _style(self):
        s = ttk.Style(self)
        s.theme_use('clam')
        s.configure('.', background=BG, foreground=TEXT, font=('Segoe UI', 10))
        s.configure('TFrame', background=BG)
        s.configure('Panel.TFrame', background=PANEL)
        s.configure('TLabel', background=BG, foreground=TEXT)
        s.configure('Panel.TLabel', background=PANEL, foreground=TEXT)
        s.configure('Muted.TLabel', background=BG, foreground=MUTED)
        s.configure('PanelMuted.TLabel', background=PANEL, foreground=MUTED)
        s.configure('Title.TLabel', background=BG, foreground=TEXT, font=('Segoe UI Semibold', 16))
        s.configure('TButton', background=PANEL, foreground=TEXT, borderwidth=1, focusthickness=2,
                    focuscolor=ACCENT, padding=(12, 6))
        s.map('TButton', background=[('active', '#22304a'), ('disabled', BG)],
              foreground=[('disabled', '#5a6476')])
        s.configure('Small.TButton', padding=(8, 6))
        s.configure('Row.TButton', padding=(2, 6))
        s.configure('TCheckbutton', background=BG, foreground=TEXT)
        s.map('TCheckbutton', background=[('active', BG)])
        s.configure('Panel.TCheckbutton', background=PANEL, foreground=TEXT)
        s.map('Panel.TCheckbutton', background=[('active', PANEL)])
        s.configure('TNotebook', background=BG, borderwidth=0)
        s.configure('TNotebook.Tab', background=PANEL, foreground=MUTED, padding=(14, 6), font=('Segoe UI Semibold', 10))
        s.map('TNotebook.Tab', background=[('selected', BG)], foreground=[('selected', ACCENT)])
        s.configure('TEntry', fieldbackground=BG, foreground=TEXT, insertcolor=TEXT)
        s.configure('TSpinbox', fieldbackground=BG, foreground=TEXT, arrowcolor=TEXT, insertcolor=TEXT)
        s.configure('Horizontal.TProgressbar', background=ACCENT, troughcolor=PANEL)
        s.configure('Thumb.TButton', padding=2)
        s.configure('Go.TButton', background=ACCENT, foreground='#0a0c14', font=('Segoe UI Semibold', 11),
                    padding=(18, 8))
        s.map('Go.TButton', background=[('active', '#b9e2ff'), ('disabled', '#2a3448')],
              foreground=[('disabled', '#6a7486')])
        s.configure('Treeview', background=PANEL, fieldbackground=PANEL, foreground=TEXT, rowheight=26,
                    borderwidth=0)
        s.configure('Treeview.Heading', background=BG, foreground=MUTED, font=('Segoe UI Semibold', 9))
        s.map('Treeview', background=[('selected', '#24406a')])
        s.configure('List.Vertical.TScrollbar', background='#8494b2', troughcolor='#0a0f1a', bordercolor=BG,
                    arrowcolor=TEXT, lightcolor='#8494b2', darkcolor='#8494b2', arrowsize=18, gripcount=0)
        s.map('List.Vertical.TScrollbar', background=[('active', ACCENT), ('pressed', ACCENT)])
        s.configure('TCombobox', fieldbackground=BG, background=PANEL, foreground=TEXT, arrowcolor=TEXT)
        s.map('TCombobox', fieldbackground=[('readonly', BG), ('disabled', PANEL)],
              foreground=[('readonly', TEXT), ('disabled', '#5a6476')],
              selectbackground=[('readonly', BG)], selectforeground=[('readonly', TEXT)])

    # ---- layout ----
    def _build(self):
        book = ttk.Notebook(self)
        book.pack(fill='both', expand=True)
        page = ttk.Frame(book)
        book.add(page, text='  Games  ')
        self.media = None
        try:
            import media_tab  # noqa: PLC0415 - the Games tab still works if the Media tab cannot load
            self.media = media_tab.MediaTab(book, self)
            book.add(self.media, text='  Media  ')
        except Exception as e:  # noqa: BLE001
            err = ttk.Frame(book, padding=20)
            ttk.Label(err, text=f'The Media tab could not start: {e}', style='Muted.TLabel').pack(anchor='w')
            book.add(err, text='  Media  ')
        self.book = book
        top = ttk.Frame(page, padding=(16, 12, 16, 6))
        top.pack(fill='x')
        # buttons first: when the window is narrow the card line shrinks, never the buttons
        self._btn(ttk.Button(top, text='Choose card folder...', command=self.choose_card)).pack(side='right')
        self._btn(ttk.Button(top, text='Find card', command=self.find_card)).pack(side='right', padx=6)
        ttk.Label(top, text='Console Game and Media Adder', style='Title.TLabel').pack(side='left')
        self.card_label = ttk.Label(top, text='', style='Muted.TLabel')
        self.card_label.pack(side='left', padx=16)

        bar = ttk.Frame(page, padding=(16, 4))
        bar.pack(fill='x')
        self._btn(ttk.Button(bar, text='+ Add game files...', command=self.pick_files)).pack(side='left')
        self._btn(ttk.Button(bar, text='+ Add a folder...', command=self.pick_folder)).pack(side='left', padx=6)
        self._btn(ttk.Button(bar, text='Remove from list', command=self.remove_selected)).pack(side='left', padx=6)
        ttk.Checkbutton(bar, text='Find covers online', variable=self.online,
                        command=self.online_changed).pack(side='left', padx=(14, 0))
        ttk.Label(bar, text='Games are only copied when you press "Add to card".',
                  style='Muted.TLabel').pack(side='right')

        mid = ttk.Frame(page, padding=(16, 6))
        mid.pack(fill='both', expand=True)
        cols = ('console', 'cover', 'what')
        self.tree = ttk.Treeview(mid, columns=cols, selectmode='browse')
        self.tree.heading('#0', text='GAME')
        self.tree.heading('console', text='CONSOLE')
        self.tree.heading('cover', text='COVER')
        self.tree.heading('what', text='WHAT HAPPENS')
        self.tree.column('#0', width=230)
        self.tree.column('console', width=170)
        self.tree.column('cover', width=150)
        self.tree.column('what', width=260)
        self.tree.tag_configure('bad', foreground=BAD)
        self.tree.tag_configure('ask', foreground=WARN)
        self.tree.bind('<<TreeviewSelect>>', lambda e: self.show_selected())

        side = ttk.Frame(mid, style='Panel.TFrame', padding=14, width=290)
        side.pack(side='right', fill='y', padx=(12, 0))
        side.pack_propagate(False)
        box = tk.Frame(side, bg=PANEL, width=250, height=250)
        box.pack()
        box.pack_propagate(False)
        self.pic = tk.Label(box, bg=PANEL)
        self.pic.pack(expand=True)
        self.sel_title = ttk.Label(side, text='Pick a game in the list', style='Panel.TLabel',
                                   wraplength=240, font=('Segoe UI Semibold', 11))
        self.sel_title.pack(anchor='w', pady=(4, 0))
        ttk.Label(side, text='Console', style='PanelMuted.TLabel').pack(anchor='w', pady=(4, 0))
        self.console_box = ttk.Combobox(side, state='disabled', values=sorted(CONSOLE_NAMES))
        self.console_box.pack(fill='x')
        self.console_box.bind('<<ComboboxSelected>>', lambda e: self.change_console())
        self.change_btn = ttk.Button(side, text='Change cover...', command=self.change_cover,
                                     state='disabled')
        self.change_btn.pack(fill='x', pady=(6, 0))
        row = ttk.Frame(side, style='Panel.TFrame')
        row.pack(fill='x', pady=(6, 0))
        # three equal buttons in one row, so they all fit in the panel
        self.cover_btn = ttk.Button(row, text='From PC...', command=self.pick_cover, state='disabled', style='Row.TButton')
        self.tile_btn = ttk.Button(row, text='Name tile', command=self.use_tile, state='disabled', style='Row.TButton')
        self.came_btn = ttk.Button(row, text='Came with', command=self.use_came_with, state='disabled',
                                   style='Row.TButton')
        for i, b in enumerate((self.cover_btn, self.tile_btn, self.came_btn)):
            row.columnconfigure(i, weight=1, uniform='cover')
            b.grid(row=0, column=i, sticky='ew', padx=(0 if i == 0 else 4, 0))
        self.scroll = ttk.Scrollbar(mid, orient='vertical', command=self.tree.yview, style='List.Vertical.TScrollbar')
        self.tree.configure(yscrollcommand=self.scroll.set)
        self.scroll.pack(side='right', fill='y')
        self.tree.pack(side='left', fill='both', expand=True)  # after the panel: the panel keeps its width

        hints = ttk.Frame(page, padding=(16, 0))
        hints.pack(side='bottom', fill='x', before=mid)
        self.pos = ttk.Label(hints, text='', style='Muted.TLabel')
        self.pos.pack(side='left')
        ttk.Label(hints, text='Keys: Up/Down move   R remove   P picture   N name tile   C came with',
                  style='Muted.TLabel').pack(side='right')
        bottom = ttk.Frame(page, padding=(16, 6, 16, 14))
        bottom.pack(side='bottom', fill='x', before=hints)  # the bottom rows keep their room; the list shrinks
        self.go = ttk.Button(bottom, text='Add to card', style='Go.TButton', command=self.add_to_card)
        self.go.pack(side='right')
        self.summary = ttk.Label(bottom, text='', style='Muted.TLabel')
        self.summary.pack(side='left', fill='x', expand=True)  # after the button: the button keeps its room
        self.refresh()
        self.bind_all('<Key>', self.on_key, add='+')

    def _btn(self, b):
        self.buttons.append(b)
        return b

    # ---- keys ----
    def on_key(self, e):
        """Up/Down move through the list, R removes, P picture, N name tile. Not while typing in a box,
        not while adding to the card, and only for the tab that is showing."""
        w = self.focus_get()
        if w is None or w.winfo_toplevel() is not self:  # a Change cover window or a message box is open
            return
        if self.grab_current() is not None or (self.picker is not None and self.picker.winfo_exists()):
            return  # the Change cover window is open (it holds the mouse, maybe not the keyboard)
        if w.winfo_class() in ('Entry', 'TEntry', 'TCombobox', 'Spinbox', 'TSpinbox', 'Text'):
            return
        if e.state & 0x4 or e.state & 0x20000:  # Ctrl or Alt held: leave the key to Windows
            return
        key = e.keysym.lower()
        on_games = self.book.index('current') == 0
        target = self if on_games else self.media
        if target is None or getattr(target, 'busy', False):
            return
        if key in ('up', 'down'):
            # the list itself moves on Up/Down when it has the focus and knows its line; otherwise we do it
            if w is not target.tree or not target.tree.focus():
                step_list(target.tree, -1 if key == 'up' else 1)
            return 'break'
        if key == 'r':
            target.remove_selected()
            return 'break'
        if on_games and key == 'p':
            g = self.selected()
            if g and not g.problem:
                self.change_cover() if self.online.get() else self.pick_cover()
            return 'break'
        if on_games and key == 'n':
            self.use_tile()
            return 'break'
        if on_games and key == 'c':
            self.use_came_with()
            return 'break'

    # ---- the card ----
    def set_card(self, root):
        self.card = root
        if root:
            try:
                free = human(core.free_bytes(root))
            except OSError:
                free = 'not readable'
            self.card_label.config(text=f'Card: {root}   ({free} free)')
        else:
            self.card_label.config(text='No card found: put the card in the PC, then press Find card')
        if root:
            self.recheck()
        self.refresh()

    def recheck(self):
        """Duplicate marks worked out again from scratch (after any change to the list)."""
        for g in self.games:
            if g.problem in core.DUPLICATE:
                g.problem = ''
        if self.card:
            core.check_against_card(self.card, self.games)
        self.queue_auto(self.games)  # a game that stopped being a duplicate can now get a cover

    def find_card(self):
        cards = core.find_cards()
        self.set_card(cards[0] if cards else '')

    def choose_card(self):
        root = filedialog.askdirectory(title='Choose the card (the folder that holds "roms")')
        if not root:
            return
        if not core.is_card(root):
            messagebox.showwarning('Not the card', 'That folder has no "roms" and "frogui" folders, '
                                   'so it is not the R36SX card.')
            return
        self.set_card(root)

    # ---- the list ----
    def add_paths(self, paths):
        if not paths:
            return
        self.config(cursor='watch')
        self.update_idletasks()
        try:
            new = core.gather(paths, self.work)
        finally:
            self.config(cursor='')
        self.games += new
        self.recheck()
        self.queue_auto(new)
        self.refresh()

    def pick_files(self):
        self.add_paths(filedialog.askopenfilenames(title='Pick game files (or .zip files)'))

    def pick_folder(self):
        folder = filedialog.askdirectory(title='Pick a folder of games')
        if folder:
            self.add_paths([folder])

    def selected(self):
        sel = self.tree.selection()
        return self.games[int(sel[0])] if sel and int(sel[0]) < len(self.games) else None

    def at(self, g):
        """Where this very game is in the list (not an equal-looking one), or None."""
        return next((i for i, x in enumerate(self.games) if x is g), None)

    # ---- covers from the internet ----
    # cover_from: ''         nothing chosen yet (may be searched)
    #             'searching' a search is running or waiting
    #             'online'    found by the automatic search
    #             'none'      searched, nothing found          'failed' the search could not reach the internet
    #             'picked'    chosen in Change cover            'pc'     a picture from the PC
    #             'tile'      the person chose the name tile   (the last three are never replaced)
    #             'pack'      a picture that came with the game (beside it, in its .zip, or in an IMAGES folder)
    #             'nonefound' / 'nonenet'  the search found nothing / could not reach the internet, so the
    #                         picture the game came with is shown; searched again like 'none' / 'failed'
    RESEARCH = ('online', 'none', 'failed', 'searching', 'nonefound', 'nonenet')

    def queue_auto(self, games):
        """Look online for a cover for every listed game that has none and no choice of its own."""
        if not self.online.get():
            return
        for g in games:
            if not g.problem and not g.cover and g.cover_from == '':
                g.cover_from = 'searching'
                g.search_seq = getattr(g, 'search_seq', 0) + 1
                self.jobs.put((g, g.search_seq, g.name, g.title, g.console))

    def _search_worker(self):
        """One game at a time per searcher (SEARCHERS run together), away from the window so it never freezes. Reads only what was handed
        to it when the job was made, and the online_on flag."""
        while True:
            g, seq, name, title, console = self.jobs.get()
            if not self.online_on.is_set():
                continue
            path, source, sugg, state = None, '', None, 'none'
            try:
                sugg = cs.Suggestions(title, console)
                im, source = cs.auto_cover(name, title, console, sugg, keep_going=self.online_on.is_set)
                if im is not None:
                    path = os.path.join(tempfile.mkdtemp(prefix='web', dir=self.work), 'cover.png')
                    im.save(path)
                    state = 'online'
            except cs.Offline:
                path, state = None, 'failed'
            except Exception:
                path, state = None, 'failed'
            if not sugg or not sugg.items:
                sugg = None  # an empty or failed answer is not kept: Change cover asks again
            self.results.put((g, seq, path, source, sugg, state))

    def _poll(self):
        changed = False
        while True:
            try:
                g, seq, path, source, sugg, state = self.results.get_nowait()
            except queue.Empty:
                break
            if self.at(g) is None or g.cover_from != 'searching' or getattr(g, 'search_seq', 0) != seq:
                continue  # removed, chosen by hand, or searched again since (new console)
            if getattr(g, 'suggestions', None) is None:
                g.suggestions = sugg
            if path:
                g.cover, g.cover_from, g.note = path, 'online', source
            elif g.came_with and os.path.isfile(g.came_with):
                # no cover found online: the picture the game came with beats the name tile
                g.cover, g.note = g.came_with, ''
                g.cover_from = 'nonenet' if state == 'failed' else 'nonefound'
            else:
                g.cover_from = state
            changed = True
        self._poll_dirty = getattr(self, '_poll_dirty', False) or changed
        now = time.monotonic()
        if self._poll_dirty and now - getattr(self, '_poll_last', 0) >= 0.5:  # at most twice a second
            self._poll_dirty, self._poll_last = False, now
            sel = self.selected()
            self.refresh(keep=self.at(sel) if sel else None)
        self.after(150, self._poll)

    def online_changed(self):
        if self.online.get():
            self.online_on.set()
            for g in self.games:
                if g.cover_from == 'nonenet':  # try again now (the picture it came with stays until then)
                    g.cover, g.cover_from = '', ''
                elif g.cover_from == 'failed':
                    g.cover_from = ''
            cs.forget_failed_lists()
            self.queue_auto(self.games)
        else:  # stop: empty the waiting list; games still searching keep the name tile
            self.online_on.clear()
            while True:
                try:
                    self.jobs.get_nowait()
                except queue.Empty:
                    break
            for g in self.games:
                if g.cover_from == 'searching':
                    g.cover_from = ''
        self.refresh()

    def change_cover(self):
        g = self.selected()
        if g and not g.problem:
            CoverPicker(self, g)

    def set_cover(self, g, path, source):
        """A cover chosen in the Change cover window (or '' for the name tile)."""
        if self.at(g) is None:
            return
        g.cover, g.cover_from, g.note = path, source, ''
        self.refresh(keep=self.at(g))

    def remove_selected(self):
        g = self.selected()
        if g:
            at = self.at(g)
            del self.games[at]
            self.recheck()
            self.refresh(keep=min(at, len(self.games) - 1) if self.games else None, show=True)

    def describe(self, g):
        if g.problem:
            return 'Skipped: ' + g.problem
        parts = []
        if self.card:
            parts.append('to roms/' + core.target_folder(self.card, g.console))
        if g.fennel:
            parts.append('translated to Lua')
        if g.choices:
            parts.append('check the console')
        if self.card and os.path.exists(core.destination(self.card, g)[1]):
            parts.append('keeps the cover already on the card')
        return ', '.join(parts) or 'ready'

    def refresh(self, keep=None, show=False):
        """keep: line to pick after the rebuild (default: the game picked now). The view stays where it
        was; show=True also scrolls the picked line into view (after a key press)."""
        if keep is None:
            keep = self.at(self.selected()) if self.selected() else None
        top = self.tree.yview()[0]
        core.recheck_sources(self.games)
        self.tree.delete(*self.tree.get_children())
        for i, g in enumerate(self.games):
            console = core.CONSOLES[g.console][0] if g.console else '?'
            cover = {'searching': 'searching...', 'online': 'found online', 'picked': 'chosen online',
                     'none': 'name tile (none found)', 'failed': 'name tile (search failed)',
                     'pc': 'your picture', 'tile': 'name tile', 'pack': 'came with the game',
                     'nonefound': 'came with (none found online)', 'nonenet': 'came with (search failed)'}.get(g.cover_from,
                                                                   'your picture' if g.cover else 'name tile')
            tag = 'bad' if g.problem else 'ask' if g.choices else ''
            label = g.name + (f'  (from {g.origin})' if g.origin else '')
            self.tree.insert('', 'end', iid=str(i), text=label,
                             values=(console, '' if g.problem else cover, self.describe(g)), tags=(tag,))
        if keep is not None and 0 <= keep < len(self.games):
            self.tree.selection_set(str(keep))
            self.tree.focus(str(keep))
        self.tree.yview_moveto(top)
        if show and keep is not None and 0 <= keep < len(self.games):
            self.tree.see(str(keep))
        ready = [g for g in self.games if not g.problem]
        skipped = len(self.games) - len(ready)
        text = f'{len(ready)} ready to add'
        searching = sum(1 for g in ready if g.cover_from == 'searching')
        if searching:
            text += f'   ·   finding covers: {searching} left'
        if skipped:
            text += f', {skipped} skipped (see the red lines)'
        if ready:
            text += f'   ·   needs about {human(core.bytes_needed(ready))}'
        self.summary.config(text=text if self.games else 'Add games with the buttons above.')
        self.go.config(state='normal' if ready and self.card and not self.busy and not searching
                           and not (getattr(self, 'media', None) and self.media.busy) else 'disabled')
        self.show_selected()

    def show_selected(self):
        g = self.selected()
        total = len(self.games)
        self.pos.config(text=(f'{self.at(g) + 1} of {total}' if g else f'{total} in the list') if total else '')
        on = g is not None and not g.problem and not self.busy
        for w in (self.cover_btn, self.tile_btn):
            w.config(state='normal' if on else 'disabled')
        self.change_btn.config(state='normal' if on and self.online.get() else 'disabled')
        self.came_btn.config(state='normal' if on and self.can_go_back(g) else 'disabled')
        movable = g is not None and (not g.problem or g.problem in core.DUPLICATE) and not self.busy
        self.console_box.config(state='readonly' if movable else 'disabled')
        if not g:
            self.pic.config(image='')
            self.sel_title.config(text='Pick a game in the list')
            self.console_box.set('')
            return
        self.sel_title.config(text=g.title if not g.problem else f'{g.name}\n\n{g.problem}')
        self.console_box.set(core.CONSOLES[g.console][0] if g.console else '')
        if g.problem:
            self.pic.config(image='')
            return
        self.preview = ImageTk.PhotoImage(core.make_cover(g))
        self.pic.config(image=self.preview)

    def change_console(self):
        g = self.selected()
        if not g:
            return
        new = CONSOLE_NAMES[self.console_box.get()]
        if (g.parts and new != 'psx') or ((g.console in core.ARCADE_KINDS) != (new in core.ARCADE_KINDS)):
            messagebox.showinfo('Console', 'A PlayStation disc in several files, or an arcade set, keeps its console.')
            self.console_box.set(core.CONSOLES[g.console][0])
            return
        g.console = new
        g.choices = []
        if g.cover_from in self.RESEARCH:  # search again for this console (never a cover chosen by hand)
            g.cover, g.cover_from, g.suggestions = '', '', None
        self.recheck()
        self.queue_auto([g])
        self.refresh(keep=self.at(g))

    def pick_cover(self):
        g = self.selected()
        if not g or g.problem or self.busy:
            return
        path = filedialog.askopenfilename(title='Pick a picture for the cover',
                                          filetypes=[('Pictures', '*.png *.jpg *.jpeg *.webp *.bmp *.gif')])
        if path:
            g.cover, g.cover_from = path, 'pc'
            self.refresh(keep=self.at(g))

    def can_go_back(self, g):
        """The game came with a picture (even a screenshot) that is not its cover right now."""
        return bool(g and g.came_with and os.path.isfile(g.came_with) and g.cover != g.came_with)

    def use_came_with(self):
        """Back to the picture the game came with (beside it, in its .zip, or in an IMAGES folder)."""
        g = self.selected()
        if g and not g.problem and not self.busy and self.can_go_back(g):
            g.cover, g.cover_from, g.note = g.came_with, 'pack', ''
            self.refresh(keep=self.at(g))

    def use_tile(self):
        g = self.selected()
        if g and not g.problem and not self.busy:
            g.cover, g.cover_from = '', 'tile'
            self.refresh(keep=self.at(g))

    # ---- adding ----
    def add_to_card(self):
        if self.busy or (self.media and self.media.busy):
            return
        self.recheck()
        self.refresh()
        ready = [g for g in self.games if not g.problem]
        if not ready or not self.card:
            return
        try:
            present = core.is_card(self.card)
            free = core.free_bytes(self.card) if present else 0
        except OSError:
            present = False
        if not present:
            messagebox.showerror('Card missing', 'The card is not there any more. Put it back and press Find card.')
            return
        need = core.bytes_needed(ready)
        if need > free:
            messagebox.showerror('Not enough space', f'These games need about {human(need)}, '
                                 f'but the card has {human(free)} free.')
            return
        lines = [f'  {g.title}  ->  roms/{core.target_folder(self.card, g.console)}' for g in ready[:15]]
        if len(ready) > 15:
            lines.append(f'  ... and {len(ready) - 15} more')
        if not messagebox.askyesno('Add to card?', f'Add {len(ready)} game(s) to {self.card}?\n\n' +
                                   '\n'.join(lines) + '\n\nOnly new files are written. '
                                   'Nothing on the card is replaced or deleted.'):
            return
        self.set_busy(True)
        done, failed, warned, log = [], [], [], []
        try:
            for i, g in enumerate(ready, 1):
                self.summary.config(text=f'Adding {i} of {len(ready)}: {g.title}')
                self.update_idletasks()
                try:
                    written, warning = self._in_background(core.add_game, self.card, g, self.work)
                    done.append(g)
                    log += [f'added  {p}' for p in written]
                    if warning:
                        warned.append((g, warning))
                        log.append(f'note   {g.name}: {warning}')
                except Exception as e:  # one bad game must not stop the rest
                    failed.append((g, str(e) or type(e).__name__))
                    log.append(f'FAILED {g.name}: {e}')
        finally:
            self.set_busy(False)
        try:
            self.write_log(log)
        except OSError:
            pass  # the games are on the card; only the PC log could not be written
        for g in done:
            i = self.at(g)
            if i is not None:
                del self.games[i]
        self.set_card(self.card)
        text = f'{len(done)} game(s) added and checked.'
        if warned:
            text += '\n\nNotes:\n' + '\n'.join(f'  {g.name}: {w}' for g, w in warned)
        if failed:
            text += '\n\nNot added:\n' + '\n'.join(f'  {g.name}: {why}' for g, why in failed)
        text += '\n\nEject the card safely in Windows before taking it out.'
        (messagebox.showwarning if failed else messagebox.showinfo)('Done', text)

    def _in_background(self, fn, *args):
        """Run fn away from the window (a PlayStation disc takes minutes to copy) while the window keeps
        answering; its result or error comes back here."""
        box = {}
        def run():
            try:
                box['ok'] = fn(*args)
            except BaseException as e:  # noqa: BLE001 - handed back to the caller
                box['err'] = e
        t = threading.Thread(target=run, daemon=True)
        t.start()
        while t.is_alive():
            self.update()
            t.join(0.05)
        if 'err' in box:
            raise box['err']
        return box['ok']

    def set_busy(self, busy):
        """While adding: every button off and the window cannot be closed."""
        self.busy = busy
        for b in self.buttons:
            b.config(state='disabled' if busy else 'normal')
        self.config(cursor='watch' if busy else '')
        try:  # one job on the cards at a time: the Media tab waits while games are copied
            self.book.tab(1, state='disabled' if busy else 'normal')
        except (AttributeError, tk.TclError):
            pass
        self.refresh()

    def write_log(self, lines):
        os.makedirs(LOGS, exist_ok=True)
        stamp = datetime.datetime.now()
        with open(os.path.join(LOGS, f'added-{stamp:%Y-%m-%d}.txt'), 'a', encoding='utf-8') as f:
            f.write(f'--- {stamp:%H:%M:%S}  card {self.card}\n')
            f.writelines(line + '\n' for line in lines)

    def media_busy_changed(self, busy):
        """While the Media tab adds, the Games tab waits (one job on the cards at a time)."""
        for b in self.buttons:
            b.config(state='disabled' if busy or self.busy else 'normal')
        self.go.config(state='disabled' if busy else 'normal')
        if not busy:
            self.refresh()

    def quit_app(self):
        if self.media and self.media.busy:
            messagebox.showinfo('Still adding', 'Media is being converted and copied. Press Stop, or close the '
                                'window when it says Done.')
            return
        if self.busy:
            messagebox.showinfo('Still adding', 'Games are being copied. Close the window when it says Done.')
            return
        shutil.rmtree(self.work, ignore_errors=True)
        self.destroy()


class CoverPicker(tk.Toplevel):
    """Change cover: ten pictures from the search; Reroll shows the next ten. A click uses one."""
    THUMB = 116

    def __init__(self, app, game):
        super().__init__(app)
        self.app, self.game = app, game
        self.title(f'Change cover - {game.title}')
        self.configure(bg=BG)
        self.resizable(False, False)
        self.transient(app)
        self.grab_set()
        app.picker = self
        self.after(50, self.focus_force)  # the keyboard goes to this window too, not the list behind it
        self.token = 0          # results of an older batch are ignored
        self.images = []        # keeps the previews alive
        self.batch = []
        self.q = queue.Queue()
        self.pool = ThreadPoolExecutor(max_workers=5)
        if getattr(game, 'suggestions', None) is None or game.suggestions.query != cs.query_for(game.title, game.console):
            game.suggestions = None
        else:
            game.suggestions.restart()  # each opening starts from the first ten
        self.first_load = True

        head = ttk.Frame(self, padding=(16, 12, 16, 4))
        head.pack(fill='x')
        ttk.Label(head, text=game.title, font=('Segoe UI Semibold', 13)).pack(anchor='w')
        self.status = ttk.Label(head, text='', style='Muted.TLabel')
        self.status.pack(anchor='w')
        grid = ttk.Frame(self, padding=(16, 6))
        grid.pack()
        self.cells = []
        for i in range(10):
            b = tk.Button(grid, bg=PANEL, activebackground='#24406a', relief='flat', bd=0,
                          width=self.THUMB, height=self.THUMB, highlightthickness=2,
                          highlightbackground=PANEL, highlightcolor=ACCENT, cursor='hand2',
                          command=lambda k=i: self.choose(k))
            b.grid(row=i // 5, column=i % 5, padx=4, pady=4)
            self.cells.append(b)
        foot = ttk.Frame(self, padding=(16, 8, 16, 14))
        foot.pack(fill='x')
        self.reroll_btn = ttk.Button(foot, text='Reroll (10 more)', command=self.load)
        self.reroll_btn.pack(side='left')
        ttk.Button(foot, text='From PC...', command=self.from_pc).pack(side='left', padx=6)
        ttk.Button(foot, text='Name tile', command=self.tile).pack(side='left')
        if app.can_go_back(game):
            ttk.Button(foot, text='Picture it came with', command=self.came_with).pack(side='left', padx=6)
        ttk.Button(foot, text='Close', command=self.close).pack(side='right')
        self.protocol('WM_DELETE_WINDOW', self.close)
        self.after(100, self._poll)
        self.load()

    def load(self):
        """The next ten results: the list first, then each preview as it arrives."""
        self.token += 1
        token = self.token
        self.batch = []
        self.images = [None] * 10
        blank = tk.PhotoImage(width=self.THUMB, height=self.THUMB)
        self._blank = blank
        for b in self.cells:
            b.config(image=blank, state='disabled')
        self.reroll_btn.config(state='disabled')
        self.status.config(text='Searching...')
        game = self.game

        sugg = getattr(game, 'suggestions', None) or cs.Suggestions(game.title, game.console)
        game.suggestions = sugg  # set here, on the main thread

        def work():
            try:
                batch = sugg.next_ten()
            except Exception:
                self.q.put((token, 'list', None))
                return
            self.q.put((token, 'list', batch))
            for k, (full, small) in enumerate(batch):
                self.pool.submit(lambda k=k, small=small, full=full:
                                 self.q.put((token, 'thumb', (k, cs.fetch_image(small) or cs.fetch_image(full)))))
        threading.Thread(target=work, daemon=True).start()

    def _poll(self):
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        while True:
            try:
                token, kind, value = self.q.get_nowait()
            except queue.Empty:
                break
            if token != self.token:
                continue
            if kind == 'list':
                if value is None:
                    self.status.config(text='No internet, or the search did not answer. Try Reroll in a moment.')
                elif not value:
                    self.status.config(text='Nothing found for this name. Try From PC or the name tile.')
                else:
                    self.batch = value
                    self.status.config(text='Click a picture to use it as the cover.')
                self.reroll_btn.config(state='normal')
            elif kind == 'thumb':
                k, im = value
                if im is not None and k < len(self.cells):
                    im = im.copy()
                    im.thumbnail((self.THUMB, self.THUMB))
                    self.images[k] = ImageTk.PhotoImage(im)
                    self.cells[k].config(image=self.images[k], state='normal')
            elif kind == 'full':
                self.got_full(value)
        self.after(100, self._poll)

    def choose(self, k):
        if k >= len(self.batch) or self.images[k] is None:
            return
        full, small = self.batch[k]
        self.status.config(text='Getting the full picture...')
        token = self.token
        self.pool.submit(lambda: self.q.put((token, 'full', cs.best_picture(full, small))))

    def got_full(self, im):
        if im is None:
            self.status.config(text='That picture would not download. Pick another one.')
            return
        try:
            path = os.path.join(tempfile.mkdtemp(prefix='web', dir=self.app.work), 'cover.png')
            im.save(path)
        except Exception:
            self.status.config(text='That picture could not be saved. Pick another one.')
            return
        self.app.set_cover(self.game, path, 'picked')
        self.close()

    def from_pc(self):
        path = filedialog.askopenfilename(parent=self, title='Pick a picture for the cover',
                                          filetypes=[('Pictures', '*.png *.jpg *.jpeg *.webp *.bmp *.gif')])
        if path:
            self.app.set_cover(self.game, path, 'pc')
            self.close()

    def tile(self):
        self.app.set_cover(self.game, '', 'tile')
        self.close()

    def came_with(self):
        self.app.set_cover(self.game, self.game.came_with, 'pack')
        self.close()

    def close(self):
        self.token += 1
        self.pool.shutdown(wait=False, cancel_futures=True)
        self.grab_release()
        self.app.picker = None
        self.destroy()


def sharp_on_scaled_screens():
    """Crisp text when Windows display scaling is above 100%."""
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        pass


if __name__ == '__main__':
    sharp_on_scaled_screens()
    App().mainloop()
