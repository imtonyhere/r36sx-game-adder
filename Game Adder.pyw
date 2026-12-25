"""Game Adder for the R36SX card: pick games, check the list, press Add to card. Works offline."""
import datetime
import os
import shutil
import sys
import tempfile
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from PIL import ImageTk

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import adder_core as core  # noqa: E402

BG, PANEL, TEXT, MUTED, ACCENT, WARN, BAD = '#0d1220', '#162033', '#f0f3f7', '#b2bac6', '#96d2ff', '#fbbf24', '#ff6b6b'
LOGS = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'logs')
CONSOLE_NAMES = {v[0]: k for k, v in core.CONSOLES.items()}


def human(n):
    for unit in ('bytes', 'KB', 'MB', 'GB'):
        if n < 1024 or unit == 'GB':
            return f'{n:.0f} {unit}' if unit == 'bytes' else f'{n:.1f} {unit}'
        n /= 1024


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title('Game Adder - R36SX')
        self.geometry('1080x620')
        self.minsize(820, 480)
        self.configure(bg=BG)
        self.work = tempfile.mkdtemp(prefix='gameadder_')
        self.games = []
        self.card = ''
        self.preview = None
        self.busy = False
        self.buttons = []
        self._style()
        self._build()
        self.find_card()
        self.protocol('WM_DELETE_WINDOW', self.quit_app)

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
        s.configure('Go.TButton', background=ACCENT, foreground='#0a0c14', font=('Segoe UI Semibold', 11),
                    padding=(18, 8))
        s.map('Go.TButton', background=[('active', '#b9e2ff'), ('disabled', '#2a3448')],
              foreground=[('disabled', '#6a7486')])
        s.configure('Treeview', background=PANEL, fieldbackground=PANEL, foreground=TEXT, rowheight=26,
                    borderwidth=0)
        s.configure('Treeview.Heading', background=BG, foreground=MUTED, font=('Segoe UI Semibold', 9))
        s.map('Treeview', background=[('selected', '#24406a')])
        s.configure('TCombobox', fieldbackground=BG, background=PANEL, foreground=TEXT, arrowcolor=TEXT)
        s.map('TCombobox', fieldbackground=[('readonly', BG), ('disabled', PANEL)],
              foreground=[('readonly', TEXT), ('disabled', '#5a6476')],
              selectbackground=[('readonly', BG)], selectforeground=[('readonly', TEXT)])

    # ---- layout ----
    def _build(self):
        top = ttk.Frame(self, padding=(16, 12, 16, 6))
        top.pack(fill='x')
        ttk.Label(top, text='Game Adder', style='Title.TLabel').pack(side='left')
        self.card_label = ttk.Label(top, text='', style='Muted.TLabel')
        self.card_label.pack(side='left', padx=16)
        self._btn(ttk.Button(top, text='Choose card folder...', command=self.choose_card)).pack(side='right')
        self._btn(ttk.Button(top, text='Find card', command=self.find_card)).pack(side='right', padx=6)

        bar = ttk.Frame(self, padding=(16, 4))
        bar.pack(fill='x')
        self._btn(ttk.Button(bar, text='+ Add game files...', command=self.pick_files)).pack(side='left')
        self._btn(ttk.Button(bar, text='+ Add a folder...', command=self.pick_folder)).pack(side='left', padx=6)
        self._btn(ttk.Button(bar, text='Remove from list', command=self.remove_selected)).pack(side='left', padx=6)
        ttk.Label(bar, text='Games are only copied when you press "Add to card".',
                  style='Muted.TLabel').pack(side='right')

        mid = ttk.Frame(self, padding=(16, 6))
        mid.pack(fill='both', expand=True)
        cols = ('console', 'cover', 'what')
        self.tree = ttk.Treeview(mid, columns=cols, selectmode='browse')
        self.tree.heading('#0', text='GAME')
        self.tree.heading('console', text='CONSOLE')
        self.tree.heading('cover', text='COVER')
        self.tree.heading('what', text='WHAT HAPPENS')
        self.tree.column('#0', width=230)
        self.tree.column('console', width=170)
        self.tree.column('cover', width=110)
        self.tree.column('what', width=300)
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
        self.sel_title.pack(anchor='w', pady=(8, 2))
        ttk.Label(side, text='Console', style='PanelMuted.TLabel').pack(anchor='w', pady=(6, 0))
        self.console_box = ttk.Combobox(side, state='disabled', values=sorted(CONSOLE_NAMES))
        self.console_box.pack(fill='x')
        self.console_box.bind('<<ComboboxSelected>>', lambda e: self.change_console())
        row = ttk.Frame(side, style='Panel.TFrame')
        row.pack(fill='x', pady=(10, 0))
        self.cover_btn = ttk.Button(row, text='Pick cover...', command=self.pick_cover, state='disabled', style='Small.TButton')
        self.cover_btn.pack(side='left')
        self.tile_btn = ttk.Button(row, text='Name tile', command=self.use_tile, state='disabled', style='Small.TButton')
        self.tile_btn.pack(side='left', padx=(6, 0))
        self.tree.pack(side='left', fill='both', expand=True)  # after the panel: the panel keeps its width

        bottom = ttk.Frame(self, padding=(16, 8, 16, 14))
        bottom.pack(fill='x')
        self.summary = ttk.Label(bottom, text='', style='Muted.TLabel')
        self.summary.pack(side='left')
        self.go = ttk.Button(bottom, text='Add to card', style='Go.TButton', command=self.add_to_card)
        self.go.pack(side='right')
        self.refresh()

    def _btn(self, b):
        self.buttons.append(b)
        return b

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
        self.refresh()

    def pick_files(self):
        self.add_paths(filedialog.askopenfilenames(title='Pick game files (or .zip files)'))

    def pick_folder(self):
        folder = filedialog.askdirectory(title='Pick a folder of games')
        if folder:
            self.add_paths([folder])

    def selected(self):
        sel = self.tree.selection()
        return self.games[int(sel[0])] if sel else None

    def remove_selected(self):
        g = self.selected()
        if g:
            self.games.remove(g)
            self.recheck()
            self.refresh()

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

    def refresh(self, keep=None):
        core.recheck_sources(self.games)
        self.tree.delete(*self.tree.get_children())
        for i, g in enumerate(self.games):
            console = core.CONSOLES[g.console][0] if g.console else '?'
            cover = 'your picture' if g.cover else 'name tile'
            tag = 'bad' if g.problem else 'ask' if g.choices else ''
            label = g.name + (f'  (from {g.origin})' if g.origin else '')
            self.tree.insert('', 'end', iid=str(i), text=label,
                             values=(console, '' if g.problem else cover, self.describe(g)), tags=(tag,))
        if keep is not None and keep < len(self.games):
            self.tree.selection_set(str(keep))
        ready = [g for g in self.games if not g.problem]
        skipped = len(self.games) - len(ready)
        text = f'{len(ready)} ready to add'
        if skipped:
            text += f', {skipped} skipped (see the red lines)'
        if ready:
            text += f'   ·   needs about {human(core.bytes_needed(ready))}'
        self.summary.config(text=text if self.games else 'Add games with the buttons above.')
        self.go.config(state='normal' if ready and self.card and not self.busy else 'disabled')
        self.show_selected()

    def show_selected(self):
        g = self.selected()
        on = g is not None and not g.problem and not self.busy
        for w in (self.cover_btn, self.tile_btn):
            w.config(state='normal' if on else 'disabled')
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
        g.console = CONSOLE_NAMES[self.console_box.get()]
        g.choices = []
        self.recheck()
        self.refresh(keep=self.games.index(g))

    def pick_cover(self):
        g = self.selected()
        if not g:
            return
        path = filedialog.askopenfilename(title='Pick a picture for the cover',
                                          filetypes=[('Pictures', '*.png *.jpg *.jpeg *.webp *.bmp *.gif')])
        if path:
            g.cover = path
            self.refresh(keep=self.games.index(g))

    def use_tile(self):
        g = self.selected()
        if g:
            g.cover = ''
            self.refresh(keep=self.games.index(g))

    # ---- adding ----
    def add_to_card(self):
        if self.busy:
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
                    written, warning = core.add_game(self.card, g, self.work)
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
            if g in self.games:
                self.games.remove(g)
        self.set_card(self.card)
        text = f'{len(done)} game(s) added and checked.'
        if warned:
            text += '\n\nNotes:\n' + '\n'.join(f'  {g.name}: {w}' for g, w in warned)
        if failed:
            text += '\n\nNot added:\n' + '\n'.join(f'  {g.name}: {why}' for g, why in failed)
        text += '\n\nEject the card safely in Windows before taking it out.'
        (messagebox.showwarning if failed else messagebox.showinfo)('Done', text)

    def set_busy(self, busy):
        """While adding: every button off and the window cannot be closed."""
        self.busy = busy
        for b in self.buttons:
            b.config(state='disabled' if busy else 'normal')
        self.config(cursor='watch' if busy else '')
        self.refresh()

    def write_log(self, lines):
        os.makedirs(LOGS, exist_ok=True)
        stamp = datetime.datetime.now()
        with open(os.path.join(LOGS, f'added-{stamp:%Y-%m-%d}.txt'), 'a', encoding='utf-8') as f:
            f.write(f'--- {stamp:%H:%M:%S}  card {self.card}\n')
            f.writelines(line + '\n' for line in lines)

    def quit_app(self):
        if self.busy:
            messagebox.showinfo('Still adding', 'Games are being copied. Close the window when it says Done.')
            return
        shutil.rmtree(self.work, ignore_errors=True)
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
