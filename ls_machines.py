# -*- coding: utf-8 -*-
"""Βάση μηχανημάτων, κεφαλών laser και υλικών + αυτόματη προσαρμογή ρυθμίσεων στα watt της κεφαλής.
Οι τιμές είναι ΑΡΧΙΚΕΣ (πηγές: Ortur materials reference, LightBurn docs, κοινότητα).
Πάντα material test πριν από νέο υλικό."""
import json
import math
import os

from ls_i18n import T

# --------------------------------------------------------------------------- Μηχανήματα (πλαίσια)
# bed σε mm, max_feed mm/min, smax = $30, origin μετά το Home
MACHINES = {
    'Ortur Laser Master 2 Pro (S1/S2)': dict(bed_w=400, bed_h=430, smax=1000, max_feed=15000, origin='front-left'),
    'Ortur Laser Master 2 (S2)': dict(bed_w=400, bed_h=430, smax=1000, max_feed=10000, origin='front-left'),
    'Ortur Laser Master 3': dict(bed_w=400, bed_h=400, smax=1000, max_feed=20000, origin='front-left'),
    'Ortur Laser Master 3 LE': dict(bed_w=400, bed_h=400, smax=1000, max_feed=20000, origin='front-left'),
    'Aufero Laser 2 (AL2)': dict(bed_w=390, bed_h=390, smax=1000, max_feed=10000, origin='front-left'),
    'Atomstack A5 Pro / X7 Pro': dict(bed_w=410, bed_h=400, smax=1000, max_feed=10000, origin='front-left'),
    'Atomstack A20 / S20 Pro': dict(bed_w=400, bed_h=400, smax=1000, max_feed=10000, origin='front-left'),
    'Sculpfun S9 / S10': dict(bed_w=410, bed_h=400, smax=1000, max_feed=10000, origin='front-left'),
    'Sculpfun S30 / S30 Pro': dict(bed_w=410, bed_h=400, smax=1000, max_feed=10000, origin='front-left'),
    'Sculpfun S30 Pro Max': dict(bed_w=600, bed_h=600, smax=1000, max_feed=10000, origin='front-left'),
    'xTool D1 / D1 Pro': dict(bed_w=432, bed_h=406, smax=1000, max_feed=24000, origin='front-left'),
    'Creality Falcon 10W': dict(bed_w=400, bed_h=415, smax=1000, max_feed=25000, origin='front-left'),
    'TwoTrees TS2 / TTS-55': dict(bed_w=450, bed_h=450, smax=1000, max_feed=10000, origin='front-left'),
    'NEJE Master 2S Max': dict(bed_w=460, bed_h=810, smax=1000, max_feed=10000, origin='front-left'),
    'EleksMaker A3 Pro': dict(bed_w=400, bed_h=400, smax=1000, max_feed=6000, origin='front-left'),
    'Mini GRBL (300x200)': dict(bed_w=300, bed_h=200, smax=1000, max_feed=6000, origin='front-left'),
    'Custom': dict(bed_w=400, bed_h=400, smax=1000, max_feed=10000, origin='front-left'),
}

# --------------------------------------------------------------------------- Κεφαλές laser
# watts = ΟΠΤΙΚΗ ισχύς (όχι ηλεκτρική). spot mm. focal mm.
HEADS = {
    'Ortur LU2-2 (2W)': dict(watts=2.1, spot=0.07, focal=30),
    'Ortur LU2-4 LF (5W)': dict(watts=5.5, spot=0.08, focal=20),
    'Ortur LU2-4 SF (5W)': dict(watts=5.5, spot=0.06, focal=20),
    'Ortur LU2-10A (10W)': dict(watts=10.0, spot=0.08, focal=50),
    'Ortur LU3-20A (20W)': dict(watts=20.0, spot=0.15, focal=50),
    'Atomstack M50 (5W)': dict(watts=5.5, spot=0.08, focal=20),
    'Atomstack M100 (10W)': dict(watts=10.0, spot=0.08, focal=20),
    'Atomstack M150 / M200 (20W)': dict(watts=20.0, spot=0.1, focal=20),
    'Sculpfun 5.5W': dict(watts=5.5, spot=0.06, focal=20),
    'Sculpfun 10W': dict(watts=10.0, spot=0.08, focal=20),
    'Sculpfun 20W': dict(watts=20.0, spot=0.1, focal=20),
    'Sculpfun 40W': dict(watts=40.0, spot=0.15, focal=20),
    'xTool 10W': dict(watts=10.0, spot=0.08, focal=17),
    'xTool 20W': dict(watts=20.0, spot=0.1, focal=17),
    'xTool 40W': dict(watts=40.0, spot=0.15, focal=17),
    'Creality 10W': dict(watts=10.0, spot=0.06, focal=17),
    'Creality 40W': dict(watts=40.0, spot=0.15, focal=17),
    'Custom': dict(watts=5.0, spot=0.08, focal=20),
}

REF_W = 10.0   # οι τιμές του πίνακα είναι για ~10W οπτική ισχύ

# --------------------------------------------------------------------------- Υλικά (για 10W, M4, air assist στο κόψιμο)
# key: (υλικό, πάχος/εργασία) -> ρυθμίσεις layer
# kind: cut / engrave / photo / mark.  warn: προειδοποίηση.
MATERIALS = [
    # ξύλο
    dict(mat='Κόντρα πλακέ / Basswood', job='3mm - κόψιμο', kind='cut', mode='Line', speed=300, power=100, passes=1, air=True),
    dict(mat='Κόντρα πλακέ / Basswood', job='5mm - κόψιμο', kind='cut', mode='Line', speed=200, power=100, passes=2, air=True),
    dict(mat='Κόντρα πλακέ / Basswood', job='χάραξη', kind='engrave', mode='Fill', speed=6000, power=60, interval=0.1),
    dict(mat='Κόντρα πλακέ / Basswood', job='φωτογραφία', kind='photo', speed=4000, power=50, min_power=0, interval=0.1, img_mode='Jarvis'),
    dict(mat='MDF', job='3mm - κόψιμο', kind='cut', mode='Line', speed=250, power=100, passes=2, air=True),
    dict(mat='MDF', job='χάραξη', kind='engrave', mode='Fill', speed=6000, power=55, interval=0.1),
    dict(mat='Μασίφ ξύλο (σκληρό)', job='χάραξη', kind='engrave', mode='Fill', speed=4000, power=70, interval=0.1),
    dict(mat='Μασίφ ξύλο (σκληρό)', job='φωτογραφία', kind='photo', speed=3000, power=60, min_power=0, interval=0.1, img_mode='Jarvis'),
    dict(mat='Φελλός', job='χάραξη', kind='engrave', mode='Fill', speed=8000, power=40, interval=0.1),
    # χαρτί
    dict(mat='Χαρτόνι κυματοειδές', job='3mm - κόψιμο', kind='cut', mode='Line', speed=700, power=100, passes=1, air=True),
    dict(mat='Χαρτόνι κυματοειδές', job='χάραξη', kind='engrave', mode='Fill', speed=8000, power=40, interval=0.1),
    dict(mat='Χαρτί (χρωματιστό)', job='κόψιμο', kind='cut', mode='Line', speed=4500, power=100, passes=1, air=True,
         warn='Λευκό χαρτί αντανακλά το μπλε laser (450nm) – δύσκολο.'),
    # δέρμα / ύφασμα
    dict(mat='Δέρμα φυτικής δέψης', job='2mm - κόψιμο', kind='cut', mode='Line', speed=300, power=100, passes=1, air=True),
    dict(mat='Δέρμα φυτικής δέψης', job='χάραξη', kind='engrave', mode='Fill', speed=8000, power=35, interval=0.1),
    dict(mat='Τσόχα (σκούρα)', job='κόψιμο', kind='cut', mode='Line', speed=1000, power=100, passes=1, air=True),
    dict(mat='Τζιν / ύφασμα (σκούρο)', job='χάραξη', kind='engrave', mode='Fill', speed=8000, power=25, interval=0.1),
    # πλαστικά
    dict(mat='Ακρυλικό ΜΑΥΡΟ (αδιαφανές)', job='3mm - κόψιμο', kind='cut', mode='Line', speed=150, power=100, passes=2, air=True,
         warn='Διάφανο, λευκό ή μπλε ακρυλικό ΔΕΝ κόβεται με laser διόδου.'),
    dict(mat='Ακρυλικό ΜΑΥΡΟ (αδιαφανές)', job='χάραξη', kind='engrave', mode='Fill', speed=8000, power=50, interval=0.1),
    # μέταλλα / πέτρα / γυαλί
    dict(mat='Ανοδιωμένο αλουμίνιο', job='χάραξη', kind='mark', mode='Fill', speed=6000, power=40, interval=0.07),
    dict(mat='Ανοξείδωτο + spray σήμανσης', job='σήμανση', kind='mark', mode='Fill', speed=2000, power=100, interval=0.05,
         warn='Χωρίς spray σήμανσης (π.χ. LMM6000) δεν γράφει σε γυμνό μέταλλο.'),
    dict(mat='Βαμμένο μέταλλο', job='αφαίρεση βαφής', kind='mark', mode='Fill', speed=3000, power=80, interval=0.07),
    dict(mat='Σχιστόλιθος (slate)', job='χάραξη', kind='engrave', mode='Fill', speed=3000, power=60, interval=0.1),
    dict(mat='Σχιστόλιθος (slate)', job='φωτογραφία', kind='photo', speed=3000, power=60, min_power=0, interval=0.1, img_mode='Jarvis'),
    dict(mat='Γυαλί / μπουκάλι (βαμμένο)', job='αφαίρεση βαφής', kind='mark', mode='Fill', speed=5000, power=100, interval=0.07,
         warn='Διάφανο γυαλί: βάψε το ή κόλλησε μαύρη ταινία/χαρτί πρώτα.'),
    dict(mat='Κεραμικό πλακάκι (+ βαφή)', job='σήμανση', kind='mark', mode='Fill', speed=2000, power=90, interval=0.07),
]

FORBIDDEN = ('PVC / βινύλιο (χλώριο – τοξικό, διαβρώνει το μηχάνημα). ΠΟΤΕ.',
             'Πολυκαρβονικό (Lexan), ABS: τοξικοί καπνοί, κακό αποτέλεσμα.',
             'Διάφανο/λευκό ακρυλικό, διάφανο γυαλί: δεν απορροφούν 450nm.')

USER_LIB = os.path.join(os.path.expanduser('~'), 'laserstudio_materials.json')


def mat_label(m):
    return f'{T(m["mat"])} – {T(m["job"])}'


def load_user_lib():
    try:
        with open(USER_LIB, encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return []


def save_user_lib(lib):
    try:
        with open(USER_LIB, 'w', encoding='utf-8') as f:
            json.dump(lib, f, ensure_ascii=False, indent=1)
    except Exception:
        pass


def all_materials():
    """Ενσωματωμένα + του χρήστη. Τα του χρήστη έχουν ref_w = watts κεφαλής όταν αποθηκεύτηκαν."""
    return MATERIALS + load_user_lib()


def scale_setting(m, watts, max_feed=15000, min_feed=60):
    """Επιστρέφει dict ρυθμίσεων layer προσαρμοσμένο στην οπτική ισχύ `watts`.
    Κανόνας: ενέργεια ανά mm ~ ισχύς% * W / ταχύτητα. Χάραξη: κρατάμε ενέργεια/mm,
    αλλάζουμε πρώτα ταχύτητα (μέσα σε όρια), μετά ισχύ. Κόψιμο: 100% και κλιμάκωση ταχύτητας/περασμάτων."""
    ref = float(m.get('ref_w', REF_W))
    W = max(0.5, float(watts))
    ratio = W / ref
    out = {k: m[k] for k in ('mode', 'speed', 'power', 'passes', 'interval', 'min_power', 'img_mode', 'air') if k in m}
    if m.get('user'):
        out['speed'] = min(out.get('speed', 1000), max_feed)
        return out
    sp, pw, ps = float(m['speed']), float(m['power']), int(m.get('passes', 1))
    if m['kind'] == 'cut':
        e = ps * ref / sp                    # «ενέργεια» ανά mm (100%)
        sp = m['speed'] * ratio
        ps = max(1, int(m.get('passes', 1)))
        if sp > 1.6 * m['speed']:            # πολύ ισχυρό: λιγότερα περάσματα αντί για πολύ γρήγορο
            while ps > 1 and W * (ps - 1) / m['speed'] >= e:
                ps -= 1
            sp = min(W * ps / e, max_feed)
        if sp < 120:                          # αδύναμο: περισσότερα περάσματα
            ps = math.ceil(e * 120 / W)
            sp = W * ps / e
        if ps > 8:
            out['warn'] = T('Η κεφαλή είναι πιθανόν πολύ αδύναμη για αυτό το κόψιμο.')
        out.update(speed=round(min(sp, max_feed) / 10) * 10, power=100, passes=ps)
    else:
        e = pw * ref / sp
        sp = sp * ratio
        if sp > max_feed:
            sp = max_feed
        pw = e * sp / W
        if pw > 100:
            pw = 100
            sp = W * pw / e
        out.update(speed=max(min_feed, round(sp / 100) * 100), power=round(pw))
        if 'min_power' in out:
            out['min_power'] = min(out['min_power'], out['power'])
    # λεπτότερο interval για μικρό spot
    return out


def head_watts(cfg):
    h = HEADS.get(cfg.get('head', ''), None)
    if cfg.get('head') == 'Custom' or h is None:
        return float(cfg.get('watts', 10.0))
    return float(cfg.get('watts', h['watts']))


# --------------------------------------------------------------------------- Rotary
def rotary_scale(cfg):
    """Συντελεστής για τον άξονα Y όταν το rotary είναι συνδεδεμένο στη θέση του Y.
    roller: k = mm_ανά_περιστροφή / (π * διάμετρος ροδέλας)
    chuck : k = mm_ανά_περιστροφή / (π * διάμετρος αντικειμένου)"""
    if not cfg.get('rotary'):
        return 1.0
    mmrot = float(cfg.get('rot_mm_per_rot', 0) or 0)
    if cfg.get('rot_type', 'roller') == 'roller':
        d = float(cfg.get('rot_roller_d', 0) or 0)
    else:
        d = float(cfg.get('rot_obj_d', 0) or 0)
    if mmrot <= 0 or d <= 0:
        return 1.0
    return mmrot / (math.pi * d)


ROTARIES = {
    'Ortur YRR 2.0 (roller)': dict(rot_type='roller', rot_roller_d=20.0, rot_mm_per_rot=62.83),
    'Ortur YRC (chuck)': dict(rot_type='chuck', rot_mm_per_rot=120.0),
    'Atomstack R3 / R2 (roller)': dict(rot_type='roller', rot_roller_d=20.0, rot_mm_per_rot=62.83),
    'Sculpfun / xTool RA2 (roller)': dict(rot_type='roller', rot_roller_d=20.0, rot_mm_per_rot=62.83),
    'Custom': dict(),
}
