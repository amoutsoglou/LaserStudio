# -*- coding: utf-8 -*-
"""LaserStudio - μοντέρνο θέμα (σκούρο / φωτεινό) και μικρά custom widgets.
Βασίζεται στο ttk 'clam' ώστε να ελέγχουμε όλα τα χρώματα. Χωρίς εξωτερικές εξαρτήσεις."""
import tkinter as tk
from tkinter import ttk, font as tkfont

PALETTES = {
    'dark': dict(
        bg='#12141a', panel='#181b22', card='#1e222b', card2='#262b36', hover='#2f3542',
        border='#2c323e', text='#e7eaf0', muted='#8a93a5', accent='#ff6a2b', accent_hi='#ff8550',
        accent_dim='#3a2418', cyan='#2dd4ef', ok='#22c55e', warn='#f59e0b', bad='#ef4444',
        ws='#0d0f13', bed='#1a1d24', bed_edge='#3a4150', grid_minor='#21252e', grid_major='#2f3542',
        ruler='#6b7385', sel='#2dd4ef', console_bg='#0b0d11', console_fg='#7dffa8'),
    'light': dict(
        bg='#eceff4', panel='#f6f7fa', card='#ffffff', card2='#f0f2f6', hover='#e4e8ef',
        border='#d6dbe4', text='#1a1e26', muted='#6b7280', accent='#ff5a1f', accent_hi='#ff7a45',
        accent_dim='#ffe6db', cyan='#0891b2', ok='#16a34a', warn='#d97706', bad='#dc2626',
        ws='#dfe3ea', bed='#ffffff', bed_edge='#b8c0cc', grid_minor='#f0f2f5', grid_major='#d9dee6',
        ruler='#7b8494', sel='#0a84ff', console_bg='#11141a', console_fg='#7dffa8'),
}

STATE_COLORS = {'Idle': 'ok', 'Run': 'cyan', 'Jog': 'cyan', 'Home': 'cyan', 'Hold': 'warn',
                'Door': 'warn', 'Check': 'warn', 'Alarm': 'bad', 'Sleep': 'muted'}


def pick_font(*names):
    try:
        fams = set(tkfont.families())
    except Exception:
        return names[-1]
    for n in names:
        if n in fams:
            return n
    return names[-1]


class Theme:
    """Κρατά την παλέτα, ρυθμίζει το ttk.Style και ξαναχρωματίζει τα custom tk widgets."""

    def __init__(self, root, mode='dark'):
        self.root = root
        self.mode = mode if mode in PALETTES else 'dark'
        self.p = dict(PALETTES[self.mode])
        self.reg = []          # (widget, {option: palette_key})
        self.hooks = []        # callables(theme) on apply
        self.ui = pick_font('Segoe UI Variable Text', 'Segoe UI', 'Helvetica', 'TkDefaultFont')
        self.mono = pick_font('Cascadia Mono', 'Consolas', 'DejaVu Sans Mono', 'Courier')
        self.sym = pick_font('Segoe UI Symbol', 'Segoe UI', 'DejaVu Sans', self.ui)
        self.style = ttk.Style(root)

    @property
    def dark(self):
        return self.mode == 'dark'

    def __getitem__(self, k):
        return self.p[k]

    def register(self, w, **opts):
        self.reg.append((w, opts))
        self._paint(w, opts)
        return w

    def _paint(self, w, opts):
        try:
            w.configure(**{o: self.p.get(k, k) for o, k in opts.items()})
        except tk.TclError:
            pass

    def set_mode(self, mode):
        self.mode = mode if mode in PALETTES else 'dark'
        self.p = dict(PALETTES[self.mode])
        self.apply()

    # ------------------------------------------------------------------ ttk
    def apply(self):
        p, s, F = self.p, self.style, self.ui
        try:
            s.theme_use('clam')
        except tk.TclError:
            pass
        r = self.root
        r.configure(bg=p['bg'])
        for k, v in (('*Toplevel.background', p['bg']), ('*Menu.background', p['card']),
                     ('*Menu.foreground', p['text']), ('*Menu.activeBackground', p['accent']),
                     ('*Menu.activeForeground', '#ffffff'), ('*Menu.relief', 'flat'),
                     ('*Menu.borderWidth', 0), ('*Menu.font', (F, 10)),
                     ('*TCombobox*Listbox.background', p['card']), ('*TCombobox*Listbox.foreground', p['text']),
                     ('*TCombobox*Listbox.selectBackground', p['accent']),
                     ('*TCombobox*Listbox.selectForeground', '#ffffff'), ('*TCombobox*Listbox.font', (F, 10)),
                     ('*Text.background', p['card2']), ('*Text.foreground', p['text']),
                     ('*Text.insertBackground', p['text']), ('*Listbox.background', p['card2']),
                     ('*Listbox.foreground', p['text'])):
            r.option_add(k, v)

        s.configure('.', background=p['bg'], foreground=p['text'], fieldbackground=p['card2'],
                    bordercolor=p['border'], lightcolor=p['border'], darkcolor=p['border'],
                    troughcolor=p['card2'], selectbackground=p['accent'], selectforeground='#ffffff',
                    insertcolor=p['text'], focuscolor=p['accent'], font=(F, 10), arrowcolor=p['muted'])
        s.map('.', foreground=[('disabled', p['muted'])])
        for name, bg in (('TFrame', p['bg']), ('Panel.TFrame', p['panel']), ('Card.TFrame', p['card']),
                         ('Strip.TFrame', p['card']), ('Header.TFrame', p['panel'])):
            s.configure(name, background=bg)
        s.configure('TLabel', background=p['bg'], foreground=p['text'])
        s.configure('Panel.TLabel', background=p['panel'])
        s.configure('Card.TLabel', background=p['card'])
        s.configure('Muted.Card.TLabel', background=p['card'], foreground=p['muted'], font=(F, 9))
        s.configure('Muted.TLabel', foreground=p['muted'], font=(F, 9))
        s.configure('CardTitle.TLabel', background=p['card'], foreground=p['muted'], font=(F, 9, 'bold'))
        s.configure('Brand.TLabel', background=p['panel'], foreground=p['text'], font=(F, 14, 'bold'))
        s.configure('BrandSub.TLabel', background=p['panel'], foreground=p['muted'], font=(F, 9))
        s.configure('DRO.TLabel', background=p['card2'], foreground=p['cyan'], font=(self.mono, 17, 'bold'))
        s.configure('DROAxis.TLabel', background=p['card2'], foreground=p['muted'], font=(self.mono, 11, 'bold'))
        s.configure('DROSmall.TLabel', background=p['card2'], foreground=p['muted'], font=(self.mono, 9))
        s.configure('DRO.TFrame', background=p['card2'])
        s.configure('Status.TLabel', background=p['panel'], foreground=p['muted'], font=(F, 9), padding=(8, 3))
        s.configure('Status.TFrame', background=p['panel'])

        # buttons
        s.configure('TButton', background=p['card2'], foreground=p['text'], bordercolor=p['border'],
                    lightcolor=p['card2'], darkcolor=p['card2'], relief='flat', padding=(10, 5), font=(F, 10))
        s.map('TButton', background=[('pressed', p['border']), ('active', p['hover'])],
              lightcolor=[('active', p['hover'])], darkcolor=[('active', p['hover'])],
              bordercolor=[('focus', p['accent']), ('active', p['border'])])
        s.configure('Accent.TButton', background=p['accent'], foreground='#ffffff', bordercolor=p['accent'],
                    lightcolor=p['accent'], darkcolor=p['accent'], font=(F, 10, 'bold'))
        s.map('Accent.TButton', background=[('pressed', p['accent']), ('active', p['accent_hi'])],
              lightcolor=[('active', p['accent_hi'])], darkcolor=[('active', p['accent_hi'])],
              bordercolor=[('active', p['accent_hi'])])
        s.configure('Ghost.TButton', background=p['panel'], bordercolor=p['panel'], lightcolor=p['panel'],
                    darkcolor=p['panel'], padding=(8, 4))
        s.map('Ghost.TButton', background=[('active', p['hover'])], bordercolor=[('active', p['hover'])],
              lightcolor=[('active', p['hover'])], darkcolor=[('active', p['hover'])])
        s.configure('Small.TButton', padding=(6, 3), font=(F, 9))
        s.configure('Jog.TButton', padding=(4, 3), font=(self.sym, 11), width=3)
        s.configure('Danger.TButton', background=p['bad'], foreground='#ffffff', bordercolor=p['bad'],
                    lightcolor=p['bad'], darkcolor=p['bad'], font=(F, 10, 'bold'))
        s.map('Danger.TButton', background=[('active', p['bad'])])
        s.configure('Toolbutton', background=p['card2'], padding=(8, 4))
        s.map('Toolbutton', background=[('selected', p['accent']), ('active', p['hover'])],
              foreground=[('selected', '#ffffff')])

        # inputs
        for w in ('TEntry', 'TCombobox', 'TSpinbox'):
            s.configure(w, fieldbackground=p['card2'], foreground=p['text'], bordercolor=p['border'],
                        lightcolor=p['card2'], darkcolor=p['card2'], padding=(6, 3), insertcolor=p['text'],
                        arrowcolor=p['muted'], background=p['card2'])
            s.map(w, bordercolor=[('focus', p['accent'])], lightcolor=[('focus', p['accent'])],
                  fieldbackground=[('readonly', p['card2']), ('disabled', p['card'])],
                  foreground=[('readonly', p['text'])], selectbackground=[('readonly', p['card2'])],
                  selectforeground=[('readonly', p['text'])])
        for w in ('TCheckbutton', 'TRadiobutton'):
            s.configure(w, background=p['bg'], foreground=p['text'], indicatorbackground=p['card2'],
                        indicatorforeground=p['accent'], upperbordercolor=p['border'], lowerbordercolor=p['border'])
            s.map(w, background=[('active', p['bg'])], indicatorbackground=[('selected', p['accent'])],
                  indicatorforeground=[('selected', '#ffffff')])
        s.configure('Card.TCheckbutton', background=p['card'])
        s.map('Card.TCheckbutton', background=[('active', p['card'])])
        s.configure('Strip.TCheckbutton', background=p['card'])
        s.map('Strip.TCheckbutton', background=[('active', p['card'])])

        # containers
        s.configure('TLabelframe', background=p['card'], bordercolor=p['border'], lightcolor=p['card'],
                    darkcolor=p['card'], relief='solid', borderwidth=1)
        s.configure('TLabelframe.Label', background=p['card'], foreground=p['muted'], font=(F, 9, 'bold'))
        s.configure('TNotebook', background=p['card'], bordercolor=p['border'], tabmargins=(4, 4, 4, 0),
                    lightcolor=p['card'], darkcolor=p['card'])
        s.configure('TNotebook.Tab', background=p['card'], foreground=p['muted'], padding=(14, 6),
                    bordercolor=p['card'], lightcolor=p['card'], font=(F, 10))
        s.map('TNotebook.Tab', background=[('selected', p['card2']), ('active', p['hover'])],
              foreground=[('selected', p['text'])], lightcolor=[('selected', p['accent'])],
              bordercolor=[('selected', p['border'])])
        s.configure('TPanedwindow', background=p['bg'])
        s.configure('Sash', sashthickness=6, gripcount=0, background=p['bg'])
        s.configure('TSeparator', background=p['border'])

        # data
        s.configure('Treeview', background=p['card'], fieldbackground=p['card'], foreground=p['text'],
                    bordercolor=p['card'], lightcolor=p['card'], darkcolor=p['card'], rowheight=28, font=(F, 10))
        s.map('Treeview', background=[('selected', p['accent_dim'])], foreground=[('selected', p['text'])])
        s.configure('Treeview.Heading', background=p['card'], foreground=p['muted'], relief='flat',
                    bordercolor=p['card'], lightcolor=p['card'], darkcolor=p['card'], font=(F, 9, 'bold'), padding=(4, 4))
        s.map('Treeview.Heading', background=[('active', p['card2'])])
        s.configure('Horizontal.TProgressbar', troughcolor=p['card2'], background=p['accent'], bordercolor=p['card2'],
                    lightcolor=p['accent'], darkcolor=p['accent'], thickness=8)
        s.configure('Horizontal.TScale', troughcolor=p['card2'], background=p['accent'], bordercolor=p['border'],
                    lightcolor=p['accent'], darkcolor=p['accent'])
        for o in ('Vertical.TScrollbar', 'Horizontal.TScrollbar'):
            s.configure(o, background=p['card2'], troughcolor=p['card'], bordercolor=p['card'],
                        lightcolor=p['card2'], darkcolor=p['card2'], arrowcolor=p['muted'])

        self.reg = [(w, o) for w, o in self.reg if _alive(w)]
        for w, o in self.reg:
            self._paint(w, o)
        for h in self.hooks:
            try:
                h(self)
            except Exception:
                pass
        try:
            self.recolor_menu(r.nametowidget(r['menu']))
        except Exception:
            pass

    def recolor_menu(self, m, seen=None):
        seen = seen or set()
        if str(m) in seen:
            return
        seen.add(str(m))
        p = self.p
        m.configure(bg=p['card'], fg=p['text'], activebackground=p['accent'], activeforeground='#ffffff',
                    selectcolor=p['accent'], relief='flat', bd=0)
        try:
            end = m.index('end')
        except tk.TclError:
            end = None
        for i in range((end or -1) + 1):
            if m.type(i) == 'cascade':
                self.recolor_menu(m.nametowidget(m.entrycget(i, 'menu')), seen)

    def display_color(self, c):
        """Χρώμα layer όπως φαίνεται στο canvas: στο σκούρο θέμα ανοίγει τα πολύ σκούρα χρώματα."""
        if not self.dark:
            return c
        try:
            r, g, b = int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16)
        except Exception:
            return c
        if r + g + b < 40:
            return '#e7eaf0'
        k = 0.35
        return '#%02x%02x%02x' % tuple(int(v + (255 - v) * k) for v in (r, g, b))


def _alive(w):
    try:
        return bool(w.winfo_exists())
    except Exception:
        return False


# ---------------------------------------------------------------------- widgets
class Tooltip:
    def __init__(self, w, text, theme):
        self.w, self.text, self.th, self.tip, self.job = w, text, theme, None, None
        w.bind('<Enter>', self._sched, add='+')
        w.bind('<Leave>', self._hide, add='+')
        w.bind('<ButtonPress>', self._hide, add='+')

    def _sched(self, _e=None):
        self._cancel()
        self.job = self.w.after(450, self._show)

    def _cancel(self):
        if self.job:
            self.w.after_cancel(self.job)
            self.job = None

    def _show(self):
        if self.tip or not self.text:
            return
        p = self.th.p
        x = self.w.winfo_rootx() + self.w.winfo_width() + 6
        y = self.w.winfo_rooty() + 2
        self.tip = t = tk.Toplevel(self.w)
        t.wm_overrideredirect(True)
        t.configure(bg=p['border'])
        tk.Label(t, text=self.text, bg=p['card2'], fg=p['text'], font=(self.th.ui, 9),
                 padx=8, pady=4, justify='left').pack(padx=1, pady=1)
        t.wm_geometry(f'+{x}+{y}')

    def _hide(self, _e=None):
        self._cancel()
        if self.tip:
            self.tip.destroy()
            self.tip = None


class RailButton(tk.Label):
    """Τετράγωνο κουμπί εργαλείου για την αριστερή μπάρα (hover + ενεργή κατάσταση)."""

    def __init__(self, parent, theme, glyph, tip, command, value=None, variable=None):
        super().__init__(parent, text=glyph, font=(theme.sym, 15), width=2, height=1, padx=8, pady=5,
                         cursor='hand2', bd=0)
        self.th, self.cmd, self.value, self.var, self._hov = theme, command, value, variable, False
        self.bind('<Enter>', lambda e: self._set_hover(True))
        self.bind('<Leave>', lambda e: self._set_hover(False))
        self.bind('<ButtonRelease-1>', self._click)
        Tooltip(self, tip, theme)
        theme.hooks.append(lambda th: self.refresh())
        if variable is not None:
            variable.trace_add('write', lambda *a: self.refresh())
        self.refresh()

    def _set_hover(self, h):
        self._hov = h
        self.refresh()

    def _click(self, _e):
        if self.var is not None and self.value is not None:
            self.var.set(self.value)
        if self.cmd:
            self.cmd()

    def refresh(self):
        if not _alive(self):
            return
        p = self.th.p
        active = self.var is not None and self.value is not None and self.var.get() == self.value
        if active:
            self.configure(bg=p['accent'], fg='#ffffff')
        elif self._hov:
            self.configure(bg=p['hover'], fg=p['text'])
        else:
            self.configure(bg=p['panel'], fg=p['muted'])


class Pill(tk.Label):
    """Χρωματιστή «ετικέτα» κατάστασης (π.χ. Idle / Run / Alarm)."""

    def __init__(self, parent, theme, text='', role='muted'):
        super().__init__(parent, text=text, font=(theme.ui, 9, 'bold'), padx=10, pady=2, bd=0)
        self.th, self.role = theme, role
        theme.hooks.append(lambda th: self.set(self.cget('text'), self.role))
        self.set(text, role)

    def set(self, text, role=None):
        if not _alive(self):
            return
        self.role = role or self.role
        p = self.th.p
        col = p.get(self.role, p['muted'])
        self.configure(text=f'● {text}' if not text.startswith('●') else text, bg=p['card2'], fg=col)


class Swatch(tk.Canvas):
    """Στρογγυλό κουμπί χρώματος layer."""

    def __init__(self, parent, theme, color, command, tip='', size=22, bg_key='card'):
        super().__init__(parent, width=size, height=size, highlightthickness=0, bd=0, cursor='hand2')
        self.th, self.color, self.cmd, self.size, self.bg_key, self._hov = theme, color, command, size, bg_key, False
        self.bind('<Enter>', lambda e: self._h(True))
        self.bind('<Leave>', lambda e: self._h(False))
        self.bind('<ButtonRelease-1>', lambda e: command())
        if tip:
            Tooltip(self, tip, theme)
        theme.hooks.append(lambda th: self.draw())
        self.draw()

    def _h(self, v):
        self._hov = v
        self.draw()

    def draw(self):
        if not _alive(self):
            return
        p, s = self.th.p, self.size
        self.configure(bg=p[self.bg_key])
        self.delete('all')
        if self._hov:
            self.create_oval(1, 1, s - 1, s - 1, outline=p['text'], width=2)
        self.create_oval(4, 4, s - 4, s - 4, fill=self.color, outline=p['border'])


def card(parent, theme, title, icon='', expand=False, pady=(0, 8)):
    """Κάρτα με τίτλο. Επιστρέφει το σώμα (Card.TFrame)."""
    outer = tk.Frame(parent, bd=0, highlightthickness=1)
    theme.register(outer, bg='card', highlightbackground='border', highlightcolor='border')
    outer.pack(fill='both' if expand else 'x', expand=expand, pady=pady)
    hdr = ttk.Frame(outer, style='Card.TFrame', padding=(10, 8, 10, 2))
    hdr.pack(fill='x')
    ttk.Label(hdr, text=(icon + '  ' if icon else '') + title.upper(), style='CardTitle.TLabel').pack(side='left')
    body = ttk.Frame(outer, style='Card.TFrame', padding=(10, 4, 10, 10))
    body.pack(fill='both', expand=True)
    body.header = hdr
    return body
