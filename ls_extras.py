# -*- coding: utf-8 -*-
"""Επιπλέον εργαλεία LaserStudio: booleans, tabs, kerf, dithers, hatch, offset fill,
DXF/SVG, πίνακες GRBL/Ortur, κουτί με δόντια, nesting."""
import math
import numpy as np
from ls_i18n import T

# --------------------------------------------------------------------------- GRBL tables
GRBL_ERRORS = {
    1: T('Η εντολή G-code δεν ξεκινά με γράμμα'), 2: T('Λείπει ή λάθος αριθμός'), 3: T('Άγνωστη εντολή $'),
    4: T('Αρνητική τιμή'), 5: T('Το homing είναι απενεργοποιημένο ($22=0)'), 6: 'Step pulse < 3us',
    7: T('Αποτυχία ανάγνωσης EEPROM'), 8: T('Εντολή $ μόνο σε IDLE'), 9: T('Κλειδωμένο (alarm/jog) - πάτα Unlock ή Home'),
    10: T('Soft limits χωρίς homing'), 11: T('Πολύ μεγάλη γραμμή'), 12: T('Υπέρβαση step rate'), 13: T('Ανοιχτή πόρτα ασφαλείας'),
    14: T('Γραμμή εκκίνησης πολύ μεγάλη'), 15: T('Jog εκτός ορίων μηχανής'), 16: T('Μη έγκυρη εντολή jog'),
    17: T('Laser mode απαιτεί PWM'), 20: T('Μη υποστηριζόμενη εντολή G-code'), 21: T('Δύο εντολές ίδιας ομάδας'),
    22: T('Δεν έχει οριστεί ταχύτητα F'), 23: T('Η τιμή πρέπει να είναι ακέραια'), 24: T('Δύο εντολές που χρειάζονται άξονες'),
    25: T('Επαναλαμβανόμενη λέξη'), 26: T('Λείπουν άξονες'), 27: T('Λάθος αριθμός γραμμής'), 28: T('Λείπει τιμή'),
    29: T('G59.x δεν υποστηρίζεται'), 30: T('G53 μόνο με G0/G1'), 31: T('Περιττοί άξονες'), 32: T('G2/G3 χωρίς άξονες στο επίπεδο'),
    33: T('Μη έγκυρος στόχος κίνησης'), 34: T('Λάθος ακτίνα τόξου'), 35: T('G2/G3 χωρίς offset'), 36: T('Αχρησιμοποίητες λέξεις'),
    37: T('G43.1 λάθος άξονας'), 38: T('Λάθος αριθμός εργαλείου')}
GRBL_ALARMS = {
    1: T('Hard limit - το μηχάνημα χτύπησε τερματικό. Κάνε Home.'),
    2: T('Soft limit - η εργασία βγαίνει εκτός περιοχής. Έλεγξε θέση/μέγεθος.'),
    3: T('Reset κατά την κίνηση - η θέση χάθηκε. Κάνε Home.'),
    4: 'Probe fail', 5: 'Probe fail',
    6: T('Homing απέτυχε (reset κατά το homing)'), 7: T('Homing απέτυχε (πόρτα)'),
    8: T('Homing απέτυχε - δεν ξεκόλλησε από τον διακόπτη'), 9: T('Homing απέτυχε - δεν βρέθηκε διακόπτης'),
    10: T('Homing απέτυχε (dual axis)')}
GRBL_SETTINGS = {
    0: T('Step pulse μs'), 1: 'Step idle delay ms', 2: 'Step port invert', 3: 'Direction invert', 4: 'Step enable invert',
    5: 'Limit pins invert', 6: 'Probe invert', 10: 'Status report mask', 11: 'Junction deviation mm',
    12: 'Arc tolerance mm', 13: 'Report inches', 20: 'Soft limits', 21: 'Hard limits', 22: 'Homing',
    23: 'Homing dir invert', 24: 'Homing feed mm/min', 25: 'Homing seek mm/min', 26: 'Homing debounce ms',
    27: 'Homing pull-off mm', 30: 'S max (Ortur: 1000)', 31: 'S min', 32: 'Laser mode (Ortur: 1)',
    100: 'X steps/mm', 101: 'Y steps/mm', 102: 'Z steps/mm', 110: 'X max rate mm/min', 111: 'Y max rate mm/min',
    112: 'Z max rate', 120: 'X accel mm/s²', 121: 'Y accel mm/s²', 122: 'Z accel', 130: 'X max travel mm',
    131: 'Y max travel mm', 132: 'Z max travel',
    261: T('Ortur: ανιχνευτής φλόγας (μην τον απενεργοποιείς)'), 262: T('Ortur: ευαισθησία κραδασμών/κίνησης (0=off)')}


def explain(line):
    """Επιστρέφει ελληνική εξήγηση για error:/ALARM:/MSG γραμμές ή None."""
    try:
        if line.startswith('error:'):
            n = int(line.split(':')[1])
            return f'error {n}: {GRBL_ERRORS.get(n, "άγνωστο")}'
        if line.startswith('ALARM:'):
            n = int(line.split(':')[1])
            return T('ALARM {}: {}  → Unlock ($X) ή Home ($H)').format(n, GRBL_ALARMS.get(n, "άγνωστο"))
    except (ValueError, IndexError):
        return None
    low = line.lower()
    if 'shock' in low or 'movement detected' in low:
        return T('ΠΡΟΣΟΧΗ: Το μηχάνημα ανίχνευσε κραδασμό/μετακίνηση. Έλεγξε το μηχάνημα, μετά Unlock/Home.')
    if 'flame' in low and 'ambient' not in low and 'disabled' not in low:
        return T('ΠΡΟΣΟΧΗ: Ανίχνευση φλόγας! Έλεγξε για φωτιά πριν συνεχίσεις.')
    return None


# realtime override bytes GRBL 1.1
OVR = {'feed_reset': b'\x90', 'feed+10': b'\x91', 'feed-10': b'\x92', 'feed+1': b'\x93', 'feed-1': b'\x94',
       'pow_reset': b'\x99', 'pow+10': b'\x9a', 'pow-10': b'\x9b', 'pow+1': b'\x9c', 'pow-1': b'\x9d'}


# --------------------------------------------------------------------------- shapely helpers
def to_geom(polys):
    """Λίστα (pts, closed) -> shapely (κλειστά με even-odd) + ανοιχτές γραμμές."""
    from shapely.geometry import Polygon, LineString
    area = Polygon()
    lines = []
    for p, c in polys:
        if c and len(p) >= 3:
            pg = Polygon(p).buffer(0)
            area = area.symmetric_difference(pg)
        elif len(p) >= 2:
            lines.append(LineString(p))
    return area, lines


def from_geom(g):
    out = []
    for pg in getattr(g, 'geoms', [g]):
        if pg.is_empty:
            continue
        if pg.geom_type == 'Polygon':
            for ring in [pg.exterior] + list(pg.interiors):
                a = np.array(ring.coords)[:-1]
                if len(a) >= 3:
                    out.append((a, True))
        elif pg.geom_type in ('MultiPolygon', 'GeometryCollection'):
            out += from_geom(pg)
        elif pg.geom_type == 'LineString':
            a = np.array(pg.coords)
            if len(a) >= 2:
                out.append((a, False))
    return out


def boolean(op, a_polys, b_polys):
    A, _ = to_geom(a_polys)
    B, _ = to_geom(b_polys)
    if op == 'union':
        g = A.union(B)
    elif op == 'diff':
        g = A.difference(B)
    elif op == 'inter':
        g = A.intersection(B)
    else:
        g = A.symmetric_difference(B)
    return from_geom(g)


def weld(polys):
    from shapely.ops import unary_union
    from shapely.geometry import Polygon
    pgs = [Polygon(p).buffer(0) for p, c in polys if c and len(p) >= 3]
    return from_geom(unary_union(pgs))


def kerf(polys, k):
    """Αντιστάθμιση kerf: εξωτερικά +k/2, τρύπες -k/2 (buffer του even-odd εμβαδού)."""
    if abs(k) < 1e-9:
        return polys
    A, lines = to_geom(polys)
    out = from_geom(A.buffer(k / 2, join_style=2, mitre_limit=3))
    return out + [(np.array(l.coords), False) for l in lines]


def offset_fill_rings(polys, iv, max_rings=2000):
    """Ομόκεντρα περιγράμματα προς τα μέσα (offset fill). Εσωτερικά πρώτα."""
    A, _ = to_geom(polys)
    rings = []
    d = iv / 2
    for _ in range(max_rings):
        g = A.buffer(-d, join_style=1, quad_segs=8)
        if g.is_empty:
            break
        rings.append(from_geom(g.simplify(iv / 4)))
        d += iv
    out = []
    for r in reversed(rings):
        out += r
    return out


def rotate_pts(p, a, c=(0, 0)):
    ca, sa = math.cos(a), math.sin(a)
    q = p - c
    return np.column_stack([q[:, 0] * ca - q[:, 1] * sa, q[:, 0] * sa + q[:, 1] * ca]) + c


# --------------------------------------------------------------------------- tabs
def apply_tabs(polys, count=4, width=1.0, min_len=20.0):
    """Σπάει κάθε κλειστό περίγραμμα σε ανοιχτά κομμάτια με κενά (γέφυρες)."""
    from shapely.geometry import LineString
    from shapely.ops import substring
    out = []
    for p, c in polys:
        if not c or count <= 0:
            out.append((p, c))
            continue
        ring = LineString(np.vstack([p, p[:1]]))
        L = ring.length
        if L < min_len or count * width >= L * 0.5:
            out.append((p, c))
            continue
        step = L / count
        for i in range(count):
            a = i * step + width / 2
            b = (i + 1) * step - width / 2
            seg = substring(ring, a, b)
            arr = np.array(seg.coords)
            if len(arr) >= 2:
                out.append((arr, False))
    return out


def dash(polys, on=3.0, off=1.0):
    """Διακεκομμένο κόψιμο (perforation)."""
    from shapely.geometry import LineString
    from shapely.ops import substring
    out = []
    for p, c in polys:
        pts = np.vstack([p, p[:1]]) if c else p
        line = LineString(pts)
        L, s = line.length, 0.0
        while s < L:
            arr = np.array(substring(line, s, min(s + on, L)).coords)
            if len(arr) >= 2:
                out.append((arr, False))
            s += on + off
    return out


# --------------------------------------------------------------------------- image
DITHER_KERNELS = {
    'Floyd-Steinberg': ([(1, 0, 7), (-1, 1, 3), (0, 1, 5), (1, 1, 1)], 16),
    'Jarvis': ([(1, 0, 7), (2, 0, 5), (-2, 1, 3), (-1, 1, 5), (0, 1, 7), (1, 1, 5), (2, 1, 3),
                (-2, 2, 1), (-1, 2, 3), (0, 2, 5), (1, 2, 3), (2, 2, 1)], 48),
    'Stucki': ([(1, 0, 8), (2, 0, 4), (-2, 1, 2), (-1, 1, 4), (0, 1, 8), (1, 1, 4), (2, 1, 2),
                (-2, 2, 1), (-1, 2, 2), (0, 2, 4), (1, 2, 2), (2, 2, 1)], 42),
    'Atkinson': ([(1, 0, 1), (2, 0, 1), (-1, 1, 1), (0, 1, 1), (1, 1, 1), (0, 2, 1)], 8),
    'Sierra': ([(1, 0, 5), (2, 0, 3), (-2, 1, 2), (-1, 1, 4), (0, 1, 5), (1, 1, 4), (2, 1, 2),
                (-1, 2, 2), (0, 2, 3), (1, 2, 2)], 32),
}
IMG_MODES_EXT = ['Dither', 'Jarvis', 'Stucki', 'Atkinson', 'Sierra', 'Bayer', 'Halftone', 'Grayscale', 'Threshold']


def error_diffuse(a, name):
    """a: float 0..255. Serpentine error diffusion, row-vectorised όσο γίνεται."""
    kern, div = DITHER_KERNELS[name]
    h, w = a.shape
    pad = 2
    buf = np.zeros((h + 3, w + 2 * pad), float)
    buf[:h, pad:pad + w] = a
    out = np.zeros((h, w), np.uint8)
    for y in range(h):
        rev = y % 2 == 1
        xs = range(w - 1, -1, -1) if rev else range(w)
        row = buf[y]
        for x in xs:
            px = x + pad
            old = row[px]
            new = 255.0 if old >= 128 else 0.0
            out[y, x] = 255 if new else 0
            e = old - new
            if e == 0:
                continue
            e /= div
            for dx, dy, wt in kern:
                buf[y + dy, px + (-dx if rev else dx)] += e * wt
    return out


def bayer(a, n=8):
    m = np.array([[0]])
    while m.shape[0] < n:
        m = np.block([[4 * m, 4 * m + 2], [4 * m + 3, 4 * m + 1]])
    t = (m + 0.5) / m.size * 255
    h, w = a.shape
    T = np.tile(t, (h // n + 1, w // n + 1))[:h, :w]
    return np.where(a > T, 255, 0).astype(np.uint8)


def halftone(a, cell=6, angle=45):
    """Κλασικό halftone με κουκίδες σε περιστραμμένο πλέγμα."""
    h, w = a.shape
    yy, xx = np.mgrid[0:h, 0:w].astype(float)
    t = math.radians(angle)
    u = (xx * math.cos(t) + yy * math.sin(t)) / cell
    v = (-xx * math.sin(t) + yy * math.cos(t)) / cell
    du, dv = u - np.round(u), v - np.round(v)
    d = np.sqrt(du ** 2 + dv ** 2) / 0.7071  # 0 κέντρο .. 1 γωνία
    import cv2
    darkness = 1 - cv2.blur(a.astype(np.float32), (cell, cell)) / 255.0
    return np.where(d < np.sqrt(darkness), 0, 255).astype(np.uint8)


# --------------------------------------------------------------------------- Vectorization
def _bez(p0, c1, c2, p1, n=8):
    t = np.linspace(0, 1, n + 1)[1:, None]
    p0, c1, c2, p1 = (np.asarray(v, float) for v in (p0, c1, c2, p1))
    return (1 - t) ** 3 * p0 + 3 * (1 - t) ** 2 * t * c1 + 3 * (1 - t) * t ** 2 * c2 + t ** 3 * p1


def trace_potrace(arr, thresh=128, turd_size=2, alphamax=1.0, opttolerance=0.2, **_):
    """Potrace (πακέτο potracer, pure python). Επιστρέφει [(Nx2 px, closed)] ή None. Συντεταγμένες px, y προς τα κάτω."""
    try:
        import potrace
    except ImportError:
        return None
    bmp = potrace.Bitmap(np.asarray(arr) < thresh)
    plist = bmp.trace(turdsize=int(turd_size), alphamax=float(alphamax), opticurve=True,
                      opttolerance=float(opttolerance))
    def P(p):
        return np.array([p.x, p.y], float) if hasattr(p, 'x') else np.asarray(p, float)

    polys = []
    for curve in plist:
        cur = P(curve.start_point)
        pts = [cur]
        for seg in curve:
            if seg.is_corner:
                pts.append(P(seg.c))
                pts.append(P(seg.end_point))
            else:
                pts.extend(_bez(cur, P(seg.c1), P(seg.c2), P(seg.end_point)))
            cur = P(seg.end_point)
        if len(pts) >= 3:
            a = np.array(pts[:-1])
            h, w = np.asarray(arr).shape[:2]
            # potracer επιστρέφει και το πλαίσιο της εικόνας: πέτα το αν οι γωνίες είναι λευκές
            if (a.min(0) <= 0.5).all() and a[:, 0].max() >= w - 0.5 and a[:, 1].max() >= h - 0.5 \
                    and np.asarray(arr)[0, 0] >= thresh:
                continue
            polys.append((a, True))
    return polys


def trace_centreline(arr, thresh=128, min_len=5, smooth=1.0, **_):
    """Centerline tracing με skeletonize (για σχέδια γραμμής). px, y προς τα κάτω."""
    import cv2
    from skimage.morphology import skeletonize
    bw = np.asarray(arr) < thresh
    skel = skeletonize(bw).astype(np.uint8) * 255
    contours, _h = cv2.findContours(skel, cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)
    polys = []
    for c in contours:
        c = c.reshape(-1, 2)
        if len(c) < min_len:
            continue
        # το contour ενός skeleton πάει μπρος-πίσω: κράτα το μισό
        half = c[: max(2, len(c) // 2 + 1)]
        a = cv2.approxPolyDP(half.reshape(-1, 1, 2), max(0.1, smooth), False).reshape(-1, 2)
        if len(a) >= 2:
            polys.append((a.astype(float), False))
    return polys


def trace_outline(arr, thresh=128, min_area=10, smooth=1.0, **_):
    """Περιγράμματα με OpenCV (εξωτερικά + τρύπες). px, y προς τα κάτω."""
    import cv2
    bw = (np.asarray(arr) < thresh).astype(np.uint8) * 255
    contours, _h = cv2.findContours(bw, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    polys = []
    for c in contours:
        if cv2.contourArea(c) < min_area:
            continue
        a = cv2.approxPolyDP(c, max(0.1, smooth), True).reshape(-1, 2)
        if len(a) >= 3:
            polys.append((a.astype(float), True))
    return polys


def auto_trace(arr, mode='auto', **kw):
    """mode: auto/potrace/outline/centreline. Όλες δέχονται thresh/min_area/smooth/turd_size/alphamax."""
    if mode == 'potrace':
        return trace_potrace(arr, **kw) or []
    if mode == 'centreline':
        return trace_centreline(arr, **kw)
    if mode == 'outline':
        return trace_outline(arr, **kw)
    if max(arr.shape) <= 1500:
        res = trace_potrace(arr, **kw)
        if res:
            return res
    return trace_outline(arr, **kw)


def adjust(a, brightness=0, contrast=0, gamma=1.0, sharpen=0.0,
           exposure=0, highlights=0, shadows=0, whites=0, blacks=0,
           vibrance=0, saturation=0, temperature=0, tint=0):
    """imag-r.com style adjustments. a: float 0..255. All params -100..100."""
    a = a.astype(float)
    if sharpen > 0:
        import cv2
        bl = cv2.GaussianBlur(a, (0, 0), 1.5)
        a = a + sharpen * (a - bl)
    if exposure:
        a = a * (2 ** (exposure / 100 * 3))
    if contrast:
        f = (259 * (contrast * 2.55 + 255)) / (255 * (259 - contrast * 2.55))
        a = f * (a - 128) + 128
    if highlights:
        mask = np.clip((a - 128) / 127, 0, 1) ** 2
        a = a + highlights * 2.55 * mask
    if shadows:
        mask = np.clip((128 - a) / 127, 0, 1) ** 2
        a = a + shadows * 2.55 * mask
    if whites:
        mask = np.clip((a - 192) / 63, 0, 1)
        a = a + whites * 2.55 * mask
    if blacks:
        mask = np.clip((64 - a) / 64, 0, 1)
        a = a - blacks * 2.55 * mask
    a = np.clip(a, 0, 255)
    if brightness:
        a = a + brightness * 2.55
    a = np.clip(a, 0, 255)
    if abs(gamma - 1) > 1e-3:
        a = 255 * (a / 255) ** (1 / gamma)
    if vibrance:
        # Simplified vibrance: boost less saturated pixels more
        pass  # grayscale only
    if temperature or tint:
        pass  # grayscale only
    return a


def curves_adjust(a, points=None):
    """Tone curves: points = [(x_in, y_out), ...] 0..255. Linear interpolation."""
    if not points or len(points) < 2:
        return a
    a = a.astype(float)
    x = np.array([p[0] for p in points])
    y = np.array([p[1] for p in points])
    # sort by x
    idx = np.argsort(x)
    x, y = x[idx], y[idx]
    # interpolate
    lut = np.interp(np.arange(256), x, y)
    return lut[a.astype(int)]


def levels_adjust(a, in_black=0, in_white=255, in_gamma=1.0, out_black=0, out_white=255):
    """Photoshop-style levels. 0..255."""
    a = a.astype(float)
    # input levels
    a = np.clip((a - in_black) / max(1, in_white - in_black) * 255, 0, 255)
    if abs(in_gamma - 1) > 1e-3:
        a = 255 * (a / 255) ** (1 / in_gamma)
    # output levels
    a = a / 255 * (out_white - out_black) + out_black
    return np.clip(a, 0, 255)


def process_image(arr, mode, **adj):
    """arr: uint8/float 0..255 grayscale (0=μαύρο=κάψιμο). Επιστρέφει float 0..255."""
    a = adjust(arr, **adj) if adj else arr.astype(float)
    if mode in DITHER_KERNELS:
        return error_diffuse(a, mode).astype(float)
    if mode == 'Dither':  # Floyd-Steinberg μέσω PIL (γρήγορο, σε C)
        from PIL import Image
        im = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8), 'L').convert('1')
        return np.where(np.array(im), 255.0, 0.0)
    if mode == 'Bayer':
        return bayer(a).astype(float)
    if mode == 'Halftone':
        return halftone(a).astype(float)
    if mode == 'Threshold':
        return np.where(a < 128, 0, 255).astype(float)
    return a


# --------------------------------------------------------------------------- DXF / SVG
def import_dxf(path):
    import ezdxf
    from ezdxf import path as ezpath
    doc = ezdxf.readfile(path)
    msp = doc.modelspace()
    units = doc.header.get('$INSUNITS', 4)
    k = {1: 25.4, 2: 304.8, 4: 1.0, 5: 10.0, 6: 1000.0}.get(units, 1.0)
    out = []
    for e in msp:
        try:
            p = ezpath.make_path(e)
        except Exception:
            continue
        for sub in p.sub_paths():
            pts = np.array([(v.x, v.y) for v in sub.flattening(0.05, segments=8)], float)
            if len(pts) < 2:
                continue
            closed = np.allclose(pts[0], pts[-1])
            if closed:
                pts = pts[:-1]
            if len(pts) >= 2:
                out.append((pts * k, closed and len(pts) >= 3))
    return out


def export_svg(path, items, bed_h):
    """items: [(polys, color)] σε mm, Y προς τα πάνω -> SVG Y προς τα κάτω."""
    allp = [p for polys, _ in items for p, _ in polys]
    if not allp:
        return
    pts = np.vstack(allp)
    mn, mx = pts.min(0), pts.max(0)
    w, h = mx - mn
    parts = []
    for polys, col in items:
        d = []
        for p, c in polys:
            q = np.column_stack([p[:, 0] - mn[0], mx[1] - p[:, 1]])
            s = 'M' + ' L'.join(f'{x:.3f},{y:.3f}' for x, y in q)
            d.append(s + (' Z' if c else ''))
        parts.append(f'<path d="{" ".join(d)}" fill="none" stroke="{col}" stroke-width="0.1"/>')
    with open(path, 'w', encoding='utf-8') as f:
        f.write(f'<svg xmlns="http://www.w3.org/2000/svg" width="{w:.3f}mm" height="{h:.3f}mm" '
                f'viewBox="0 0 {w:.3f} {h:.3f}">\n' + '\n'.join(parts) + '\n</svg>\n')


def export_dxf(path, items):
    import ezdxf
    doc = ezdxf.new('R2010')
    doc.header['$INSUNITS'] = 4
    msp = doc.modelspace()
    for polys, _ in items:
        for p, c in polys:
            msp.add_lwpolyline(p.tolist(), close=c)
    doc.saveas(path)


# --------------------------------------------------------------------------- generators
def finger_box(W, D, H, t=3.0, finger=10.0, kerf_=0.0, gap=5.0):
    """Κουτί με δόντια (κλειστό, 6 πλευρές). Διαστάσεις εξωτερικές mm. Επιστρέφει polys."""
    def edge(length, n_out, start, direction, normal, out_first):
        # ακμή με δόντια βάθους t προς normal
        n = max(3, int(length / finger))
        if n % 2 == 0:
            n += 1
        seg = length / n
        pts = []
        p = np.array(start, float)
        d = np.array(direction, float)
        nv = np.array(normal, float)
        for i in range(n):
            out = (i % 2 == 0) == out_first
            off = nv * (t if out else 0)
            pts.append(p + d * (i * seg) + off)
            pts.append(p + d * ((i + 1) * seg) + off)
        return pts

    def panel(w, h, tabs):
        # tabs: για κάθε πλευρά (bottom,right,top,left): True = δόντια προς τα έξω στην αρχή
        x0, y0 = 0, 0
        iw, ih = w - 2 * t, h - 2 * t
        P = []
        P += edge(iw, 0, (t, t), (1, 0), (0, -1), tabs[0])
        P += edge(ih, 0, (t + iw, t), (0, 1), (1, 0), tabs[1])
        P += edge(iw, 0, (t + iw, t + ih), (-1, 0), (0, 1), tabs[2])
        P += edge(ih, 0, (t, t + ih), (0, -1), (-1, 0), tabs[3])
        a = np.array(P)
        keep = np.r_[True, np.any(np.abs(np.diff(a, axis=0)) > 1e-9, axis=1)]
        return a[keep]

    panels = [
        (W, D, (True, True, True, True)),     # πάτος
        (W, D, (True, True, True, True)),     # καπάκι
        (W, H, (False, True, False, True)),   # μπρος
        (W, H, (False, True, False, True)),   # πίσω
        (D, H, (False, False, False, False)),  # πλάι
        (D, H, (False, False, False, False)),  # πλάι
    ]
    out = []
    x = 0.0
    y = 0.0
    rowh = 0.0
    for i, (w, h, tb) in enumerate(panels):
        if i == 2:
            x, y, rowh = 0.0, y + rowh + gap, 0.0
        if i == 4:
            x, y, rowh = 0.0, y + rowh + gap, 0.0
        p = panel(w, h, tb) + [x, y]
        out.append((p, True))
        x += w + gap
        rowh = max(rowh, h)
    if kerf_:
        out = kerf(out, kerf_)
    return out


def nest_bboxes(sizes, bed_w, gap=3.0, bed_h=None):
    """Shelf packing. sizes: [(w,h)] -> [(x,y)] ή None αν δεν χωράει."""
    order = sorted(range(len(sizes)), key=lambda i: -sizes[i][1])
    pos = [None] * len(sizes)
    x = y = shelf = 0.0
    for i in order:
        w, h = sizes[i]
        if w > bed_w:
            return None
        if x + w > bed_w and x > 0:
            x, y, shelf = 0.0, y + shelf + gap, 0.0
        if bed_h is not None and y + h > bed_h:
            return None
        pos[i] = (x, y)
        x += w + gap
        shelf = max(shelf, h)
    return pos


def text_on_circle(text, size, radius, family='DejaVu Sans', start_deg=90, inside=False):
    """Κείμενο σε τόξο κύκλου (κέντρο 0,0)."""
    from matplotlib.textpath import TextPath
    from matplotlib.font_manager import FontProperties
    fp = FontProperties(family=family)
    widths = []
    glyphs = []
    for ch in text:
        tp = TextPath((0, 0), ch if ch != ' ' else 'n', size=size, prop=fp)
        bb = tp.get_extents()
        widths.append(max(bb.width, size * 0.3) + size * 0.08)
        glyphs.append(None if ch == ' ' else tp)
    total = sum(widths)
    sign = 1 if inside else -1
    ang = math.radians(start_deg) - sign * total / radius / 2
    out = []
    for tp, w in zip(glyphs, widths):
        mid = ang + sign * (w / 2) / radius
        if tp is not None:
            bb = tp.get_extents()
            for poly in tp.to_polygons(closed_only=False):
                p = np.asarray(poly, float)
                if len(p) < 2:
                    continue
                closed = np.allclose(p[0], p[-1])
                if closed:
                    p = p[:-1]
                p = p - [bb.x0 + bb.width / 2, 0]
                if inside:
                    p = np.column_stack([p[:, 0], -p[:, 1] - size * 0.7])
                    p[:, 0] = -p[:, 0]
                rot = mid - math.pi / 2
                q = rotate_pts(p, rot) + [radius * math.cos(mid), radius * math.sin(mid)]
                if inside:
                    q = q[::-1]
                out.append((q, closed))
        ang += sign * w / radius
    return out
