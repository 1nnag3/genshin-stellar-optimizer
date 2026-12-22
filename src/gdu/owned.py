"""The player's account as data: owned characters and owned weapons.

Read from data/account/account.json (characters) and data/account/owned_weapons.json (weapons), written when a
Genshin Optimizer export (GOOD format) is imported (with a read fallback to the legacy app/data/ location). When a
file is missing, the shipped *.sample.json is used, so a fresh checkout runs without anyone's account. Nothing here is
specific to one player. For a what-if run, either use the in-process owned.override(...) context manager or set the
environment variables GDU_ACCOUNT_FILE and GDU_WEAPONS_FILE (worker processes inherit env vars).

    characters() -> {name: (constellation, owns_signature)}
    weapons()    -> {weapon name: highest owned refinement}
    from_good(dict) -> (characters, weapons, unmatched character keys)
    import_good(path_or_dict) -> summary dict
    override(characters=..., weapons=...) -> context manager for what-if runs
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

from .data import character, scripted_names

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / 'data' / 'account'
_LEGACY_DATA = ROOT / 'app' / 'data'
ACCOUNT = Path(os.environ.get('GDU_ACCOUNT_FILE') or DATA / 'account.json')
WEAPONS = Path(os.environ.get('GDU_WEAPONS_FILE') or DATA / 'owned_weapons.json')

# GOOD character keys that differ from the model's names. The rest match after removing punctuation and case.
GOOD_KEY = {'Yae': 'YaeMiko', 'Vody': 'Vodyanitsa', 'CMC': 'TravelerCryo', 'Mizuki': 'YumemizukiMizuki', 'Ayaka': 'KamisatoAyaka',
            'Tsaritsa': 'Anastasya'}
GOOD_KEY.update({n: character(n)['good_key'] for n in scripted_names() if 'good_key' in character(n)})


def norm(s: str) -> str:
    return re.sub(r'[^a-z0-9]', '', s.lower())


def _resolve(path: Path) -> Path:
    """Return path if present, else a legacy app/data copy for default paths, else the sibling sample file."""
    if path.exists():
        return path
    if path.parent == DATA:
        legacy = _LEGACY_DATA / path.name
        if legacy.exists():
            return legacy
    return path.with_name(path.stem + '.sample.json')


def _read(path: Path) -> dict:
    src = _resolve(path)
    if src.exists():
        return json.loads(src.read_text(encoding='utf-8-sig'))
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
        src = _resolve(path)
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


def import_good(export_or_path, *, replace_roster: bool = True, save_equipped: bool = True) -> dict:
    """Import a GOOD JSON file or dict into data/account/{account,owned_weapons,equipped_good}.json."""
    from .data import write_json_atomic
    from . import equipped as EQ

    if isinstance(export_or_path, (str, Path)):
        raw = json.loads(Path(export_or_path).read_text(encoding='utf-8-sig'))
    else:
        raw = export_or_path
    snapshot = EQ.validate_good(raw)
    found, owned_w, missing = from_good(snapshot)
    if not replace_roster and ACCOUNT.exists():
        existing = json.loads(ACCOUNT.read_text(encoding='utf-8-sig'))
        roster = {**existing, **found}
    else:
        roster = dict(found)
    write_json_atomic(ACCOUNT, roster, indent=1)
    weapons_payload = weapon_file(snapshot)
    write_json_atomic(WEAPONS, weapons_payload, indent=1)
    equipped_path = None
    if save_equipped:
        EQ.save_export(snapshot)
        equipped_path = str(EQ.INVENTORY)
    invalidate()
    return {
        'account_file': str(ACCOUNT),
        'weapons_file': str(WEAPONS),
        'equipped_file': equipped_path,
        'characters': len(roster),
        'imported_characters': len(found),
        'weapons': len(owned_w),
        'artifacts': len(snapshot.get('artifacts', [])),
        'missing': missing,
    }


@contextmanager
def override(*, characters=None, weapons=None, talents=None, weapon_copies=None,
             copies_at_refinement=None, merge: bool = True):
    """Temporarily override owned account getters in this process for what-if runs.

    When merge=True (default), supplied entries update the current account; newly added weapons
    automatically get 1 copy unless weapon_copies/copies_at_refinement override them.
    """
    mod = sys.modules[__name__]
    orig = {
        'characters': mod.characters,
        'talents': mod.talents,
        'weapons': mod.weapons,
        'weapon_copies': mod.weapon_copies,
        'copies_at_refinement': mod.copies_at_refinement,
    }
    base_chars = orig['characters']() if merge else {}
    base_talents = orig['talents']() if merge else {}
    base_weapons = orig['weapons']() if merge else {}
    base_copies = orig['weapon_copies']() if merge else {}
    base_copies_ref = orig['copies_at_refinement']() if merge else {}

    eff_chars = {**base_chars, **characters} if characters is not None else dict(base_chars)
    eff_talents = {**base_talents, **talents} if talents is not None else dict(base_talents)
    eff_weapons = {**base_weapons, **weapons} if weapons is not None else dict(base_weapons)
    eff_copies = dict(base_copies)
    eff_copies_ref = dict(base_copies_ref)
    if weapons is not None:
        for w in weapons:
            eff_copies.setdefault(w, 1)
            eff_copies_ref.setdefault(w, 1)
    if weapon_copies is not None:
        eff_copies.update(weapon_copies)
        if copies_at_refinement is None:
            for w, n in weapon_copies.items():
                eff_copies_ref[w] = n
    if copies_at_refinement is not None:
        eff_copies_ref.update(copies_at_refinement)

    mod.characters = lambda: dict(eff_chars)
    mod.talents = lambda: {k: dict(v) for k, v in eff_talents.items()}
    mod.weapons = lambda: dict(eff_weapons)
    mod.weapon_copies = lambda: dict(eff_copies)
    mod.copies_at_refinement = lambda: dict(eff_copies_ref)
    _invalidate_engine()
    try:
        yield
    finally:
        for attr, fn in orig.items():
            setattr(mod, attr, fn)
        _invalidate_engine()
