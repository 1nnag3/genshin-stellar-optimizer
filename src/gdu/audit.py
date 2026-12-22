"""Provenance auditing and confidence-tag normalization across data/unified/.

Every `confidence` tag in data/unified/**/*.json uses one of six canonical levels
(CONFIDENCE_LEVELS), with any extra prose stored in a sibling `confidence_note` field.
Reads data/unified/; writes nothing unless normalize_data_files() is called explicitly.
"""
from __future__ import annotations

from collections import Counter
import json
from pathlib import Path
from typing import Iterable

from .data import DATA, character

CONFIDENCE_LEVELS = (
    'verified_live',
    'beta_datamine',
    'community',
    'inferred',
    'assumed',
    'reference',
)
CONFIDENCE_SET = frozenset(CONFIDENCE_LEVELS)


def classify_confidence(raw: str) -> tuple[str, str | None]:
    """Map a legacy free-form confidence string to (canonical_level, optional_note)."""
    text = raw.strip()
    if text in CONFIDENCE_SET:
        return text, None
    low = text.lower()
    if low == 'no data used':
        return 'reference', text
    if 'beta' in low or '7.3.50' in low or '7_4' in low or 'datamined' in low or 'pre-release' in low or 'leak' in low:
        return 'beta_datamine', text
    if low.startswith('assumed') or 'assumed:' in low or 'assumption' in low or 'timings assumed' in low or 'position assumed' in low or 'partly assumed' in low:
        return 'assumed', text
    if 'inferred' in low or low == 'model_ranking':
        return 'inferred', text
    if low.startswith('verified_live') or low == 'transcribed_live' or low.startswith('established') or low.startswith('long-standing live') or low.startswith('live kqm'):
        note = text.split(':', 1)[1].strip() if ':' in text else (text.split(';', 1)[1].strip() if ';' in text else (None if low == 'verified_live' else text))
        return 'verified_live', note or None
    if any(token in low for token in ('meropide', 'kqm', 'fandom', 'community', 'transcrib', 'database', 'gachabase', 'r1 passive', 'icy veins', 'theorycrafting')):
        return 'community', text
    return 'community', text


def normalize_provenance_data(obj) -> tuple[object, int]:
    """Return a normalized copy of JSON data and the count of confidence tags normalized."""
    changed = 0

    def walk(node):
        nonlocal changed
        if isinstance(node, list):
            return [walk(item) for item in node]
        if not isinstance(node, dict):
            return node
        out = {}
        raw_conf = node.get('confidence')
        norm_level = None
        norm_note = None
        if isinstance(raw_conf, str) and raw_conf not in CONFIDENCE_SET:
            norm_level, norm_note = classify_confidence(raw_conf)
            changed += 1
        for key, value in node.items():
            if key == 'confidence' and norm_level is not None:
                out['confidence'] = norm_level
                if norm_note:
                    existing = node.get('confidence_note')
                    if existing and norm_note not in str(existing):
                        out['confidence_note'] = f'{existing}; {norm_note}'
                    elif not existing:
                        out['confidence_note'] = norm_note
            elif key == 'confidence_note' and 'confidence_note' in out:
                continue
            else:
                out[key] = walk(value)
        return out

    return walk(obj), changed


def _category_of(rel_path: str) -> str:
    parts = Path(rel_path).parts
    if len(parts) >= 2:
        return parts[0]
    return 'reference'


def _team_scope(team_names: Iterable[str]) -> tuple[set[str], set[str]]:
    """Return (character_stems, signature_weapon_names) relevant to a team audit."""
    stems = set()
    sigs = set()
    for raw in team_names:
        name = raw.strip()
        if not name:
            continue
        stems.add(name.lower().replace(' ', '_'))
        try:
            sig = character(name).get('signature')
        except OSError:
            sig = None
        if sig:
            sigs.add(sig)
    return stems, sigs


def audit_data(*, levels: Iterable[str] | None = None, team: Iterable[str] | None = None,
               include_verified: bool = False, include_reference: bool = False,
               root: Path | None = None) -> dict:
    """Scan data/unified/**/*.json and summarize provenance tags and non-live assumptions."""
    base = root or DATA
    selected_levels = None if levels is None else set(levels)
    if selected_levels is not None:
        invalid = selected_levels - CONFIDENCE_SET
        if invalid:
            raise ValueError(f'Unknown confidence level(s): {", ".join(sorted(invalid))}.')

    stems, sigs = _team_scope(team) if team else (None, None)
    counts: Counter[str] = Counter()
    findings = []

    for path in sorted(base.rglob('*.json')):
        rel = path.relative_to(base).as_posix()
        category = _category_of(rel)
        if not include_reference and category == 'reference':
            continue
        if stems is not None:
            if category == 'characters' and path.stem not in stems:
                continue
        data = json.loads(path.read_text(encoding='utf-8'))

        def walk(node, trail):
            if isinstance(node, list):
                for idx, item in enumerate(node):
                    label = item.get('name', str(idx)) if isinstance(item, dict) and 'name' in item else str(idx)
                    walk(item, f'{trail}[{label}]')
                return
            if not isinstance(node, dict):
                return
            if 'confidence' in node and isinstance(node['confidence'], str):
                conf = node['confidence']
                if stems is not None and category == 'weapons' and trail.startswith('signature_weapons.'):
                    wname = trail.split('.', 1)[1]
                    if wname not in sigs:
                        return
                counts[conf] += 1
                keep = (
                    (selected_levels is not None and conf in selected_levels)
                    or (selected_levels is None and (include_verified or conf != 'verified_live'))
                )
                if keep:
                    findings.append({
                        'file': rel,
                        'category': category,
                        'path': trail or '$',
                        'confidence': conf,
                        'source': node.get('source', ''),
                        'note': node.get('confidence_note') or node.get('note') or '',
                    })
            for key, value in node.items():
                next_trail = f'{trail}.{key}' if trail else key
                walk(value, next_trail)

        walk(data, '')

    return {
        'total_tags': sum(counts.values()),
        'counts_by_level': {level: counts.get(level, 0) for level in CONFIDENCE_LEVELS if counts.get(level, 0)},
        'invalid_levels': sorted(k for k in counts if k not in CONFIDENCE_SET),
        'findings': findings,
    }
