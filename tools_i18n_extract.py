# -*- coding: utf-8 -*-
"""Εργαλείο: βρίσκει όλα τα T('...') στον κώδικα και ενημερώνει lang/_keys.json
και αναφέρει ποια λείπουν σε κάθε lang/<code>.json.  python tools_i18n_extract.py"""
import ast
import glob
import json
import os

here = os.path.dirname(os.path.abspath(__file__))
keys = []
for fn in sorted(glob.glob(os.path.join(here, '*.py'))):
    tree = ast.parse(open(fn, encoding='utf-8').read())
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == 'T' and n.args \
                and isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str):
            if n.args[0].value not in keys:
                keys.append(n.args[0].value)
os.makedirs(os.path.join(here, 'lang'), exist_ok=True)
json.dump(keys, open(os.path.join(here, 'lang', '_keys.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=0)
print(len(keys), 'keys')
for f in glob.glob(os.path.join(here, 'lang', '[a-z][a-z].json')):
    cat = json.load(open(f, encoding='utf-8'))
    miss = [k for k in keys if k not in cat]
    print(os.path.basename(f), 'missing', len(miss))
