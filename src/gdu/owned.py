"""The player's account as data: owned characters and owned weapons.

Read from app/data/account.json (characters) and app/data/owned_weapons.json (weapons), which the app writes when a
Genshin Optimizer export (GOOD format) is imported. When a file is missing, the shipped *.sample.json is used, so a fresh
checkout runs without anyone's account. Nothing here is specific to one player. For a what-if run, the environment
variables GDU_ACCOUNT_FILE and GDU_WEAPONS_FILE point at other files; worker processes inherit them.

    characters() -> {name: (constellation, owns_signature)}
    weapons()    -> {weapon name: highest owned refinement}
    from_good(dict) -> (characters, weapons, unmatched character keys)
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Dict, Tuple

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / 'app' / 'data'
ACCOUNT = Path(os.environ.get('GDU_ACCOUNT_FILE') or DATA / 'account.json')
WEAPONS = Path(os.environ.get('GDU_WEAPONS_FILE') or DATA / 'owned_weapons.json')

# GOOD character keys that differ from the model's names. The rest match after removing punctuation and case.
GOOD_KEY = {'Yae': 'YaeMiko', 'Vody': 'Vodyanitsa', 'CMC': 'TravelerCryo', 'Mizuki': 'YumemizukiMizuki', 'Ayaka': 'KamisatoAyaka',
            'Tsaritsa': 'Anastasya'}


def norm(s: str) -> str:
    return re.sub(r'[^a-z0-9]', '', s.lower())


def _read(path: Path) -> dict:
    for p in (path, path.with_name(path.stem + '.sample.json')):
        if p.exists():
            return json.loads(p.read_text(encoding='utf-8'))
    return {}


_cache: Dict[str, tuple] = {}
# A process reads the account files once and keeps them: searches read the account tens of thousands of times per
# refine, and checking the file for changes each time (a stat, about 1 ms on a WSL /mnt/c drive) was ~70% of an
# Account-mode search. A long-running process that should notice outside edits (the Streamlit app) calls watch();
# code that writes these files calls invalidate() so its own change shows at once.
_watching = False


def watch() -> None:
    """Check the account files for changes on every read, as the app needs (it runs while an export is re-imported)."""
    global _watching
    _watching = True


def invalidate() -> None:
    """Forget the cached account files and downstream engine caches so the next read sees updated talents/weapons."""
    _cache.clear()
    opt = sys.modules.get('gdu.optimizer')
    if opt is not None and hasattr(opt, '_timeline') and hasattr(opt._timeline, 'cache_clear'):
        opt._timeline.cache_clear()
    wpn = sys.modules.get('gdu.weapons')
    if wpn is not None and hasattr(wpn, '_REFINED_CACHE'):
        wpn._REFINED_CACHE.clear()


def _fresh(key: str) -> bool:
    """True when key is cached and doesn't need checking (the process isn't watching)."""
    return key in _cache and not _watching


def _cached(path: Path, build, suffix: str = ''):
    """Re-read a file only when it changes (the app can import a new export while running)."""
    key = str(path) + suffix
    if _fresh(key):
        return _cache[key][1]
    src = path if path.exists() else path.with_name(path.stem + '.sample.json')
    stamp = (str(src), src.stat().st_mtime_ns, src.stat().st_size) if src.exists() else None
    hit = _cache.get(key)
    if hit is None or hit[0] != stamp:
        hit = (stamp, build(_read(path)))
        _cache[key] = hit
    return hit[1]


def characters() -> Dict[str, Tuple[int, bool]]:
    return dict(_cached(ACCOUNT, lambda d: {n: (int(v.get('cons', 0)), bool(v.get('signature', False))) for n, v in d.items()}))


# Owned characters below this level count as not built yet: their talents are assumed levelled to 10, like a new pull.
BUILT_LEVEL = 80


def talents() -> Dict[str, Dict[str, int]]:
    """{character: {'na', 'skill', 'burst'}} base talent levels on the imported account (no constellation bonus)."""
    if _fresh('talents'):
        return dict(_cache['talents'][1])
    src = ACCOUNT if ACCOUNT.exists() else ACCOUNT.with_name(ACCOUNT.stem + '.sample.json')
    stamp = src.stat().st_mtime if src.exists() else None
    hit = _cache.get('talents')
    if hit is None or hit[0] != stamp:
        hit = (stamp, {n: {k: int(v['talents'][k]) for k in ('na', 'skill', 'burst') if k in v['talents']}
                       for n, v in _read(ACCOUNT).items() if isinstance(v, dict) and isinstance(v.get('talents'), dict)})
        _cache['talents'] = hit
    return dict(hit[1])


def _ref(v):
    return int(v['refinement']) if isinstance(v, dict) else int(v)


def weapons() -> Dict[str, int]:
    """{weapon: highest owned refinement}. owned_weapons.json holds either a refinement or {"refinement", "copies"}."""
    return dict(_cached(WEAPONS, lambda d: {str(k): _ref(v) for k, v in d.items()}))


def weapon_copies() -> Dict[str, int]:
    """{weapon: copies owned}; 1 when the file doesn't say."""
    return dict(_cached(WEAPONS, lambda d: {str(k): (int(v.get('copies', 1)) if isinstance(v, dict) else 1) for k, v in d.items()}, ':copies'))


def copies_from_good(good: dict) -> Dict[str, int]:
    """{model weapon: copies} in a GOOD export."""
    from .data import weapons as weapon_table
    table = weapon_table()
    known = {norm(w['name']): w['name'] for w in table['alternatives']}
    known.update({norm(k): k for k in table['signature_weapons']})
    out: Dict[str, int] = {}
    for w in good.get('weapons', []):
        name = known.get(norm(str(w.get('key', ''))))
        if name:
            out[name] = out.get(name, 0) + 1
    return out


def weapon_file(good: dict) -> Dict[str, dict]:
    """What the app writes to owned_weapons.json: refinement and copies for each model weapon in the export."""
    _, refs, _ = from_good(good)
    copies = copies_from_good(good)
    return {w: {'refinement': r, 'copies': copies.get(w, 1)} for w, r in sorted(refs.items())}


def from_good(good: dict) -> Tuple[Dict[str, dict], Dict[str, int], list]:
    """Owned model characters and model weapons in a GOOD export. Artifacts are ignored.

    A character's signature counts as owned when any copy of it is in the export.
    """
    from .constants import ELEMENT
    from .data import character, weapons as weapon_table
    table = weapon_table()
    known = {norm(w['name']): w['name'] for w in table['alternatives']}
    known.update({norm(k): k for k in table['signature_weapons']})
    owned_w: Dict[str, int] = {}
    for w in good.get('weapons', []):
        name = known.get(norm(str(w.get('key', ''))))
        if name:
            owned_w[name] = max(owned_w.get(name, 0), int(w.get('refinement', 1)))
    by_key = {norm(str(c.get('key', ''))): c for c in good.get('characters', [])}
    chars: Dict[str, dict] = {}
    missing = []
    for n in sorted(ELEMENT):
        c = by_key.get(norm(GOOD_KEY.get(n, n)))
        if c is None and n == 'CMC':
            c = by_key.get('traveler')
        if c is None:
            missing.append(n)
            continue
        sig = character(n).get('signature')
        chars[n] = dict(cons=int(c.get('constellation', 0)), signature=bool(sig and sig in owned_w))
        t = c.get('talent') or {}
        if t and int(c.get('level', 90)) >= BUILT_LEVEL:
            chars[n]['talents'] = {'na': int(t.get('auto', 10)), 'skill': int(t.get('skill', 10)), 'burst': int(t.get('burst', 10))}
    return chars, owned_w, missing
