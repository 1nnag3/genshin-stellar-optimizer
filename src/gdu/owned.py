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
from collections import Counter, defaultdict
from contextlib import contextmanager
from contextvars import ContextVar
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
            return json.loads(p.read_text(encoding='utf-8-sig'))
    return {}


_cache: Dict[str, tuple] = {}
# A process reads the account files once and keeps them: searches read the account tens of thousands of times per
# refine, and checking the file for changes each time (a stat, about 1 ms on a WSL /mnt/c drive) was ~70% of an
# Account-mode search. A long-running process that should notice outside edits (the Streamlit app) calls watch();
# code that writes these files calls invalidate() so its own change shows at once.
_watching = False
_search_snapshot: ContextVar[dict | None] = ContextVar('owned_search_snapshot', default=None)


def watch() -> None:
    """Check the account files for changes on every read, as the app needs (it runs while an export is re-imported)."""
    global _watching
    _watching = True


def invalidate() -> None:
    """Forget the cached account files and downstream engine caches so the next read sees updated talents/weapons."""
    _cache.clear()
    _invalidate_engine()


def _invalidate_engine() -> None:
    opt = sys.modules.get('gdu.optimizer')
    if opt is not None and hasattr(opt, '_timeline') and hasattr(opt._timeline, 'cache_clear'):
        opt._timeline.cache_clear()
    wpn = sys.modules.get('gdu.weapons')
    if wpn is not None and hasattr(wpn, '_REFINED_CACHE'):
        wpn._REFINED_CACHE.clear()


@contextmanager
def search_cache():
    """Pin watched account data for one search, including nested calls in this context.

    Other app sessions continue to watch for changes. A later search checks the
    files again. Unwatched worker processes already reuse their cached data.
    """
    if not _watching or _search_snapshot.get() is not None:
        yield
        return

    snapshot = {}
    token = _search_snapshot.set(snapshot)
    try:
        characters()
        talents()
        weapons()
        weapon_copies()
        copies_at_refinement()
        yield
    finally:
        _search_snapshot.reset(token)
        # Another session may have refreshed the account during this search.
        # Retire any timelines built with the older snapshot after that refresh.
        if any(_cache.get(key) is not entry for key, entry in snapshot.items()):
            _invalidate_engine()


def _cached(path: Path, build, suffix: str = '', *, optional=False):
    """Re-read a file only when it changes (the app can import a new export while running)."""
    key = str(path) + suffix
    snapshot = _search_snapshot.get()
    if snapshot is not None and key in snapshot:
        return snapshot[key][1]
    hit = _cache.get(key)
    if hit is None or _watching:
        src = path if path.exists() else path.with_name(path.stem + '.sample.json')
        stat = src.stat() if src.exists() else None
        stamp = (str(src), stat.st_mtime_ns, stat.st_size) if stat else None
        if hit is None or hit[0] != stamp:
            if hit is not None:
                _invalidate_engine()
            try:
                value = build(_read(path))
            except (OSError, ValueError, TypeError, AttributeError):
                if not optional:
                    raise
                value = {}
            hit = (stamp, value)
            _cache[key] = hit
    if snapshot is not None:
        snapshot[key] = hit
    return hit[1]


def characters() -> Dict[str, Tuple[int, bool]]:
    return dict(_cached(ACCOUNT, lambda d: {n: (int(v.get('cons', 0)), bool(v.get('signature', False))) for n, v in d.items()}))


# Owned characters below this level count as not built yet: their talents are assumed levelled to 10, like a new pull.
BUILT_LEVEL = 80


def talents() -> Dict[str, Dict[str, int]]:
    """{character: {'na', 'skill', 'burst'}} base talent levels on the imported account (no constellation bonus)."""
    def build(data):
        return {n: {k: int(v['talents'][k]) for k in ('na', 'skill', 'burst') if k in v['talents']}
                for n, v in data.items() if isinstance(v, dict) and isinstance(v.get('talents'), dict)}

    return dict(_cached(ACCOUNT, build, ':talents'))


def _ref(v):
    return int(v['refinement']) if isinstance(v, dict) else int(v)


def _weapon_stock(data):
    """Decode both current and legacy owned_weapons.json records in a single read."""
    refs = {}
    totals = {}
    eligible = {}
    legacy = {}
    for name, item in data.items():
        rank = _ref(item)
        count = int(item.get('copies', 1)) if isinstance(item, dict) else 1
        refs[name] = rank
        totals[name] = count
        if count <= 1 or rank == 1:
            eligible[name] = count
        elif 'copies_at_refinement' in item:
            eligible[name] = min(count, int(item['copies_at_refinement']))
        else:
            # Old imports only prove that one copy has the highest listed rank.
            eligible[name] = 1
            legacy[name] = (rank, count)
    return refs, totals, eligible, legacy


def weapons() -> Dict[str, int]:
    """Highest owned refinement per weapon, used by every holder in Account mode."""
    return dict(_cached(WEAPONS, _weapon_stock, ':stock')[0])


def weapon_copies() -> Dict[str, int]:
    """Total owned copies across all refinements for the account inventory."""
    return dict(_cached(WEAPONS, _weapon_stock, ':stock')[1])


def copies_at_refinement() -> Dict[str, int]:
    """Count copies at each weapon's simulated rank, verifying older imports where possible.

    A separately imported GOOD snapshot can be stale. Only use it for a legacy
    weapon whose name, highest rank and total count all agree with the account.
    """
    _, _, eligible, legacy = _cached(WEAPONS, _weapon_stock, ':stock')
    counts = eligible.copy()
    if legacy:
        path = WEAPONS.with_name('equipped_good.json')
        saved = _cached(path, weapon_file, ':legacy_stock', optional=True)
        for name, (rank, total) in legacy.items():
            row = saved.get(name)
            if row and row['refinement'] == rank and row['copies'] == total:
                counts[name] = row['copies_at_refinement']
    return counts


def _good_weapons(good, min_level=0):
    """Count each model weapon by refinement before reducing it to the account model."""
    from .data import weapons as weapon_table
    table = weapon_table()
    known = {norm(w['name']): w['name'] for w in table['alternatives']}
    known.update({norm(k): k for k in table['signature_weapons']})
    out = defaultdict(Counter)
    for w in good.get('weapons', []):
        name = known.get(norm(str(w.get('key', ''))))
        if not name or (min_level and int(w.get('level', 0)) < min_level):
            continue
        out[name][int(w.get('refinement', 1))] += 1
    return out


def copies_from_good(good: dict, *, min_level=0, refinements=None) -> Dict[str, int]:
    """Count copies in a GOOD export, optionally requiring the level and refinement being simulated."""
    stock = _good_weapons(good, min_level)
    if refinements is None:
        return {name: ranks.total() for name, ranks in stock.items()}
    from .weapons import refinement, weapon_data

    out = {}
    for name, ranks in stock.items():
        rank = refinements.get(name)
        if rank is None:
            # With no import the simulator uses the weapon data's own rank.
            rank = refinement(weapon_data(name))
        if ranks[rank]:
            out[name] = ranks[rank]
    return out


def weapon_file(good: dict) -> Dict[str, dict]:
    """Save total inventory and counts at the highest refinement for simultaneous builds."""
    out = {}
    for name, ranks in sorted(_good_weapons(good).items()):
        rank = max(ranks)
        row = {'refinement': rank, 'copies': ranks.total()}
        if row['copies'] > 1 and rank > 1:
            row['copies_at_refinement'] = ranks[rank]
        out[name] = row
    return out


def from_good(good: dict) -> Tuple[Dict[str, dict], Dict[str, int], list]:
    """Owned model characters and model weapons in a GOOD export. Artifacts are ignored.

    A character's signature counts as owned when any copy of it is in the export.
    """
    from .constants import ELEMENT
    from .data import character
    owned_w = {name: max(ranks) for name, ranks in _good_weapons(good).items()}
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
