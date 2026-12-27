"""Offline-first public DPS benchmark runner, regression differ, and display-only reference lookup.

Reads the pinned verified stygian.moe snapshots in data/benchmarks/:
- stygian_moe_dummy.jsonl (+ stygian_moe_dummy.meta.json): 146 DPS Test Dummy++ runs
- stygian_moe_clears.jsonl (+ stygian_moe_clears.meta.json): 40 Dire boss clear groups

Writes nothing unless write_results(), write_clear_results(), run_benchmark(..., progress_file=...),
or run_clears_benchmark(..., progress_file=...) is called explicitly.

Public DPS benchmarks are used for simulator validation, bug discovery, regression diffs, and
display-only context in `gdu check --bench`. They are never applied inside optimizer searches
or boss clear-time math.
"""
from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor, as_completed
import csv
from dataclasses import replace
from functools import lru_cache
import io
import json
from pathlib import Path
import re
import statistics
import time
import traceback
from typing import Callable, Iterable, Sequence

import numpy as np

from . import calibration, constants, damage, data, optimizer, owned
from .characters import Allocation
from .data import ROOT, write_json_atomic, write_text_atomic
from .mixed_reactions import lunar_kinds
from .rotation import BASELINE, Member
from .weapons import signature_of

BENCHMARKS_DIR = ROOT / 'data' / 'benchmarks'
STYGIAN_DUMMY_FILE = BENCHMARKS_DIR / 'stygian_moe_dummy.jsonl'
STYGIAN_DUMMY_META = BENCHMARKS_DIR / 'stygian_moe_dummy.meta.json'
STYGIAN_CLEARS_FILE = BENCHMARKS_DIR / 'stygian_moe_clears.jsonl'
STYGIAN_CLEARS_META = BENCHMARKS_DIR / 'stygian_moe_clears.meta.json'

CHAR_ALIAS = {
    'Anastasya': 'Tsaritsa',
    'Vodyanitsa': 'Vody',
    'Traveler (Cryo)': 'CMC',
    'Traveler (Pyro)': 'Traveler Pyro',
    'Yae Miko': 'Yae',
}

HAND_NO_ONFIELD = frozenset((
    'Danica',
    'Odette',
    'Faruzan',
    'Vody',
    'Yae',
    'Alyosha',
    'Valeriy',
    'Qiqi',
    'Diona',
    'Beidou',
    'Sucrose',
    'Bennett',
    'Xiangling',
    'Furina',
    'Escoffier',
    'Zhongli',
    'Yelan',
    'Shenhe',
    'Xianyun',
    'Qingping',
))

CSV_COLUMNS = (
    'id',
    'slice',
    'slot1',
    'carry_used',
    'slot1_matched',
    'archetype',
    'coverage',
    'cost',
    'red',
    'overlevel',
    'max_level',
    'real_dps',
    'model_dps',
    'model_dps_lv110',
    'real_over_model',
    'real_over_model_lv110',
    'talent_share',
    'teams_sim_dps',
    'missed_bursts',
    'unreliable_fav',
    'sets',
    'team_label',
    'error',
)

CLEAR_CSV_COLUMNS = (
    'id',
    'boss',
    'family',
    'carry',
    'clears',
    'best_s',
    'median_s',
    'model_dps',
    'model_s',
    'hp_share',
    'cleared',
    'best_over_model',
    'median_over_model',
    'missed_bursts',
    'unreliable_fav',
    'sets',
    'team_label',
    'error',
)


def canonical_character(name: str) -> str:
    """Normalize public leaderboard character names into the engine's canonical names."""
    clean = name.strip()
    return CHAR_ALIAS.get(clean, clean)


def norm_name(text: str) -> str:
    """Alphanumeric lowercase key for forgiving weapon and filter matching."""
    return re.sub(r'[^a-z0-9]', '', text.lower())


@lru_cache(maxsize=1)
def weapon_lookup() -> dict[str, str]:
    """Map normalized weapon names to canonical weapon names from data/unified/weapons/."""
    table = data.weapons()
    out = {norm_name(w['name']): w['name'] for w in table['alternatives']}
    out.update({norm_name(k): k for k in table['signature_weapons']})
    return out


def run_slices(run: dict) -> tuple[str, ...]:
    """Return slice tags attached to a benchmark run (e.g. ('c0', 'best_c2'))."""
    raw = str(run.get('slice', '')).strip()
    if not raw:
        return ()
    return tuple(part.strip() for part in raw.split(',') if part.strip())


def run_characters(run: dict) -> tuple[str, ...]:
    """Canonical character names in slot order for a benchmark run."""
    return tuple(canonical_character(slot[0]) for slot in run['slots'])


def is_clean_run(run: dict) -> bool:
    """Whether a run is a clean Lv.90 Green submission (no Red flags, no Lv.95/100 overlevel)."""
    return not bool(run.get('red', False)) and not bool(run.get('overlevel', False))


def classify_archetype(names: Sequence[str], slot1: str | None = None) -> str:
    """Classify a 4-character lineup into a readable reaction/team archetype."""
    canonical = [canonical_character(n) for n in names]
    lead = canonical_character(slot1) if slot1 else (canonical[0] if canonical else '')
    nset = set(canonical)
    elements = {constants.ELEMENT[n] for n in canonical if n in constants.ELEMENT}
    lk = lunar_kinds(canonical)
    if 'bloom' in lk and constants.DENDRO in elements:
        return 'Lunar-Bloom'
    if 'crystallize' in lk and constants.GEO in elements:
        return 'Lunar-Crystallize'
    if 'charged' in lk and constants.ELECTRO in elements:
        return 'Lunar-Charged'
    if nset & constants.STELLAR_SWIRL_LINCHPINS and (
        lead in ('Vesna', 'Mizuki') or 'Vesna' in nset or 'Mizuki' in nset
    ):
        return 'Stellar-Swirl'
    if nset & (constants.STELLAR_CONDUCT_LINCHPINS | constants.STELLAR_SWIRL_LINCHPINS):
        return 'Stellar-Conduct'
    if 'Skirk' in nset or ('Escoffier' in nset and 'Furina' in nset):
        return 'Freeze'
    if 'Chevreuse' in nset:
        return 'Overload'
    if 'Citlali' in nset or 'Rosaria' in nset:
        return 'Melt'
    if 'Mualani' in nset or 'Neuvillette' in nset:
        return 'Vaporize'
    if 'Kinich' in nset:
        return 'Burning'
    if 'Tighnari' in nset:
        return 'Quicken'
    return 'Hexerei/Other'


def load_dummy_meta(path: Path | str | None = None) -> dict:
    """Load provenance metadata for the pinned stygian.moe DPS Dummy snapshot."""
    target = Path(path) if path is not None else STYGIAN_DUMMY_META
    if not target.is_file():
        return {}
    return json.loads(target.read_text(encoding='utf-8'))


def _as_set(values: str | Iterable[str] | None) -> set[str] | None:
    if values is None:
        return None
    raw_items = [values] if isinstance(values, str) else list(values)
    items = []
    for raw in raw_items:
        for part in str(raw).split(','):
            stripped = part.strip()
            if stripped:
                items.append(stripped)
    return set(items) if items else None


def load_dummy_runs(
    path: Path | str | None = None,
    *,
    slices: str | Iterable[str] | None = None,
    carries: str | Iterable[str] | None = None,
    archetypes: str | Iterable[str] | None = None,
    clean_only: bool = False,
    green_only: bool = False,
    lv90_only: bool = False,
    ids: str | Iterable[str] | None = None,
    smoke: bool = False,
) -> list[dict]:
    """Load and optionally filter verified runs from the pinned stygian.moe DPS Dummy snapshot."""
    target = Path(path) if path is not None else STYGIAN_DUMMY_FILE
    raw_lines = target.read_text(encoding='utf-8').splitlines()
    runs = [json.loads(line) for line in raw_lines if line.strip()]

    if smoke:
        meta_path = target.with_name(f'{target.stem}.meta.json') if path is not None else STYGIAN_DUMMY_META
        meta = load_dummy_meta(meta_path)
        smoke_ids = meta.get('smoke_ids', [])
        if smoke_ids:
            by_id = {run['id']: run for run in runs}
            runs = [by_id[rid] for rid in smoke_ids if rid in by_id]

    slice_filter = _as_set(slices)
    carry_filter = _as_set(carries)
    arch_filter = _as_set(archetypes)
    id_filter = _as_set(ids)

    carry_keys = {norm_name(canonical_character(c)) for c in carry_filter} if carry_filter else None
    arch_keys = {norm_name(a) for a in arch_filter} if arch_filter else None
    id_prefixes = tuple(i.lower() for i in id_filter) if id_filter else None

    out = []
    for run in runs:
        if slice_filter is not None and not (set(run_slices(run)) & slice_filter):
            continue
        if clean_only and not is_clean_run(run):
            continue
        if green_only and bool(run.get('red', False)):
            continue
        if lv90_only and bool(run.get('overlevel', False)):
            continue
        chars = run_characters(run)
        slot1 = chars[0]
        if carry_keys is not None and norm_name(slot1) not in carry_keys:
            continue
        if arch_keys is not None and norm_name(classify_archetype(chars, slot1)) not in arch_keys:
            continue
        if id_prefixes is not None:
            rid = str(run['id']).lower()
            if not any(rid.startswith(prefix) for prefix in id_prefixes):
                continue
        out.append(run)
    return out


def candidate_plans(members: Sequence[Member], slot1: str) -> list[tuple[str, object]]:
    """Return (tag, Plan) candidates honoring the leaderboard Slot 1 Main DPS when supported."""
    from . import rotation

    scripted = data.scripted_names()
    std = rotation.burst_when_ready(rotation.standard_plan(members))
    if slot1 in ('Sandrone', 'Vesna'):
        p1 = rotation.burst_when_ready(rotation.default_plan(members))
        return [('slot1', p1)]
    if slot1 == 'Tsaritsa':
        p1 = rotation.burst_when_ready(rotation.honor_plan(members))
        return [('slot1', p1)]
    if slot1 == 'Mitya':
        p1 = rotation.burst_when_ready(rotation.mitya_plan(members))
        return [('slot1', p1)]
    if slot1 == 'Mizuki':
        p1 = rotation.burst_when_ready(rotation.mizuki_plan(members))
        return [('slot1', p1)]
    if slot1 in rotation.CARRY_PLAN_NAMES or slot1 in rotation.LIYUE_CARRIES or (
        slot1 == 'Pingmo' and any(m.name == 'Pingmo' and m.cons >= 6 for m in members)
    ):
        p1 = rotation.burst_when_ready(rotation.carry_plan(members, slot1))
        return [('slot1', p1)]
    if slot1 in scripted:
        role = data.character(slot1)['script'].get('role', 'support')
        p1 = rotation.burst_when_ready(rotation.carry_plan(members, slot1))
        if role == 'support':
            plans = [('slot1_support_carry', p1)]
            if std.carry_mode != slot1:
                plans.append(('standard_plan', std))
            return plans
        return [('slot1', p1)]
    return [('standard_fallback', std)]


def run_plan_fast(alloc: Allocation, members: Sequence[Member], plan, sc, fixed_weapons: dict[str, str] | None):
    """Fast bounded search: 2 gear sweeps -> screen-only rotation pass -> 2 gear sweeps -> roll polish."""
    from . import evaluate

    ctx = optimizer.FightContext(members, plan, sc)
    gear = optimizer.initial_gear(ctx)
    optimizer._legal_start(ctx, gear, fixed_weapons)
    optimizer.search_gear(ctx, gear, sweeps=2, fixed_weapons=fixed_weapons)
    best = optimizer._result(alloc, ctx, gear, 'S1')
    rotated = optimizer._rotation_pass(alloc, best, sc, 'high', deep=False, screen_only=True)
    if rotated.dps > best.dps + 1e-6:
        ctx2 = optimizer.FightContext(members, rotated.plan, sc)
        gear2 = [replace(g, rolls=g.rolls.copy()) for g in rotated.gear]
        optimizer.search_gear(ctx2, gear2, sweeps=2, fixed_weapons=fixed_weapons)
        cand = optimizer._result(alloc, ctx2, gear2, 'S2')
        if cand.dps > rotated.dps:
            best = cand
        else:
            best = rotated
    ctx_f = optimizer.FightContext(members, best.plan, sc)
    gear_f = [replace(g, rolls=g.rolls.copy()) for g in best.gear]
    ev_f = ctx_f.ev(gear_f)
    evaluate.optimize_rolls(ev_f, gear_f, passes=1)
    polished = optimizer._result(alloc, ctx_f, gear_f, best.stage)
    if polished.dps > best.dps:
        best = polished
    return best


def try_specialized_teams(slots: Sequence[tuple[str, int, str, int, int]]) -> dict | None:
    """Cross-check against gdu.teams when the 4-character lineup and weapons match a preset model."""
    from . import teams
    from .teams.gear import CHARACTERS, default_build

    names = {s[0] for s in slots}
    matched_model = None
    matched_supports = None
    for key, spec in teams.TEAMS.items():
        if key == 'skirk':
            base = set(spec.lineup[:3])
            if base < names:
                rem = (names - base).pop()
                if rem in spec.support_pool:
                    matched_model = key
                    matched_supports = (rem,)
                    break
        elif key == 'neuvillette':
            if 'Neuvillette' in names and (names - {'Neuvillette'}) <= set(spec.support_pool):
                matched_model = key
                matched_supports = tuple(sorted(names - {'Neuvillette'}))
                break
        elif set(spec.lineup) == names:
            matched_model = key
            break
    if matched_model is None:
        return None
    by_name = {n: (c, wp, ref) for n, c, wp, ref, _ in slots}
    order = teams.lineup(matched_model, matched_supports)
    builds = []
    for n in order:
        c, wp, ref = by_name[n]
        kit = CHARACTERS.get(n)
        if not kit or wp not in kit['weapons']:
            return {'model': matched_model, 'dps': None, 'note': f'{n} weapon {wp!r} not in gdu.teams'}
        b0 = default_build(n)
        builds.append(replace(b0, weapon=wp, refinement=ref, cons=c, talents=(10, 10, 10)))
    try:
        _, combo, res = teams.optimize(matched_model, tuple(builds), seconds=120., full_energy=False, resistance=.10)
        return {
            'model': matched_model,
            'dps': round(float(res.dps), 1),
            'combo': combo,
            'per_char': {k: round(float(v) / 120., 1) for k, v in res.damage_by_character.items()},
        }
    except Exception as exc:
        return {'model': matched_model, 'dps': None, 'note': repr(exc)[:120]}


def active_carry_of(plan, members: Sequence[Member]) -> str:
    """Identify which character actually took on-field carry priority in the simulated plan."""
    names = [m.name for m in members]
    if plan.carry_mode:
        return plan.carry_mode
    if plan.mitya_mode == 'overload' and 'Mitya' in names:
        return 'Mitya'
    if plan.tsaritsa_mode == 'honor' and 'Tsaritsa' in names:
        return 'Tsaritsa'
    if 'Vesna' in names:
        return 'Vesna'
    if 'Sandrone' in names:
        return 'Sandrone'
    return plan.order[-1]


def evaluate_run(run: dict, *, include_teams_sim: bool = True) -> dict:
    """Simulate a single public DPS Dummy run at its exact constellations, weapons, and refinements."""
    t0 = time.time()
    wmap = weapon_lookup()
    slots = []
    weaps: dict[str, int] = {}
    copies: dict[str, int] = {}
    notes = []
    for ch, cons, wp, ref, lv in run['slots']:
        cn = canonical_character(ch)
        wn = wmap[norm_name(wp)]
        ref_i = int(ref)
        if wn in weaps and weaps[wn] != ref_i:
            notes.append(f'shared weapon {wn} R{weaps[wn]}/R{ref_i} simulated at R{max(weaps[wn], ref_i)}')
        weaps[wn] = max(weaps.get(wn, 0), ref_i)
        copies[wn] = copies.get(wn, 0) + 1
        slots.append((cn, int(cons), wn, ref_i, int(lv)))

    slot1 = slots[0][0]
    fixed_weapons = {n: wp for n, _, wp, _, _ in slots}
    chars_ov = {n: (c, wp == signature_of(n)) for n, c, wp, _, _ in slots}
    scripted = data.scripted_names()
    n_scripted = sum(1 for n, *_ in slots if n in scripted)
    coverage = 'scripted_only' if n_scripted == 4 else 'hand_only' if n_scripted == 0 else 'mixed'
    archetype = classify_archetype([n for n, *_ in slots], slot1)
    team_label = ' / '.join(f'{n} C{c} ({wp} R{r})' for n, c, wp, r, _ in slots)

    try:
        with owned.override(
            characters=chars_ov,
            weapons=weaps,
            talents={},
            weapon_copies=copies,
            copies_at_refinement=copies,
            merge=False,
        ):
            sc = replace(BASELINE, account=True, owned_talents=False, free_beams=True, require_bursts=True)
            members = sorted([Member(n, c, wp == signature_of(n)) for n, c, wp, _, _ in slots], key=lambda m: m.name)
            alloc = Allocation(tuple((m.name, m.cons, m.signature) for m in members))
            plans = candidate_plans(members, slot1)

            results = []
            for tag, plan in plans:
                res = run_plan_fast(alloc, members, plan, sc, fixed_weapons)
                if res.dps == 0.0:
                    sc_relaxed = replace(sc, min_fav_probability=0.0)
                    res = run_plan_fast(alloc, members, plan, sc_relaxed, fixed_weapons)
                    notes.append('relaxed min_fav_probability from 0.90 to 0.0 (zero feasible builds at 0.90)')
                results.append((tag, res))

            best_tag, best = max(results, key=lambda pair: pair[1].dps)
            slot1_dps = results[0][1].dps if results[0][0].startswith('slot1') else None

            sc_eval = replace(sc, min_fav_probability=0.0) if any('relaxed min_fav_probability' in nt for nt in notes) else sc
            ctx = optimizer.FightContext(members, best.plan, sc_eval)
            ev = ctx.ev(best.gear)
            dmg_mat = ev.character_damage(best.gear)
            per_char = {n: round(float(dmg_mat[i].sum()) / sc.fight_seconds, 1) for i, n in enumerate(ctx.names)}
            ev_strict = optimizer.FightContext(members, best.plan, sc).ev(best.gear)
            missed = len(ev_strict.counted_misses())
            unrel_fav = len(ev_strict.unreliable_favonius())

            kinds = ev.tl.arrays['kind']
            talent_mask = kinds == constants.TALENT
            total_dmg = float(dmg_mat.sum())
            talent_dmg = float(dmg_mat[:, talent_mask].sum()) if total_dmg > 0 else 0.0
            talent_share = (talent_dmg / total_dmg) if total_dmg > 0 else 0.0
            lv110_scale = damage.def_multiplier(90, 110) / damage.def_multiplier(90, 100)
            model_dps_lv110 = best.dps * ((1.0 - talent_share) + talent_share * lv110_scale)

            carry_used = active_carry_of(best.plan, members)
            gear_summary = [
                {
                    'name': n,
                    'cons': next(c for nn, c, *_ in slots if nn == n),
                    'weapon': g.weapon,
                    'ref': next(r for nn, _, _, r, _ in slots if nn == n),
                    'level': next(lv for nn, _, _, _, lv in slots if nn == n),
                    'set': g.artifact_set,
                    'mains': [g.sands, g.goblet, g.circlet],
                    'er': round(float(best.er_built[n]), 3),
                    'dps': per_char[n],
                }
                for n, g in zip(ctx.names, best.gear)
            ]

            teams_check = try_specialized_teams(slots) if include_teams_sim else None

            return {
                'id': run['id'],
                'slice': run.get('slice', ''),
                'real_dps': run['dps'],
                'cost': run.get('cost'),
                'red': bool(run.get('red', False)),
                'overlevel': bool(run.get('overlevel', False)),
                'max_level': max(lv for *_, lv in slots),
                'tags': list(run.get('tags', ())),
                'slot1': slot1,
                'carry_used': carry_used,
                'slot1_matched': carry_used == slot1,
                'slot1_onfield_kit': slot1 not in HAND_NO_ONFIELD,
                'plan_tag': best_tag,
                'archetype': archetype,
                'coverage': coverage,
                'n_scripted': n_scripted,
                'team_label': team_label,
                'model_dps': round(float(best.dps), 1),
                'model_dps_lv110': round(float(model_dps_lv110), 1),
                'slot1_dps': round(float(slot1_dps), 1) if slot1_dps is not None else None,
                'talent_share': round(float(talent_share), 4),
                'real_over_model': round(float(run['dps']) / float(best.dps), 4) if best.dps > 0 else None,
                'real_over_model_lv110': round(float(run['dps']) / float(model_dps_lv110), 4) if model_dps_lv110 > 0 else None,
                'missed_bursts': missed,
                'unreliable_fav': unrel_fav,
                'order': list(best.plan.order),
                'q_every': dict(best.plan.q_every),
                'gear': gear_summary,
                'teams_sim': teams_check,
                'notes': notes,
                'elapsed_s': round(time.time() - t0, 2),
                'error': None,
            }
    except Exception as exc:
        return {
            'id': run['id'],
            'slice': run.get('slice', ''),
            'real_dps': run['dps'],
            'cost': run.get('cost'),
            'red': bool(run.get('red', False)),
            'overlevel': bool(run.get('overlevel', False)),
            'slot1': slot1,
            'archetype': archetype,
            'coverage': coverage,
            'team_label': team_label,
            'model_dps': None,
            'real_over_model': None,
            'elapsed_s': round(time.time() - t0, 2),
            'error': f'{type(exc).__name__}: {exc}\n{traceback.format_exc()[-400:]}',
        }


def _worker_init() -> None:
    from .unified_pipeline import lower_priority

    lower_priority()


def _eval_worker_job(job: tuple[dict, bool]) -> dict:
    run, include_teams_sim = job
    return evaluate_run(run, include_teams_sim=include_teams_sim)


def run_benchmark(
    runs: Sequence[dict],
    *,
    workers: int = 8,
    include_teams_sim: bool = True,
    progress_file: Path | str | None = None,
    resume: bool = False,
    on_result: Callable[[dict, int, int], None] | None = None,
) -> list[dict]:
    """Evaluate a sequence of benchmark runs sequentially or in parallel, preserving input order."""
    pfile = Path(progress_file) if progress_file is not None else None
    results_by_id: dict[str, dict] = {}
    if resume and pfile is not None and pfile.is_file():
        for line in pfile.read_text(encoding='utf-8').splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            if not row.get('error') and (row.get('model_dps') or 0) > 0:
                results_by_id[row['id']] = row
        write_text_atomic(pfile, ''.join(json.dumps(r) + '\n' for r in results_by_id.values()))
    elif pfile is not None and pfile.is_file() and not resume:
        pfile.unlink()

    todo = [r for r in runs if r['id'] not in results_by_id]
    total = len(runs)
    done = len(results_by_id)

    if pfile is not None:
        pfile.parent.mkdir(parents=True, exist_ok=True)

    def _record(res: dict) -> None:
        nonlocal done
        results_by_id[res['id']] = res
        done += 1
        if pfile is not None:
            with pfile.open('a', encoding='utf-8') as fh:
                fh.write(json.dumps(res) + '\n')
        if on_result is not None:
            on_result(res, done, total)

    if workers <= 1 or len(todo) <= 1:
        for run in todo:
            _record(evaluate_run(run, include_teams_sim=include_teams_sim))
    else:
        pool_workers = max(1, min(int(workers), len(todo)))
        with ProcessPoolExecutor(pool_workers, initializer=_worker_init) as pool:
            futures = [pool.submit(_eval_worker_job, (run, include_teams_sim)) for run in todo]
            for fut in as_completed(futures):
                _record(fut.result())

    return [results_by_id[r['id']] for r in runs]


def _average_ranks(values: Sequence[float]) -> np.ndarray:
    arr = np.asarray(values, dtype=float)
    n = len(arr)
    order = np.argsort(arr, kind='mergesort')
    ranks = np.empty(n, dtype=float)
    i = 0
    while i < n:
        j = i + 1
        while j < n and arr[order[j]] == arr[order[i]]:
            j += 1
        avg_rank = 0.5 * (i + j - 1) + 1.0
        ranks[order[i:j]] = avg_rank
        i = j
    return ranks


def spearman_rho(xs: Sequence[float], ys: Sequence[float]) -> float | None:
    """Compute tie-aware Spearman rank correlation without requiring SciPy."""
    if len(xs) != len(ys) or len(xs) < 3:
        return None
    rx = _average_ranks(xs)
    ry = _average_ranks(ys)
    sx = float(np.std(rx))
    sy = float(np.std(ry))
    if sx == 0.0 or sy == 0.0:
        return None
    corr = float(np.corrcoef(rx, ry)[0, 1])
    return round(corr, 4)


def _cohort_stats(rows: Sequence[dict]) -> dict:
    total = len(rows)
    ok = [r for r in rows if not r.get('error') and (r.get('model_dps') or 0) > 0 and r.get('real_over_model') is not None]
    errors = total - len(ok)
    if not ok:
        return {
            'total': total,
            'succeeded': 0,
            'errors': errors,
            'median_ratio': None,
            'median_ratio_lv110': None,
            'iqr': None,
            'range': None,
            'within_080_125': 0,
            'within_080_125_pct': 0.0,
            'spearman_rho': None,
        }
    ratios = sorted(float(r['real_over_model']) for r in ok)
    ratios_110 = sorted(float(r['real_over_model_lv110']) for r in ok if r.get('real_over_model_lv110') is not None)
    if len(ratios) >= 4:
        qs = statistics.quantiles(ratios, n=4)
        iqr = [round(qs[0], 4), round(qs[2], 4)]
    else:
        iqr = [round(ratios[0], 4), round(ratios[-1], 4)]
    within = sum(1 for v in ratios if 0.80 <= v <= 1.25)
    rho = spearman_rho([float(r['real_dps']) for r in ok], [float(r['model_dps']) for r in ok])
    return {
        'total': total,
        'succeeded': len(ok),
        'errors': errors,
        'median_ratio': round(statistics.median(ratios), 4),
        'median_ratio_lv110': round(statistics.median(ratios_110), 4) if ratios_110 else None,
        'iqr': iqr,
        'range': [round(ratios[0], 4), round(ratios[-1], 4)],
        'within_080_125': within,
        'within_080_125_pct': round(100.0 * within / len(ok), 1),
        'spearman_rho': rho,
    }


def _row_slices(row: dict) -> set[str]:
    return {part.strip() for part in str(row.get('slice', '')).split(',') if part.strip()}


def _row_is_clean(row: dict) -> bool:
    return not bool(row.get('red', False)) and not bool(row.get('overlevel', False))


def summarize(rows: Sequence[dict]) -> dict:
    """Summarize benchmark results across cohorts, kit coverage, archetypes, and carries."""
    clean = [r for r in rows if _row_is_clean(r)]
    c0_all = [r for r in rows if 'c0' in _row_slices(r)]
    c0_clean = [r for r in clean if 'c0' in _row_slices(r)]
    best_c2 = [r for r in rows if 'best_c2' in _row_slices(r)]
    best_all = [r for r in rows if 'best_all' in _row_slices(r)]
    red_or_ol = [r for r in rows if not _row_is_clean(r)]

    cohorts = {
        'all': _cohort_stats(rows),
        'clean_lv90_green': _cohort_stats(clean),
        'c0': _cohort_stats(c0_all),
        'c0_clean_green': _cohort_stats(c0_clean),
        'best_c2': _cohort_stats(best_c2),
        'best_all': _cohort_stats(best_all),
        'red_or_overlevel': _cohort_stats(red_or_ol),
    }

    by_coverage = {}
    for cov in ('hand_only', 'mixed', 'scripted_only'):
        sub_all = [r for r in rows if r.get('coverage') == cov]
        sub_clean = [r for r in clean if r.get('coverage') == cov]
        if sub_all:
            by_coverage[cov] = {
                'all': _cohort_stats(sub_all),
                'clean_lv90_green': _cohort_stats(sub_clean),
            }

    arch_groups: dict[str, list[dict]] = {}
    for row in rows:
        arch = row.get('archetype') or 'Unknown'
        arch_groups.setdefault(arch, []).append(row)
    by_archetype = {}
    for arch, group in sorted(arch_groups.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        by_archetype[arch] = {
            'all': _cohort_stats(group),
            'clean_lv90_green': _cohort_stats([r for r in group if _row_is_clean(r)]),
        }

    carry_groups: dict[str, list[dict]] = {}
    for row in rows:
        carry = row.get('slot1') or 'Unknown'
        carry_groups.setdefault(carry, []).append(row)
    by_carry = {}
    for carry, group in sorted(carry_groups.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        by_carry[carry] = {
            'all': _cohort_stats(group),
            'clean_lv90_green': _cohort_stats([r for r in group if _row_is_clean(r)]),
        }

    return {
        'cohorts': cohorts,
        'by_coverage': by_coverage,
        'by_archetype': by_archetype,
        'by_carry': by_carry,
    }


def diff_results(
    current_rows: Sequence[dict],
    baseline_rows: Sequence[dict],
    *,
    top: int = 15,
    min_change_pct: float = 0.005,
) -> dict:
    """Compare a current benchmark run against a saved baseline comparison by run ID."""
    cur_map = {r['id']: r for r in current_rows}
    base_map = {r['id']: r for r in baseline_rows}
    shared_ids = [r['id'] for r in current_rows if r['id'] in base_map]

    shared_cur = [cur_map[i] for i in shared_ids]
    shared_base = [base_map[i] for i in shared_ids]

    unblocked = []
    newly_failed = []
    changes = []

    for rid in shared_ids:
        before = base_map[rid]
        after = cur_map[rid]
        b_ok = not before.get('error') and (before.get('model_dps') or 0) > 0
        a_ok = not after.get('error') and (after.get('model_dps') or 0) > 0
        if not b_ok and a_ok:
            unblocked.append({
                'id': rid,
                'slot1': after.get('slot1'),
                'real_dps': after.get('real_dps'),
                'after_dps': after.get('model_dps'),
                'after_ratio': after.get('real_over_model'),
                'team_label': after.get('team_label'),
            })
        elif b_ok and not a_ok:
            newly_failed.append({
                'id': rid,
                'slot1': after.get('slot1'),
                'before_dps': before.get('model_dps'),
                'error': (after.get('error') or 'zero DPS').splitlines()[0],
                'team_label': after.get('team_label'),
            })
        elif b_ok and a_ok:
            b_dps = float(before['model_dps'])
            a_dps = float(after['model_dps'])
            delta_pct = (a_dps - b_dps) / b_dps
            changes.append({
                'id': rid,
                'slice': after.get('slice', ''),
                'slot1': after.get('slot1'),
                'archetype': after.get('archetype'),
                'real_dps': after.get('real_dps'),
                'before_dps': round(b_dps, 1),
                'after_dps': round(a_dps, 1),
                'before_ratio': before.get('real_over_model'),
                'after_ratio': after.get('real_over_model'),
                'delta_pct': round(delta_pct, 4),
                'team_label': after.get('team_label'),
            })

    gains = sorted([c for c in changes if c['delta_pct'] >= min_change_pct], key=lambda c: -c['delta_pct'])[:top]
    drops = sorted([c for c in changes if c['delta_pct'] <= -min_change_pct], key=lambda c: c['delta_pct'])[:top]
    median_delta = round(statistics.median(c['delta_pct'] for c in changes), 4) if changes else 0.0

    return {
        'shared_runs': len(shared_ids),
        'only_in_current': len(cur_map) - len(shared_ids),
        'only_in_baseline': len(base_map) - len(shared_ids),
        'before_all': _cohort_stats(shared_base),
        'after_all': _cohort_stats(shared_cur),
        'before_clean': _cohort_stats([r for r in shared_base if _row_is_clean(r)]),
        'after_clean': _cohort_stats([r for r in shared_cur if _row_is_clean(r)]),
        'median_dps_change_pct': median_delta,
        'improved_count': sum(1 for c in changes if c['delta_pct'] >= min_change_pct),
        'regressed_count': sum(1 for c in changes if c['delta_pct'] <= -min_change_pct),
        'unblocked': unblocked,
        'newly_failed': newly_failed,
        'top_gains': gains,
        'top_drops': drops,
    }


def load_comparison(path: Path | str) -> list[dict]:
    """Load saved benchmark rows from a comparison.json file (list or {'rows': [...]})"""
    payload = json.loads(Path(path).read_text(encoding='utf-8'))
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict) and isinstance(payload.get('rows'), list):
        return payload['rows']
    raise ValueError(f'Unrecognized benchmark comparison format in {path}')


def write_results(rows: Sequence[dict], out_dir: Path | str) -> tuple[Path, Path]:
    """Atomically write comparison.json and comparison.csv into out_dir."""
    target = Path(out_dir)
    target.mkdir(parents=True, exist_ok=True)
    out_json = target / 'comparison.json'
    out_csv = target / 'comparison.csv'
    write_json_atomic(out_json, list(rows), indent=1)

    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=CSV_COLUMNS)
    writer.writeheader()
    for row in rows:
        ts_dps = row.get('teams_sim', {}).get('dps') if isinstance(row.get('teams_sim'), dict) else None
        sets = '/'.join(f'{g["name"]}:{g["set"]}' for g in row.get('gear', ()))
        writer.writerow({
            'id': row['id'],
            'slice': row.get('slice', ''),
            'slot1': row.get('slot1', ''),
            'carry_used': row.get('carry_used', ''),
            'slot1_matched': row.get('slot1_matched', ''),
            'archetype': row.get('archetype', ''),
            'coverage': row.get('coverage', ''),
            'cost': row.get('cost', ''),
            'red': row.get('red', ''),
            'overlevel': row.get('overlevel', ''),
            'max_level': row.get('max_level', ''),
            'real_dps': row.get('real_dps', ''),
            'model_dps': row.get('model_dps', ''),
            'model_dps_lv110': row.get('model_dps_lv110', ''),
            'real_over_model': row.get('real_over_model', ''),
            'real_over_model_lv110': row.get('real_over_model_lv110', ''),
            'talent_share': row.get('talent_share', ''),
            'teams_sim_dps': '' if ts_dps is None else ts_dps,
            'missed_bursts': row.get('missed_bursts', ''),
            'unreliable_fav': row.get('unreliable_fav', ''),
            'sets': sets,
            'team_label': row.get('team_label', ''),
            'error': '' if not row.get('error') else str(row['error']).splitlines()[0],
        })
    write_text_atomic(out_csv, buf.getvalue())
    return out_json, out_csv


def _extract_member_info(members: Sequence) -> tuple[list[str], dict[str, int] | None, dict[str, bool] | None]:
    names = []
    cons_map: dict[str, int] = {}
    sig_map: dict[str, bool] = {}
    has_cons = True
    has_sig = True
    for item in members:
        if isinstance(item, str):
            names.append(canonical_character(item))
            has_cons = False
            has_sig = False
        elif isinstance(item, Member):
            cn = canonical_character(item.name)
            names.append(cn)
            cons_map[cn] = int(item.cons)
            sig_map[cn] = bool(item.signature)
        elif isinstance(item, (list, tuple)) and len(item) >= 2:
            cn = canonical_character(str(item[0]))
            names.append(cn)
            cons_map[cn] = int(item[1])
            if len(item) >= 3:
                sig_map[cn] = bool(item[2])
            else:
                has_sig = False
        else:
            raise ValueError(f'Unsupported member entry: {item!r}')
    return names, (cons_map if has_cons else None), (sig_map if has_sig else None)


def _guess_primary_carry(names: Sequence[str]) -> str:
    from . import planner

    nset = set(names)
    for carry in planner.CARRY_PRIORITY:
        if carry in nset:
            return carry
    scripted = set(data.scripted_names())
    for name in names:
        if name in scripted and data.character(name)['script'].get('role') == 'carry':
            return name
    return names[0] if names else ''


def _format_match(run: dict, *, exact_cons: bool, model_dps: float | None) -> dict:
    slots_fmt = [
        f'{canonical_character(ch)} C{cons} ({wp} R{ref})'
        for ch, cons, wp, ref, _ in run['slots']
    ]
    real_dps = int(run['dps'])
    ratio = round(real_dps / float(model_dps), 3) if model_dps and model_dps > 0 else None
    return {
        'id': run['id'],
        'slice': run.get('slice', ''),
        'real_dps': real_dps,
        'real_over_model': ratio,
        'cost': run.get('cost'),
        'clean': is_clean_run(run),
        'red': bool(run.get('red', False)),
        'overlevel': bool(run.get('overlevel', False)),
        'exact_cons': exact_cons,
        'slot1': canonical_character(run['slots'][0][0]),
        'team_label': ' / '.join(slots_fmt),
    }


def load_clear_meta(path: Path | str | None = None) -> dict:
    """Load provenance metadata for the pinned stygian.moe Dire Clears snapshot."""
    target = Path(path) if path is not None else STYGIAN_CLEARS_META
    if not target.is_file():
        return {}
    return json.loads(target.read_text(encoding='utf-8'))


def load_clear_runs(
    path: Path | str | None = None,
    *,
    bosses: str | Iterable[str] | None = None,
    carries: str | Iterable[str] | None = None,
    families: str | Iterable[str] | None = None,
    ids: str | Iterable[str] | None = None,
    smoke: bool = False,
) -> list[dict]:
    """Load and optionally filter verified Dire clear groups from stygian_moe_clears.jsonl."""
    target = Path(path) if path is not None else STYGIAN_CLEARS_FILE
    raw_lines = target.read_text(encoding='utf-8').splitlines()
    groups = [json.loads(line) for line in raw_lines if line.strip()]

    if smoke:
        meta_path = target.with_name(f'{target.stem}.meta.json') if path is not None else STYGIAN_CLEARS_META
        meta = load_clear_meta(meta_path)
        smoke_ids = meta.get('smoke_ids', [])
        if smoke_ids:
            by_id = {g['id']: g for g in groups}
            groups = [by_id[gid] for gid in smoke_ids if gid in by_id]

    boss_filter = _as_set(bosses)
    carry_filter = _as_set(carries)
    family_filter = _as_set(families)
    id_filter = _as_set(ids)

    boss_keys = {norm_name(b) for b in boss_filter} if boss_filter else None
    carry_keys = {norm_name(canonical_character(c)) for c in carry_filter} if carry_filter else None
    family_keys = {norm_name(f) for f in family_filter} if family_filter else None
    id_prefixes = tuple(i.lower() for i in id_filter) if id_filter else None

    out = []
    for group in groups:
        if boss_keys is not None and norm_name(str(group['boss'])) not in boss_keys:
            continue
        carry = canonical_character(str(group.get('carry') or _guess_primary_carry([m[0] for m in group['members']])))
        if carry_keys is not None and norm_name(carry) not in carry_keys:
            continue
        if family_keys is not None and norm_name(str(group.get('family', ''))) not in family_keys:
            continue
        if id_prefixes is not None:
            gid = str(group['id']).lower()
            if not any(gid.startswith(prefix) for prefix in id_prefixes):
                continue
        out.append(group)
    return out


def _clear_team_label(members: Sequence) -> str:
    return ' / '.join(
        f"{canonical_character(m[0])} C{int(m[1])}{'R1' if bool(m[2]) else ''}"
        for m in members
    )


def evaluate_clear(group: dict) -> dict:
    """Simulate a Dire clear group in Generic mode and score it against its target Stygian boss."""
    from . import stygian

    t0 = time.time()
    boss = str(group['boss'])
    raw_members = sorted(
        [(canonical_character(str(m[0])), int(m[1]), bool(m[2])) for m in group['members']],
        key=lambda item: item[0],
    )
    members = [Member(n, c, s) for n, c, s in raw_members]
    carry = canonical_character(str(group.get('carry') or _guess_primary_carry([m.name for m in members])))
    family = str(group.get('family') or carry)
    team_label = _clear_team_label(raw_members)
    notes = []

    try:
        if boss not in stygian.BOSSES:
            raise ValueError(f'Unknown Stygian boss {boss!r}')
        sc = replace(BASELINE, account=False, free_beams=True, require_bursts=True)
        alloc = Allocation(tuple(raw_members))
        plans = candidate_plans(members, carry)

        results = []
        for tag, plan in plans:
            res = run_plan_fast(alloc, members, plan, sc, fixed_weapons=None)
            if res.dps == 0.0:
                sc_relaxed = replace(sc, min_fav_probability=0.0)
                res = run_plan_fast(alloc, members, plan, sc_relaxed, fixed_weapons=None)
                notes.append('relaxed min_fav_probability from 0.90 to 0.0 (zero feasible builds at 0.90)')
            results.append((tag, res))

        _, best = max(results, key=lambda pair: pair[1].dps)
        sc_eval = replace(sc, min_fav_probability=0.0) if notes else sc
        ctx = optimizer.FightContext(members, best.plan, sc_eval)
        ev = ctx.ev(best.gear)
        ev_strict = optimizer.FightContext(members, best.plan, sc).ev(best.gear)
        missed = len(ev_strict.counted_misses())
        unrel_fav = len(ev_strict.unreliable_favonius())

        boss_out = stygian.BOSSES[boss](ev, best.gear)
        model_s = None if boss_out['kill'] is None else round(float(boss_out['kill']), 2)
        hp_share = round(min(1.0, float(boss_out['damage']) / float(stygian.HP[boss])), 4)
        cleared = model_s is not None
        best_s = float(group['best_s'])
        median_s = float(group['median_s'])
        gear_summary = [
            {
                'name': n,
                'weapon': g.weapon,
                'set': g.artifact_set,
                'mains': [g.sands, g.goblet, g.circlet],
                'er': round(float(best.er_built[n]), 3),
            }
            for n, g in zip(ctx.names, best.gear)
        ]

        return {
            'id': group['id'],
            'boss': boss,
            'family': family,
            'carry': carry,
            'clears': int(group['clears']),
            'best_s': best_s,
            'median_s': median_s,
            'team_label': team_label,
            'model_dps': round(float(best.dps), 1),
            'model_s': model_s,
            'hp_share': hp_share,
            'cleared': cleared,
            'best_over_model': round(best_s / model_s, 4) if model_s and model_s > 0 else None,
            'median_over_model': round(median_s / model_s, 4) if model_s and model_s > 0 else None,
            'missed_bursts': missed,
            'unreliable_fav': unrel_fav,
            'order': list(best.plan.order),
            'gear': gear_summary,
            'notes': notes,
            'elapsed_s': round(time.time() - t0, 2),
            'error': None,
        }
    except Exception as exc:
        return {
            'id': group['id'],
            'boss': boss,
            'family': family,
            'carry': carry,
            'clears': int(group['clears']),
            'best_s': float(group['best_s']),
            'median_s': float(group['median_s']),
            'team_label': team_label,
            'model_dps': None,
            'model_s': None,
            'hp_share': None,
            'cleared': False,
            'best_over_model': None,
            'median_over_model': None,
            'elapsed_s': round(time.time() - t0, 2),
            'error': f'{type(exc).__name__}: {exc}\n{traceback.format_exc()[-400:]}',
        }


def _eval_clear_worker_job(group: dict) -> dict:
    return evaluate_clear(group)


def run_clears_benchmark(
    groups: Sequence[dict],
    *,
    workers: int = 8,
    progress_file: Path | str | None = None,
    resume: bool = False,
    on_result: Callable[[dict, int, int], None] | None = None,
) -> list[dict]:
    """Evaluate Dire clear groups sequentially or in parallel, preserving input order."""
    pfile = Path(progress_file) if progress_file is not None else None
    results_by_id: dict[str, dict] = {}
    if resume and pfile is not None and pfile.is_file():
        for line in pfile.read_text(encoding='utf-8').splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            if not row.get('error') and row.get('hp_share') is not None:
                results_by_id[row['id']] = row
        write_text_atomic(pfile, ''.join(json.dumps(r) + '\n' for r in results_by_id.values()))
    elif pfile is not None and pfile.is_file() and not resume:
        pfile.unlink()

    todo = [g for g in groups if g['id'] not in results_by_id]
    total = len(groups)
    done = len(results_by_id)

    if pfile is not None:
        pfile.parent.mkdir(parents=True, exist_ok=True)

    def _record(res: dict) -> None:
        nonlocal done
        results_by_id[res['id']] = res
        done += 1
        if pfile is not None:
            with pfile.open('a', encoding='utf-8') as fh:
                fh.write(json.dumps(res) + '\n')
        if on_result is not None:
            on_result(res, done, total)

    if workers <= 1 or len(todo) <= 1:
        for group in todo:
            _record(evaluate_clear(group))
    else:
        pool_workers = max(1, min(int(workers), len(todo)))
        with ProcessPoolExecutor(pool_workers, initializer=_worker_init) as pool:
            futures = [pool.submit(_eval_clear_worker_job, group) for group in todo]
            for fut in as_completed(futures):
                _record(fut.result())

    return [results_by_id[g['id']] for g in groups]


def _clear_group_stats(rows: Sequence[dict]) -> dict:
    total = len(rows)
    ok = [r for r in rows if not r.get('error') and r.get('hp_share') is not None]
    errors = total - len(ok)
    cleared = [r for r in ok if r.get('cleared') and r.get('best_over_model') is not None]
    failed = [r for r in ok if not r.get('cleared')]
    best_ratios = sorted(float(r['best_over_model']) for r in cleared)
    med_ratios = sorted(float(r['median_over_model']) for r in cleared if r.get('median_over_model') is not None)
    if len(best_ratios) >= 4:
        qs = statistics.quantiles(best_ratios, n=4)
        iqr = [round(qs[0], 4), round(qs[2], 4)]
    elif best_ratios:
        iqr = [round(best_ratios[0], 4), round(best_ratios[-1], 4)]
    else:
        iqr = None
    fail_shares = [float(r['hp_share']) for r in failed if r.get('hp_share') is not None]
    return {
        'total': total,
        'succeeded': len(ok),
        'errors': errors,
        'cleared': len(cleared),
        'model_failed': len(failed),
        'clear_rate_pct': round(100.0 * len(cleared) / len(ok), 1) if ok else 0.0,
        'median_best_over_model': round(statistics.median(best_ratios), 4) if best_ratios else None,
        'median_median_over_model': round(statistics.median(med_ratios), 4) if med_ratios else None,
        'iqr_best_over_model': iqr,
        'median_hp_share_when_failed': round(statistics.median(fail_shares), 4) if fail_shares else None,
    }


def summarize_clears(rows: Sequence[dict]) -> dict:
    """Summarize Dire clear benchmark results overall, by boss, and by team family."""
    by_boss_groups: dict[str, list[dict]] = {}
    by_family_groups: dict[str, list[dict]] = {}
    for row in rows:
        by_boss_groups.setdefault(row.get('boss') or 'Unknown', []).append(row)
        by_family_groups.setdefault(row.get('family') or 'Unknown', []).append(row)
    return {
        'overall': _clear_group_stats(rows),
        'by_boss': {
            boss: _clear_group_stats(group)
            for boss, group in sorted(by_boss_groups.items(), key=lambda kv: (-len(kv[1]), kv[0]))
        },
        'by_family': {
            fam: _clear_group_stats(group)
            for fam, group in sorted(by_family_groups.items(), key=lambda kv: (-len(kv[1]), kv[0]))
        },
    }


def diff_clears(
    current_rows: Sequence[dict],
    baseline_rows: Sequence[dict],
    *,
    top: int = 15,
    min_change_s: float = 1.0,
) -> dict:
    """Compare Dire clear benchmark results against a saved baseline comparison by group ID."""
    cur_map = {r['id']: r for r in current_rows}
    base_map = {r['id']: r for r in baseline_rows}
    shared_ids = [r['id'] for r in current_rows if r['id'] in base_map]
    shared_cur = [cur_map[i] for i in shared_ids]
    shared_base = [base_map[i] for i in shared_ids]

    newly_cleared = []
    newly_failed_clear = []
    deltas = []

    for gid in shared_ids:
        before = base_map[gid]
        after = cur_map[gid]
        b_ok = not before.get('error') and before.get('hp_share') is not None
        a_ok = not after.get('error') and after.get('hp_share') is not None
        if not (b_ok and a_ok):
            continue
        b_cl = bool(before.get('cleared'))
        a_cl = bool(after.get('cleared'))
        if not b_cl and a_cl:
            newly_cleared.append({
                'id': gid,
                'boss': after['boss'],
                'best_s': after['best_s'],
                'before_hp_share': before['hp_share'],
                'after_s': after['model_s'],
                'team_label': after['team_label'],
            })
        elif b_cl and not a_cl:
            newly_failed_clear.append({
                'id': gid,
                'boss': after['boss'],
                'best_s': after['best_s'],
                'before_s': before['model_s'],
                'after_hp_share': after['hp_share'],
                'team_label': after['team_label'],
            })
        elif b_cl and a_cl:
            delta_s = round(float(after['model_s']) - float(before['model_s']), 2)
            deltas.append({
                'id': gid,
                'boss': after['boss'],
                'best_s': after['best_s'],
                'before_s': before['model_s'],
                'after_s': after['model_s'],
                'delta_s': delta_s,
                'team_label': after['team_label'],
            })

    faster = sorted([d for d in deltas if d['delta_s'] <= -min_change_s], key=lambda d: d['delta_s'])[:top]
    slower = sorted([d for d in deltas if d['delta_s'] >= min_change_s], key=lambda d: -d['delta_s'])[:top]
    med_delta = round(statistics.median(d['delta_s'] for d in deltas), 2) if deltas else 0.0

    return {
        'shared_runs': len(shared_ids),
        'before_overall': _clear_group_stats(shared_base),
        'after_overall': _clear_group_stats(shared_cur),
        'median_time_delta_s': med_delta,
        'faster_count': sum(1 for d in deltas if d['delta_s'] <= -min_change_s),
        'slower_count': sum(1 for d in deltas if d['delta_s'] >= min_change_s),
        'newly_cleared': newly_cleared,
        'newly_failed_clear': newly_failed_clear,
        'top_faster': faster,
        'top_slower': slower,
    }


def write_clear_results(rows: Sequence[dict], out_dir: Path | str) -> tuple[Path, Path]:
    """Atomically write Dire clear benchmark comparison.json and comparison.csv into out_dir."""
    target = Path(out_dir)
    target.mkdir(parents=True, exist_ok=True)
    out_json = target / 'comparison.json'
    out_csv = target / 'comparison.csv'
    write_json_atomic(out_json, list(rows), indent=1)

    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=CLEAR_CSV_COLUMNS)
    writer.writeheader()
    for row in rows:
        sets = '/'.join(f'{g["name"]}:{g["set"]}' for g in row.get('gear', ()))
        writer.writerow({
            'id': row['id'],
            'boss': row.get('boss', ''),
            'family': row.get('family', ''),
            'carry': row.get('carry', ''),
            'clears': row.get('clears', ''),
            'best_s': row.get('best_s', ''),
            'median_s': row.get('median_s', ''),
            'model_dps': row.get('model_dps', ''),
            'model_s': '' if row.get('model_s') is None else row['model_s'],
            'hp_share': '' if row.get('hp_share') is None else row['hp_share'],
            'cleared': row.get('cleared', ''),
            'best_over_model': '' if row.get('best_over_model') is None else row['best_over_model'],
            'median_over_model': '' if row.get('median_over_model') is None else row['median_over_model'],
            'missed_bursts': row.get('missed_bursts', ''),
            'unreliable_fav': row.get('unreliable_fav', ''),
            'sets': sets,
            'team_label': row.get('team_label', ''),
            'error': '' if not row.get('error') else str(row['error']).splitlines()[0],
        })
    write_text_atomic(out_csv, buf.getvalue())
    return out_json, out_csv


def lookup_team(
    members: Sequence,
    *,
    model_dps: float | None = None,
    runs: Sequence[dict] | None = None,
    clears: Sequence[dict] | None = None,
    clean_only: bool = False,
    limit: int = 8,
) -> dict:
    """Look up display-only public stygian.moe reference runs for a 4-character team.

    Matches exact 4-character lineups across both the DPS Dummy snapshot and the Dire Clears
    snapshot (tagging constellation/signature matches and clean Lv.90 Green runs), plus clean
    same-carry peers and the archetype's pinned reference median. Never modifies model DPS
    or boss clear times.
    """
    names, cons_map, sig_map = _extract_member_info(members)
    name_set = set(names)
    carry = _guess_primary_carry(names)
    archetype = classify_archetype(names, carry)

    meta = load_dummy_meta()
    pool = list(runs) if runs is not None else load_dummy_runs()

    exact_matches = []
    carry_peers = []
    for run in pool:
        if clean_only and not is_clean_run(run):
            continue
        r_chars = run_characters(run)
        r_cons = {canonical_character(ch): int(c) for ch, c, *_ in run['slots']}
        if set(r_chars) == name_set:
            same_cons = cons_map is not None and all(r_cons.get(n) == cons_map[n] for n in name_set)
            exact_matches.append(_format_match(run, exact_cons=same_cons, model_dps=model_dps))
        elif is_clean_run(run) and r_chars[0] == carry:
            carry_peers.append(_format_match(run, exact_cons=False, model_dps=model_dps))

    exact_matches.sort(key=lambda m: (not m['exact_cons'], not m['clean'], -m['real_dps']))
    carry_peers.sort(key=lambda m: -m['real_dps'])

    if clears is not None:
        clear_pool = list(clears)
    elif STYGIAN_CLEARS_FILE.is_file():
        clear_pool = load_clear_runs()
    else:
        clear_pool = []

    dire_matches = []
    for group in clear_pool:
        g_members = [(canonical_character(m[0]), int(m[1]), bool(m[2])) for m in group['members']]
        if {m[0] for m in g_members} != name_set:
            continue
        g_cons = {n: c for n, c, _ in g_members}
        g_sigs = {n: s for n, _, s in g_members}
        same_cons = cons_map is not None and all(g_cons.get(n) == cons_map[n] for n in name_set)
        same_sig = sig_map is not None and all(g_sigs.get(n) == sig_map[n] for n in name_set)
        dire_matches.append({
            'id': group['id'],
            'boss': group['boss'],
            'clears': int(group['clears']),
            'best_s': float(group['best_s']),
            'median_s': float(group['median_s']),
            'exact_cons': same_cons,
            'exact_sig': same_sig,
            'team_label': _clear_team_label(g_members),
        })
    dire_matches.sort(key=lambda m: (not (m['exact_cons'] and m['exact_sig']), not m['exact_cons'], m['boss'], m['best_s']))

    clean_exact = [m for m in exact_matches if m['clean']]
    all_dps = [m['real_dps'] for m in exact_matches]
    clean_dps = [m['real_dps'] for m in clean_exact]
    clean_med = round(statistics.median(clean_dps), 1) if clean_dps else None
    all_med = round(statistics.median(all_dps), 1) if all_dps else None

    return {
        'snapshot': {
            'name': meta.get('name', 'stygian_moe_dummy'),
            'source': meta.get('source', 'https://www.stygian.moe/dps-dummy'),
            'retrieved': meta.get('retrieved', '2026-12-22'),
            'total_runs': len(pool),
        },
        'carry': carry,
        'archetype': archetype,
        'archetype_reference': calibration.stygian_dummy_reference(archetype),
        'model_dps': round(float(model_dps), 1) if model_dps is not None else None,
        'same_team_count': len(exact_matches),
        'clean_same_team_count': len(clean_exact),
        'exact_cons_count': sum(1 for m in exact_matches if m['exact_cons']),
        'clean_dps_range': [min(clean_dps), max(clean_dps)] if clean_dps else None,
        'clean_dps_median': clean_med,
        'clean_real_over_model': round(clean_med / float(model_dps), 3) if clean_med and model_dps else None,
        'all_dps_range': [min(all_dps), max(all_dps)] if all_dps else None,
        'all_dps_median': all_med,
        'all_real_over_model': round(all_med / float(model_dps), 3) if all_med and model_dps else None,
        'matches': exact_matches[:limit],
        'carry_peers': carry_peers[: min(limit, 5)],
        'dire_clear_count': len(dire_matches),
        'dire_clears': dire_matches[:limit],
        'note': 'Display-only public reference from pinned stygian.moe snapshots; not applied to model DPS or boss times.',
    }
