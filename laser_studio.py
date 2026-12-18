#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
LaserStudio - σχεδίαση και έλεγχος laser για μηχανήματα GRBL 1.1 (Ortur, Atomstack, Sculpfun, xTool κ.ά.).
Ροή εργασίας εμπνευσμένη από Vectric Aspire (σχεδίαση/διανύσματα/offset/trace)
και LightBurn (layers χρωμάτων, Line/Fill/Image, frame, streaming GRBL).
Γραμμένο από την αρχή - δεν περιέχει κώδικα τρίτων εφαρμογών.
"""
import base64, collections, copy, io, json, math, os, queue, threading, time
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import numpy as np
from ls_i18n import T
from PIL import Image, ImageOps, ImageTk

try:
    import serial
    import serial.tools.list_ports
except ImportError:
    serial = None

# Import extra modules
import ls_extras as LSE
import ls_machines as LSM
import ls_theme as LST

APP = 'LaserStudio'
CFG_PATH = os.path.join(os.path.expanduser('~'), 'laserstudio_settings.json')
AUTOSAVE_PATH = os.path.join(os.path.expanduser('~'), 'laserstudio_autosave.lstudio')
RULER = 22                      # πάχος χαράκων στο canvas (px)
DEFAULT_CFG = {'bed_w': 400.0, 'bed_h': 400.0, 'smax': 1000, 'baud': 115200,
               'travel': 6000, 'return_home': True, 'frame_laser': False,
               'frame_power': 1.0, 'spindle': 'M4', 'clamp': True, 'origin': 'front-left',
               'machine': '', 'head': '', 'watts': 10.0,
               'rotary': False, 'rot_type': 'roller', 'rot_roller_d': 20.0, 'rot_obj_d': 30.0, 'rot_mm_per_rot': 62.83,
               'lang': 'en', 'theme': 'dark'}
LAYER_COLORS = ['#000000', '#0000ff', '#ff0000', '#00a000', '#ff8000',
                '#c000c0', '#008080', '#808000', '#ff3399', '#6060ff']
MODES = ['Line', 'Fill', 'Line+Fill', 'Offset Fill']
ORDERS = ['inner', 'nearest', 'none']
LASER_ON = ['default', 'M4', 'M3']

def _material_presets(cfg):
    """Επιστρέφει λίστα (label, settings dict) για τις ρυθμίσεις υλικών."""
    out = []
    for m in LSM.all_materials():
        s = LSM.scale_setting(m, LSM.head_watts(cfg), cfg.get('travel', 10000))
        label = LSM.mat_label(m)
        if m.get('warn'):
            label += f'  ⚠ {T(m["warn"])}'
        out.append((label, s))
    # Add user editable
    out.append((T('Νέο υλικό...'), {}))
    return out


def load_cfg():
    cfg = dict(DEFAULT_CFG)
    try:
        with open(CFG_PATH, encoding='utf-8') as f:
            cfg.update(json.load(f))
    except Exception:
        pass
    return cfg


def save_cfg(cfg):
    try:
        with open(CFG_PATH, 'w', encoding='utf-8') as f:
            json.dump(cfg, f, indent=2)
    except Exception:
        pass


def default_layer(i):
    return {'name': f'C{i:02d}', 'color': LAYER_COLORS[i], 'mode': 'Line',
            'speed': 1000.0, 'power': 50.0, 'min_power': 0.0, 'passes': 1,
            'interval': 0.1, 'bidir': True, 'overscan': 2.0, 'overscan_pct': 0.0,
            'img_mode': 'Dither', 'negative': False, 'air': False, 'output': True,
            'laser_on': 'default', 'order': 'inner', 'dot_width': 0.0,
            'lead_in': 0.0, 'lead_out': 0.0, 'overcut': 0.0, 'ramp_len': 0.0, 'ramp_min': 20.0,
            'perf': False, 'perf_on': 1.0, 'perf_off': 1.0, 'subs': []}


def fm(v):
    s = f'{v:.3f}'.rstrip('0').rstrip('.')
    return '0' if s in ('', '-0') else s


# --------------------------------------------------------------------------- objects
class Obj:
    _n = 0

    def __init__(self, kind, layer=0):
        Obj._n += 1
        self.id = Obj._n
        self.kind = kind          # 'path' | 'image'
        self.layer = layer
        self.polys = []           # [(np.ndarray Nx2, closed)]
        self.img = None           # PIL 'L'
        self.x = self.y = 0.0
        self.w = self.h = 10.0

    def bbox(self):
        if self.kind == 'image':
            return (self.x, self.y, self.x + self.w, self.y + self.h)
        if not self.polys:
            return (0, 0, 0, 0)
        pts = np.vstack([p for p, _ in self.polys])
        mn, mx = pts.min(0), pts.max(0)
        return (mn[0], mn[1], mx[0], mx[1])

    def map(self, fn):
        self.polys = [(fn(p), c) for p, c in self.polys]

    def translate(self, dx, dy):
        if self.kind == 'image':
            self.x += dx
            self.y += dy
        else:
            self.map(lambda p: p + np.array([dx, dy]))

    def clone(self):
        o = Obj(self.kind, self.layer)
        o.polys = [(p.copy(), c) for p, c in self.polys]
        o.img, o.x, o.y, o.w, o.h = self.img, self.x, self.y, self.w, self.h
        return o

    def to_dict(self):
        d = {'kind': self.kind, 'layer': self.layer}
        if self.kind == 'path':
            d['polys'] = [[p.round(4).tolist(), c] for p, c in self.polys]
        else:
            buf = io.BytesIO()
            self.img.save(buf, 'PNG')
            d.update(img=base64.b64encode(buf.getvalue()).decode(), x=self.x, y=self.y, w=self.w, h=self.h)
        return d

    @staticmethod
    def from_dict(d):
        o = Obj(d['kind'], d.get('layer', 0))
        if o.kind == 'path':
            o.polys = [(np.array(p, float), bool(c)) for p, c in d['polys']]
        else:
            o.img = Image.open(io.BytesIO(base64.b64decode(d['img']))).convert('L')
            o.x, o.y, o.w, o.h = d['x'], d['y'], d['w'], d['h']
        return o


# --------------------------------------------------------------------------- geometry
def rect_poly(x, y, w, h, r=0.0):
    if r <= 0:
        return np.array([[x, y], [x + w, y], [x + w, y + h], [x, y + h]], float)
    r = min(r, w / 2, h / 2)
    pts = []
    for cx, cy, a0 in ((x + w - r, y + r, -90), (x + w - r, y + h - r, 0), (x + r, y + h - r, 90), (x + r, y + r, 180)):
        for a in np.linspace(a0, a0 + 90, 10):
            pts.append((cx + r * math.cos(math.radians(a)), cy + r * math.sin(math.radians(a))))
    return np.array(pts)


def ellipse_poly(cx, cy, rx, ry):
    n = max(24, int(2 * math.pi * max(rx, ry) / 0.5))
    t = np.linspace(0, 2 * math.pi, n, endpoint=False)
    return np.column_stack([cx + rx * np.cos(t), cy + ry * np.sin(t)])


def star_poly(cx, cy, r, n, inner):
    pts = []
    k = 2 * n if inner < 1 else n
    for i in range(k):
        rr = r if (inner >= 1 or i % 2 == 0) else r * inner
        a = math.pi / 2 + i * 2 * math.pi / k
        pts.append((cx + rr * math.cos(a), cy + rr * math.sin(a)))
    return np.array(pts)


def text_polys(text, size, family='DejaVu Sans', bold=False, italic=False):
    from matplotlib.textpath import TextPath
    from matplotlib.font_manager import FontProperties
    fp = FontProperties(family=family, weight='bold' if bold else 'normal', style='italic' if italic else 'normal')
    out = []
    lines = text.split('\n')
    for li, line in enumerate(lines):
        if not line.strip():
            continue
        tp = TextPath((0, -li * size * 1.3), line, size=size, prop=fp)
        for p in tp.to_polygons(closed_only=False):
            p = np.asarray(p, float)
            if len(p) < 2:
                continue
            closed = np.allclose(p[0], p[-1])
            if closed:
                p = p[:-1]
            if len(p) >= 2:
                out.append((p, closed))
    return out


def import_svg(path):
    from svgelements import SVG, Shape, Path as SPath, Move, Close, Line
    svg = SVG.parse(path, reify=True, ppi=96)
    k = 25.4 / 96.0
    polys = []
    for e in svg.elements():
        if not isinstance(e, Shape):
            continue
        try:
            p = SPath(e)
        except Exception:
            continue
        if len(p) == 0:
            continue
        for sub in p.as_subpaths():
            pts, closed = [], False
            for seg in sub:
                if isinstance(seg, Move):
                    if len(pts) > 1:
                        polys.append((np.array(pts), False))
                    pts = [(seg.end.x, seg.end.y)]
                elif isinstance(seg, Close):
                    closed = True
                elif isinstance(seg, Line):
                    pts.append((seg.end.x, seg.end.y))
                else:
                    try:
                        L = seg.length(error=1e-3)
                    except Exception:
                        L = 10
                    n = max(4, int(L / 0.4))
                    for t in np.linspace(0, 1, n + 1)[1:]:
                        q = seg.point(t)
                        pts.append((q.x, q.y))
            if len(pts) > 1:
                a = np.array(pts, float) * k
                a[:, 1] = -a[:, 1]
                if np.allclose(a[0], a[-1]):
                    closed, a = True, a[:-1]
                if len(a) >= 2:
                    polys.append((a, closed))
    return polys


def trace_image(img, width_mm, height_mm=None, thresh=128, invert=False, smooth=1.0, min_area=4):
    import cv2
    g = np.array(img.convert('L'))
    _, bw = cv2.threshold(g, thresh, 255, cv2.THRESH_BINARY if invert else cv2.THRESH_BINARY_INV)
    contours, _ = cv2.findContours(bw, cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)
    if height_mm is None:
        height_mm = width_mm * g.shape[0] / g.shape[1]
    sx = width_mm / g.shape[1]
    sy = height_mm / g.shape[0]
    out = []
    for c in contours:
        if cv2.contourArea(c) < min_area:
            continue
        c = cv2.approxPolyDP(c, smooth, True).reshape(-1, 2)
        if len(c) < 3:
            continue
        out.append((np.column_stack([c[:, 0] * sx, (g.shape[0] - c[:, 1]) * sy]).astype(float), True))
    return out


def offset_polys(polys, dist):
    from shapely.geometry import Polygon, LineString
    from shapely.ops import unary_union
    area = Polygon()
    lines = []
    for p, c in polys:
        if c and len(p) >= 3:
            area = area.symmetric_difference(Polygon(p).buffer(0))
        elif len(p) >= 2:
            lines.append(LineString(p))
    g = unary_union([area] + lines).buffer(dist, join_style=1, quad_segs=16)
    out = []
    geoms = getattr(g, 'geoms', [g])
    for pg in geoms:
        if pg.is_empty or pg.geom_type != 'Polygon':
            continue
        for ring in [pg.exterior] + list(pg.interiors):
            a = np.array(ring.coords)[:-1]
            if len(a) >= 3:
                out.append((a, True))
    return out


def fill_rows(polys, iv):
    edges = []
    for p, c in polys:
        if not c or len(p) < 3:
            continue
        q = np.vstack([p, p[:1]])
        edges.append(np.hstack([q[:-1], q[1:]]))
    if not edges:
        return []
    E = np.vstack(edges)
    x1, y1, x2, y2 = E.T
    ymin, ymax = min(y1.min(), y2.min()), max(y1.max(), y2.max())
    rows = []
    for y in np.arange(ymin + iv / 2, ymax, iv):
        m = ((y1 <= y) & (y2 > y)) | ((y2 <= y) & (y1 > y))
        if not m.any():
            continue
        xs = np.sort(x1[m] + (y - y1[m]) * (x2[m] - x1[m]) / (y2[m] - y1[m]))
        segs = [(xs[i], xs[i + 1]) for i in range(0, len(xs) - 1, 2) if xs[i + 1] - xs[i] > 1e-6]
        if segs:
            rows.append((y, segs))
    return rows


def order_paths(paths, mode='inner'):
    """Σειρά διαδρομών. inner: εσωτερικά σχήματα πρώτα (για κόψιμο) + nearest-neighbour,
    nearest: μόνο nearest-neighbour, none: όπως σχεδιάστηκαν."""
    if not paths:
        return []
    if mode == 'none':
        return list(paths)
    bbs = np.array([[*p.min(0), *p.max(0)] for p, _ in paths])
    closed = np.array([c for _, c in paths])
    depth = np.zeros(len(paths), int)
    cl = np.flatnonzero(closed)
    for i in range(len(paths) if mode == 'inner' else 0):
        b = bbs[i]
        inside = (bbs[cl, 0] <= b[0]) & (bbs[cl, 1] <= b[1]) & (bbs[cl, 2] >= b[2]) & (bbs[cl, 3] >= b[3])
        depth[i] = inside.sum() - (1 if closed[i] else 0)
    out, cur = [], np.zeros(2)
    for d in sorted(set(depth), reverse=True):
        idx = np.flatnonzero(depth == d)
        st = np.array([paths[i][0][0] for i in idx])
        en = np.array([paths[i][0][-1] for i in idx])
        cflag = closed[idx]
        used = np.zeros(len(idx), bool)
        for _ in range(len(idx)):
            d1 = ((st - cur) ** 2).sum(1)
            d2 = np.where(cflag, np.inf, ((en - cur) ** 2).sum(1))
            d1[used] = np.inf
            d2[used] = np.inf
            i1, i2 = int(d1.argmin()), int(d2.argmin())
            if d2[i2] < d1[i1]:
                k, rev = i2, True
            else:
                k, rev = i1, False
            used[k] = True
            p, c = paths[idx[k]]
            if rev:
                p = p[::-1]
            out.append((p, c))
            cur = p[0] if c else p[-1]
    return out


# --------------------------------------------------------------------------- G-code
class GBuild:
    def __init__(self, cfg, off=(0, 0), cap=300000):
        self.L = []
        self.cfg = cfg
        self.ox, self.oy = off
        self.x = self.y = 0.0
        self.ex = self.ey = None
        self.s = None
        self.f = None
        self.t = 0.0
        self.segs = []
        self.seg_t = []           # χρόνος (s) στο τέλος κάθε segment, για slider προεπισκόπησης
        self.cap = cap
        self.smax = cfg['smax']
        self.ky = LSM.rotary_scale(cfg)

    def _xy(self, x, y):
        X, Y = x + self.ox, (y + self.oy) * self.ky
        if self.cfg.get('clamp') and not self.cfg.get('rotary'):
            X = min(max(X, 0), self.cfg['bed_w'])
            Y = min(max(Y, 0), self.cfg['bed_h'])
        p = ''
        if self.ex is None or abs(X - self.ex) > 1e-4:
            p += f' X{fm(X)}'
        if self.ey is None or abs(Y - self.ey) > 1e-4:
            p += f' Y{fm(Y)}'
        self.ex, self.ey = X, Y
        return p

    def _acc(self, x, y, F, S):
        d = math.hypot(x - self.x, y - self.y)
        self.t += d / max(F, 1) * 60
        if len(self.segs) < self.cap and d > 1e-6:
            self.segs.append((self.x, self.y, x, y, S / self.smax))
            self.seg_t.append(self.t)
        self.x, self.y = x, y

    def g0(self, x, y):
        p = self._xy(x, y)
        if p:
            self.L.append('G0' + p)
        self._acc(x, y, self.cfg['travel'], 0)

    def g1(self, x, y, S, F):
        p = self._xy(x, y)
        if not p:
            return
        line = 'G1' + p
        S = int(round(S))
        if S != self.s:
            line += f' S{S}'
            self.s = S
        if F != self.f:
            line += f' F{int(F)}'
            self.f = F
        self.L.append(line)
        self._acc(x, y, F, S)

    def raw(self, s):
        self.L.append(s)
        if s.startswith(('M3', 'M4', 'M5')):
            self.s = None


def _unit(a, b_):
    d = np.asarray(b_, float) - np.asarray(a, float)
    n = math.hypot(*d)
    return d / n if n > 1e-9 else None


def _walk(pts, length):
    """Σημεία κατά μήκος της πολυγραμμής από την αρχή, μέχρι μήκος `length`."""
    out = []
    for i in range(1, len(pts)):
        seg = math.hypot(*(pts[i] - pts[i - 1]))
        if seg >= length:
            if seg > 1e-9:
                out.append(pts[i - 1] + (pts[i] - pts[i - 1]) * (length / seg))
            return out
        out.append(pts[i])
        length -= seg
    return out


def _densify(pts, upto, step=0.5):
    """Πυκνώνει τα πρώτα `upto` mm σε βήματα `step` (για ramp ισχύος)."""
    out, acc = [pts[0]], 0.0
    for i in range(1, len(pts)):
        a, c = pts[i - 1], pts[i]
        seg = math.hypot(*(c - a))
        if acc < upto and seg > step:
            n = int(min(seg, upto - acc) / step)
            for k in range(1, n + 1):
                out.append(a + (c - a) * (k * step / seg))
        out.append(c)
        acc += seg
    return np.array(out)


def emit_lines(b, paths, S, F, L=None):
    """Περιγράμματα. Προαιρετικά (από layer): lead-in/out, overcut, ramp ισχύος, perforation, σειρά."""
    L = L or {}
    lead_in = float(L.get('lead_in', 0) or 0)
    lead_out = float(L.get('lead_out', 0) or 0)
    overcut = float(L.get('overcut', 0) or 0)
    ramp = float(L.get('ramp_len', 0) or 0)
    ramp_min = float(L.get('ramp_min', 20) or 0) / 100
    if L.get('perf'):
        paths = LSE.dash(paths, max(0.05, float(L.get('perf_on', 1.0))), max(0.05, float(L.get('perf_off', 1.0))))
    for p, c in order_paths(paths, L.get('order', 'inner')):
        p = np.asarray(p, float)
        if len(p) < 2:
            continue
        pts = np.vstack([p, p[:1]]) if c else p
        if c and overcut > 0:
            extra = _walk(pts, overcut)
            if extra:
                pts = np.vstack([pts, extra])
        u0 = _unit(pts[1], pts[0])
        if lead_in > 0 and u0 is not None:
            b.g0(*(pts[0] + u0 * lead_in))
            b.g1(*pts[0], S, F)
        else:
            b.g0(*pts[0])
        if ramp > 0:
            pts = _densify(pts, ramp)
            cum = np.r_[0, np.cumsum(np.hypot(*np.diff(pts, axis=0).T))]
            for (x, y), dist in zip(pts[1:], cum[1:]):
                k = min(1.0, dist / ramp)
                b.g1(x, y, S * (ramp_min + (1 - ramp_min) * k), F)
        else:
            for x, y in pts[1:]:
                b.g1(x, y, S, F)
        if lead_out > 0:
            u1 = _unit(pts[-2], pts[-1])
            if u1 is not None:
                b.g1(*(pts[-1] + u1 * lead_out), S, F)


def overscan_mm(L, F):
    """Overscan σε mm. Αν δοθεί %, υπολογίζεται από την ταχύτητα: (F/60 mm/s) × % (όπως στο LightBurn)."""
    pct = float(L.get('overscan_pct', 0) or 0)
    if pct > 0:
        return F / 60.0 * pct / 100.0
    return float(L.get('overscan', 0) or 0)


def emit_fill(b, polys, L, S, F):
    angle = math.radians(L.get('fill_angle', 0))
    cross = L.get('crosshatch', False)
    passes = 2 if cross else 1
    for pass_i in range(passes):
        a = angle + (math.pi / 2 if pass_i == 1 else 0)
        ca, sa = math.cos(a), math.sin(a)
        # rotate polygons
        rpolys = []
        for p, c in polys:
            if not c or len(p) < 3:
                continue
            # rotate by -a into scan frame (scanlines horizontal there)
            q = np.column_stack([p[:, 0] * ca + p[:, 1] * sa, -p[:, 0] * sa + p[:, 1] * ca])
            rpolys.append((q, c))
        ov = overscan_mm(L, F)
        dw = float(L.get('dot_width', 0) or 0) / 2
        fwd = True
        back = lambda x, y: (x * ca - y * sa, x * sa + y * ca)   # rotate +a back
        for y, segs in fill_rows(rpolys, L['interval']):
            if not fwd:
                segs = [(e, s) for s, e in reversed(segs)]
            d = 1 if fwd else -1
            b.g0(*back(segs[0][0] - d * ov, y))
            for x0, x1 in segs:
                if dw > 0:                     # dot width correction: κοντύτερη καύση κατά ½ κουκκίδα σε κάθε άκρη
                    if (x1 - x0) * d <= 2 * dw:
                        continue
                    x0, x1 = x0 + d * dw, x1 - d * dw
                b.g1(*back(x0, y), 0, F)
                b.g1(*back(x1, y), S, F)
            b.g1(*back(segs[-1][1] + d * ov, y), 0, F)
            if L['bidir']:
                fwd = not fwd


def emit_image(b, o, L, smax_s, F):
    iv = max(0.03, L['interval'])
    pw, ph = max(1, int(round(o.w / iv))), max(1, int(round(o.h / iv)))
    im = o.img.resize((pw, ph), Image.LANCZOS)
    arr = np.array(im, float)
    # Use LSE.process_image for extended modes
    mode = L.get('img_mode', 'Dither')
    if mode in LSE.IMG_MODES_EXT and mode not in ('Grayscale', 'Threshold'):
        arr = LSE.process_image(arr, mode)
    elif mode == 'Dither':
        arr = np.where(np.array(im.convert('1')), 255.0, 0.0)
    elif mode == 'Threshold':
        arr = np.where(arr < 128, 0.0, 255.0)
    # else Grayscale: use as-is
    if L.get('negative', False):
        arr = 255.0 - arr
    frac = 1.0 - arr / 255.0
    smin = L['min_power'] / 100 * b.smax
    S = np.where(frac > 0.004, smin + frac * (smax_s - smin), 0).round().astype(int)
    dx, dy = o.w / pw, o.h / ph
    ov = overscan_mm(L, F)
    fwd = True
    for r in range(ph):
        row = S[r]
        nz = np.flatnonzero(row)
        if not len(nz):
            continue
        first, last = nz[0], nz[-1]
        s = row[first:last + 1]
        ch = np.flatnonzero(np.diff(s)) + 1
        starts, ends = np.r_[0, ch], np.r_[ch, len(s)]
        y = o.y + o.h - (r + 0.5) * dy
        xa, xb = o.x + first * dx, o.x + (last + 1) * dx
        if fwd:
            b.g0(xa - ov, y)
            b.g1(xa, y, 0, F)
            for st, en in zip(starts, ends):
                b.g1(o.x + (first + en) * dx, y, s[st], F)
            b.g1(xb + ov, y, 0, F)
        else:
            b.g0(xb + ov, y)
            b.g1(xb, y, 0, F)
            for st, en in zip(starts[::-1], ends[::-1]):
                b.g1(o.x + (first + st) * dx, y, s[st], F)
            b.g1(xa - ov, y, 0, F)
        if L['bidir']:
            fwd = not fwd


def rotary_mirror(objs):
    """Καθρέφτης Y γύρω από το κέντρο του σχεδίου (για rotary που γυρίζει ανάποδα)."""
    out = [o.clone() for o in objs]
    bbs = [o.bbox() for o in out]
    if not bbs:
        return out
    cy = (min(b[1] for b in bbs) + max(b[3] for b in bbs)) / 2
    for o in out:
        if o.kind == 'image':
            o.y = 2 * cy - (o.y + o.h)
            o.img = ImageOps.flip(o.img)
        else:
            o.map(lambda p: np.column_stack([p[:, 0], 2 * cy - p[:, 1]]))
    return out


def build_gcode(objs, layers, cfg, off=(0, 0)):
    if cfg.get('rotary') and cfg.get('rot_mirror'):
        objs = rotary_mirror(objs)
    b = GBuild(cfg, off)
    b.raw(f'; {APP} - GRBL 1.1 ($32=1)')
    b.raw('G21')
    b.raw('G90')
    b.raw('M5')
    for li, L0 in enumerate(layers):
        lo = [o for o in objs if o.layer == li]
        if not lo or not L0['output']:
            continue
        paths = [(p, c) for o in lo if o.kind == 'path' for p, c in o.polys]
        # sub-layers: επιπλέον λειτουργίες στα ίδια αντικείμενα (π.χ. Fill και μετά Line)
        ops = [L0] + [dict(L0, **sl) for sl in L0.get('subs', []) if sl.get('output', True)]
        for k, L in enumerate(ops):
            S = L['power'] / 100 * cfg['smax']
            F = L['speed']
            tag = f'.{k}' if k else ''
            b.raw(f'; Layer {L0["name"]}{tag} {L["mode"]} F{F:g} P{L["power"]:g}% x{L["passes"]}')
            if L.get('air'):
                b.raw('M8')  # Air assist on (coolant)
            laser_cmd = L.get('laser_on', 'default')
            b.raw(f'{cfg["spindle"] if laser_cmd not in ("M3", "M4") else laser_cmd} S0')
            for _ in range(int(L['passes'])):
                if k == 0:                         # εικόνες μόνο στην κύρια λειτουργία
                    for o in lo:
                        if o.kind == 'image':
                            emit_image(b, o, L, S, F)
                if L['mode'] in ('Fill', 'Line+Fill'):
                    emit_fill(b, paths, L, S, F)
                if L['mode'] == 'Offset Fill':
                    rings = LSE.offset_fill_rings(paths, max(0.03, L['interval']))
                    emit_lines(b, rings, S, F, dict(L, order='nearest', lead_in=0, lead_out=0, overcut=0, perf=False))
                if L['mode'] in ('Line', 'Line+Fill'):
                    emit_lines(b, paths, S, F, L)
            b.raw('M5')
            if L.get('air'):
                b.raw('M9')  # Air assist off
    b.raw('M5')
    if cfg.get('return_home'):
        b.raw('G0 X0 Y0')
        b._acc(-off[0], -off[1], cfg['travel'], 0)
    b.raw('M2')
    return b


def material_test(p, cfg):
    b = GBuild(cfg)
    b.raw('; Material test')
    b.raw('G21')
    b.raw('G90')
    b.raw(f'{cfg["spindle"]} S0')
    sz, gap, lab = p['size'], p['gap'], 8.0
    speeds = np.linspace(p['smin'], p['smax'], p['cols'])
    powers = np.linspace(p['pmin'], p['pmax'], p['rows'])
    L = {'interval': p['interval'], 'overscan': 1.0, 'bidir': True}
    x0, y0 = p['x'], p['y']
    for r, pw in enumerate(powers):
        for c, sp in enumerate(speeds):
            x, y = x0 + lab + c * (sz + gap), y0 + lab + r * (sz + gap)
            poly = [(rect_poly(x, y, sz, sz), True)]
            S = pw / 100 * cfg['smax']
            if p['mode'] == 'Fill':
                emit_fill(b, poly, L, S, sp)
            else:
                emit_lines(b, poly, S, sp)
    LS, LF = p['lpow'] / 100 * cfg['smax'], p['lspeed']
    for c, sp in enumerate(speeds):
        t = text_polys(f'{sp:.0f}', 2.2)
        x = x0 + lab + c * (sz + gap)
        emit_lines(b, [(q + [x, y0 + lab + p['rows'] * (sz + gap) + 1], cl) for q, cl in t], LS, LF)
    for r, pw in enumerate(powers):
        t = text_polys(f'{pw:.0f}', 2.2)
        emit_lines(b, [(q + [x0, y0 + lab + r * (sz + gap) + sz / 3], cl) for q, cl in t], LS, LF)
    emit_lines(b, [(q + [x0, y0 + 2], cl) for q, cl in text_polys('S=mm/min  P=%', 2.2)], LS, LF)
    b.raw('M5')
    b.raw('M2')
    return b


# --------------------------------------------------------------------------- GRBL
def parse_status(ln):
    parts = ln.strip('<>').split('|')
    d = {'state': parts[0]}
    for p in parts[1:]:
        k, _, v = p.partition(':')
        if k in ('MPos', 'WPos', 'WCO', 'FS', 'F', 'Ov'):
            try:
                d[k] = [float(x) for x in v.split(',')]
            except ValueError:
                pass
        else:
            d[k] = v
    return d


class Grbl:
    RX = 127

    def __init__(self, evq):
        self.evq = evq
        self.ser = None
        self.alive = False
        self.manual = collections.deque()
        self.rt = collections.deque()
        self.inflight = collections.deque()
        self.job, self.ji, self.done = [], 0, 0
        self.last_job = []
        self.job_base = 0
        self.running = False
        self.paused = False
        self.stop_req = False
        self.t0 = 0

    @property
    def connected(self):
        return self.alive and self.ser is not None

    def connect(self, port, baud):
        self.ser = serial.Serial(port, baud, timeout=0.05, write_timeout=2)
        self.inflight.clear()
        self.alive = True
        threading.Thread(target=self.loop, daemon=True).start()

    def disconnect(self):
        self.alive = False
        time.sleep(0.15)
        try:
            self.ser.close()
        except Exception:
            pass
        self.ser = None

    def send(self, line):
        self.manual.append(line.strip())

    def realtime(self, b):
        self.rt.append(b)

    def start_job(self, lines, keep=False):
        self.job = [l for l in lines if l and not l.startswith(';')]
        if not keep:
            self.last_job = list(self.job)
            self.job_base = 0
        self.ji = self.done = 0
        self.paused = False
        self.t0 = time.time()
        self.running = True

    def pause(self):
        self.paused = True
        self.realtime(b'!')

    def resume(self):
        self.paused = False
        self.realtime(b'~')

    @staticmethod
    def resume_lines(job, idx):
        """Νέα λίστα εντολών που συνεχίζει από τη γραμμή idx με σωστό modal state
        (G90/G21, M3/M4, M8, θέση, S, F). Λέιζερ σβηστό μέχρι την πρώτη G1."""
        spindle, air, S, F, X, Y = 'M4', False, 0, 1000, 0.0, 0.0
        for ln in job[:idx]:
            for tok in ln.split():
                c, v = tok[:1], tok[1:]
                try:
                    if c == 'S':
                        S = int(float(v))
                    elif c == 'F':
                        F = float(v)
                    elif c == 'X':
                        X = float(v)
                    elif c == 'Y':
                        Y = float(v)
                except ValueError:
                    pass
            if ln.startswith(('M3', 'M4')):
                spindle = ln[:2]
            elif ln.startswith('M8'):
                air = True
            elif ln.startswith('M9'):
                air = False
        pre = ['G21', 'G90', 'M5', f'G0 X{fm(X)} Y{fm(Y)}']
        if air:
            pre.append('M8')
        pre.append(f'{spindle} S0')
        rest = list(job[idx:])
        if rest and rest[0].startswith('G1'):
            l0 = rest[0]
            if ' S' not in l0:
                l0 += f' S{S}'
            if ' F' not in l0:
                l0 += f' F{int(F)}'
            rest[0] = l0
        elif rest:
            pre.append(f'G1 X{fm(X)} Y{fm(Y)} S0 F{int(F)}')
            # επόμενη G1 που δεν δηλώνει S θα έχει S0: πρόσθεσε S στην πρώτη G1 της συνέχειας
            for i, l in enumerate(rest):
                if l.startswith('G1'):
                    if ' S' not in l:
                        rest[i] = l + f' S{S}'
                    break
                if ' S' in l or l.startswith(('M3', 'M4')):
                    break
        return pre + rest

    def resume_from(self, line_idx):
        """Ξαναξεκινά την τελευταία εργασία από τη γραμμή line_idx (μετά από Stop/Alarm/Pause)."""
        job = self.last_job or self.job
        if not job or not 0 <= line_idx < len(job):
            return False
        if self.running:
            return False
        lines = self.resume_lines(job, line_idx)
        self.start_job(lines, keep=True)
        self.job_base = line_idx - (len(lines) - (len(job) - line_idx))
        return True

    def stop(self):
        self.stop_req = True

    def loop(self):
        buf, last_q, last_p = b'', 0, 0
        while self.alive:
            try:
                if self.stop_req:
                    self.stop_req = False
                    self.running = False
                    # real-time: feed hold (laser mode σβήνει το laser), μετά soft reset (M5).
                    # Όχι 'M5\n' πριν, γιατί θα έμπαινε πίσω από γεμάτο RX buffer.
                    self.ser.write(b'!')
                    time.sleep(0.3)
                    self.ser.write(b'\x18')
                    self.manual.clear()
                    self.inflight.clear()
                    time.sleep(0.5)
                    self.ser.write(b'M5\n')
                    self.evq.put(('line', T('** Διακοπή εργασίας (M5 + feed hold + reset). Πάτα Unlock αν χρειαστεί.')))
                    self.evq.put(('jobend', False))
                while self.rt:
                    self.ser.write(self.rt.popleft())
                now = time.time()
                if now - last_q > 0.25:
                    self.ser.write(b'?')
                    last_q = now
                self._fill()
                data = self.ser.read(self.ser.in_waiting or 1)
                if data:
                    buf += data
                    while b'\n' in buf:
                        ln, buf = buf.split(b'\n', 1)
                        self._handle(ln.decode(errors='replace').strip())
                if self.running and now - last_p > 0.3:
                    last_p = now
                    self.evq.put(('progress', self.done, len(self.job), now - self.t0))
            except Exception as e:
                self.evq.put(('line', T('!! Σφάλμα σειριακής: {}').format(e)))
                self.alive = False
                self.running = False
                self.evq.put(('disc',))
                break

    def _room(self):
        return self.RX - sum(n for n, _, _ in self.inflight)

    def _fill(self):
        while True:
            if self.manual:
                line, src = self.manual[0], 'm'
            elif self.running and not self.paused and self.ji < len(self.job):
                line, src = self.job[self.ji], 'j'
            else:
                return
            data = (line + '\n').encode()
            if len(data) > self._room() and self.inflight:
                return
            self.ser.write(data)
            self.inflight.append((len(data), src, line))
            if src == 'm':
                self.manual.popleft()
                self.evq.put(('line', '> ' + line))
            else:
                self.ji += 1

    def _handle(self, ln):
        if not ln:
            return
        if ln.startswith('<'):
            self.evq.put(('status', parse_status(ln)))
            return
        if ln == 'ok' or ln.startswith('error'):
            if self.inflight:
                _, src, line = self.inflight.popleft()
                if src == 'j':
                    self.done += 1
                    if ln.startswith('error'):
                        self.evq.put(('line', f'{ln}  @ {line}  → {LSE.explain(ln) or ""}'))
                    if self.running and self.done >= len(self.job):
                        self.running = False
                        self.evq.put(('progress', self.done, len(self.job), time.time() - self.t0))
                        self.evq.put(('jobend', True))
                else:
                    self.evq.put(('line', ln if ln == 'ok' else f'{ln}  ({line})'))
            return
        if ln.startswith('ALARM'):
            if self.running:
                self.running = False
                self.evq.put(('jobend', False))
        if ln.startswith('Grbl') or ln.lower().startswith('ortur'):
            self.inflight.clear()
        self.evq.put(('line', ln))
        if ln.startswith(('ALARM', '[MSG')):
            ex = LSE.explain(ln)
            if ex:
                self.evq.put(('line', '   → ' + ex))


# --------------------------------------------------------------------------- UI helpers
class Dialog(tk.Toplevel):
    """Γενικό dialog πεδίων. fields: [(key, label, type, default, options)]"""

    def __init__(self, parent, title, fields, extra=None, tabs=None):
        """tabs: προαιρετικά [(τίτλος, fields)] για επιπλέον καρτέλες (ttk.Notebook)."""
        super().__init__(parent)
        self.title(title)
        self.transient(parent)
        self.resizable(True, True)
        self.result = None
        self.vars = {}
        outer = ttk.Frame(self, padding=10)
        outer.pack(fill='both', expand=True)
        outer.columnconfigure(1, weight=1)
        if tabs:
            nb = ttk.Notebook(outer)
            nb.grid(row=0, column=0, columnspan=2, sticky='nsew')
            f = ttk.Frame(nb, padding=8)
            nb.add(f, text=T('Γενικά'))
            for tt, tf in tabs:
                pg = ttk.Frame(nb, padding=8)
                nb.add(pg, text=tt)
                self._fields(pg, tf, 0)
            self._fields(f, fields, 0)
            r = len(fields)
            if extra:
                extra(f, r, self)
            f = outer
            r = 1
        else:
            f = outer
            r = self._fields(f, fields, 0)
            if extra:
                extra(f, r, self)
                r += 1
        bf = ttk.Frame(f)
        bf.grid(row=r + 1, column=0, columnspan=2, pady=(10, 0))
        ttk.Button(bf, text='OK', style='Accent.TButton', command=self.ok).pack(side='left', padx=4)
        ttk.Button(bf, text=T('Άκυρο'), command=self.destroy).pack(side='left', padx=4)
        self.bind('<Escape>', lambda e: self.destroy())
        self.grab_set()
        self.wait_window()

    def _fields(self, f, fields, r):
        for key, label, typ, default, *opt in fields:
            ttk.Label(f, text=label).grid(row=r, column=0, sticky='w', pady=2, padx=(0, 8))
            if typ == 'bool':
                v = tk.BooleanVar(value=default)
                ttk.Checkbutton(f, variable=v).grid(row=r, column=1, sticky='w')
            elif typ == 'choice':
                v = tk.StringVar(value=default)
                ttk.Combobox(f, textvariable=v, values=opt[0], state='readonly', width=28).grid(row=r, column=1, sticky='we')
            elif typ == 'combo':
                v = tk.StringVar(value=default)
                ttk.Combobox(f, textvariable=v, values=opt[0], width=28).grid(row=r, column=1, sticky='we')
            elif typ == 'text':
                v = tk.Text(f, width=32, height=4, font=('Segoe UI', 11))
                v.insert('1.0', default)
                v.grid(row=r, column=1, sticky='we')
            else:
                v = tk.StringVar(value=str(default))
                ttk.Entry(f, textvariable=v, width=30).grid(row=r, column=1, sticky='we')
            self.vars[key] = (v, typ)
            r += 1
        return r

    def ok(self):
        res = {}
        try:
            for k, (v, typ) in self.vars.items():
                if typ == 'bool':
                    res[k] = v.get()
                elif typ == 'text':
                    res[k] = v.get('1.0', 'end-1c')
                elif typ == 'float':
                    res[k] = float(v.get().replace(',', '.'))
                elif typ == 'int':
                    res[k] = int(float(v.get()))
                else:
                    res[k] = v.get()
        except ValueError as e:
            messagebox.showerror(APP, T('Μη έγκυρη τιμή: {}').format(e), parent=self)
            return
        self.result = res
        self.destroy()


class ImageEditor(tk.Toplevel):
    """Μεγάλο, resizable παράθυρο επεξεργασίας εικόνας με ζωντανό preview (πρωτότυπο / αποτέλεσμα)."""
    SLIDERS = (('brightness', 'Φωτεινότητα', -100, 100, 0), ('contrast', 'Αντίθεση', -100, 100, 0),
               ('gamma', 'Gamma', 0.2, 3.0, 1.0), ('sharpen', 'Ευκρίνεια', 0, 5, 0),
               ('exposure', 'Έκθεση', -100, 100, 0), ('highlights', 'Φωτεινά σημεία', -100, 100, 0),
               ('shadows', 'Σκιές', -100, 100, 0), ('whites', 'Λευκά', -100, 100, 0),
               ('blacks', 'Μαύρα', -100, 100, 0), ('in_black', 'Levels: μαύρο εισόδου (0-255)', 0, 254, 0),
               ('in_white', 'Levels: λευκό εισόδου (0-255)', 1, 255, 255))

    def __init__(self, parent, o, L):
        super().__init__(parent)
        self.title(T('Επεξεργασία εικόνας'))
        self.transient(parent)
        self.result = None
        self.o, self.L = o, L
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.geometry(f'{int(sw * 0.85)}x{int(sh * 0.85)}+{int(sw * 0.075)}+{int(sh * 0.05)}')
        self.minsize(800, 500)
        self.src = o.img.convert('L')
        self._job = None
        self._photos = []

        side = ttk.Frame(self, padding=8)
        side.pack(side='left', fill='y')
        ttk.Label(side, text=T('Λειτουργία χάραξης')).pack(anchor='w')
        self.mode = tk.StringVar(value=L.get('img_mode', 'Dither'))
        ttk.Combobox(side, textvariable=self.mode, values=LSE.IMG_MODES_EXT, state='readonly',
                     width=24).pack(fill='x', pady=(0, 6))
        self.mode.trace_add('write', lambda *a: self.schedule())
        self.neg = tk.BooleanVar(value=L.get('negative', False))
        ttk.Checkbutton(side, text=T('Αρνητικό εικόνας'), variable=self.neg, command=self.schedule).pack(anchor='w')
        self.vars = {}
        for key, lbl, lo, hi, dv in self.SLIDERS:
            fr = ttk.Frame(side)
            fr.pack(fill='x', pady=(6, 0))
            v = tk.DoubleVar(value=dv)
            val = ttk.Label(fr, width=6, anchor='e')
            ttk.Label(fr, text=T(lbl)).pack(side='left')
            val.pack(side='right')
            sc = ttk.Scale(side, from_=lo, to=hi, variable=v, length=260,
                           command=lambda _x, v=v, val=val, fl=isinstance(dv, float): (
                               val.config(text=f'{v.get():.2f}' if fl else f'{v.get():.0f}'), self.schedule()))
            sc.pack(fill='x')
            val.config(text=f'{dv:.2f}' if isinstance(dv, float) else str(dv))
            self.vars[key] = (v, dv)
        ttk.Button(side, text=T('Επαναφορά'), command=self.reset).pack(fill='x', pady=(12, 2))
        self.info = ttk.Label(side, text='', wraplength=260, foreground='#666')
        self.info.pack(anchor='w', pady=6)
        bf = ttk.Frame(side)
        bf.pack(side='bottom', fill='x')
        ttk.Button(bf, text='OK', command=self.ok).pack(side='left', expand=True, fill='x', padx=2)
        ttk.Button(bf, text=T('Άκυρο'), command=self.destroy).pack(side='left', expand=True, fill='x', padx=2)

        right = ttk.Frame(self, padding=(0, 8, 8, 8))
        right.pack(side='left', fill='both', expand=True)
        hdr = ttk.Frame(right)
        hdr.pack(fill='x')
        ttk.Label(hdr, text=T('Πρωτότυπο'), font=('Segoe UI', 10, 'bold')).pack(side='left', expand=True)
        ttk.Label(hdr, text=T('Αποτέλεσμα (όπως θα χαραχτεί)'), font=('Segoe UI', 10, 'bold')).pack(side='left', expand=True)
        self.cv = tk.Canvas(right, bg='#808080', highlightthickness=0)
        self.cv.pack(fill='both', expand=True)
        self.cv.bind('<Configure>', lambda e: self.schedule())
        self.bind('<Escape>', lambda e: self.destroy())
        self.bind('<Return>', lambda e: self.ok())
        self.after(50, self.render)
        self.grab_set()
        self.wait_window()

    def params(self):
        return {k: (v.get() if isinstance(dv, float) else round(v.get())) for k, (v, dv) in self.vars.items()}

    def reset(self):
        for v, dv in self.vars.values():
            v.set(dv)
        self.schedule()

    def schedule(self):
        if self._job:
            self.after_cancel(self._job)
        self._job = self.after(200, self.render)

    def adjust(self, img):
        p = self.params()
        a = LSE.adjust(np.array(img, float), brightness=p['brightness'], contrast=p['contrast'], gamma=p['gamma'],
                       sharpen=p['sharpen'], exposure=p['exposure'], highlights=p['highlights'], shadows=p['shadows'],
                       whites=p['whites'], blacks=p['blacks'])
        if p['in_black'] > 0 or p['in_white'] < 255:
            a = LSE.levels_adjust(a, p['in_black'], min(255, max(p['in_black'] + 1, p['in_white'])))
        return a

    def render(self):
        self._job = None
        cw, ch = max(self.cv.winfo_width(), 100), max(self.cv.winfo_height(), 100)
        half = (cw - 30) // 2
        o, L = self.o, self.L
        iv = max(0.03, L.get('interval', 0.1))
        # ανάλυση όπως στο laser (px = mm / interval), περιορισμένη για ταχύτητα
        lw, lh = max(1, int(round(o.w / iv))), max(1, int(round(o.h / iv)))
        mode = self.mode.get()
        cap = 320 if mode in LSE.DITHER_KERNELS else 1400   # τα python error-diffusion είναι αργά
        k = min(1.0, cap / max(lw, lh))
        pw, ph = max(1, int(lw * k)), max(1, int(lh * k))
        small = self.src.resize((pw, ph), Image.LANCZOS)
        a = self.adjust(small)
        if mode == 'Grayscale':
            res = a
        else:
            res = LSE.process_image(a, mode)
        if self.neg.get():
            res = 255.0 - res
        out = Image.fromarray(np.clip(res, 0, 255).astype(np.uint8), 'L')
        s = min(half / pw, (ch - 20) / ph)
        dw, dh = max(1, int(pw * s)), max(1, int(ph * s))
        orig = self.src.resize((dw, dh), Image.LANCZOS)
        out = out.resize((dw, dh), Image.NEAREST if s >= 1 else Image.LANCZOS)
        self._photos = [ImageTk.PhotoImage(orig), ImageTk.PhotoImage(out)]
        self.cv.delete('all')
        y = (ch - dh) // 2
        x1 = 10 + (half - dw) // 2
        x2 = 20 + half + (half - dw) // 2
        self.cv.create_image(x1, y, image=self._photos[0], anchor='nw')
        self.cv.create_image(x2, y, image=self._photos[1], anchor='nw')
        txt = T('{:.0f}×{:.0f} mm, {}×{} px στο laser (interval {} mm)').format(o.w, o.h, lw, lh, iv)
        if k < 1:
            txt += '\n' + T('Preview σε μειωμένη ανάλυση {}×{}').format(pw, ph)
        self.info.config(text=txt)

    def ok(self):
        a = self.adjust(self.src)
        self.result = (Image.fromarray(np.clip(a, 0, 255).astype(np.uint8), 'L'), self.mode.get(), self.neg.get())
        self.destroy()


# --------------------------------------------------------------------------- App
class App:
    def __init__(self, root):
        self.root = root
        root.title(APP)
        self.cfg = load_cfg()
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        root.minsize(min(1000, sw), min(650, sh))
        geo = self.cfg.get('win_geo')
        root.geometry(geo if geo else f'{int(sw * 0.9)}x{int(sh * 0.85)}+20+20')
        if self.cfg.get('win_zoomed', True):
            try:
                root.state('zoomed')
            except tk.TclError:
                pass
        self.layers = [default_layer(i) for i in range(len(LAYER_COLORS))]
        self.objs, self.sel = [], []
        self.undo_stack, self.redo_stack = [], []
        self.zoom, self.ox, self.oy = 1.5, 40.0, 700.0
        self.tool = 'select'
        self.drag = None
        self.segs = None
        self.photos = []
        self.img_cache = {}
        self.evq = queue.Queue()
        self.grbl = Grbl(self.evq)
        self.wpos, self.mpos, self.wco = [0, 0, 0], [0, 0, 0], [0, 0, 0]
        self.mstate = T('Αποσυνδεδεμένο')
        self.project_path = None
        self.dirty = False
        self.clip = []
        self.build_ui()
        self.set_dirty(False)
        root.after(150, self.fit_view)
        root.after(100, self.poll)
        root.protocol('WM_DELETE_WINDOW', self.on_close)

    # ---------------- UI
    def build_ui(self):
        r = self.root
        th = self.th = LST.Theme(r, self.cfg.get('theme', 'dark'))
        th.apply()
        S = th.sym

        # ---------------- menu
        m = tk.Menu(r)
        fm_ = tk.Menu(m, tearoff=0)
        fm_.add_command(label=T('Νέο'), accelerator='Ctrl+N', command=self.new_project)
        fm_.add_command(label=T('Άνοιγμα έργου...'), accelerator='Ctrl+O', command=self.open_project)
        self.recent_menu = tk.Menu(fm_, tearoff=0)
        fm_.add_cascade(label=T('Πρόσφατα'), menu=self.recent_menu)
        fm_.add_command(label=T('Αποθήκευση'), accelerator='Ctrl+S', command=self.save_project)
        fm_.add_command(label=T('Αποθήκευση ως...'), accelerator='Ctrl+Shift+S', command=lambda: self.save_project(True))
        fm_.add_separator()
        fm_.add_command(label=T('Εισαγωγή SVG / εικόνας...'), accelerator='Ctrl+I', command=self.import_file)
        fm_.add_command(label=T('Εισαγωγή DXF...'), command=self.import_dxf)
        fm_.add_command(label=T('Εξαγωγή G-code...'), command=self.export_gcode)
        fm_.add_command(label=T('Εξαγωγή SVG...'), command=self.export_svg_dialog)
        fm_.add_command(label=T('Εξαγωγή DXF...'), command=self.export_dxf_dialog)
        fm_.add_separator()
        fm_.add_command(label=T('Ρυθμίσεις μηχανής...'), command=self.settings_dialog)
        fm_.add_separator()
        fm_.add_command(label=T('Έξοδος'), command=self.on_close)
        m.add_cascade(label=T('Αρχείο'), menu=fm_)
        em = tk.Menu(m, tearoff=0)
        em.add_command(label=T('Αναίρεση'), accelerator='Ctrl+Z', command=self.undo)
        em.add_command(label=T('Επανάληψη'), accelerator='Ctrl+Y', command=self.redo)
        em.add_separator()
        em.add_command(label=T('Αποκοπή'), accelerator='Ctrl+X', command=self.cut_sel)
        em.add_command(label=T('Αντιγραφή'), accelerator='Ctrl+C', command=self.copy_sel)
        em.add_command(label=T('Επικόλληση'), accelerator='Ctrl+V', command=self.paste)
        em.add_command(label=T('Διπλότυπο'), accelerator='Ctrl+D', command=self.duplicate)
        em.add_command(label=T('Διαγραφή'), accelerator='Del', command=self.delete_sel)
        em.add_separator()
        em.add_command(label=T('Επιλογή όλων'), accelerator='Ctrl+A', command=self.select_all)
        m.add_cascade(label=T('Επεξεργασία'), menu=em)
        tm = tk.Menu(m, tearoff=0)
        tm.add_command(label=T('Κείμενο...'), accelerator='T', command=self.add_text)
        tm.add_command(label=T('Πολύγωνο / Αστέρι...'), command=self.add_star)
        tm.add_separator()
        tm.add_command(label='Boolean (Union/Diff/Inter/XOR)...', command=self.boolean_dialog)
        tm.add_command(label=T('Weld (Συγκόλληση)...'), command=lambda: self.boolean_dialog('weld'))
        tm.add_command(label=T('Offset (περίγραμμα)...'), command=self.offset_sel)
        tm.add_command(label=T('Tabs / Γέφυρες...'), command=self.tabs_dialog)
        tm.add_command(label=T('Kerf / Διόρθωση δέσμης...'), command=self.kerf_dialog)
        tm.add_command(label=T('Πίνακας αντιγράφων...'), command=self.array_sel)
        tm.add_command(label=T('Trace εικόνας σε διανύσματα...'), command=self.trace_sel)
        tm.add_command(label=T('Κεντράρισμα στο τραπέζι'), command=self.center_sel)
        tm.add_separator()
        tm.add_command(label=T('Εικόνα: φωτεινότητα/αντίθεση/gamma...'), command=self.image_adjust_dialog)
        tm.add_separator()
        tm.add_command(label=T('Κουτί με δόντια...'), command=self.finger_box_dialog)
        tm.add_command(label=T('Nesting / Τακτοποίηση...'), command=self.nesting_dialog)
        tm.add_command(label=T('Κείμενο σε κύκλο...'), command=self.text_on_circle_dialog)
        tm.add_command(label=T('Στοίχιση / κατανομή...'), command=self.align_distribute_dialog)
        tm.add_separator()
        tm.add_command(label='Material test...', command=self.material_test_dialog)
        tm.add_command(label=T('Προεπισκόπηση διαδρομών'), accelerator='Ctrl+P', command=self.preview)
        m.add_cascade(label=T('Εργαλεία'), menu=tm)
        sm = tk.Menu(m, tearoff=0)
        sm.add_command(label=T('Ρυθμίσεις GRBL ($$)...'), command=self.grbl_settings_dialog)
        sm.add_command(label='Feed/Power Override...', command=self.override_dialog)
        sm.add_command(label=T('Ανίχνευση φλόγας/κραδασμού ($261/$262 - Ortur firmware)...'), command=self.ortur_safety_dialog)
        m.add_cascade(label='Laser', menu=sm)
        vm = tk.Menu(m, tearoff=0)
        import ls_i18n
        lm = tk.Menu(vm, tearoff=0)
        self.lang_var = tk.StringVar(value=self.cfg.get('lang', 'en'))
        for code, name in ls_i18n.LANGS.items():
            lm.add_radiobutton(label=name, value=code, variable=self.lang_var, command=self.set_language)
        vm.add_cascade(label=T('Γλώσσα') + ' / Language', menu=lm)
        self.theme_var = tk.StringVar(value=th.mode)
        vm.add_radiobutton(label=T('Σκούρο θέμα'), value='dark', variable=self.theme_var, command=self.set_theme)
        vm.add_radiobutton(label=T('Φωτεινό θέμα'), value='light', variable=self.theme_var, command=self.set_theme)
        vm.add_separator()
        self.snap_var = tk.BooleanVar(value=self.cfg.get('snap', True))
        vm.add_checkbutton(label=T('Έλξη στο πλέγμα (Alt = χωρίς)'), variable=self.snap_var,
                           command=lambda: self.cfg.__setitem__('snap', self.snap_var.get()))
        vm.add_command(label=T('Προσαρμογή στο τραπέζι'), accelerator='F', command=self.fit_view)
        vm.add_command(label=T('Zoom στην επιλογή'), accelerator='Shift+F', command=self.zoom_selection)
        vm.add_command(label='Zoom +', accelerator='Ctrl++', command=lambda: self.zoom_step(1.25))
        vm.add_command(label='Zoom −', accelerator='Ctrl+-', command=lambda: self.zoom_step(0.8))
        m.add_cascade(label=T('Προβολή'), menu=vm)
        hm = tk.Menu(m, tearoff=0)
        hm.add_command(label=T('Οδηγίες'), command=self.help)
        hm.add_command(label=T('Συντομεύσεις πληκτρολογίου'), accelerator='F1', command=self.shortcuts_help)
        m.add_cascade(label=T('Βοήθεια'), menu=hm)
        r.config(menu=m)
        self.refresh_recent()

        # ---------------- header
        hdr = ttk.Frame(r, style='Header.TFrame', padding=(12, 6))
        hdr.pack(side='top', fill='x')
        logo = tk.Canvas(hdr, width=30, height=30, highlightthickness=0, bd=0)
        th.register(logo, bg='panel')
        logo.create_polygon(15, 2, 28, 15, 15, 28, 2, 15, fill=th['accent'], outline='', tags='d')
        logo.create_line(15, 9, 15, 21, fill='#ffffff', width=2)
        logo.create_line(9, 15, 21, 15, fill='#ffffff', width=2)
        th.hooks.append(lambda t: logo.itemconfigure('d', fill=t['accent']))
        logo.pack(side='left')
        bt = ttk.Frame(hdr, style='Header.TFrame')
        bt.pack(side='left', padx=(8, 18))
        ttk.Label(bt, text=APP, style='Brand.TLabel').pack(anchor='w')
        self.brand_sub = ttk.Label(bt, text='', style='BrandSub.TLabel')
        self.brand_sub.pack(anchor='w')
        for g, tip, cmd in (('🗋', T('Νέο') + '  Ctrl+N', self.new_project),
                            ('📂', T('Άνοιγμα έργου...') + '  Ctrl+O', self.open_project),
                            ('💾', T('Αποθήκευση') + '  Ctrl+S', self.save_project),
                            ('⤓', T('Εισαγωγή SVG / εικόνας...') + '  Ctrl+I', self.import_file),
                            (None, None, None),
                            ('↶', T('Αναίρεση') + '  Ctrl+Z', self.undo),
                            ('↷', T('Επανάληψη') + '  Ctrl+Y', self.redo),
                            (None, None, None),
                            ('👁', T('Προεπισκόπηση διαδρομών') + '  Ctrl+P', self.preview),
                            ('⛶', T('Προσαρμογή στο τραπέζι') + '  F', self.fit_view)):
            if g is None:
                ttk.Separator(hdr, orient='vertical').pack(side='left', fill='y', padx=6, pady=4)
                continue
            b = tk.Label(hdr, text=g, font=(S, 13), padx=8, pady=2, cursor='hand2')
            th.register(b, bg='panel', fg='muted')
            b.bind('<Enter>', lambda e, b=b: b.configure(bg=th['hover'], fg=th['text']))
            b.bind('<Leave>', lambda e, b=b: b.configure(bg=th['panel'], fg=th['muted']))
            b.bind('<ButtonRelease-1>', lambda e, c=cmd: c())
            LST.Tooltip(b, tip, th)
            b.pack(side='left', padx=1)
        right = ttk.Frame(hdr, style='Header.TFrame')
        right.pack(side='right')
        self.theme_btn = tk.Label(right, text='☀' if th.dark else '☾', font=(S, 14), padx=8, cursor='hand2')
        th.register(self.theme_btn, bg='panel', fg='muted')
        self.theme_btn.bind('<ButtonRelease-1>', lambda e: (self.theme_var.set('light' if self.th.dark else 'dark'),
                                                            self.set_theme()))
        LST.Tooltip(self.theme_btn, T('Σκούρο θέμα') + ' / ' + T('Φωτεινό θέμα'), th)
        self.theme_btn.pack(side='right', padx=(10, 0))
        self.hdr_state = LST.Pill(right, th, T('Αποσυνδεδεμένο'), 'muted')
        self.hdr_state.pack(side='right')
        self.est_lbl = ttk.Label(right, text='', style='BrandSub.TLabel')
        self.est_lbl.pack(side='right', padx=12)
        line = tk.Frame(r, height=1)
        th.register(line, bg='border')
        line.pack(fill='x')

        # ---------------- status bar
        sb = ttk.Frame(r, style='Status.TFrame')
        sb.pack(side='bottom', fill='x')
        self.status = ttk.Label(sb, text='', style='Status.TLabel', anchor='w')
        self.status.pack(side='left', fill='x', expand=True)
        self.zoom_lbl = ttk.Label(sb, text='', style='Status.TLabel')
        self.zoom_lbl.pack(side='right')
        self.mach_lbl = ttk.Label(sb, text='', style='Status.TLabel')
        self.mach_lbl.pack(side='right')

        body = ttk.Frame(r)
        body.pack(fill='both', expand=True)

        # ---------------- left tool rail
        rail = tk.Frame(body, bd=0)
        th.register(rail, bg='panel')
        rail.pack(side='left', fill='y')
        self.tool_var = tk.StringVar(value='select')
        self.tool_var.trace_add('write', lambda *a: setattr(self, 'tool', self.tool_var.get()))

        def sep():
            f = tk.Frame(rail, height=1)
            th.register(f, bg='border')
            f.pack(fill='x', padx=10, pady=6)

        th.register(tk.Frame(rail, height=6, bd=0), bg='panel').pack()
        for g, tip, val in (('⬉', T('Επιλογή') + '  (V)', 'select'), ('▭', T('Ορθογώνιο') + '  (R)', 'rect'),
                            ('◯', T('Έλλειψη') + '  (E)', 'ellipse')):
            LST.RailButton(rail, th, g, tip, None, value=val, variable=self.tool_var).pack(padx=6, pady=2)
        for g, tip, cmd in (('T', T('Κείμενο...') + '  (T)', self.add_text),
                            ('★', T('Πολύγωνο / Αστέρι...'), self.add_star)):
            LST.RailButton(rail, th, g, tip, cmd).pack(padx=6, pady=2)
        sep()
        for g, tip, cmd in (('⧉', T('Offset (περίγραμμα)...'), self.offset_sel),
                            ('◐', 'Boolean (Union/Diff/Inter/XOR)...', self.boolean_dialog),
                            ('⊕', T('Weld (Συγκόλληση)...'), lambda: self.boolean_dialog('weld')),
                            ('▦', T('Πίνακας αντιγράφων...'), self.array_sel),
                            ('⫼', T('Στοίχιση / κατανομή...'), self.align_distribute_dialog),
                            ('⌖', T('Κεντράρισμα στο τραπέζι'), self.center_sel)):
            LST.RailButton(rail, th, g, tip, cmd).pack(padx=6, pady=2)
        sep()
        for g, tip, cmd in (('✎', T('Trace εικόνας σε διανύσματα...'), self.trace_sel),
                            ('☼', T('Εικόνα: φωτεινότητα/αντίθεση/gamma...'), self.image_adjust_dialog),
                            ('▣', T('Κουτί με δόντια...'), self.finger_box_dialog),
                            ('◎', T('Κείμενο σε κύκλο...'), self.text_on_circle_dialog),
                            ('⧈', T('Nesting / Τακτοποίηση...'), self.nesting_dialog),
                            ('▤', 'Material test...', self.material_test_dialog)):
            LST.RailButton(rail, th, g, tip, cmd).pack(padx=6, pady=2)
        rl = tk.Frame(body, width=1)
        th.register(rl, bg='border')
        rl.pack(side='left', fill='y')

        pw = ttk.PanedWindow(body, orient='horizontal')
        pw.pack(fill='both', expand=True)
        cf = ttk.Frame(pw)

        # ---------------- properties strip
        tb = ttk.Frame(cf, style='Strip.TFrame', padding=(10, 6))
        tb.pack(side='top', fill='x')
        self.pv = {}
        for k in ('X', 'Y', 'W', 'H'):
            ttk.Label(tb, text=k, style='Muted.Card.TLabel').pack(side='left', padx=(6, 3))
            v = tk.StringVar()
            e = ttk.Entry(tb, textvariable=v, width=8)
            e.pack(side='left')
            e.bind('<Return>', lambda ev: self.apply_props())
            self.pv[k] = v
        ttk.Label(tb, text='mm', style='Muted.Card.TLabel').pack(side='left', padx=(3, 8))
        self.lock_ratio = tk.BooleanVar(value=True)
        b = ttk.Checkbutton(tb, text='🔗', variable=self.lock_ratio, style='Toolbutton')
        b.pack(side='left')
        LST.Tooltip(b, T('Αναλογία'), th)
        ttk.Separator(tb, orient='vertical').pack(side='left', fill='y', padx=10)
        ttk.Label(tb, text='⟳', style='Muted.Card.TLabel', font=(S, 12)).pack(side='left', padx=(0, 3))
        self.rot_var = tk.StringVar(value='90')
        ttk.Entry(tb, textvariable=self.rot_var, width=5).pack(side='left')
        ttk.Label(tb, text='°', style='Muted.Card.TLabel').pack(side='left', padx=(2, 4))
        for g, tip, cmd in (('↻', T('Περιστροφή°') + ' CW', lambda: self.rotate_sel(-self._f(self.rot_var))),
                            ('↺', T('Περιστροφή°') + ' CCW', lambda: self.rotate_sel(self._f(self.rot_var))),
                            ('⇋', 'Mirror ↔', lambda: self.mirror_sel(True)),
                            ('⇅', 'Mirror ↕', lambda: self.mirror_sel(False))):
            b = ttk.Button(tb, text=g, width=3, style='Small.TButton', command=cmd)
            b.pack(side='left', padx=1)
            LST.Tooltip(b, tip.strip(), th)
        sl = tk.Frame(cf, height=1)
        th.register(sl, bg='border')
        sl.pack(side='top', fill='x')

        # ---------------- canvas + preview bar
        self.prev_bar = ttk.Frame(cf, style='Strip.TFrame', padding=(10, 4))
        ttk.Label(self.prev_bar, text='▶ ' + T('Χρόνος προεπισκόπησης'), style='Muted.Card.TLabel').pack(side='left')
        self.prev_t = tk.DoubleVar(value=100.0)
        ttk.Scale(self.prev_bar, from_=0, to=100, variable=self.prev_t,
                  command=lambda _v: self.redraw()).pack(side='left', fill='x', expand=True, padx=10)
        self.prev_lbl = ttk.Label(self.prev_bar, text='', width=18, style='Card.TLabel')
        self.prev_lbl.pack(side='left')
        ttk.Button(self.prev_bar, text='✕', width=3, style='Small.TButton',
                   command=lambda: (setattr(self, 'segs', None), self.redraw())).pack(side='left', padx=(6, 0))
        self.prev_seg_t = []
        self.prev_total = 0.0
        self.cv = tk.Canvas(cf, highlightthickness=0, bd=0)
        th.register(self.cv, bg='ws')
        self.cv.pack(fill='both', expand=True)
        pw.add(cf, weight=4)

        # ---------------- right sidebar
        side = tk.Frame(pw, bd=0, padx=10, pady=10)
        th.register(side, bg='bg')
        pw.add(side, weight=0)
        self._pw = pw
        r.after(250, lambda: pw.sashpos(0, max(500, pw.winfo_width() - int(self.cfg.get('side_w', 440)))))

        # layers card
        lf = LST.card(side, th, T('Layers'), '◧')
        ttk.Label(lf.header, text=T('διπλό κλικ = ρυθμίσεις'), style='Muted.Card.TLabel').pack(side='right')
        cols = ('mode', 'speed', 'power', 'passes', 'out')
        self.ltree = ttk.Treeview(lf, columns=cols, height=5, selectmode='browse')
        self.ltree.heading('#0', text='Layer')
        self.ltree.column('#0', width=78)
        for c, t, w in zip(cols, ('Mode', 'mm/min', T('Ισχύς %'), T('Περ.'), T('Έξοδος')), (78, 60, 55, 38, 50)):
            self.ltree.heading(c, text=t)
            self.ltree.column(c, width=w, anchor='center')
        self.ltree.pack(fill='x')
        self.ltree.bind('<Double-1>', self.edit_layer_ev)
        pal = ttk.Frame(lf, style='Card.TFrame')
        pal.pack(fill='x', pady=(6, 0))
        ttk.Label(pal, text=T('Ορισμός layer:'), style='Muted.Card.TLabel').pack(side='left', padx=(0, 4))
        self.swatches = []
        for i, c in enumerate(LAYER_COLORS):
            sw = LST.Swatch(pal, th, c, lambda i=i: self.set_layer(i), tip=f'Layer C{i:02d}', bg_key='card')
            sw.pack(side='left')
            self.swatches.append(sw)

        # job card (always visible at the bottom)
        jobc = tk.Frame(side, bd=0)
        th.register(jobc, bg='bg')
        jobc.pack(side='bottom', fill='x')
        jb = LST.card(jobc, th, T('Εργασία'), '⚡', pady=(8, 0))
        row = ttk.Frame(jb, style='Card.TFrame')
        row.pack(fill='x')
        ttk.Button(row, text='▶  ' + T('▶ Έναρξη').replace('▶', '').strip(), style='Accent.TButton',
                   command=self.start_job).pack(side='left', fill='x', expand=True, ipady=4)
        for g, tip, cmd, st in (('⏸', T('⏸ Παύση'), self.grbl.pause, 'TButton'),
                                ('⏵', T('⏵ Συνέχεια'), self.grbl.resume, 'TButton'),
                                ('⏹', '⏹ Stop', self.stop_job, 'Danger.TButton')):
            b = ttk.Button(row, text=g, width=3, style=st, command=cmd)
            b.pack(side='left', padx=(4, 0), ipady=4)
            LST.Tooltip(b, tip, th)
        row = ttk.Frame(jb, style='Card.TFrame')
        row.pack(fill='x', pady=(6, 0))
        ttk.Button(row, text='Frame', style='Small.TButton', command=self.frame).pack(side='left', fill='x', expand=True)
        ttk.Button(row, text=T('Frame σχήμα'), style='Small.TButton', command=lambda: self.frame(True)).pack(
            side='left', fill='x', expand=True, padx=4)
        ttk.Button(row, text=T('🔄 Συνέχεια από...'), style='Small.TButton', command=self.resume_from_dialog).pack(
            side='left', fill='x', expand=True)
        self.prog = ttk.Progressbar(jb, maximum=100)
        self.prog.pack(fill='x', pady=(8, 2))
        self.prog_lbl = ttk.Label(jb, text='', style='Muted.Card.TLabel')
        self.prog_lbl.pack(anchor='w')

        nb = ttk.Notebook(side)
        nb.pack(fill='both', expand=True)

        # laser tab
        mf = ttk.Frame(nb, style='Card.TFrame', padding=10)
        nb.add(mf, text='  ⌁ Laser  ')
        row = ttk.Frame(mf, style='Card.TFrame')
        row.pack(fill='x')
        self.port_var = tk.StringVar()
        self.port_cb = ttk.Combobox(row, textvariable=self.port_var, width=10)
        self.port_cb.pack(side='left', fill='x', expand=True)
        ttk.Button(row, text='⟳', width=3, style='Small.TButton', command=self.refresh_ports).pack(side='left', padx=4)
        self.conn_btn = ttk.Button(row, text=T('Σύνδεση'), style='Accent.TButton', command=self.toggle_connect)
        self.conn_btn.pack(side='left')

        dro = ttk.Frame(mf, style='DRO.TFrame', padding=(10, 8))
        dro.pack(fill='x', pady=(10, 6))
        top = ttk.Frame(dro, style='DRO.TFrame')
        top.pack(fill='x')
        self.state_lbl = ttk.Label(top, text=T('Αποσυνδεδεμένο'), style='DROAxis.TLabel')
        self.state_lbl.pack(side='left')
        self.fs_lbl = ttk.Label(top, text='F 0   S 0', style='DROSmall.TLabel')
        self.fs_lbl.pack(side='right')
        axes = ttk.Frame(dro, style='DRO.TFrame')
        axes.pack(fill='x', pady=(4, 0))
        self.dro = {}
        for i, a in enumerate('XY'):
            ttk.Label(axes, text=a, style='DROAxis.TLabel').grid(row=0, column=i * 2, sticky='w', padx=(0 if i == 0 else 16, 6))
            lb = ttk.Label(axes, text='   0.00', style='DRO.TLabel')
            lb.grid(row=0, column=i * 2 + 1, sticky='w')
            self.dro[a] = lb

        row = ttk.Frame(mf, style='Card.TFrame')
        row.pack(fill='x')
        for i, (lbl, cmd) in enumerate((('⌂ Home', lambda: self.cmd('$H')), ('🔓 Unlock', lambda: self.cmd('$X')),
                                        (T('Origin εδώ'), lambda: self.cmd('G10 L20 P1 X0 Y0')),
                                        (T('Πήγαινε 0,0'), lambda: self.cmd('G90 G0 X0 Y0')))):
            ttk.Button(row, text=lbl, style='Small.TButton', command=cmd).grid(row=i // 2, column=i % 2, sticky='we', padx=2, pady=2)
        row.columnconfigure((0, 1), weight=1)

        jf = ttk.Frame(mf, style='Card.TFrame')
        jf.pack(fill='x', pady=(8, 0))
        grid = ttk.Frame(jf, style='Card.TFrame')
        grid.pack(side='left')
        for (rr, cc, t, dx, dy) in ((0, 1, '▲', 0, 1), (1, 0, '◀', -1, 0), (1, 2, '▶', 1, 0), (2, 1, '▼', 0, -1),
                                    (0, 0, '◤', -1, 1), (0, 2, '◥', 1, 1), (2, 0, '◣', -1, -1), (2, 2, '◢', 1, -1)):
            ttk.Button(grid, text=t, style='Jog.TButton', command=lambda dx=dx, dy=dy: self.jog(dx, dy)).grid(
                row=rr, column=cc, padx=1, pady=1)
        b = ttk.Button(grid, text='■', style='Jog.TButton', command=lambda: self.grbl.realtime(b'\x85'))
        b.grid(row=1, column=1, padx=1, pady=1)
        LST.Tooltip(b, 'Jog cancel', th)
        jo = ttk.Frame(jf, style='Card.TFrame')
        jo.pack(side='left', padx=(12, 0), fill='x', expand=True)
        ttk.Label(jo, text=T('Βήμα mm'), style='Muted.Card.TLabel').grid(row=0, column=0, sticky='w')
        self.step_var = tk.StringVar(value='10')
        ttk.Combobox(jo, textvariable=self.step_var, values=['0.1', '1', '5', '10', '50', '100'], width=6).grid(
            row=1, column=0, sticky='we')
        ttk.Label(jo, text=T('Ταχ. jog'), style='Muted.Card.TLabel').grid(row=0, column=1, sticky='w', padx=(6, 0))
        self.jogf_var = tk.StringVar(value='3000')
        ttk.Entry(jo, textvariable=self.jogf_var, width=7).grid(row=1, column=1, sticky='we', padx=(6, 0))
        ttk.Label(jo, text=T('Έναρξη από'), style='Muted.Card.TLabel').grid(row=2, column=0, sticky='w', pady=(6, 0))
        self.start_var = tk.StringVar(value=T('Απόλυτες συντεταγμένες'))
        ttk.Combobox(jo, textvariable=self.start_var, state='readonly', width=20,
                     values=[T('Απόλυτες συντεταγμένες'), T('Τρέχουσα θέση'), T('Origin χρήστη')]).grid(
            row=3, column=0, columnspan=2, sticky='we')
        ttk.Label(jo, text='Ctrl + ←↑→↓ = jog', style='Muted.Card.TLabel').grid(row=4, column=0, columnspan=2,
                                                                              sticky='w', pady=(6, 0))
        jo.columnconfigure((0, 1), weight=1)

        # macros tab
        self.macro_row = ttk.Frame(nb, style='Card.TFrame', padding=10)
        nb.add(self.macro_row, text='  ⚙ Macros  ')
        self.build_macros()

        # console tab
        cof = ttk.Frame(nb, style='Card.TFrame', padding=10)
        nb.add(cof, text='  ⌨ ' + T('Κονσόλα') + '  ')
        self.console = tk.Text(cof, height=10, font=(th.mono, 9), wrap='none', bd=0, padx=8, pady=6,
                               highlightthickness=0)
        th.register(self.console, bg='console_bg', fg='console_fg', insertbackground='console_fg')
        self.console.pack(fill='both', expand=True)
        row = ttk.Frame(cof, style='Card.TFrame')
        row.pack(fill='x', pady=(6, 0))
        self.cmd_var = tk.StringVar()
        e = ttk.Entry(row, textvariable=self.cmd_var, font=(th.mono, 10))
        e.pack(side='left', fill='x', expand=True)
        e.bind('<Return>', lambda ev: (self.cmd(self.cmd_var.get()), self.cmd_var.set('')))
        ttk.Button(row, text='$$', width=4, style='Small.TButton', command=lambda: self.cmd('$$')).pack(side='left', padx=(4, 0))
        ttk.Button(row, text='?', width=3, style='Small.TButton', command=lambda: self.grbl.realtime(b'?')).pack(side='left', padx=(4, 0))

        # ---------------- bindings
        c = self.cv
        self._user_view = False      # μέχρι ο χρήστης να κάνει zoom/pan, το τραπέζι γεμίζει το canvas
        c.bind('<Configure>', lambda e: self.redraw() if self._user_view else self.fit_view())
        c.bind('<ButtonPress-1>', self.on_down)
        c.bind('<B1-Motion>', self.on_drag)
        c.bind('<ButtonRelease-1>', self.on_up)
        for b in ('2', '3'):
            c.bind(f'<ButtonPress-{b}>', self.pan_start)
            c.bind(f'<B{b}-Motion>', self.pan_move)
        c.bind('<MouseWheel>', self.on_wheel)
        c.bind('<Button-4>', lambda e: (setattr(e, 'delta', 120), self.on_wheel(e)))
        c.bind('<Button-5>', lambda e: (setattr(e, 'delta', -120), self.on_wheel(e)))
        c.bind('<Motion>', self.on_motion)
        c.bind('<Leave>', lambda e: self.cv.delete('cursor'))
        c.bind('<Double-1>', lambda e: self.fit_view() if not self.sel else (
            self.image_adjust_dialog() if any(o.kind == 'image' for o in self.sel) else None))
        for k, f in (('<Control-z>', self.undo), ('<Control-y>', self.redo), ('<Control-Z>', self.redo),
                     ('<Control-a>', self.select_all), ('<Control-d>', self.duplicate),
                     ('<Control-s>', self.save_project), ('<Control-S>', lambda: self.save_project(True)),
                     ('<Control-o>', self.open_project), ('<Control-n>', self.new_project),
                     ('<Control-i>', self.import_file), ('<Control-p>', self.preview),
                     ('<Control-plus>', lambda: self.zoom_step(1.25)), ('<Control-equal>', lambda: self.zoom_step(1.25)),
                     ('<Control-minus>', lambda: self.zoom_step(0.8)), ('<Control-0>', self.fit_view),
                     ('<F1>', self.shortcuts_help)):
            r.bind(k, lambda e, f=f: f())
        for k, f in (('<Control-c>', self.copy_sel), ('<Control-x>', self.cut_sel), ('<Control-v>', self.paste),
                     ('<Escape>', self.escape), ('<Key-v>', lambda: self.tool_var.set('select')),
                     ('<Key-r>', lambda: self.tool_var.set('rect')), ('<Key-e>', lambda: self.tool_var.set('ellipse')),
                     ('<Key-t>', self.add_text), ('<Key-f>', self.fit_view), ('<Key-F>', self.zoom_selection)):
            r.bind_all(k, lambda e, f=f: f() if self._can_edit() else None)
        r.bind_all('<Delete>', lambda e: self.delete_sel() if self._can_edit() else None)
        for key, dx, dy in (('Left', -1, 0), ('Right', 1, 0), ('Up', 0, 1), ('Down', 0, -1)):
            r.bind_all(f'<{key}>', lambda e, dx=dx, dy=dy: self.nudge(dx, dy, e) if self._can_edit() else None)
            r.bind_all(f'<Control-{key}>', lambda e, dx=dx, dy=dy: self.jog(dx, dy) if self._can_edit() else None)
        th.hooks.append(lambda t: (self.redraw(), self.refresh_layers()))
        self.refresh_ports()
        self.refresh_layers()
        self.update_machine_label()
        self.log(T('{} έτοιμο. Ορίσε θύρα COM και πάτα Σύνδεση.').format(APP))

    # ---------------- νέα βοηθητικά UI
    def update_machine_label(self):
        c = self.cfg
        txt = f"{c.get('machine') or 'Custom'}  ·  {c.get('head') or ''} {c.get('watts', 0):g}W  ·  {c['bed_w']:g}×{c['bed_h']:g} mm"
        self.mach_lbl.config(text=txt)
        self.brand_sub.config(text=c.get('machine') or 'GRBL 1.1 laser')

    def set_machine_state(self, state, pos=None, fs=None):
        role = LST.STATE_COLORS.get(state.split(':')[0], 'muted')
        self.state_lbl.config(text=state)
        self.state_lbl.configure(foreground=self.th[role] if role != 'muted' else self.th['muted'])
        self.hdr_state.set(state, role)
        if pos is not None:
            self.dro['X'].config(text=f'{pos[0]:8.2f}')
            self.dro['Y'].config(text=f'{pos[1]:8.2f}')
        if fs is not None:
            self.fs_lbl.config(text=f'F {fs[0]:g}   S {fs[1] if len(fs) > 1 else 0:g}')

    def build_macros(self):
        for w in self.macro_row.winfo_children():
            w.destroy()
        macros = self.cfg.get('macros') or [
            {'name': 'Air ON', 'gcode': 'M8'}, {'name': 'Air OFF', 'gcode': 'M9'},
            {'name': 'Laser OFF', 'gcode': 'M5'}, {'name': 'Park', 'gcode': 'G90 G0 X0 Y0'}]
        self.cfg['macros'] = macros
        hdr = ttk.Frame(self.macro_row, style='Card.TFrame')
        hdr.pack(fill='x')
        ttk.Label(hdr, text=T('Κουμπιά με δικές σου εντολές G-code'), style='Muted.Card.TLabel').pack(side='left')
        ttk.Button(hdr, text='✎', width=3, style='Small.TButton', command=self.edit_macros).pack(side='right')
        g = ttk.Frame(self.macro_row, style='Card.TFrame')
        g.pack(fill='x', pady=(4, 0))
        for i, mc in enumerate(macros[:12]):
            b = ttk.Button(g, text=mc['name'], style='Small.TButton',
                           command=lambda gc=mc['gcode']: [self.cmd(l) for l in gc.split(';') if l.strip()])
            b.grid(row=i // 3, column=i % 3, sticky='we', padx=2, pady=2)
            LST.Tooltip(b, mc['gcode'].replace(';', '\n'), self.th)
        g.columnconfigure((0, 1, 2), weight=1)

    def edit_macros(self):
        txt = '\n'.join(f"{m['name']} = {m['gcode']}" for m in self.cfg.get('macros', []))
        d = Dialog(self.root, 'Macros', [
            ('m', T('Μία ανά γραμμή:  Όνομα = G-code (πολλές εντολές με ;)'), 'text', txt)])
        if not d.result:
            return
        out = []
        for ln in d.result['m'].splitlines():
            if '=' in ln:
                n, g = ln.split('=', 1)
                if n.strip() and g.strip():
                    out.append({'name': n.strip()[:14], 'gcode': g.strip()})
        self.cfg['macros'] = out
        save_cfg(self.cfg)
        self.build_macros()

    def refresh_recent(self):
        m = self.recent_menu
        m.delete(0, 'end')
        rec = [p for p in self.cfg.get('recent', []) if os.path.exists(p)]
        if not rec:
            m.add_command(label=T('(κανένα)'), state='disabled')
        for p in rec:
            m.add_command(label=os.path.basename(p) + '   —   ' + os.path.dirname(p),
                          command=lambda p=p: self.open_project(p))

    def add_recent(self, p):
        rec = [x for x in self.cfg.get('recent', []) if x != p]
        self.cfg['recent'] = [p] + rec[:7]
        save_cfg(self.cfg)
        self.refresh_recent()

    def set_dirty(self, v=True):
        self.dirty = v
        name = os.path.basename(self.project_path) if self.project_path else T('Χωρίς τίτλο')
        self.root.title(f"{'● ' if v else ''}{name} — {APP}")

    def confirm_discard(self):
        """True αν μπορούμε να προχωρήσουμε (αποθηκεύτηκε ή ο χρήστης δέχτηκε να χαθούν οι αλλαγές)."""
        if not getattr(self, 'dirty', False) or not self.objs:
            return True
        a = messagebox.askyesnocancel(APP, T('Υπάρχουν μη αποθηκευμένες αλλαγές. Αποθήκευση πριν συνεχίσεις;'))
        if a is None:
            return False
        if a:
            self.save_project()
            return not self.dirty
        return True

    def autosave(self):
        try:
            if getattr(self, 'dirty', False) and self.objs:
                data = {'version': 1, 'layers': self.layers, 'objs': [o.to_dict() for o in self.objs],
                        'path': self.project_path}
                tmp = AUTOSAVE_PATH + '.tmp'
                with open(tmp, 'w', encoding='utf-8') as f:
                    json.dump(data, f)
                os.replace(tmp, AUTOSAVE_PATH)
        except Exception:
            pass
        self.root.after(60000, self.autosave)

    def check_recovery(self):
        if not os.path.exists(AUTOSAVE_PATH):
            return
        try:
            with open(AUTOSAVE_PATH, encoding='utf-8') as f:
                data = json.load(f)
            if data.get('objs') and messagebox.askyesno(
                    APP, T('Βρέθηκε αυτόματη αποθήκευση από προηγούμενη συνεδρία που δεν έκλεισε κανονικά. Ανάκτηση;')):
                self._load_data(data, data.get('path'))
                self.set_dirty(True)
                self.log(T('Ανακτήθηκε η αυτόματη αποθήκευση.'))
        except Exception:
            pass

    def copy_sel(self):
        if not self.sel:
            return
        self.clip = [o.clone() for o in self.sel]
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(json.dumps({'laserstudio': [o.to_dict() for o in self.sel]}))
        except Exception:
            pass

    def cut_sel(self):
        self.copy_sel()
        self.delete_sel()

    def paste(self):
        objs = None
        try:
            d = json.loads(self.root.clipboard_get())
            objs = [Obj.from_dict(x) for x in d['laserstudio']]
        except Exception:
            objs = [o.clone() for o in getattr(self, 'clip', [])]
        if not objs:
            return
        self.push_undo()
        for o in objs:
            o.translate(5, -5)
        self.objs.extend(objs)
        self.sel = objs
        self.clip = [o.clone() for o in objs]
        self.changed()

    def escape(self):
        if self.drag:
            self.drag = None
            self.cv.delete('band')
        elif self.tool != 'select':
            self.tool_var.set('select')
        elif self.segs:
            self.segs = None
        else:
            self.sel = []
            self.update_props()
        self.redraw()

    def zoom_step(self, k, cx=None, cy=None):
        self._user_view = True
        cx = self.cv.winfo_width() / 2 if cx is None else cx
        cy = self.cv.winfo_height() / 2 if cy is None else cy
        wx, wy = self.s2w(cx, cy)
        self.zoom = min(max(self.zoom * k, 0.2), 80)
        self.ox, self.oy = cx - wx * self.zoom, cy + wy * self.zoom
        self.redraw()

    def zoom_selection(self):
        if not self.sel:
            return self.fit_view()
        b = self.sel_bbox()
        cw, ch = max(self.cv.winfo_width(), 200), max(self.cv.winfo_height(), 200)
        w, h = max(b[2] - b[0], 1), max(b[3] - b[1], 1)
        self._user_view = True
        self.zoom = min(max(min((cw - 120) / w, (ch - 120) / h), 0.2), 80)
        self.ox = cw / 2 - (b[0] + b[2]) / 2 * self.zoom
        self.oy = ch / 2 + (b[1] + b[3]) / 2 * self.zoom
        self.redraw()

    def shortcuts_help(self):
        rows = [('V / R / E / T', T('Επιλογή') + ' / ' + T('Ορθογώνιο') + ' / ' + T('Έλλειψη') + ' / ' + T('Κείμενο')),
                ('Ctrl+C / X / V', T('Αντιγραφή') + ' / ' + T('Αποκοπή') + ' / ' + T('Επικόλληση')),
                ('Ctrl+D', T('Διπλότυπο')), ('Del', T('Διαγραφή')), ('Ctrl+Z / Ctrl+Y', T('Αναίρεση') + ' / ' + T('Επανάληψη')),
                ('← ↑ → ↓', T('Μετακίνηση επιλογής 1 mm (Shift = 10 mm)')),
                ('Ctrl + ← ↑ → ↓', T('Jog του laser')),
                ('F / Shift+F', T('Προσαρμογή στο τραπέζι') + ' / ' + T('Zoom στην επιλογή')),
                ('Ctrl + / Ctrl − / Ctrl+0', 'Zoom + / − / fit'),
                (T('Τροχός / δεξί κλικ'), 'Zoom / Pan'),
                (T('Λαβές επιλογής'), T('Αλλαγή μεγέθους (Shift = ελεύθερη αναλογία)')),
                ('Alt + ' + T('σύρσιμο'), T('Χωρίς έλξη στο πλέγμα')),
                ('Esc', T('Ακύρωση / αποεπιλογή')),
                ('Ctrl+P', T('Προεπισκόπηση διαδρομών')), ('Ctrl+N / O / S', T('Νέο') + ' / ' + T('Άνοιγμα') + ' / ' + T('Αποθήκευση'))]
        w = tk.Toplevel(self.root)
        w.title(T('Συντομεύσεις πληκτρολογίου'))
        w.transient(self.root)
        f = LST.card(w, self.th, T('Συντομεύσεις πληκτρολογίου'), '⌨', expand=True, pady=0)
        for i, (k, d) in enumerate(rows):
            ttk.Label(f, text=k, style='Card.TLabel', font=(self.th.mono, 10, 'bold'),
                      foreground=self.th['accent']).grid(row=i, column=0, sticky='w', padx=(0, 18), pady=2)
            ttk.Label(f, text=d, style='Card.TLabel').grid(row=i, column=1, sticky='w', pady=2)
        ttk.Button(f, text='OK', style='Accent.TButton', command=w.destroy).grid(row=len(rows), column=0, columnspan=2, pady=(12, 0))
        w.bind('<Escape>', lambda e: w.destroy())

    def update_estimate(self):
        """Εκτίμηση χρόνου εργασίας στο header (υπολογίζεται με καθυστέρηση μετά από αλλαγές)."""
        if getattr(self, '_est_job', None):
            self.root.after_cancel(self._est_job)
        self._est_job = self.root.after(900, self._do_estimate)

    def _do_estimate(self):
        self._est_job = None
        objs = [o for o in self.objs if self.layers[o.layer]['output']]
        if not objs or self.grbl.running:
            self.est_lbl.config(text='')
            return
        self._est_gen = getattr(self, '_est_gen', 0) + 1
        gen, layers, cfg, objs_all = self._est_gen, copy.deepcopy(self.layers), dict(self.cfg), list(self.objs)

        def work():
            try:
                b = build_gcode(objs_all, layers, cfg, (0, 0))
                self.evq.put(('est', gen, b.t, len(objs)))
            except Exception:
                self.evq.put(('est', gen, None, 0))
        threading.Thread(target=work, daemon=True).start()

    def _can_edit(self):
        """True if no Entry/Text/Combobox has focus."""
        w = self.root.focus_get()
        if w is None or w == self.cv or isinstance(w, tk.Tk):
            return True
        return not isinstance(w, (ttk.Entry, tk.Entry, tk.Text, ttk.Combobox))

    def focus_canvas(self):
        w = self.root.focus_get()
        return w is None or w == self.cv or isinstance(w, (tk.Tk,))

    @staticmethod
    def _f(var, default=0.0):
        try:
            return float(var.get().replace(',', '.'))
        except ValueError:
            return default

    def log(self, msg):
        self.console.insert('end', msg + '\n')
        n = int(self.console.index('end').split('.')[0])
        if n > 3000:
            self.console.delete('1.0', f'{n - 2000}.0')
        self.console.see('end')

    # ---------------- view
    def w2s(self, x, y):
        return self.ox + x * self.zoom, self.oy - y * self.zoom

    def s2w(self, sx, sy):
        return (sx - self.ox) / self.zoom, (self.oy - sy) / self.zoom

    def fit_view(self):
        cw, ch = max(self.cv.winfo_width(), 200), max(self.cv.winfo_height(), 200)
        bw, bh = self.cfg['bed_w'], self.cfg['bed_h']
        self._user_view = False
        self.zoom = min((cw - 60) / bw, (ch - 60) / bh)
        self.ox = (cw - bw * self.zoom) / 2
        self.oy = ch - (ch - bh * self.zoom) / 2
        self.redraw()

    def on_wheel(self, e):
        self._user_view = True
        wx, wy = self.s2w(e.x, e.y)
        self.zoom *= 1.15 if e.delta > 0 else 1 / 1.15
        self.zoom = min(max(self.zoom, 0.2), 80)
        self.ox = e.x - wx * self.zoom
        self.oy = e.y + wy * self.zoom
        self.redraw()

    def pan_start(self, e):
        self._user_view = True
        self._pan = (e.x, e.y, self.ox, self.oy)

    def pan_move(self, e):
        x, y, ox, oy = self._pan
        self.ox, self.oy = ox + e.x - x, oy + e.y - y
        self.redraw()

    def on_motion(self, e):
        x, y = self.s2w(e.x, e.y)
        txt = T('X {:7.2f}  Y {:7.2f} mm   |   αντικείμενα: {}  επιλεγμένα: {}').format(x, y, len(self.objs), len(self.sel))
        if self.sel:
            b = self.sel_bbox()
            txt += f'   ({b[2] - b[0]:.2f} x {b[3] - b[1]:.2f} mm)'
        self.status.config(text=txt)
        # δείκτες θέσης πάνω στους χάρακες
        c, p = self.cv, self.th
        c.delete('cursor')
        c.create_line(e.x, 0, e.x, RULER, fill=p['accent'], width=2, tags='cursor')
        c.create_line(0, e.y, RULER, e.y, fill=p['accent'], width=2, tags='cursor')
        if self.sel and self.tool == 'select' and not self.drag:
            h = self.handle_at(e.x, e.y)
            c.configure(cursor={'nw': 'size_nw_se', 'se': 'size_nw_se', 'ne': 'size_ne_sw', 'sw': 'size_ne_sw',
                                'n': 'sb_v_double_arrow', 's': 'sb_v_double_arrow', 'e': 'sb_h_double_arrow',
                                'w': 'sb_h_double_arrow'}.get(h, '') if h else ('fleur' if self.hit(x, y) in self.sel else ''))
        elif self.tool in ('rect', 'ellipse'):
            c.configure(cursor='crosshair')

    def redraw(self):
        c, p = self.cv, self.th
        c.delete('all')
        self.photos = []
        bw, bh = self.cfg['bed_w'], self.cfg['bed_h']
        x0, y0 = self.w2s(0, 0)
        x1, y1 = self.w2s(bw, bh)
        # σκιά + τραπέζι
        c.create_rectangle(x0 + 5, y1 + 5, x1 + 5, y0 + 5, fill='#07080b' if p.dark else '#c9d0da', outline='')
        c.create_rectangle(x0, y1, x1, y0, fill=p['bed'], outline='')
        z = self.zoom
        minor = 1 if z > 8 else (5 if z > 2.5 else (10 if z > 0.8 else 25))
        major = minor * (10 if minor in (1, 5) else 5) if minor != 10 else 50
        if minor * z >= 5:
            for gx in np.arange(0, bw + 0.01, minor):
                if gx % major:
                    sx = self.ox + gx * z
                    c.create_line(sx, y0, sx, y1, fill=p['grid_minor'])
            for gy in np.arange(0, bh + 0.01, minor):
                if gy % major:
                    sy = self.oy - gy * z
                    c.create_line(x0, sy, x1, sy, fill=p['grid_minor'])
        for gx in np.arange(0, bw + 0.01, major):
            sx = self.ox + gx * z
            c.create_line(sx, y0, sx, y1, fill=p['grid_major'])
        for gy in np.arange(0, bh + 0.01, major):
            sy = self.oy - gy * z
            c.create_line(x0, sy, x1, sy, fill=p['grid_major'])
        c.create_rectangle(x0, y1, x1, y0, outline=p['bed_edge'])
        # origin
        org = self.cfg.get('origin', 'front-left')
        wx = {'front-left': 0, 'rear-left': 0, 'front-right': bw, 'rear-right': bw}.get(org, bw / 2)
        wy = {'front-left': 0, 'front-right': 0, 'rear-left': bh, 'rear-right': bh}.get(org, bh / 2)
        sx, sy = self.w2s(wx, wy)
        c.create_oval(sx - 5, sy - 5, sx + 5, sy + 5, fill=p['accent'], outline=p['bed'], width=2)

        for o in self.objs:
            col = p.display_color(self.layers[o.layer]['color'])
            if o.kind == 'image':
                self.draw_image(o)
                a, b_ = self.w2s(o.x, o.y + o.h)
                d, e = self.w2s(o.x + o.w, o.y)
                c.create_rectangle(a, b_, d, e, outline=col)
            else:
                for pp, cl in o.polys:
                    s = np.column_stack([self.ox + pp[:, 0] * z, self.oy - pp[:, 1] * z])
                    if cl:
                        s = np.vstack([s, s[:1]])
                    if len(s) >= 2:
                        c.create_line(*s.ravel().tolist(), fill=col, width=1.4 if o in self.sel else 1)
        if self.segs:
            self.draw_preview()
            if not self.prev_bar.winfo_ismapped():
                self.prev_bar.pack(side='bottom', fill='x', before=self.cv)
        elif self.prev_bar.winfo_ismapped():
            self.prev_bar.pack_forget()
        if self.sel:
            for o in self.sel:
                b = o.bbox()
                a, b_ = self.w2s(b[0], b[3])
                d, e = self.w2s(b[2], b[1])
                c.create_rectangle(a, b_, d, e, outline=p['sel'], dash=(3, 3))
            if self.tool == 'select':
                hs = self.handles()
                (ax, ay), (dx, dy) = hs['nw'], hs['se']
                c.create_rectangle(ax, ay, dx, dy, outline=p['sel'])
                for k, (hx, hy) in hs.items():
                    c.create_rectangle(hx - 4, hy - 4, hx + 4, hy + 4, fill=p['bed'], outline=p['sel'], width=1.5)
                bb = self.sel_bbox()
                lbl = f'{bb[2] - bb[0]:.1f} × {bb[3] - bb[1]:.1f} mm'
                t = c.create_text((ax + dx) / 2, dy + 16, text=lbl, fill='#ffffff', font=(p.ui, 8, 'bold'))
                r_ = c.bbox(t)
                c.create_rectangle(r_[0] - 6, r_[1] - 2, r_[2] + 6, r_[3] + 2, fill=p['sel'], outline='')
                c.tag_raise(t)
        self.draw_rulers()
        self.draw_head()
        try:
            self.zoom_lbl.config(text=f'🔍 {self.zoom / 3.78 * 100:.0f}%')
        except Exception:
            pass

    def draw_rulers(self):
        c, p, z = self.cv, self.th, self.zoom
        W, H = max(c.winfo_width(), 10), max(c.winfo_height(), 10)
        c.create_rectangle(0, 0, W, RULER, fill=p['panel'], outline='')
        c.create_rectangle(0, 0, RULER, H, fill=p['panel'], outline='')
        c.create_line(0, RULER, W, RULER, fill=p['border'])
        c.create_line(RULER, 0, RULER, H, fill=p['border'])
        step = next(s for s in (1, 2, 5, 10, 20, 50, 100, 200, 500) if s * z >= 45)
        sub = step / 5
        f = (p.ui, 7)
        wx0, wy1 = self.s2w(RULER, RULER)
        wx1, wy0 = self.s2w(W, H)
        v = math.floor(wx0 / sub) * sub
        while v <= wx1:
            sx = self.ox + v * z
            if sx > RULER:
                big = abs(v / step - round(v / step)) < 1e-6
                c.create_line(sx, RULER - (9 if big else 4), sx, RULER, fill=p['ruler'])
                if big:
                    c.create_text(sx + 3, 2, text=f'{v:g}', anchor='nw', fill=p['ruler'], font=f)
            v += sub
        v = math.floor(wy0 / sub) * sub
        while v <= wy1:
            sy = self.oy - v * z
            if sy > RULER:
                big = abs(v / step - round(v / step)) < 1e-6
                c.create_line(RULER - (9 if big else 4), sy, RULER, sy, fill=p['ruler'])
                if big:
                    c.create_text(RULER - 2, sy - 1, text=f'{v:g}', anchor='se', fill=p['ruler'], font=(p.ui, 6))
            v += sub
        c.create_rectangle(0, 0, RULER, RULER, fill=p['panel'], outline='')
        c.create_text(RULER / 2, RULER / 2, text='mm', fill=p['muted'], font=(p.ui, 6))

    def handles(self):
        b = self.sel_bbox()
        a, b_ = self.w2s(b[0], b[3])
        d, e = self.w2s(b[2], b[1])
        a, b_, d, e = a - 6, b_ - 6, d + 6, e + 6
        mx, my = (a + d) / 2, (b_ + e) / 2
        return {'nw': (a, b_), 'n': (mx, b_), 'ne': (d, b_), 'e': (d, my),
                'se': (d, e), 's': (mx, e), 'sw': (a, e), 'w': (a, my)}

    def handle_at(self, sx, sy):
        if not self.sel:
            return None
        for k, (hx, hy) in self.handles().items():
            if abs(sx - hx) <= 7 and abs(sy - hy) <= 7:
                return k
        return None

    def snap(self, wx, wy, e=None):
        if not self.snap_var.get() or (e is not None and e.state & 0x20008):   # Alt
            return wx, wy
        z = self.zoom
        g = 1 if z > 8 else (5 if z > 2.5 else (10 if z > 0.8 else 25))
        g = g / 2 if g >= 5 else g
        return round(wx / g) * g, round(wy / g) * g

    def scale_sel_to(self, x, y, w, h):
        b = self.sel_bbox()
        bw, bh = b[2] - b[0], b[3] - b[1]
        sx = w / bw if bw > 1e-9 else 1
        sy = h / bh if bh > 1e-9 else 1
        for o in self.sel:
            if o.kind == 'image':
                o.x, o.y = x + (o.x - b[0]) * sx, y + (o.y - b[1]) * sy
                o.w, o.h = o.w * sx, o.h * sy
            else:
                o.map(lambda p: np.column_stack([x + (p[:, 0] - b[0]) * sx, y + (p[:, 1] - b[1]) * sy]))

    def draw_image(self, o):
        sw, sh = int(o.w * self.zoom), int(o.h * self.zoom)
        if sw < 1 or sh < 1:
            return
        if sw * sh > 9e6:
            sw, sh = int(sw / 3), int(sh / 3)
        key = (id(o.img), sw, sh)
        ph = self.img_cache.get(key)
        if ph is None:
            if len(self.img_cache) > 40:
                self.img_cache.clear()
            ph = ImageTk.PhotoImage(o.img.resize((sw, sh), Image.BILINEAR))
            self.img_cache[key] = ph
        self.photos.append(ph)
        sx, sy = self.w2s(o.x, o.y + o.h)
        self.cv.create_image(sx, sy, image=ph, anchor='nw')
        if sw != int(o.w * self.zoom):
            self.cv.create_text(sx + 4, sy + 4, text=T('(μειωμένη προβολή)'), anchor='nw', fill='#888')

    def set_preview(self, b):
        self.segs = b.segs
        self.prev_seg_t = b.seg_t
        self.prev_total = b.t
        self.prev_t.set(100.0)
        if not self.prev_bar.winfo_ismapped():
            self.prev_bar.pack(side='bottom', fill='x', before=self.cv)

    def draw_preview(self):
        segs = self.segs
        tt = self.prev_seg_t
        if tt and len(tt) == len(segs) and self.prev_t.get() < 99.99:
            import bisect
            lim = self.prev_total * self.prev_t.get() / 100
            segs = segs[:bisect.bisect_right(tt, lim)]
            cur = lim
        else:
            cur = self.prev_total
        self.prev_lbl.config(text=f"{cur / 60:.1f}' / {self.prev_total / 60:.1f}'")
        if segs and self.prev_t.get() < 99.99:
            x, y = segs[-1][2], segs[-1][3]
            sx, sy = self.ox + x * self.zoom, self.oy - y * self.zoom
            self.cv.create_oval(sx - 5, sy - 5, sx + 5, sy + 5, outline='#e00', width=2, tags='prevhead')
        burn = [s for s in segs if s[4] > 0]
        travel = [s for s in segs if s[4] <= 0]
        z = self.zoom
        if len(travel) < 30000:
            for x0, y0, x1, y1, _ in travel:
                self.cv.create_line(self.ox + x0 * z, self.oy - y0 * z, self.ox + x1 * z, self.oy - y1 * z, fill='#ff9090', dash=(2, 3))
        step = max(1, len(burn) // 80000)
        for x0, y0, x1, y1, s in burn[::step]:
            g = int(200 * (1 - min(s, 1)))
            self.cv.create_line(self.ox + x0 * z, self.oy - y0 * z, self.ox + x1 * z, self.oy - y1 * z,
                                fill=f'#{g:02x}{g:02x}ff', width=2)

    def draw_head(self):
        self.cv.delete('head')
        if not self.grbl.connected:
            return
        sx, sy = self.w2s(self.wpos[0], self.wpos[1])
        col = self.th['bad']
        self.cv.create_oval(sx - 9, sy - 9, sx + 9, sy + 9, outline=col, width=1, tags='head')
        self.cv.create_line(sx - 14, sy, sx + 14, sy, fill=col, width=2, tags='head')
        self.cv.create_line(sx, sy - 14, sx, sy + 14, fill=col, width=2, tags='head')
        self.cv.create_oval(sx - 3, sy - 3, sx + 3, sy + 3, fill=col, outline='', tags='head')

    # ---------------- mouse
    def hit(self, wx, wy):
        tol = 4 / self.zoom
        best, ba = None, 1e18
        for o in self.objs:
            b = o.bbox()
            if b[0] - tol <= wx <= b[2] + tol and b[1] - tol <= wy <= b[3] + tol:
                a = (b[2] - b[0] + tol) * (b[3] - b[1] + tol)
                if a < ba:
                    best, ba = o, a
        return best

    def on_down(self, e):
        self.cv.focus_set()
        wx, wy = self.s2w(e.x, e.y)
        shift = e.state & 0x1
        if self.tool in ('rect', 'ellipse'):
            wx, wy = self.snap(wx, wy, e)
            self.drag = ['draw', wx, wy]
            return
        h = self.handle_at(e.x, e.y)
        if h:
            self.drag = ['scale', h, False]
            return
        o = self.hit(wx, wy)
        if o:
            if shift:
                if o in self.sel:
                    self.sel.remove(o)
                else:
                    self.sel.append(o)
            elif o not in self.sel:
                self.sel = [o]
            b = self.sel_bbox() if self.sel else (wx, wy)
            self.drag = ['move', wx, wy, False, b[0], b[1]]
        else:
            if not shift:
                self.sel = []
            self.drag = ['band', e.x, e.y]
        self.update_props()
        self.redraw()

    def on_drag(self, e):
        if not self.drag:
            return
        wx, wy = self.s2w(e.x, e.y)
        k = self.drag[0]
        p = self.th
        if k == 'move' and self.sel:
            if not self.drag[3]:
                self.push_undo()
                self.drag[3] = True
            tx, ty = self.snap(self.drag[4] + wx - self.drag[1], self.drag[5] + wy - self.drag[2], e)
            b = self.sel_bbox()
            dx, dy = tx - b[0], ty - b[1]
            if dx or dy:
                for o in self.sel:
                    o.translate(dx, dy)
            self.segs = None
            self.redraw()
            self.update_props()
        elif k == 'scale' and self.sel:
            if not self.drag[2]:
                self.push_undo()
                self.drag[2] = True
            wx, wy = self.snap(wx, wy, e)
            h = self.drag[1]
            b = list(self.sel_bbox())
            bw, bh = b[2] - b[0], b[3] - b[1]
            nb = list(b)
            if 'w' in h:
                nb[0] = min(wx, b[2] - 0.1)
            if 'e' in h:
                nb[2] = max(wx, b[0] + 0.1)
            if 's' in h:
                nb[1] = min(wy, b[3] - 0.1)
            if 'n' in h:
                nb[3] = max(wy, b[1] + 0.1)
            if len(h) == 2 and self.lock_ratio.get() and not (e.state & 0x1) and bw > 1e-9 and bh > 1e-9:
                kx, ky = (nb[2] - nb[0]) / bw, (nb[3] - nb[1]) / bh
                kk = kx if abs(kx - 1) > abs(ky - 1) else ky
                nw, nh = bw * kk, bh * kk
                if 'w' in h:
                    nb[0] = nb[2] - nw
                else:
                    nb[2] = nb[0] + nw
                if 's' in h:
                    nb[1] = nb[3] - nh
                else:
                    nb[3] = nb[1] + nh
            self.scale_sel_to(nb[0], nb[1], nb[2] - nb[0], nb[3] - nb[1])
            self.segs = None
            self.redraw()
            self.update_props()
        elif k == 'band':
            self.cv.delete('band')
            self.cv.create_rectangle(self.drag[1], self.drag[2], e.x, e.y, outline=p['sel'], dash=(3, 2), tags='band')
        elif k == 'draw':
            wx, wy = self.snap(wx, wy, e)
            self.cv.delete('band')
            sx, sy = self.w2s(self.drag[1], self.drag[2])
            ex, ey = self.w2s(wx, wy)
            f = self.cv.create_rectangle if self.tool == 'rect' else self.cv.create_oval
            f(sx, sy, ex, ey, outline=p['accent'], width=1.5, tags='band')
            self.cv.create_text(ex + 10, ey + 10, anchor='nw', tags='band', fill=p['accent'], font=(p.ui, 8, 'bold'),
                                text=f'{abs(wx - self.drag[1]):.1f} × {abs(wy - self.drag[2]):.1f} mm')

    def on_up(self, e):
        if not self.drag:
            return
        k = self.drag[0]
        wx, wy = self.s2w(e.x, e.y)
        if k == 'band':
            x0, y0 = self.s2w(self.drag[1], self.drag[2])
            bx = (min(x0, wx), min(y0, wy), max(x0, wx), max(y0, wy))
            if bx[2] - bx[0] > 0.5 or bx[3] - bx[1] > 0.5:
                for o in self.objs:
                    b = o.bbox()
                    if b[0] >= bx[0] and b[1] >= bx[1] and b[2] <= bx[2] and b[3] <= bx[3] and o not in self.sel:
                        self.sel.append(o)
        elif k == 'draw':
            wx, wy = self.snap(wx, wy, e)
            x0, y0 = self.drag[1], self.drag[2]
            w, h = abs(wx - x0), abs(wy - y0)
            if w > 0.5 and h > 0.5:
                self.push_undo()
                o = Obj('path', self.cur_layer())
                if self.tool == 'rect':
                    o.polys = [(rect_poly(min(x0, wx), min(y0, wy), w, h), True)]
                else:
                    o.polys = [(ellipse_poly((x0 + wx) / 2, (y0 + wy) / 2, w / 2, h / 2), True)]
                self.objs.append(o)
                self.sel = [o]
            self.tool_var.set('select')
        moved = k in ('draw',) or (k == 'move' and self.drag[3]) or (k == 'scale' and self.drag[2])
        self.drag = None
        self.cv.delete('band')
        self.cv.configure(cursor='')
        if moved:
            self.changed()
        else:
            self.update_props()
            self.redraw()

    def nudge(self, dx, dy, e):
        if not self.sel:
            return
        s = 10 if e.state & 0x1 else 1
        self.push_undo()
        for o in self.sel:
            o.translate(dx * s, dy * s)
        self.changed()

    # ---------------- state
    def changed(self, dirty=True):
        self.segs = None
        self.refresh_layers()
        self.update_props()
        self.redraw()
        if dirty:
            self.set_dirty(True)
        self.update_estimate()

    def push_undo(self):
        self.undo_stack.append([o.clone() for o in self.objs])
        self.undo_stack = self.undo_stack[-40:]
        self.redo_stack.clear()

    def undo(self):
        if self.undo_stack:
            self.redo_stack.append(self.objs)
            old_ids = {id(o) for o in self.sel}
            self.objs = self.undo_stack.pop()
            self.sel = [o for o in self.objs if id(o) in old_ids]
            self.changed()

    def redo(self):
        if self.redo_stack:
            self.undo_stack.append(self.objs)
            old_ids = {id(o) for o in self.sel}
            self.objs = self.redo_stack.pop()
            self.sel = [o for o in self.objs if id(o) in old_ids]
            self.changed()

    def cur_layer(self):
        s = self.ltree.selection()
        return int(s[0]) if s else 0

    def refresh_layers(self):
        t = self.ltree
        keep = t.selection()
        t.delete(*t.get_children())
        for i in range(len(self.layers)):
            L = self.layers[i]
            t.tag_configure(f'L{i}', foreground=self.th.display_color(L['color']) if hasattr(self, 'th') else L['color'])
            has_img = any(o.layer == i and o.kind == 'image' for o in self.objs)
            mode = L['mode'] + ('+Img' if has_img else '') + ''.join('→' + s['mode'] for s in L.get('subs', []))
            t.insert('', 'end', iid=str(i), text=f'■ {L["name"]}', tags=(f'L{i}',),
                     values=(mode, f'{L["speed"]:g}', f'{L["power"]:g}', L['passes'], T('Ναι') if L['output'] else T('Όχι')))
        if keep and t.exists(keep[0]):
            t.selection_set(keep[0])

    def set_layer(self, i):
        if not self.sel:
            self.ltree.selection_set(str(i)) if self.ltree.exists(str(i)) else None
            return
        self.push_undo()
        for o in self.sel:
            o.layer = i
        self.changed()

    def edit_layer_ev(self, e):
        s = self.ltree.identify_row(e.y)
        if s:
            self.edit_layer(int(s))

    def edit_layer(self, i):
        L = self.layers[i]

        def extra(f, r, dlg):
            presets = _material_presets(self.cfg)
            ttk.Label(f, text=T('Preset υλικού')).grid(row=r, column=0, sticky='w')
            pv = tk.StringVar()
            cb = ttk.Combobox(f, textvariable=pv, values=[p[0] for p in presets], state='readonly', width=32)
            cb.grid(row=r, column=1)

            def apply_p(_):
                idx = cb.current()
                if 0 <= idx < len(presets):
                    for k, v in presets[idx][1].items():
                        if k in dlg.vars:
                            var, typ = dlg.vars[k]
                            var.set(v if typ in ('bool', 'choice') else str(v))
            cb.bind('<<ComboboxSelected>>', apply_p)

        g = L.get
        fields = [('name', T('Όνομα'), 'str', L['name']),
                  ('mode', T('Λειτουργία (διανύσματα)'), 'choice', L['mode'], MODES),
                  ('speed', T('Ταχύτητα mm/min'), 'float', L['speed']),
                  ('power', T('Ισχύς max %'), 'float', L['power']),
                  ('passes', T('Περάσματα'), 'int', L['passes']),
                  ('laser_on', T('Εντολή laser (M4 = δυναμική ισχύς)'), 'choice', g('laser_on', 'default'), LASER_ON),
                  ('air', 'Air assist (M8/M9)', 'bool', g('air', False)),
                  ('output', T('Έξοδος (ενεργό)'), 'bool', L['output'])]
        t_fill = [('interval', T('Διάστημα γραμμών mm'), 'float', L['interval']),
                  ('bidir', T('Αμφίδρομο σκανάρισμα'), 'bool', L['bidir']),
                  ('overscan', 'Overscan mm', 'float', L['overscan']),
                  ('overscan_pct', T('Overscan % ταχύτητας (0 = χρήση mm)'), 'float', g('overscan_pct', 0.0)),
                  ('fill_angle', T('Γωνία γέμισμα °'), 'float', g('fill_angle', 0)),
                  ('crosshatch', T('Διασταυρούμενο (crosshatch)'), 'bool', g('crosshatch', False)),
                  ('dot_width', T('Διόρθωση πλάτους κουκκίδας mm'), 'float', g('dot_width', 0.0)),
                  ('min_power', T('Ισχύς min % (εικόνα)'), 'float', L['min_power']),
                  ('img_mode', T('Λειτουργία εικόνας'), 'choice', g('img_mode', 'Dither'), LSE.IMG_MODES_EXT),
                  ('negative', T('Αρνητικό εικόνας'), 'bool', g('negative', False))]
        t_line = [('order', T('Σειρά κοπής (inner = εσωτερικά πρώτα)'), 'choice', g('order', 'inner'), ORDERS),
                  ('lead_in', 'Lead-in mm', 'float', g('lead_in', 0.0)),
                  ('lead_out', 'Lead-out mm', 'float', g('lead_out', 0.0)),
                  ('overcut', 'Overcut mm', 'float', g('overcut', 0.0)),
                  ('ramp_len', T('Ramp μήκος mm (σταδιακή ισχύς)'), 'float', g('ramp_len', 0.0)),
                  ('ramp_min', T('Ramp αρχική ισχύς %'), 'float', g('ramp_min', 20.0)),
                  ('perf', T('Perforation (διάτρηση)'), 'bool', g('perf', False)),
                  ('perf_on', T('Perforation: κόψιμο mm'), 'float', g('perf_on', 1.0)),
                  ('perf_off', T('Perforation: κενό mm'), 'float', g('perf_off', 1.0))]
        sub = (g('subs') or [{}])[0]
        t_sub = [('sub_on', T('Ενεργό sub-layer (2η λειτουργία στα ίδια αντικείμενα)'), 'bool', bool(g('subs'))),
                 ('sub_mode', T('Λειτουργία'), 'choice', sub.get('mode', 'Line'), MODES),
                 ('sub_speed', T('Ταχύτητα mm/min'), 'float', sub.get('speed', L['speed'])),
                 ('sub_power', T('Ισχύς max %'), 'float', sub.get('power', L['power'])),
                 ('sub_passes', T('Περάσματα'), 'int', sub.get('passes', 1)),
                 ('sub_interval', T('Διάστημα γραμμών mm'), 'float', sub.get('interval', L['interval']))]
        d = Dialog(self.root, f'Layer {L["name"]}', fields, extra,
                   tabs=[(T('Fill / Εικόνα'), t_fill), (T('Line / Κόψιμο'), t_line), ('Sub-layer', t_sub)])
        if d.result:
            r = d.result
            clamp_pct = lambda v: min(max(v, 0), 100)
            r['power'] = clamp_pct(r['power'])
            r['passes'] = max(1, r['passes'])
            r['interval'] = max(0.03, r['interval'])
            r['ramp_min'] = clamp_pct(r['ramp_min'])
            for k in ('overscan', 'overscan_pct', 'dot_width', 'lead_in', 'lead_out', 'overcut', 'ramp_len'):
                r[k] = max(0.0, r[k])
            if r.pop('sub_on'):
                r['subs'] = [{'mode': r['sub_mode'], 'speed': r['sub_speed'], 'power': clamp_pct(r['sub_power']),
                              'passes': max(1, r['sub_passes']), 'interval': max(0.03, r['sub_interval'])}]
            else:
                r['subs'] = []
            for k in ('sub_mode', 'sub_speed', 'sub_power', 'sub_passes', 'sub_interval'):
                r.pop(k)
            L.update(r)
            self.changed()

    # ---------------- selection ops
    def sel_bbox(self, objs=None):
        bbs = np.array([o.bbox() for o in (objs or self.sel)])
        return (bbs[:, 0].min(), bbs[:, 1].min(), bbs[:, 2].max(), bbs[:, 3].max())

    def update_props(self):
        if not self.sel:
            for v in self.pv.values():
                v.set('')
            return
        b = self.sel_bbox()
        for k, v in zip('XYWH', (b[0], b[1], b[2] - b[0], b[3] - b[1])):
            self.pv[k].set(f'{v:.2f}')

    def apply_props(self):
        if not self.sel:
            return
        try:
            x, y, w, h = (float(self.pv[k].get().replace(',', '.')) for k in 'XYWH')
        except ValueError:
            return
        b = self.sel_bbox()
        bw, bh = b[2] - b[0], b[3] - b[1]
        if self.lock_ratio.get() and bw > 1e-9 and bh > 1e-9:
            if abs(w - bw) > 1e-6:
                h = w * bh / bw
            elif abs(h - bh) > 1e-6:
                w = h * bw / bh
        sx = w / bw if bw > 1e-9 else 1
        sy = h / bh if bh > 1e-9 else 1
        self.push_undo()
        for o in self.sel:
            if o.kind == 'image':
                o.x, o.y = x + (o.x - b[0]) * sx, y + (o.y - b[1]) * sy
                o.w, o.h = o.w * sx, o.h * sy
            else:
                o.map(lambda p: np.column_stack([x + (p[:, 0] - b[0]) * sx, y + (p[:, 1] - b[1]) * sy]))
        self.changed()

    def rotate_sel(self, deg):
        if not self.sel:
            return
        self.push_undo()
        b = self.sel_bbox()
        cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        a = math.radians(deg)
        c, s = math.cos(a), math.sin(a)

        def rot(p):
            return np.column_stack([cx + (p[:, 0] - cx) * c - (p[:, 1] - cy) * s,
                                    cy + (p[:, 0] - cx) * s + (p[:, 1] - cy) * c])
        for o in self.sel:
            if o.kind == 'image':
                ppm = max(o.img.width / o.w, o.img.height / o.h)
                im = o.img.resize((max(1, round(o.w * ppm)), max(1, round(o.h * ppm))))
                # For 90-degree multiples, use expand=False and swap dimensions
                if abs(deg % 90) < 1e-9:
                    im = im.rotate(deg, expand=False, fillcolor=255, resample=Image.BICUBIC)
                    if abs(deg % 180) == 90:
                        o.w, o.h = o.h, o.w
                else:
                    im = im.rotate(deg, expand=True, fillcolor=255, resample=Image.BICUBIC)
                    o.w, o.h = im.width / ppm, im.height / ppm
                oc = rot(np.array([[o.x + o.w / 2, o.y + o.h / 2]]))[0]
                o.img = im
                o.x, o.y = oc[0] - o.w / 2, oc[1] - o.h / 2
            else:
                o.map(rot)
        self.changed()

    def mirror_sel(self, horiz):
        if not self.sel:
            return
        self.push_undo()
        b = self.sel_bbox()
        cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        for o in self.sel:
            if o.kind == 'image':
                if horiz:
                    o.x = 2 * cx - (o.x + o.w)
                    o.img = ImageOps.mirror(o.img)
                else:
                    o.y = 2 * cy - (o.y + o.h)
                    o.img = ImageOps.flip(o.img)
            elif horiz:
                o.map(lambda p: np.column_stack([2 * cx - p[:, 0], p[:, 1]]))
            else:
                o.map(lambda p: np.column_stack([p[:, 0], 2 * cy - p[:, 1]]))
        self.changed()

    def select_all(self):
        self.sel = list(self.objs)
        self.changed()

    def delete_sel(self):
        if self.sel:
            self.push_undo()
            self.objs = [o for o in self.objs if o not in self.sel]
            self.sel = []
            self.changed()

    def duplicate(self):
        if not self.sel:
            return
        self.push_undo()
        new = []
        for o in self.sel:
            n = o.clone()
            n.translate(5, -5)
            new.append(n)
        self.objs += new
        self.sel = new
        self.changed()

    def center_sel(self):
        objs = self.sel or self.objs
        if not objs:
            return
        self.push_undo()
        b = self.sel_bbox(objs)
        dx = self.cfg['bed_w'] / 2 - (b[0] + b[2]) / 2
        dy = self.cfg['bed_h'] / 2 - (b[1] + b[3]) / 2
        for o in objs:
            o.translate(dx, dy)
        self.changed()

    def place_new(self, o):
        b = o.bbox()
        x0, y0 = self.s2w(self.cv.winfo_width() / 2, self.cv.winfo_height() / 2)
        x0 = min(max(x0, 0), self.cfg['bed_w'])
        y0 = min(max(y0, 0), self.cfg['bed_h'])
        o.translate(x0 - (b[0] + b[2]) / 2, y0 - (b[1] + b[3]) / 2)
        self.push_undo()
        self.objs.append(o)
        self.sel = [o]
        self.changed()

    # ---------------- tools
    def add_text(self):
        try:
            from matplotlib import font_manager
            fonts = sorted({f.name for f in font_manager.fontManager.ttflist})
        except Exception:
            fonts = ['DejaVu Sans']
        d = Dialog(self.root, T('Κείμενο'), [('text', T('Κείμενο'), 'text', T('Γεια σου')),
                                          ('font', T('Γραμματοσειρά'), 'combo', 'Arial' if 'Arial' in fonts else 'DejaVu Sans', fonts),
                                          ('size', T('Ύψος mm'), 'float', 20),
                                          ('bold', T('Έντονα'), 'bool', False),
                                          ('italic', T('Πλάγια'), 'bool', False)])
        if not d.result or not d.result['text'].strip():
            return
        r = d.result
        try:
            polys = text_polys(r['text'], r['size'], r['font'], r['bold'], r['italic'])
        except Exception as e:
            messagebox.showerror(APP, T('Σφάλμα γραμματοσειράς: {}').format(e))
            return
        if not polys:
            return
        o = Obj('path', self.cur_layer())
        o.polys = polys
        self.place_new(o)

    def add_star(self):
        d = Dialog(self.root, T('Πολύγωνο / Αστέρι'), [('n', T('Κορυφές'), 'int', 5), ('r', T('Ακτίνα mm'), 'float', 30),
                                                     ('inner', T('Εσωτ. λόγος (1 = πολύγωνο)'), 'float', 0.45)])
        if d.result:
            o = Obj('path', self.cur_layer())
            o.polys = [(star_poly(0, 0, d.result['r'], max(3, d.result['n']), d.result['inner']), True)]
            self.place_new(o)

    def offset_sel(self):
        paths = [o for o in self.sel if o.kind == 'path']
        if not paths:
            messagebox.showinfo(APP, T('Επίλεξε διανυσματικά αντικείμενα.'))
            return
        d = Dialog(self.root, 'Offset', [('dist', T('Απόσταση mm (+ έξω / - μέσα)'), 'float', 2.0),
                                         ('keep', T('Κράτα το αρχικό'), 'bool', True)])
        if not d.result:
            return
        try:
            polys = offset_polys([pc for o in paths for pc in o.polys], d.result['dist'])
        except Exception as e:
            messagebox.showerror(APP, T('Offset απέτυχε: {}').format(e))
            return
        if not polys:
            messagebox.showinfo(APP, T('Το offset δεν έδωσε αποτέλεσμα (πολύ μεγάλη αρνητική τιμή;).'))
            return
        self.push_undo()
        if not d.result['keep']:
            self.objs = [o for o in self.objs if o not in paths]
        o = Obj('path', paths[0].layer)
        o.polys = polys
        self.objs.append(o)
        self.sel = [o]
        self.changed()

    def array_sel(self):
        if not self.sel:
            return
        d = Dialog(self.root, T('Πίνακας αντιγράφων'), [('cols', T('Στήλες'), 'int', 3), ('rows', T('Γραμμές'), 'int', 2),
                                                     ('gx', T('Κενό X mm'), 'float', 5), ('gy', T('Κενό Y mm'), 'float', 5)])
        if not d.result:
            return
        r = d.result
        b = self.sel_bbox()
        w, h = b[2] - b[0], b[3] - b[1]
        self.push_undo()
        new = list(self.sel)
        for i in range(max(1, r['rows'])):
            for j in range(max(1, r['cols'])):
                if i == 0 and j == 0:
                    continue
                for o in self.sel:
                    n = o.clone()
                    n.translate(j * (w + r['gx']), i * (h + r['gy']))
                    self.objs.append(n)
                    new.append(n)
        self.sel = new
        self.changed()

    def trace_sel(self):
        imgs = [o for o in self.sel if o.kind == 'image']
        if not imgs:
            messagebox.showinfo(APP, T('Επίλεξε μια εικόνα.'))
            return
        o = imgs[0]
        d = Dialog(self.root, T('Vectorize / Trace εικόνας'), [
            ('method', T('Μέθοδος'), 'choice', 'Auto', ['Auto', 'Potrace (outline)', 'Outline (OpenCV)', 'Centreline (skeleton)']),
            ('thresh', T('Κατώφλι (0-255)'), 'int', 128),
            ('invert', T('Αντιστροφή'), 'bool', False),
            ('smooth', T('Εξομάλυνση (px)'), 'float', 1.0),
            ('min_area', T('Ελάχ. εμβαδόν'), 'int', 10),
            ('turd', 'Potrace turd size', 'int', 2),
            ('alphamax', 'Potrace alphamax', 'float', 1.0),
            ('hide', T('Διαγραφή εικόνας μετά'), 'bool', False)])
        if not d.result:
            return
        r = d.result
        arr = np.array(o.img.convert('L'))
        if r['invert']:
            arr = 255 - arr
        method_map = {'Auto': 'auto', 'Potrace (outline)': 'potrace', 'Outline (OpenCV)': 'outline', 'Centreline (skeleton)': 'centreline'}
        polys = LSE.auto_trace(arr, mode=method_map[r['method']],
                               thresh=r['thresh'], min_area=r['min_area'], smooth=r['smooth'],
                               turd_size=r['turd'], alphamax=r['alphamax'])
        if not polys:
            messagebox.showinfo(APP, T('Δεν βρέθηκαν διανύσματα.'))
            return
        # Scale to object size
        h, w = arr.shape
        sx, sy = o.w / w, o.h / h
        polys = [(np.column_stack([p[:, 0] * sx + o.x, o.y + o.h - p[:, 1] * sy]), c) for p, c in polys]
        self.push_undo()
        n = Obj('path', (o.layer + 1) % len(self.layers))
        n.polys = polys
        self.objs.append(n)
        if r['hide']:
            self.objs.remove(o)
        self.sel = [n]
        self.changed()

    # ---------------- files
    def import_file(self):
        fs = filedialog.askopenfilenames(filetypes=[(T('Υποστηριζόμενα'), '*.svg *.png *.jpg *.jpeg *.bmp *.gif *.tif *.tiff *.webp *.dxf'),
                                                    ('SVG', '*.svg'), (T('Εικόνες'), '*.png *.jpg *.jpeg *.bmp *.gif *.tif *.tiff *.webp'), ('DXF', '*.dxf')])
        for f in fs:
            try:
                if f.lower().endswith('.svg'):
                    polys = import_svg(f)
                    if not polys:
                        messagebox.showwarning(APP, T('Κανένα διάνυσμα στο {}').format(os.path.basename(f)))
                        continue
                    o = Obj('path', self.cur_layer())
                    o.polys = polys
                elif f.lower().endswith('.dxf'):
                    polys = LSE.import_dxf(f)
                    if not polys:
                        messagebox.showwarning(APP, T('Κανένα διάνυσμα στο {}').format(os.path.basename(f)))
                        continue
                    o = Obj('path', self.cur_layer())
                    o.polys = polys
                else:
                    im = Image.open(f)
                    im.load()
                    if im.mode in ('RGBA', 'LA', 'P'):
                        im = im.convert('RGBA')
                        bg = Image.new('RGBA', im.size, (255, 255, 255, 255))
                        im = Image.alpha_composite(bg, im)
                    im = im.convert('L')
                    dpi = im.info.get('dpi', (0, 0))[0] if isinstance(im.info.get('dpi'), tuple) else 0
                    w = im.width * 25.4 / dpi if dpi and dpi > 30 else 100.0
                    w = min(w, self.cfg['bed_w'] * 0.8)
                    o = Obj('image', self.cur_layer())
                    o.img, o.w, o.h = im, w, w * im.height / im.width
                self.place_new(o)
            except Exception as e:
                messagebox.showerror(APP, T('Αποτυχία εισαγωγής {}:\n{}').format(os.path.basename(f), e))

    def import_dxf(self):
        f = filedialog.askopenfilename(filetypes=[('DXF', '*.dxf')])
        if not f:
            return
        try:
            polys = LSE.import_dxf(f)
            if not polys:
                messagebox.showwarning(APP, T('Κανένα διάνυσμα στο DXF'))
                return
            o = Obj('path', self.cur_layer())
            o.polys = polys
            self.place_new(o)
        except Exception as e:
            messagebox.showerror(APP, T('Αποτυχία εισαγωγής DXF:\n{}').format(e))

    def export_svg_dialog(self):
        if not self.objs:
            messagebox.showinfo(APP, T('Δεν υπάρχουν αντικείμενα.'))
            return
        f = filedialog.asksaveasfilename(defaultextension='.svg', filetypes=[('SVG', '*.svg')])
        if not f:
            return
        try:
            items = []
            for o in self.objs:
                if o.kind == 'path' and self.layers[o.layer]['output']:
                    items.append((o.polys, self.layers[o.layer]['color']))
            LSE.export_svg(f, items, self.cfg['bed_h'])
            self.log(f'SVG: {f}')
        except Exception as e:
            messagebox.showerror(APP, T('Αποτυχία εξαγωγής SVG:\n{}').format(e))

    def export_dxf_dialog(self):
        if not self.objs:
            messagebox.showinfo(APP, T('Δεν υπάρχουν αντικείμενα.'))
            return
        f = filedialog.asksaveasfilename(defaultextension='.dxf', filetypes=[('DXF', '*.dxf')])
        if not f:
            return
        try:
            items = []
            for o in self.objs:
                if o.kind == 'path' and self.layers[o.layer]['output']:
                    items.append((o.polys, self.layers[o.layer]['color']))
            LSE.export_dxf(f, items)
            self.log(f'DXF: {f}')
        except Exception as e:
            messagebox.showerror(APP, T('Αποτυχία εξαγωγής DXF:\n{}').format(e))

    # -------- Boolean operations
    def boolean_dialog(self, op='union'):
        paths = [o for o in self.sel if o.kind == 'path']
        if len(paths) < 2:
            messagebox.showinfo(APP, T('Επίλεξε τουλάχιστον 2 διανυσματικά αντικείμενα.'))
            return
        ops = {'union': T('Ένωση (Union)'), 'diff': T('Αφαίρεση (A - B)'), 'inter': T('Τομή (Intersection)'), 'xor': 'XOR', 'weld': T('Συγκόλληση (Weld)')}
        if op != 'weld':
            names = list(ops.values())[:4]
            d = Dialog(self.root, 'Boolean', [('op', T('Πράξη (A = πρώτο επιλεγμένο)'), 'choice', ops.get(op, names[0]), names)])
            if not d.result:
                return
            op = {v: k for k, v in ops.items()}[d.result['op']]
        if op == 'weld':
            # weld all selected into one
            all_polys = [pc for o in paths for pc in o.polys]
            result = LSE.weld(all_polys)
        else:
            # A - B for first two, or combine sequentially
            base_polys = paths[0].polys
            for o in paths[1:]:
                base_polys = LSE.boolean(op, base_polys, o.polys)
            result = base_polys
        if not result:
            messagebox.showinfo(APP, T('Το αποτέλεσμα είναι κενό.'))
            return
        self.push_undo()
        for o in paths:
            if o in self.objs:
                self.objs.remove(o)
        n = Obj('path', paths[0].layer)
        n.polys = result
        self.objs.append(n)
        self.sel = [n]
        self.changed()

    def tabs_dialog(self):
        paths = [o for o in self.sel if o.kind == 'path']
        if not paths:
            messagebox.showinfo(APP, T('Επίλεξε διανυσματικά αντικείμενα.'))
            return
        d = Dialog(self.root, T('Tabs / Γέφυρες'), [('count', T('Αριθμός γεφυρών ανά περίγραμμα'), 'int', 4),
                                                   ('width', T('Πλάτος γέφυρας mm'), 'float', 1.0),
                                                   ('minlen', T('Ελάχ. μήκος περιγράμματος'), 'float', 20.0)])
        if not d.result:
            return
        r = d.result
        self.push_undo()
        for o in paths:
            new_polys = LSE.apply_tabs(o.polys, r['count'], r['width'], r['minlen'])
            o.polys = new_polys
        self.changed()

    def kerf_dialog(self):
        paths = [o for o in self.sel if o.kind == 'path']
        if not paths:
            messagebox.showinfo(APP, T('Επίλεξε διανυσματικά αντικείμενα.'))
            return
        d = Dialog(self.root, T('Kerf / Διόρθωση δέσμης'), [('k', T('Kerf mm (συνήθως 0.08-0.15)'), 'float', 0.1)])
        if not d.result:
            return
        r = d.result
        self.push_undo()
        for o in paths:
            o.polys = LSE.kerf(o.polys, r['k'])
        self.changed()

    def image_adjust_dialog(self):
        imgs = [o for o in self.sel if o.kind == 'image']
        if not imgs:
            messagebox.showinfo(APP, T('Επίλεξε μια εικόνα.'))
            return
        o = imgs[0]
        d = ImageEditor(self.root, o, self.layers[o.layer])
        if not d.result:
            return
        img, mode, neg = d.result
        # Η εικόνα κρατά τους τόνους· το dithering γίνεται στην έξοδο με τη λειτουργία του layer
        self.push_undo()
        o.img = img
        self.layers[o.layer]['img_mode'] = mode
        self.layers[o.layer]['negative'] = neg
        self.refresh_layers()
        self.changed()

    def finger_box_dialog(self):
        d = Dialog(self.root, T('Κουτί με δόντια'), [('W', T('Πλάτος εξωτερικό mm'), 'float', 100),
                                                    ('D', T('Βάθος εξωτερικό mm'), 'float', 80),
                                                    ('H', T('Ύψος εξωτερικό mm'), 'float', 60),
                                                    ('t', T('Πάχος υλικού mm'), 'float', 3),
                                                    ('finger', T('Πλάτος δόντιου mm'), 'float', 10),
                                                    ('kerf', 'Kerf mm', 'float', 0.1),
                                                    ('gap', T('Κενό ανάμεσα στα κομμάτια mm'), 'float', 5)])
        if not d.result:
            return
        r = d.result
        polys = LSE.finger_box(r['W'], r['D'], r['H'], r['t'], r['finger'], r['kerf'], r['gap'])
        o = Obj('path', self.cur_layer())
        o.polys = polys
        self.place_new(o)

    def nesting_dialog(self):
        paths = [o for o in self.sel if o.kind == 'path']
        if not paths:
            messagebox.showinfo(APP, T('Επίλεξε αντικείμενα για nesting.'))
            return
        d = Dialog(self.root, T('Nesting / Τακτοποίηση'), [('gap', T('Κενό μεταξύ κομματιών mm'), 'float', 3.0)])
        if not d.result:
            return
        r = d.result
        bboxes = [o.bbox() for o in paths]
        sizes = [(b[2]-b[0], b[3]-b[1]) for b in bboxes]
        pos = LSE.nest_bboxes(sizes, self.cfg['bed_w'], r['gap'], self.cfg['bed_h'])
        if pos is None:
            messagebox.showinfo(APP, T('Δεν χωράνε στο τραπέζι.'))
            return
        self.push_undo()
        for o, (x, y) in zip(paths, pos):
            b = o.bbox()
            o.translate(x - b[0], y - b[1])
        self.changed()

    def text_on_circle_dialog(self):
        d = Dialog(self.root, T('Κείμενο σε κύκλο'), [('text', T('Κείμενο'), 'text', T('ΓΕΙΑ ΣΟΥ')),
                                                      ('size', T('Ύψος γραμμάτων mm'), 'float', 8),
                                                      ('radius', T('Ακτίνα mm'), 'float', 40),
                                                      ('font', T('Γραμματοσειρά'), 'combo', 'Arial', sorted({f.name for f in __import__('matplotlib.font_manager', fromlist=['fontManager']).fontManager.ttflist})),
                                                      ('start', T('Αρχική γωνία °'), 'float', 90),
                                                      ('inside', T('Εσωτερικό'), 'bool', False)])
        if not d.result or not d.result['text'].strip():
            return
        r = d.result
        polys = LSE.text_on_circle(r['text'], r['size'], r['radius'], r['font'], r['start'], r['inside'])
        o = Obj('path', self.cur_layer())
        o.polys = polys
        self.place_new(o)

    def align_distribute_dialog(self):
        if len(self.sel) < 2:
            messagebox.showinfo(APP, T('Επίλεξε τουλάχιστον 2 αντικείμενα.'))
            return
        d = Dialog(self.root, T('Στοίχιση / κατανομή'), [('action', T('Ενέργεια'), 'choice', T('Αριστερά'),
            [T('Αριστερά'), T('Κέντρο X'), T('Δεξιά'), T('Πάνω'), T('Κέντρο Y'), T('Κάτω'),
             T('Κατανομή οριζόντια'), T('Κατανομή κατακόρυφα')])])
        if not d.result:
            return
        r = d.result
        self.push_undo()
        bboxes = [o.bbox() for o in self.sel]
        if r['action'] in (T('Αριστερά'), T('Κέντρο X'), T('Δεξιά'), T('Πάνω'), T('Κέντρο Y'), T('Κάτω')):
            # align
            if r['action'] == T('Αριστερά'):
                x0 = min(b[0] for b in bboxes)
                for o in self.sel:
                    b = o.bbox()
                    o.translate(x0 - b[0], 0)
            elif r['action'] == T('Δεξιά'):
                x1 = max(b[2] for b in bboxes)
                for o in self.sel:
                    b = o.bbox()
                    o.translate(x1 - b[2], 0)
            elif r['action'] == T('Κέντρο X'):
                xc = sum((b[0]+b[2])/2 for b in bboxes) / len(bboxes)
                for o in self.sel:
                    b = o.bbox()
                    o.translate(xc - (b[0]+b[2])/2, 0)
            elif r['action'] == T('Πάνω'):
                y1 = max(b[3] for b in bboxes)
                for o in self.sel:
                    b = o.bbox()
                    o.translate(0, y1 - b[3])
            elif r['action'] == T('Κάτω'):
                y0 = min(b[1] for b in bboxes)
                for o in self.sel:
                    b = o.bbox()
                    o.translate(0, y0 - b[1])
            elif r['action'] == T('Κέντρο Y'):
                yc = sum((b[1]+b[3])/2 for b in bboxes) / len(bboxes)
                for o in self.sel:
                    b = o.bbox()
                    o.translate(0, yc - (b[1]+b[3])/2)
        else:
            # distribute
            k = 0 if r['action'] == T('Κατανομή οριζόντια') else 1
            items = sorted(self.sel, key=lambda o: o.bbox()[k] + o.bbox()[k + 2])
            bbs = [o.bbox() for o in items]
            lo, hi = bbs[0][k], max(b[k + 2] for b in bbs)
            gap = (hi - lo - sum(b[k + 2] - b[k] for b in bbs)) / (len(bbs) - 1)
            pos = lo
            for o, b in zip(items, bbs):
                dd = pos - b[k]
                o.translate(dd, 0) if k == 0 else o.translate(0, dd)
                pos += b[k + 2] - b[k] + gap
        self.changed()

    def new_project(self):
        if not self.confirm_discard():
            return
        self.objs, self.sel = [], []
        self.undo_stack.clear()
        self.redo_stack.clear()
        self.layers = [default_layer(i) for i in range(len(LAYER_COLORS))]
        self.project_path = None
        self.changed(dirty=False)
        self.set_dirty(False)

    def save_project(self, as_=False):
        p = self.project_path
        if as_ or not p:
            p = filedialog.asksaveasfilename(defaultextension='.lstudio', filetypes=[('LaserStudio', '*.lstudio')])
            if not p:
                return
        data = {'version': 1, 'layers': self.layers, 'objs': [o.to_dict() for o in self.objs]}
        tmp = p + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(data, f)
        os.replace(tmp, p)
        self.project_path = p
        self.set_dirty(False)
        self.add_recent(p)
        self.log(T('Αποθηκεύτηκε: {}').format(p))

    def _load_data(self, data, path):
        layers = [default_layer(i) for i in range(len(LAYER_COLORS))]
        for L, d in zip(layers, data.get('layers', [])):
            L.update(d)
        objs = [Obj.from_dict(d) for d in data['objs']]
        self.layers, self.objs = layers, objs
        self.sel = []
        self.undo_stack.clear()
        self.redo_stack.clear()
        self.project_path = path
        self.changed(dirty=False)

    def open_project(self, p=None):
        if not self.confirm_discard():
            return
        p = p or filedialog.askopenfilename(filetypes=[('LaserStudio', '*.lstudio')])
        if not p:
            return
        try:
            with open(p, encoding='utf-8') as f:
                data = json.load(f)
            self._load_data(data, p)
        except Exception as e:
            messagebox.showerror(APP, T('Αποτυχία ανοίγματος: {}').format(e))
            return
        self.set_dirty(False)
        self.add_recent(p)

    # ---------------- gcode
    def job_offset(self):
        mode = self.start_var.get()
        objs = [o for o in self.objs if self.layers[o.layer]['output']]
        if mode == T('Απόλυτες συντεταγμένες') or not objs:
            return (0.0, 0.0)
        b = self.sel_bbox(objs)
        bw, bh = self.cfg['bed_w'], self.cfg['bed_h']
        origin = self.cfg.get('origin', 'front-left')
        if mode == T('Τρέχουσα θέση'):
            return (self.wpos[0] - b[0], self.wpos[1] - b[1])
        if mode == T('Origin χρήστη'):
            # origin is already set by G10 L20 P1
            return (-b[0], -b[1])
        # Map design (0,0 at front-left of bed) to machine coordinates based on origin
        # Design coords: X right, Y up from front-left of bed
        # Machine coords after homing depend on $23
        if origin == 'front-left':
            return (-b[0], -b[1])
        elif origin == 'rear-left':
            return (-b[0], bh - b[3])
        elif origin == 'front-right':
            return (bw - b[2], -b[1])
        elif origin == 'rear-right':
            return (bw - b[2], bh - b[3])
        elif origin == 'center':
            return (bw/2 - (b[0]+b[2])/2, bh/2 - (b[1]+b[3])/2)
        return (-b[0], -b[1])

    def make_gcode(self):
        if not self.objs:
            messagebox.showinfo(APP, T('Δεν υπάρχουν αντικείμενα.'))
            return None
        outs = [o for o in self.objs if self.layers[o.layer]['output']]
        if outs and not self.cfg.get('rotary'):
            ox, oy = self.job_offset()
            bb = self.sel_bbox(outs)
            if (bb[0] + ox < -0.01 or bb[1] + oy < -0.01 or
                    bb[2] + ox > self.cfg['bed_w'] + 0.01 or bb[3] + oy > self.cfg['bed_h'] + 0.01):
                if not messagebox.askyesno(APP, T('Το σχέδιο βγαίνει εκτός ορίων της επιφάνειας εργασίας. Συνέχεια;')):
                    return None
        self.root.config(cursor='watch')
        self.root.update()
        try:
            b = build_gcode(self.objs, self.layers, self.cfg, self.job_offset())
        finally:
            self.root.config(cursor='')
        return b

    def preview(self):
        if self.segs:
            self.segs = None
            self.redraw()
            return
        b = self.make_gcode()
        if b:
            off = self.job_offset()
            self.set_preview(b)
            self.redraw()
            self.log(T('Προεπισκόπηση: {} γραμμές G-code, εκτίμηση χρόνου ~{:.1f} λεπτά').format(len(b.L), b.t / 60)
                     + (f'  (offset {off[0]:.1f},{off[1]:.1f})' if off != (0.0, 0.0) else ''))

    def export_gcode(self):
        b = self.make_gcode()
        if not b:
            return
        p = filedialog.asksaveasfilename(defaultextension='.gcode', filetypes=[('G-code', '*.gcode *.nc *.gc')])
        if p:
            with open(p, 'w', encoding='ascii', errors='replace') as f:
                f.write('\n'.join(b.L) + '\n')
            self.log(T('G-code: {} ({} γραμμές, ~{:.1f} λεπτά)').format(p, len(b.L), b.t / 60))

    # ---------------- machine
    def refresh_ports(self):
        if serial is None:
            self.port_cb['values'] = []
            return
        ports = list(serial.tools.list_ports.comports())
        self.port_cb['values'] = [p.device for p in ports]
        pref = [p.device for p in ports if 'CH340' in (p.description or '') or 'USB' in (p.description or '')]
        if not self.port_var.get() and (pref or ports):
            self.port_var.set(pref[0] if pref else ports[0].device)

    def toggle_connect(self):
        if self.grbl.connected:
            self.grbl.disconnect()
            self.conn_btn.config(text=T('Σύνδεση'))
            self.set_machine_state(T('Αποσυνδεδεμένο'))
            self.draw_head()
            return
        if serial is None:
            messagebox.showerror(APP, T('Λείπει το pyserial: python -m pip install pyserial'))
            return
        port = self.port_var.get().strip()
        if not port:
            messagebox.showerror(APP, T('Διάλεξε θύρα COM.'))
            return
        try:
            self.grbl.connect(port, int(self.cfg['baud']))
            # Request WCO ($#) after connect - GRBL sends it in response
            self.root.after(500, lambda: self.grbl.send('$#'))
        except Exception as e:
            messagebox.showerror(APP, T('Αποτυχία σύνδεσης {}: {}').format(port, e))
            return
        self.conn_btn.config(text=T('Αποσύνδεση'))
        self.set_machine_state(T('Σύνδεση') + '…', None)
        self.log(T('Σύνδεση σε {} @ {}').format(port, self.cfg["baud"]))

    def need_conn(self):
        if not self.grbl.connected:
            messagebox.showinfo(APP, T('Δεν υπάρχει σύνδεση με το laser.'))
            return False
        return True

    def cmd(self, line):
        line = line.strip()
        if line and self.need_conn():
            self.grbl.send(line)

    def jog(self, dx, dy):
        if not self.need_conn() or self.grbl.running:
            return
        s = self._f(self.step_var, 10)
        f = self._f(self.jogf_var, 3000)
        self.grbl.send(f'$J=G91 G21 X{fm(dx * s)} Y{fm(dy * s)} F{int(f)}')

    def frame(self, shape=False):
        if not self.need_conn() or self.grbl.running:
            return
        objs = [o for o in self.objs if self.layers[o.layer]['output']]
        if not objs:
            return
        ox, oy = self.job_offset()
        if shape:
            from shapely.geometry import MultiPoint
            all_pts = []
            for o in objs:
                if o.kind == 'path':
                    for p, _ in o.polys:
                        all_pts.append(p + [ox, oy])
                else:
                    b = o.bbox()
                    all_pts.append(np.array([[b[0]+ox, b[1]+oy], [b[2]+ox, b[1]+oy], [b[2]+ox, b[3]+oy], [b[0]+ox, b[3]+oy]]))
            if all_pts:
                hull = MultiPoint(np.vstack(all_pts)).convex_hull
                if hull.geom_type == 'Polygon':
                    pts = [(x - ox, y - oy) for x, y in hull.exterior.coords]
                else:
                    b = self.sel_bbox(objs)
                    pts = [(b[0], b[1]), (b[2], b[1]), (b[2], b[3]), (b[0], b[3]), (b[0], b[1])]
            else:
                b = self.sel_bbox(objs)
                pts = [(b[0], b[1]), (b[2], b[1]), (b[2], b[3]), (b[0], b[3]), (b[0], b[1])]
        else:
            b = self.sel_bbox(objs)
            pts = [(b[0], b[1]), (b[2], b[1]), (b[2], b[3]), (b[0], b[3]), (b[0], b[1])]
        ky = LSM.rotary_scale(self.cfg)
        pts = [(x + ox, (y + oy) * ky) for x, y in pts]
        self.grbl.send('G90 G21')
        self.grbl.send(f'G0 X{fm(pts[0][0])} Y{fm(pts[0][1])} F{int(self.cfg["travel"])}')
        if self.cfg.get('frame_laser'):
            S = int(self.cfg['frame_power'] / 100 * self.cfg['smax'])
            self.grbl.send(f'{self.cfg.get("spindle", "M4")} S{S}')
            try:
                for x, y in pts[1:]:
                    self.grbl.send(f'G1 X{fm(x)} Y{fm(y)} F3000')
            finally:
                self.grbl.send('M5 S0')
        else:
            for x, y in pts[1:]:
                self.grbl.send(f'G0 X{fm(x)} Y{fm(y)}')

    def start_job(self):
        if not self.need_conn():
            return
        if self.grbl.running:
            messagebox.showinfo(APP, T('Τρέχει ήδη εργασία.'))
            return
        # Check for alarm state - job cannot start in Alarm
        if 'Alarm' in self.state_lbl.cget('text'):
            messagebox.showerror(APP, T('Το laser είναι σε Alarm. Πάτα Unlock ή Home πρώτα.'))
            return
        b = self.make_gcode()
        if not b:
            return
        self._send_builder(b)

    def _send_builder(self, b):
        if not messagebox.askokcancel(APP, T('Έναρξη εργασίας;\n\nΓραμμές: {}\nΕκτίμηση: ~{:.1f} λεπτά\n\nΑΣΦΑΛΕΙΑ: φόρα γυαλιά προστασίας για το μήκος κύματος του laser σου, έχε εξαερισμό, και μην αφήνεις το μηχάνημα χωρίς επίβλεψη (κίνδυνος φωτιάς).').format(len(b.L), b.t / 60)):
            return
        self.set_preview(b)
        self.redraw()
        self.grbl.start_job(b.L)
        self.prog['value'] = 0
        self.log(T('Έναρξη εργασίας: {} εντολές').format(len(self.grbl.job)))

    def stop_job(self):
        if self.grbl.connected:
            self.grbl.stop()

    def resume_from_dialog(self):
        g = self.grbl
        if not g.connected or not g.last_job:
            messagebox.showinfo(APP, T('Δεν υπάρχει εργασία για να συνεχιστεί.'))
            return
        if g.running:
            messagebox.showinfo(APP, T('Η εργασία τρέχει ακόμα. Πάτα Stop πρώτα, μετά Unlock/Home αν χρειάζεται.'))
            return
        if 'Alarm' in self.state_lbl.cget('text'):
            messagebox.showerror(APP, T('Το laser είναι σε Alarm. Πάτα Unlock ή Home πρώτα.'))
            return
        # γραμμές που είχαν επιβεβαιωθεί (ok) στην αρχική εργασία
        sug = max(0, g.job_base + g.done - 20)
        d = Dialog(self.root, T('Συνέχεια από γραμμή'), [
            ('line', T('Γραμμή (0-{}). Προτείνεται λίγο πριν το σημείο διακοπής').format(len(g.last_job) - 1), 'int', sug)])
        if not d.result:
            return
        if not messagebox.askokcancel(APP, T('Συνέχεια εργασίας; Βεβαιώσου ότι το κομμάτι δεν μετακινήθηκε και ότι έγινε Home αν το μηχάνημα έχανε θέση.\n\nΦόρα γυαλιά προστασίας.')):
            return
        if g.resume_from(d.result['line']):
            self.prog['value'] = 0
            self.log(T('Συνέχεια από γραμμή {}').format(d.result["line"]))
        else:
            messagebox.showerror(APP, T('Αποτυχία συνέχισης.'))

    def material_test_dialog(self):
        d = Dialog(self.root, 'Material test', [
            ('mode', T('Λειτουργία'), 'choice', 'Fill', ['Fill', 'Line']),
            ('smin', T('Ταχύτητα από mm/min'), 'float', 1000), ('smax', T('Ταχύτητα έως'), 'float', 6000),
            ('cols', T('Στήλες (ταχύτητες)'), 'int', 5),
            ('pmin', T('Ισχύς από %'), 'float', 20), ('pmax', T('Ισχύς έως %'), 'float', 100),
            ('rows', T('Γραμμές (ισχύς)'), 'int', 5),
            ('size', T('Μέγεθος τετραγώνου mm'), 'float', 5), ('gap', T('Κενό mm'), 'float', 2),
            ('interval', T('Διάστημα γραμμών mm'), 'float', 0.1),
            ('lpow', T('Ισχύς ετικετών %'), 'float', 30), ('lspeed', T('Ταχύτητα ετικετών'), 'float', 2000),
            ('x', T('Θέση X mm'), 'float', 10), ('y', T('Θέση Y mm'), 'float', 10),
            ('action', T('Ενέργεια'), 'choice', T('Προεπισκόπηση'), [T('Προεπισκόπηση'), T('Αποθήκευση G-code'), T('Αποστολή στο laser')])])
        if not d.result:
            return
        p = d.result
        p['cols'], p['rows'] = max(1, p['cols']), max(1, p['rows'])
        b = material_test(p, self.cfg)
        self.set_preview(b)
        self.redraw()
        self.log(T('Material test: {} γραμμές, ~{:.1f} λεπτά').format(len(b.L), b.t / 60))
        if p['action'] == T('Αποθήκευση G-code'):
            f = filedialog.asksaveasfilename(defaultextension='.gcode', filetypes=[('G-code', '*.gcode')])
            if f:
                with open(f, 'w', encoding='ascii') as fh:
                    fh.write('\n'.join(b.L) + '\n')
        elif p['action'] == T('Αποστολή στο laser') and self.need_conn() and not self.grbl.running:
            self._send_builder(b)

    def settings_dialog(self):
        c = self.cfg
        machines = LSM.MACHINES
        heads = LSM.HEADS

        def extra(f, r, dlg):
            # Machine
            ttk.Label(f, text=T('Μηχάνημα')).grid(row=r, column=0, sticky='w')
            mv = tk.StringVar(value=c.get('machine', ''))
            cb = ttk.Combobox(f, textvariable=mv, values=list(machines), state='readonly', width=36)
            cb.grid(row=r, column=1)

            def apply_m(_):
                m = machines[mv.get()]
                dlg.vars['bed_w'][0].set(str(m['bed_w']))
                dlg.vars['bed_h'][0].set(str(m['bed_h']))
                dlg.vars['smax'][0].set(str(m.get('smax', 1000)))
                dlg.vars['travel'][0].set(str(m.get('max_feed', 10000)))
                dlg.vars['origin'][0].set(m.get('origin', 'front-left'))
            cb.bind('<<ComboboxSelected>>', apply_m)

            # Head
            ttk.Label(f, text=T('Κεφαλή Laser')).grid(row=r+1, column=0, sticky='w')
            hv = tk.StringVar(value=c.get('head', ''))
            cbh = ttk.Combobox(f, textvariable=hv, values=list(heads), state='readonly', width=36)
            cbh.grid(row=r+1, column=1)

            def apply_h(_):
                h = heads[hv.get()]
                dlg.vars['watts'][0].set(str(h['watts']))
            cbh.bind('<<ComboboxSelected>>', apply_h)

            # Manual watts
            ttk.Label(f, text=T('Οπτικοί Watt (εισοδος)')).grid(row=r+2, column=0, sticky='w')
            wv = tk.StringVar(value=str(c.get('watts', 10.0)))
            ttk.Entry(f, textvariable=wv, width=10).grid(row=r+2, column=1, sticky='w')
            dlg.vars['watts'] = (wv, 'float')

            # Origin
            ttk.Label(f, text=T('Θέση 0,0 (origin)')).grid(row=r+3, column=0, sticky='w')
            ov = tk.StringVar(value=c.get('origin', 'front-left'))
            ttk.Combobox(f, textvariable=ov, values=['front-left', 'rear-left', 'front-right', 'rear-right', 'center'],
                         state='readonly', width=28).grid(row=r+3, column=1)
            dlg.vars['origin'] = (ov, 'choice')

            # Rotary
            ttk.Label(f, text=T('Rotary')).grid(row=r+4, column=0, sticky='w')
            rv = tk.BooleanVar(value=c.get('rotary', False))
            ttk.Checkbutton(f, variable=rv, command=lambda: self._toggle_rotary_fields(dlg, rv.get())).grid(row=r+4, column=1, sticky='w')
            dlg.vars['rotary'] = (rv, 'bool')

            dlg.rotary_frame = ttk.Frame(f)
            dlg.rotary_frame.grid(row=r+5, column=0, columnspan=2, sticky='ew', pady=4)
            self._build_rotary_fields(dlg, r+5)

            if self.grbl.connected:
                ttk.Button(f, text=T('Διάβασε από GRBL ($130/$131)'), command=lambda: self._read_bed_from_grbl(dlg)).grid(row=r+6, column=0, columnspan=2, pady=4)

        fields = [
            ('bed_w', T('Πλάτος περιοχής X mm'), 'float', c['bed_w']),
            ('bed_h', T('Ύψος περιοχής Y mm'), 'float', c['bed_h']),
            ('smax', 'S max ($30)', 'int', c['smax']),
            ('baud', 'Baud rate', 'int', c['baud']),
            ('travel', T('Ταχύτητα μετακίνησης G0 (εκτίμηση)'), 'float', c['travel']),
            ('spindle', T('Εντολή laser'), 'choice', c['spindle'], ['M4', 'M3']),
            ('return_home', T('Επιστροφή στο 0,0 στο τέλος'), 'bool', c['return_home']),
            ('clamp', T('Περιορισμός overscan στα όρια'), 'bool', c.get('clamp', True)),
            ('frame_laser', T('Frame με χαμηλή ισχύ laser'), 'bool', c['frame_laser']),
            ('frame_power', T('Ισχύς frame %'), 'float', c['frame_power']),
        ]
        d = Dialog(self.root, T('Ρυθμίσεις μηχανής'), fields, extra)
        if d.result:
            c.update(d.result)
            save_cfg(c)
            self.fit_view()
            self.update_machine_label()
            self.update_estimate()
            self.log(T('Ρυθμίσεις αποθηκεύτηκαν. Αν άλλαξε η κεφαλή, ξανατρέξε Material Test.'))

    def _read_bed_from_grbl(self, dlg):
        def do():
            self.grbl.send('$$')
            time.sleep(0.3)
            self.log(T('Στείλε $$ στην κονσόλα και κοιτάξε $130 (X max) και $131 (Y max)'))
        threading.Thread(target=do, daemon=True).start()

    def grbl_settings_dialog(self):
        if not self.grbl.connected:
            messagebox.showinfo(APP, T('Δεν υπάρχει σύνδεση.'))
            return
        self.grbl.send('$$')
        messagebox.showinfo(APP, T('Οι ρυθμίσεις τυπώθηκαν στην κονσόλα. Χρησιμοποίησε $$ για να τις δεις, και $N=value για αλλαγή.\n\nΣυνήθεις τιμές για laser διόδου (GRBL):\n$30  = S max (πρέπει να ταιριάζει με τις Ρυθμίσεις)\n$31=0     (S min)\n$32=1     (Laser mode)\n$130/$131 = μέγεθος επιφάνειας X/Y\n\nOrtur firmware: μην απενεργοποιείς $261 (φλόγα) ή $262 (κραδασμός).'))

    def override_dialog(self):
        if not self.grbl.connected:
            messagebox.showinfo(APP, T('Δεν υπάρχει σύνδεση.'))
            return
        d = Dialog(self.root, 'Feed / Power Override', [
            ('action', T('Ενέργεια'), 'choice', 'Feed +10%', [
                'Feed Reset', 'Feed +10%', 'Feed -10%', 'Feed +1%', 'Feed -1%',
                'Power Reset', 'Power +10%', 'Power -10%', 'Power +1%', 'Power -1%'])])
        if d.result:
            mapping = {
                'Feed Reset': LSE.OVR['feed_reset'], 'Feed +10%': LSE.OVR['feed+10'], 'Feed -10%': LSE.OVR['feed-10'],
                'Feed +1%': LSE.OVR['feed+1'], 'Feed -1%': LSE.OVR['feed-1'],
                'Power Reset': LSE.OVR['pow_reset'], 'Power +10%': LSE.OVR['pow+10'], 'Power -10%': LSE.OVR['pow-10'],
                'Power +1%': LSE.OVR['pow+1'], 'Power -1%': LSE.OVR['pow-1'],
            }
            self.grbl.realtime(mapping[d.result['action']])
            self.log(f'Override: {d.result["action"]}')

    def ortur_safety_dialog(self):
        if not self.grbl.connected:
            messagebox.showinfo(APP, T('Δεν υπάρχει σύνδεση.'))
            return
        d = Dialog(self.root, T('Ασφάλεια ($261/$262 - Ortur firmware)'), [
            ('flame', T('Ανιχνευτής φλόγας ($261)'), 'choice', T('1 (Ενεργός)'), [T('1 (Ενεργός)'), T('0 (Απενεργοποιημένος)')]),
            ('shock', T('Ευαισθησία κραδασμών $262 (0=off)'), 'int', 1000)])
        if not d.result:
            return
        r = d.result
        flame_val = 1 if r['flame'].startswith('1') else 0
        self.grbl.send(f'$261={flame_val}')
        self.grbl.send(f'$262={r["shock"]}')
        self.log(T('Ασφάλεια: $261={} (flame), $262={} (shock)').format(flame_val, r["shock"]))
        messagebox.showinfo(APP, T('Οι αλλαγές εγγραφήθηκαν. Προσοχή: η απενεργοποίηση της ανίχνευσης φλόγας αυξάνει τον κίνδυνο φωτιάς.'))

    def help(self):
        messagebox.showinfo(APP, (
            T('ΓΡΗΓΟΡΗ ΧΡΗΣΗ\n1. Σύνδεση: διάλεξε COM (CH340) και πάτα Σύνδεση. Μετά Home ή Unlock.\n2. Σχεδίασε (Ορθογώνιο/Έλλειψη/Κείμενο) ή Εισαγωγή SVG/εικόνας.\n3. Επίλεξε αντικείμενα και πάτα χρώμα στην παλέτα για layer.\n4. Διπλό κλικ στο layer: Line (κόψιμο/περίγραμμα), Fill (γέμισμα), εικόνες = raster.\n5. Προεπισκόπηση, Frame για έλεγχο θέσης, μετά Έναρξη.\n\nΠοντίκι: τροχός = zoom, δεξί/μεσαίο = pan, Shift = πολλαπλή επιλογή, βελάκια = μετακίνηση 1mm (Shift 10mm).\nΗ θέση του 0,0 ορίζεται στις Ρυθμίσεις (Origin).\n\nGRBL: $32=1 (laser mode), το S max να ταιριάζει με το $30. Κάνε Material test πριν από νέο υλικό.')))

    # ---------------- events
    def poll(self):
        try:
            for _ in range(500):
                ev = self.evq.get_nowait()
                k = ev[0]
                if k == 'line':
                    self.log(ev[1])
                elif k == 'status':
                    d = ev[1]
                    if 'WCO' in d:
                        self.wco = d['WCO']
                    if 'MPos' in d:
                        self.mpos = d['MPos']
                        self.wpos = [a - b for a, b in zip(self.mpos, self.wco)]
                    elif 'WPos' in d:
                        self.wpos = d['WPos']
                    fs = d.get('FS', [0, 0])
                    self.set_machine_state(d['state'], self.wpos, fs)
                    self.draw_head()
                elif k == 'progress':
                    done, total, el = ev[1:]
                    pct = 100 * done / max(total, 1)
                    self.prog['value'] = pct
                    rem = el / done * (total - done) if done else 0
                    self.prog_lbl.config(text=T("{}/{}  ({:.1f}%)  πέρασαν {:.1f}'  απομένουν ~{:.1f}'").format(done, total, pct, el / 60, rem / 60))
                elif k == 'jobend':
                    self.log(T('✔ Η εργασία ολοκληρώθηκε.') if ev[1] else T('✖ Η εργασία διακόπηκε.'))
                    if ev[1]:
                        self.prog['value'] = 100
                elif k == 'disc':
                    self.conn_btn.config(text=T('Σύνδεση'))
                    self.set_machine_state(T('Αποσυνδεδεμένο'))
                elif k == 'est':
                    if ev[1] == getattr(self, '_est_gen', 0):
                        t = ev[2]
                        self.est_lbl.config(text='' if t is None else
                                            f"⏱ ~{int(t // 60)}:{int(t % 60):02d}  ·  {ev[3]} obj")
        except queue.Empty:
            pass
        self.root.after(80, self.poll)

    def _toggle_rotary_fields(self, dlg, enabled):
        for w in dlg.rotary_frame.winfo_children():
            w.destroy()
        if enabled:
            self._build_rotary_fields(dlg, 0)

    def _build_rotary_fields(self, dlg, row):
        c = self.cfg
        rotaries = LSM.ROTARIES
        ttk.Label(dlg.rotary_frame, text=T('Τύπος')).grid(row=row, column=0, sticky='w')
        rv = tk.StringVar(value=c.get('rot_type', 'roller'))
        ttk.Combobox(dlg.rotary_frame, textvariable=rv, values=['roller', 'chuck'], state='readonly', width=10).grid(row=row, column=1, sticky='w')
        dlg.vars['rot_type'] = (rv, 'choice')

        ttk.Label(dlg.rotary_frame, text=T('mm ανά περιστροφή (roller: π*D, chuck: βαθμονόμηση)')).grid(row=row+1, column=0, sticky='w')
        mmv = tk.StringVar(value=str(c.get('rot_mm_per_rot', 62.83)))
        ttk.Entry(dlg.rotary_frame, textvariable=mmv, width=10).grid(row=row+1, column=1, sticky='w')
        dlg.vars['rot_mm_per_rot'] = (mmv, 'float')

        ttk.Label(dlg.rotary_frame, text=T('Διάμετρος ροδέλας mm (roller)')).grid(row=row+2, column=0, sticky='w')
        rdv = tk.StringVar(value=str(c.get('rot_roller_d', 20.0)))
        ttk.Entry(dlg.rotary_frame, textvariable=rdv, width=10).grid(row=row+2, column=1, sticky='w')
        dlg.vars['rot_roller_d'] = (rdv, 'float')

        ttk.Label(dlg.rotary_frame, text=T('Διάμετρος αντικειμένου mm (chuck)')).grid(row=row+3, column=0, sticky='w')
        odv = tk.StringVar(value=str(c.get('rot_obj_d', 30.0)))
        ttk.Entry(dlg.rotary_frame, textvariable=odv, width=10).grid(row=row+3, column=1, sticky='w')
        dlg.vars['rot_obj_d'] = (odv, 'float')

        # Presets
        ttk.Label(dlg.rotary_frame, text=T('Preset')).grid(row=row+4, column=0, sticky='w')
        rpv = tk.StringVar()
        cb = ttk.Combobox(dlg.rotary_frame, textvariable=rpv, values=list(rotaries), state='readonly', width=30)
        cb.grid(row=row+4, column=1, sticky='w')
        def apply_rp(_):
            r = rotaries[rpv.get()]
            dlg.vars['rot_type'][0].set(r.get('rot_type', 'roller'))
            dlg.vars['rot_mm_per_rot'][0].set(str(r.get('rot_mm_per_rot', '')))
            dlg.vars['rot_roller_d'][0].set(str(r.get('rot_roller_d', '')))
        cb.bind('<<ComboboxSelected>>', apply_rp)

        mv = tk.BooleanVar(value=c.get('rot_mirror', False))
        ttk.Checkbutton(dlg.rotary_frame, text=T('Καθρέφτης Y (αν γυρίζει ανάποδα)'), variable=mv).grid(
            row=row+5, column=0, columnspan=2, sticky='w')
        dlg.vars['rot_mirror'] = (mv, 'bool')

        def test_rot():
            if not self.need_conn() or self.grbl.running:
                return
            try:
                tmp = dict(c, rotary=True, rot_type=rv.get(), rot_mm_per_rot=float(mmv.get()),
                           rot_roller_d=float(rdv.get()), rot_obj_d=float(odv.get()))
            except ValueError:
                return
            circ = math.pi * float(tmp['rot_obj_d'])
            dy = circ * LSM.rotary_scale(tmp)
            self.grbl.send(f'$J=G91 G21 Y{fm(dy)} F1000')
            self.log(T('Rotary test: Y {} mm = 1 περιστροφή αντικειμένου ⌀{} mm. Σημάδεψε το αντικείμενο και έλεγξε.').format(
                fm(dy), fm(tmp['rot_obj_d'])))
        ttk.Button(dlg.rotary_frame, text=T('Test: 1 περιστροφή'), command=test_rot).grid(
            row=row+6, column=0, columnspan=2, sticky='w', pady=2)
        ttk.Label(dlg.rotary_frame, text=T('Βάλε το rotary στη θύρα Y. Συνιστάται $22=0 (χωρίς homing) και $20=0 (χωρίς soft limits).'),
                  wraplength=380, foreground='#c60').grid(row=row+7, column=0, columnspan=2, sticky='w')

    # ---------------- first-run wizard
    def first_run_wizard(self):
        """Πρώτη εκκίνηση: machine, head, work area, origin, rotary."""
        c = self.cfg
        if c.get('machine') and c.get('head'):
            return False  # already configured

        steps = [
            self._wizard_lang,
            self._wizard_machine,
            self._wizard_head,
            self._wizard_origin,
            self._wizard_rotary,
        ]
        for step in steps:
            if not step():
                return False
        c['first_run'] = False
        save_cfg(c)
        self.log(T('Πρώτη ρύθμιση ολοκληρώθηκε. Κάνε Material Test πριν την πρώτη δουλειά.'))
        return True

    def set_language(self):
        code = self.lang_var.get()
        if code == self.cfg.get('lang'):
            return
        self.cfg['lang'] = code
        save_cfg(self.cfg)
        messagebox.showinfo('LaserStudio', T('Η γλώσσα θα αλλάξει μετά από επανεκκίνηση.')
                            + '\nLanguage will change after restart.')

    def set_theme(self, save=True):
        mode = self.theme_var.get() if hasattr(self, 'theme_var') else self.cfg.get('theme', 'dark')
        self.th.set_mode(mode)
        self.theme_btn.configure(text='☀' if self.th.dark else '☾')
        if save:
            self.cfg['theme'] = mode
            save_cfg(self.cfg)

    def _wizard_lang(self):
        d = Dialog(self.root, T('Γλώσσα / Language'), [
            ('lang', T('Γλώσσα'), 'choice', 'en', ['en', 'de', 'fr', 'it', 'es', 'el']),
        ])
        if not d.result:
            return False
        self.cfg['lang'] = d.result['lang']
        save_cfg(self.cfg)
        import ls_i18n
        ls_i18n.set_lang(d.result['lang'])
        return True

    def _wizard_machine(self):
        machines = LSM.MACHINES
        d = Dialog(self.root, T('Μηχάνημα'), [
            ('machine', T('Μηχάνημα'), 'choice', 'Ortur Laser Master 2 Pro (S1/S2)', list(machines)),
        ])
        if not d.result:
            return False
        m = machines[d.result['machine']]
        self.cfg['machine'] = d.result['machine']
        self.cfg['bed_w'] = m['bed_w']
        self.cfg['bed_h'] = m['bed_h']
        self.cfg['smax'] = m.get('smax', 1000)
        self.cfg['travel'] = m.get('max_feed', 10000)
        self.cfg['origin'] = m.get('origin', 'front-left')
        save_cfg(self.cfg)
        return True

    def _wizard_head(self):
        heads = LSM.HEADS
        d = Dialog(self.root, T('Κεφαλή Laser'), [
            ('head', T('Κεφαλή'), 'choice', 'Ortur LU2-10A (10W)', list(heads)),
        ])
        if not d.result:
            return False
        h = heads[d.result['head']]
        self.cfg['head'] = d.result['head']
        self.cfg['watts'] = h['watts']
        save_cfg(self.cfg)
        return True

    def _wizard_origin(self):
        d = Dialog(self.root, T('Θέση 0,0 (Origin)'), [
            ('origin', T('Origin'), 'choice', 'front-left', ['front-left', 'rear-left', 'front-right', 'rear-right', 'center']),
        ])
        if not d.result:
            return False
        self.cfg['origin'] = d.result['origin']
        save_cfg(self.cfg)
        return True

    def _wizard_rotary(self):
        d = Dialog(self.root, T('Rotary (ροδικό/μπουκάλια)'), [
            ('rotary', T('Έχεις rotary;'), 'bool', False),
        ])
        if not d.result:
            return False
        if d.result['rotary']:
            rotaries = LSM.ROTARIES
            d2 = Dialog(self.root, T('Ρύθμιση Rotary'), [
                ('rot_type', T('Τύπος'), 'choice', 'roller', ['roller', 'chuck']),
                ('rot_mm_per_rot', T('mm ανά περιστροφή'), 'float', 62.83),
                ('rot_roller_d', T('Διάμετρος ροδέλας mm'), 'float', 20.0),
                ('rot_obj_d', T('Διάμετρος αντικειμένου mm'), 'float', 30.0),
            ])
            if not d2.result:
                return False
            self.cfg['rotary'] = True
            self.cfg.update(d2.result)
        else:
            self.cfg['rotary'] = False
        save_cfg(self.cfg)
        return True

    def on_close(self):
        if self.grbl.running and not messagebox.askyesno(APP, T('Τρέχει εργασία! Διακοπή και έξοδος;')):
            return
        if not self.confirm_discard():
            return
        try:
            if os.path.exists(AUTOSAVE_PATH):
                os.remove(AUTOSAVE_PATH)
        except Exception:
            pass
        if self.grbl.connected:
            if self.grbl.running:
                self.grbl.stop()
                time.sleep(0.5)
            else:
                try:
                    self.grbl.ser.write(b'M5\n')
                    time.sleep(0.1)
                except Exception:
                    pass
            self.grbl.disconnect()
        try:
            z = self.root.state() == 'zoomed'
            self.cfg['win_zoomed'] = z
            if not z:
                self.cfg['win_geo'] = self.root.geometry()
            save_cfg(self.cfg)
        except Exception:
            pass
        self.root.destroy()


def main():
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    root = tk.Tk()
    app = App(root)
    root.after(100, lambda: (app.first_run_wizard(), app.check_recovery(), app.update_machine_label()))
    root.after(60000, app.autosave)
    root.mainloop()


if __name__ == '__main__':
    main()
