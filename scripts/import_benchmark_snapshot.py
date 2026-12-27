"""Import, validate, normalize, and optionally update pinned public DPS benchmark snapshots.

Reads a local JSON/JSONL file (or an explicit opt-in --url JSON endpoint) for either:
- `dummy` -> data/benchmarks/stygian_moe_dummy.jsonl (+ .meta.json)
- `clears` -> data/benchmarks/stygian_moe_clears.jsonl (+ .meta.json)

Runs in dry-run mode by default so you can inspect validation checks and added/updated/removed
counts before writing. Pass --write to atomically replace the pinned snapshot and metadata.

    python scripts/import_benchmark_snapshot.py dummy path/to/runs.jsonl
    python scripts/import_benchmark_snapshot.py dummy path/to/runs.jsonl --retrieved 2026-12-27 --write
    python scripts/import_benchmark_snapshot.py clears path/to/clears.jsonl --write
"""
from __future__ import annotations

import argparse
from datetime import date
import json
from pathlib import Path
import re
import sys
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / 'src') not in sys.path:
    sys.path.insert(0, str(ROOT / 'src'))

from gdu import benchmarks as B, constants, stygian
from gdu.data import write_json_atomic, write_text_atomic


def load_raw_records(source_path: Path | None = None, *, url: str = '') -> list[dict]:
    """Load records from a JSON list, {'runs'/'data': [...]}, or JSONL file/URL."""
    if bool(source_path) == bool(url):
        raise ValueError('Provide exactly one of a local file path or --url.')
    if url:
        req = urllib.request.Request(url, headers={'User-Agent': 'gdu-benchmark-importer/1.0'})
        with urllib.request.urlopen(req, timeout=30) as resp:
            text = resp.read().decode('utf-8')
    else:
        text = Path(source_path).read_text(encoding='utf-8-sig')
    stripped = text.strip()
    if not stripped:
        return []
    if stripped.startswith('[') or stripped.startswith('{'):
        try:
            obj = json.loads(stripped)
        except json.JSONDecodeError:
            obj = None
        if isinstance(obj, list):
            return obj
        if isinstance(obj, dict):
            for key in ('runs', 'clears', 'data', 'items', 'rows'):
                if isinstance(obj.get(key), list):
                    return obj[key]
            return [obj]
    return [json.loads(line) for line in stripped.splitlines() if line.strip()]


def normalize_dummy_records(records: list[dict]) -> tuple[list[dict], list[str]]:
    """Validate, deduplicate by ID, and normalize stygian.moe DPS Dummy records."""
    wmap = B.weapon_lookup()
    by_id: dict[str, dict] = {}
    errors = []

    for idx, raw in enumerate(records):
        rid = str(raw.get('id', '')).strip()
        if not rid:
            errors.append(f'row {idx}: missing id')
            continue
        slots = raw.get('slots')
        if not isinstance(slots, list) or len(slots) != 4:
            errors.append(f'row {idx} ({rid}): expected 4 slots')
            continue
        dps = raw.get('dps')
        if not isinstance(dps, (int, float)) or dps <= 0:
            errors.append(f'row {idx} ({rid}): invalid dps {dps!r}')
            continue

        norm_slots = []
        row_ok = True
        for slot in slots:
            if not isinstance(slot, (list, tuple)) or len(slot) < 5:
                errors.append(f'row {idx} ({rid}): malformed slot {slot!r}')
                row_ok = False
                break
            ch, cons, wp, ref, lv = slot[0], slot[1], slot[2], slot[3], slot[4]
            cn = B.canonical_character(str(ch))
            if cn not in constants.ELEMENT:
                errors.append(f'row {idx} ({rid}): unknown character {ch!r}')
                row_ok = False
                break
            wkey = B.norm_name(str(wp))
            if wkey not in wmap:
                errors.append(f'row {idx} ({rid}): unknown weapon {wp!r}')
                row_ok = False
                break
            cons_i = int(cons)
            ref_i = int(ref)
            lv_i = int(lv)
            if not (0 <= cons_i <= 6 and 1 <= ref_i <= 5 and lv_i >= 1):
                errors.append(f'row {idx} ({rid}): out-of-range slot values {slot!r}')
                row_ok = False
                break
            norm_slots.append([str(ch).strip(), cons_i, wmap[wkey], ref_i, lv_i])
        if not row_ok:
            continue

        entry = {
            'slice': str(raw.get('slice', '')).strip(),
            'id': rid,
            'dps': int(round(float(dps))),
            'cost': raw.get('cost'),
            'red': bool(raw.get('red', False)),
            'scam': raw.get('scam'),
            'overlevel': bool(raw.get('overlevel', any(s[4] > 90 for s in norm_slots))),
            'tags': list(raw.get('tags') or ()),
            'slots': norm_slots,
        }
        if rid in by_id:
            prev_slices = list(B.run_slices(by_id[rid]))
            for sl in B.run_slices(entry):
                if sl not in prev_slices:
                    prev_slices.append(sl)
            entry['slice'] = ','.join(prev_slices)
        by_id[rid] = entry

    return list(by_id.values()), errors


def _clear_id(boss: str, members: list[list]) -> str:
    parts = [re.sub(r'[^a-z0-9]', '', boss.lower())]
    for name, cons, sig in sorted(members, key=lambda m: m[0]):
        nm = re.sub(r'[^a-z0-9]', '', name.lower())
        parts.append(f"{nm}-c{cons}{'r1' if sig else ''}")
    return '-'.join(parts)


def normalize_clear_records(records: list[dict]) -> tuple[list[dict], list[str]]:
    """Validate, deduplicate by ID, and normalize stygian.moe Dire Clears records."""
    by_id: dict[str, dict] = {}
    errors = []

    for idx, raw in enumerate(records):
        boss = str(raw.get('boss', '')).strip()
        if boss not in stygian.BOSSES:
            errors.append(f'row {idx}: unknown Stygian boss {boss!r}')
            continue
        raw_members = raw.get('members')
        if not isinstance(raw_members, list) or len(raw_members) != 4:
            errors.append(f'row {idx} ({boss}): expected 4 members')
            continue

        members = []
        row_ok = True
        for item in raw_members:
            if not isinstance(item, (list, tuple)) or len(item) < 3:
                errors.append(f'row {idx} ({boss}): malformed member {item!r}')
                row_ok = False
                break
            cn = B.canonical_character(str(item[0]))
            if cn not in constants.ELEMENT:
                errors.append(f'row {idx} ({boss}): unknown character {item[0]!r}')
                row_ok = False
                break
            cons_i = int(item[1])
            if not (0 <= cons_i <= 6):
                errors.append(f'row {idx} ({boss}): invalid constellation {cons_i}')
                row_ok = False
                break
            members.append([cn, cons_i, bool(item[2])])
        if not row_ok:
            continue

        members.sort(key=lambda m: m[0])
        best_s = float(raw.get('best_s', 0.0))
        median_s = float(raw.get('median_s', best_s))
        clears = int(raw.get('clears', 1))
        if best_s <= 0 or median_s <= 0 or clears <= 0:
            errors.append(f'row {idx} ({boss}): invalid clear timing/count')
            continue
        names = [m[0] for m in members]
        carry = B.canonical_character(str(raw.get('carry') or B._guess_primary_carry(names)))
        family = str(raw.get('family') or (carry + (' + Sucrose' if 'Sucrose' in names else '')))
        gid = str(raw.get('id') or _clear_id(boss, members)).strip()
        by_id[gid] = {
            'id': gid,
            'boss': boss,
            'family': family,
            'carry': carry,
            'clears': clears,
            'best_s': best_s,
            'median_s': median_s,
            'members': members,
        }

    return list(by_id.values()), errors


def diff_snapshot(existing: list[dict], incoming: list[dict]) -> dict:
    """Summarize added, removed, and changed records between existing and incoming snapshots."""
    old_map = {r['id']: r for r in existing}
    new_map = {r['id']: r for r in incoming}
    added = [rid for rid in new_map if rid not in old_map]
    removed = [rid for rid in old_map if rid not in new_map]
    changed = [rid for rid in new_map if rid in old_map and new_map[rid] != old_map[rid]]
    return {
        'existing': len(existing),
        'incoming': len(incoming),
        'added': len(added),
        'removed': len(removed),
        'changed': len(changed),
    }


def import_snapshot(
    target: str,
    records: list[dict],
    *,
    out_file: Path | None = None,
    meta_file: Path | None = None,
    retrieved: str | None = None,
    write: bool = False,
) -> dict:
    """Validate, diff, and optionally write a pinned benchmark snapshot and its metadata."""
    if target == 'dummy':
        default_out, default_meta = B.STYGIAN_DUMMY_FILE, B.STYGIAN_DUMMY_META
        normalized, errors = normalize_dummy_records(records)
        existing = B.load_dummy_runs(out_file or default_out) if (out_file or default_out).is_file() else []
    elif target == 'clears':
        default_out, default_meta = B.STYGIAN_CLEARS_FILE, B.STYGIAN_CLEARS_META
        normalized, errors = normalize_clear_records(records)
        existing = B.load_clear_runs(out_file or default_out) if (out_file or default_out).is_file() else []
    else:
        raise ValueError(f'Unknown target {target!r} (expected dummy or clears).')

    target_out = out_file or default_out
    target_meta = meta_file or default_meta
    delta = diff_snapshot(existing, normalized)

    if write and errors:
        raise ValueError(f'Refusing to write snapshot with {len(errors)} validation error(s): {errors[0]}')

    if write:
        write_text_atomic(target_out, ''.join(json.dumps(r) + '\n' for r in normalized))
        meta = json.loads(target_meta.read_text(encoding='utf-8')) if target_meta.is_file() else {
            'name': f'stygian_moe_{target}',
            'confidence': 'community',
        }
        new_ids = {r['id'] for r in normalized}
        meta['total_runs'] = len(normalized)
        meta['retrieved'] = retrieved or date.today().isoformat()
        if 'smoke_ids' in meta:
            meta['smoke_ids'] = [sid for sid in meta['smoke_ids'] if sid in new_ids]
        write_json_atomic(target_meta, meta, indent=2)

    return {
        'target': target,
        'out_file': str(target_out),
        'meta_file': str(target_meta),
        'written': write,
        'errors': errors,
        'diff': delta,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description='Import and validate a pinned public DPS benchmark snapshot')
    ap.add_argument('target', choices=('dummy', 'clears'), help='Snapshot kind to update')
    ap.add_argument('source', nargs='?', type=Path, default=None, help='Path to local JSON/JSONL file')
    ap.add_argument('--url', default='', help='Optional explicit JSON/JSONL URL to fetch')
    ap.add_argument('--retrieved', default='', help='Retrieved date stamp (YYYY-MM-DD, defaults to today)')
    ap.add_argument('--out', type=Path, default=None, help='Override target JSONL path')
    ap.add_argument('--meta', type=Path, default=None, help='Override target meta JSON path')
    ap.add_argument('--write', action='store_true', help='Atomically write updated snapshot (default: dry-run)')
    ap.add_argument('--json', action='store_true', help='Print JSON summary')
    ns = ap.parse_args(argv)

    records = load_raw_records(ns.source, url=ns.url)
    summary = import_snapshot(
        ns.target,
        records,
        out_file=ns.out,
        meta_file=ns.meta,
        retrieved=ns.retrieved or None,
        write=ns.write,
    )
    if ns.json:
        print(json.dumps(summary, indent=2))
        return
    d = summary['diff']
    mode = 'WRITTEN' if summary['written'] else 'DRY-RUN'
    print(
        f"[{mode}] {summary['target']}: incoming={d['incoming']} existing={d['existing']} "
        f"(+{d['added']} added, -{d['removed']} removed, ~{d['changed']} changed), errors={len(summary['errors'])}"
    )
    for err in summary['errors'][:10]:
        print(f'  ERROR: {err}')
    if summary['errors'] and not ns.write:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
