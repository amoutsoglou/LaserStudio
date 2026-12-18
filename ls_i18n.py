# -*- coding: utf-8 -*-
"""Πολυγλωσσία LaserStudio. Τα κείμενα στον κώδικα είναι ελληνικά (κλειδιά) μέσα σε T('...').
Οι μεταφράσεις βρίσκονται στο φάκελο lang/<code>.json  {ελληνικό: μετάφραση}.
Η γλώσσα διαβάζεται από τις ρυθμίσεις κατά την εκκίνηση (αλλαγή = επανεκκίνηση)."""
import json
import os
import sys

LANGS = {'en': 'English', 'el': 'Ελληνικά', 'de': 'Deutsch', 'fr': 'Français', 'it': 'Italiano', 'es': 'Español'}
CFG_PATH = os.path.join(os.path.expanduser('~'), 'laserstudio_settings.json')


def _base_dir():
    if getattr(sys, 'frozen', False):
        return getattr(sys, '_MEIPASS', os.path.dirname(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


LANG_DIR = os.path.join(_base_dir(), 'lang')


def _initial_lang():
    try:
        with open(CFG_PATH, encoding='utf-8') as f:
            return json.load(f).get('lang', 'en')
    except Exception:
        return 'en'          # πρώτη εκκίνηση: Αγγλικά


_cat = {}
lang = 'el'


def set_lang(code):
    global _cat, lang
    lang = code if code in LANGS else 'en'
    _cat = {}
    if lang == 'el':
        return
    try:
        with open(os.path.join(LANG_DIR, lang + '.json'), encoding='utf-8') as f:
            _cat = json.load(f)
    except Exception:
        _cat = {}


def T(s):
    return _cat.get(s) or s


set_lang(_initial_lang())
