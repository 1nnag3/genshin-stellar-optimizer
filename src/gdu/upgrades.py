"""Artifact upgrade advisor: leveling priority, Sanctifying Elixir crafting, talent ROI, and stop-leveling policy.

Operates on in-memory team states and GOOD exports (read-only; writes no files). Replaces ad-hoc study scripts
(level_priority, elixir_priority, level_policy) with reusable library functions shared by the `gdu upgrades` CLI.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, replace
from functools import lru_cache
from itertools import combinations
import random
from typing import Sequence

from . import equipped as EQ, inventory as INV, owned
from .constants import ELEMENT, ELEMENT_NAMES
from .data import artifacts as _artifacts
from .optimizer import FightContext, standard_rotation
from .rotation import BASELINE, Member, Plan

# Substat pool weights in Genshin Impact (flower/plume/sands/goblet/circlet drop tables).
SUBSTAT_WEIGHTS = {
    'hp': 6,
    'atk': 6,
    'def': 6,
    'hp_': 4,
    'atk_': 4,
    'def_': 4,
    'enerRech_': 4,
    'eleMas': 4,
    'critRate_': 3,
    'critDMG_': 3,
}

# Mapping between GOOD substat keys and gdu.artifacts tier keys.
_GOOD_TO_TIER = {
    'hp': 'hp_flat',
    'atk': 'atk_flat',
    'def': 'def_flat',
    'hp_': 'hp_pct',
    'atk_': 'atk_pct',
    'def_': 'def_pct',
    'eleMas': 'em',
    'enerRech_': 'er',
    'critRate_': 'cr',
    'critDMG_': 'cd',
}

# Cumulative Artifact EXP for a 5-star artifact at each 4-level breakpoint, and 80% fodder refund.
ARTIFACT_EXP = {0: 0, 4: 16_300, 8: 44_725, 12: 87_150, 16: 153_300, 20: 270_475}
BREAKPOINTS = (0, 4, 8, 12, 16, 20)
EXP_REFUND = 0.8
ROLL_TIERS_TENTHS = (7, 8, 9, 10)
AVG_ROLL_FRAC = 0.85
CV_PER_TENTH = 0.777  # 1/10 of a max CRIT roll (3.89 CR * 2 or 7.77 CD).

ELIXIR_MAINS = {
    'flower': ('hp',),
    'plume': ('atk',),
    'sands': ('atk_', 'eleMas', 'enerRech_', 'hp_'),
    'goblet': ('atk_', 'eleMas', 'hp_', 'ELEMENT'),
    'circlet': ('critRate_', 'critDMG_', 'atk_', 'eleMas', 'hp_'),
}
ELIXIR_SUBSTATS = ('critRate_', 'critDMG_', 'atk_', 'eleMas', 'enerRech_', 'hp_')


@lru_cache(maxsize=1)
def max_good_rolls() -> dict[str, float]:
    """Max single 5-star substat roll in GOOD units (percentages as 0-100, flat/EM as raw)."""
    tiers = _artifacts()['substat_rolls']['tiers']
    out = {}
    for good_key, tier_key in _GOOD_TO_TIER.items():
        val = max(tiers[tier_key])
        out[good_key] = val * 100.0 if good_key.endswith('_') else float(val)
    return out


def ensure_artifact_ids(export: dict) -> dict:
    """Return a shallow copy of export whose artifacts all carry unique string IDs."""
    arts = []
    seen = set()
    for i, piece in enumerate(export.get('artifacts', [])):
        raw_id = piece.get('id')
        pid = str(raw_id) if raw_id is not None and str(raw_id) != '' else f'artifact_{i}'
        if pid in seen:
            pid = f'{pid}_{i}'
        seen.add(pid)
        row = dict(piece)
        row['id'] = pid
        arts.append(row)
    return {**export, 'artifacts': arts}


def describe_piece(piece: dict) -> str:
    """Concise one-line description of a GOOD artifact dict."""
    subs = ', '.join(f"{s['key']} {s['value']:.1f}" for s in piece.get('substats', []) if s.get('key'))
    hidden = ', '.join(
        f"{s['key']} {s['value']:.1f}"
        for s in (piece.get('unactivatedSubstats') or [])
        if s.get('key')
    )
    extra = f' | hidden {hidden}' if hidden else ''
    loc = piece.get('location') or '(unequipped)'
    return f"{piece.get('setKey', '')} {piece.get('slotKey', '')} {piece.get('mainStatKey', '')} +{piece.get('level', 0)} [{subs}{extra}] on {loc}"


def project_piece(piece: dict, *, target_level: int = 20) -> dict:
    """Project a 5-star GOOD artifact to target_level at expected roll values (non-mutating)."""
    if target_level % 4 != 0 or not 0 <= target_level <= 20:
        raise ValueError('target_level must be a multiple of 4 between 0 and 20.')
    projected = copy.deepcopy(piece)
    level = int(projected.get('level', 0))
    if level >= target_level:
        return projected
    max_rolls = max_good_rolls()
    upgrades = target_level // 4 - level // 4
    lines = [dict(s) for s in projected.get('substats', []) if s.get('key')]
    if len(lines) < 4 and upgrades > 0:
        hidden = [dict(s) for s in (projected.get('unactivatedSubstats') or []) if s.get('key')]
        need = 4 - len(lines)
        if hidden:
            lines.extend(hidden[:need])
        else:
            # No hidden substat listed: add expected random 4th line distributed across eligible pool.
            main_key = projected.get('mainStatKey', '')
            used = {s['key'] for s in lines} | {main_key}
            pool = {k: w for k, w in SUBSTAT_WEIGHTS.items() if k not in used}
            total = sum(pool.values())
            for k, w in pool.items():
                lines.append({'key': k, 'value': (w / total) * AVG_ROLL_FRAC * max_rolls[k]})
        upgrades -= 1
    if upgrades > 0 and lines:
        # Four known lines each receive upgrades/4 expected rolls; synthetic pool entries stay weighted.
        known = [s for s in lines if s['key'] in max_rolls]
        if len(known) == 4:
            for s in known:
                s['value'] = float(s['value']) + (upgrades / 4.0) * AVG_ROLL_FRAC * max_rolls[s['key']]
        else:
            # First 3 lines are real; remaining synthetic entries collectively represent the 4th line.
            for s in known[:3]:
                s['value'] = float(s['value']) + (upgrades / 4.0) * AVG_ROLL_FRAC * max_rolls[s['key']]
            main_key = projected.get('mainStatKey', '')
            used = {s['key'] for s in known[:3]} | {main_key}
            pool = {k: w for k, w in SUBSTAT_WEIGHTS.items() if k not in used}
            total = sum(pool.values())
            for s in known[3:]:
                w = pool.get(s['key'], 0)
                s['value'] = float(s['value']) + (w / total) * (upgrades / 4.0) * AVG_ROLL_FRAC * max_rolls[s['key']]
    projected['substats'] = lines
    projected['unactivatedSubstats'] = []
    projected['level'] = target_level
    return projected


def elixir_piece(set_key: str, slot: str, main_stat: str, substat_pair: tuple[str, str], *, four_line_rate: float = 0.25) -> dict:
    """Expected +20 Sanctifying Elixir 5-star artifact dict for (set_key, slot, main_stat, substat_pair)."""
    if len(substat_pair) != 2 or substat_pair[0] == substat_pair[1]:
        raise ValueError('substat_pair must contain two distinct GOOD substat keys.')
    if main_stat in substat_pair:
        raise ValueError('Chosen Elixir substats cannot duplicate the main stat.')
    max_rolls = max_good_rolls()
    chosen_rolls = four_line_rate * 2.75 + (1.0 - four_line_rate) * 2.5
    random_rolls = four_line_rate * 1.75 + (1.0 - four_line_rate) * 1.5
    subs = [{'key': k, 'value': chosen_rolls * AVG_ROLL_FRAC * max_rolls[k]} for k in substat_pair]
    pool = {k: w for k, w in SUBSTAT_WEIGHTS.items() if k != main_stat and k not in substat_pair}
    total = sum(pool.values())
    subs.extend(
        {'key': k, 'value': 2.0 * (w / total) * random_rolls * AVG_ROLL_FRAC * max_rolls[k]}
        for k, w in pool.items()
    )
    return {
        'setKey': set_key,
        'slotKey': slot,
        'mainStatKey': main_stat,
        'rarity': 5,
        'level': 20,
        'substats': subs,
        'location': '',
        'desc': f'{set_key} {slot} {main_stat} ({substat_pair[0]} + {substat_pair[1]})',
    }


@dataclass
class TeamState:
    """One team's members, rotation, scenario, gear, and worn Pieces in sorted member order."""
    members: list[Member]
    plan: Plan
    scenario: object
    gear: list
    pieces: list[list[INV.Piece]]

    @property
    def names(self) -> list[str]:
        return [m.name for m in self.members]

    def context(self) -> FightContext:
        return FightContext(self.members, self.plan, self.scenario)


def team_states_from_fitted(teams: Sequence[tuple[Sequence[Member], Plan]], fitted_results: Sequence[dict],
                            scenario, export: dict) -> list[TeamState]:
    """Build TeamState objects directly from translation.optimise_from_theory / inventory outputs."""
    clean = ensure_artifact_ids(export)
    pool = {p.id: p for p in INV.inventory(clean)}
    states = []
    for (members, _), result in zip(teams, fitted_results):
        ordered = sorted(members, key=lambda m: m.name)
        worn = []
        for m in ordered:
            rows = [pool[p['id']] for p in result['pieces'] if p['character'] == m.name and p['id'] in pool]
            worn.append(rows)
        states.append(TeamState(ordered, result['plan'], scenario, list(result['gear']), worn))
    return states


def team_states_from_equipped(team_names: Sequence[Sequence[str]], export: dict, *,
                              scenario=None, standard: bool = True) -> list[TeamState]:
    """Build TeamState objects from currently equipped GOOD gear without running an artifact search."""
    from .data import weapons as weapon_table

    clean = ensure_artifact_ids(export)
    EQ.validate_good(clean)
    pool = INV.inventory(clean)
    table = weapon_table()
    weapon_names = {EQ.norm(w['name']): w['name'] for w in table['alternatives']}
    weapon_names.update({EQ.norm(w): w for w in table['signature_weapons']})
    roster = owned.characters()
    sc = scenario if scenario is not None else replace(BASELINE, account=True, free_beams=True)

    states = []
    for names in team_names:
        loadouts = {n: EQ.loadout(clean, n) for n in names}
        ordered_names = sorted(names)
        members = []
        gear = []
        worn = []
        for n in ordered_names:
            row = loadouts[n]
            g = EQ.stellar_gear(row, weapon_names)
            cons, sig = roster.get(n, (row.constellation, False))
            members.append(Member(n, cons, sig))
            gear.append(g)
            homes = {INV.location_key(n)} | ({'traveler'} if n == 'CMC' else set())
            worn.append([p for p in pool if INV.norm(p.location) in homes])
        plan = standard_rotation(members, sc, gear) if standard else None
        if plan is None:
            from .planner import carry_start_plan
            from .rotation import default_plan
            plan = default_plan(members) if {'Sandrone', 'Vesna'} & set(ordered_names) else carry_start_plan(members)
        states.append(TeamState(members, plan, sc, gear, worn))
    return states


def _score_candidate(ctx: FightContext, gear: list, idx: int, worn_pieces: list[INV.Piece],
                     piece: INV.Piece, *, preserve_bursts: bool) -> float | None:
    replaced = [piece if q.slot == piece.slot else q for q in worn_pieces]
    if piece.slot not in {q.slot for q in worn_pieces}:
        replaced.append(piece)
    trial = list(gear)
    trial[idx] = INV.gear_for(gear[idx].weapon, replaced)
    ev = ctx.ev(trial)
    if preserve_bursts and ctx.scenario.require_bursts and ev.counted_misses():
        return None
    return float(ev.dps(trial))


def rank_leveling_candidates(states: Sequence[TeamState], export: dict, *, min_gain: float = 0.0005,
                             exclude_ids=None, top: int = 25, preserve_bursts: bool = True) -> list[dict]:
    """Rank unlevelled 5-star GOOD artifacts by expected team DPS gain at +20 across all teams."""
    clean = ensure_artifact_ids(export)
    used_ids = {p.id for s in states for row in s.pieces for p in row}
    if exclude_ids:
        used_ids |= {str(x) for x in exclude_ids}

    raw_by_id = {}
    projected_rows = []
    for piece in clean.get('artifacts', []):
        if int(piece.get('rarity', 0)) != 5 or int(piece.get('level', 0)) >= 20:
            continue
        pid = piece['id']
        if pid in used_ids:
            continue
        raw_by_id[pid] = piece
        projected_rows.append(project_piece(piece, target_level=20))

    if not projected_rows:
        return []
    candidates = INV.inventory({'artifacts': projected_rows})
    best_by_id: dict[str, dict] = {}
    for team_idx, state in enumerate(states):
        ctx = state.context()
        base = float(ctx.dps(state.gear))
        if base <= 0:
            continue
        for member_idx, name in enumerate(state.names):
            worn = state.pieces[member_idx]
            for cand in candidates:
                dps = _score_candidate(ctx, state.gear, member_idx, worn, cand, preserve_bursts=preserve_bursts)
                if dps is None or dps <= base * (1.0 + min_gain):
                    continue
                gain = dps / base - 1.0
                prev = best_by_id.get(cand.id)
                if prev is None or gain > prev['gain']:
                    best_by_id[cand.id] = {
                        'artifact_id': cand.id,
                        'team_index': team_idx,
                        'character': name,
                        'slot': cand.slot,
                        'gain': gain,
                        'base_dps': base,
                        'new_dps': dps,
                        'description': describe_piece(raw_by_id[cand.id]),
                    }
    ranked = sorted(best_by_id.values(), key=lambda row: -row['gain'])
    return ranked[:top] if top else ranked


def rank_talent_upgrades(states: Sequence[TeamState], *, target_level: int = 10) -> list[dict]:
    """Score the team DPS gain of raising each member's base talents to target_level/target_level/target_level."""
    current = owned.talents()
    out = []
    for team_idx, state in enumerate(states):
        base_dps = float(state.context().dps(state.gear))
        if base_dps <= 0:
            continue
        for name in state.names:
            now = current.get(name)
            with owned.override(talents={name: {'na': target_level, 'skill': target_level, 'burst': target_level}}):
                new_dps = float(state.context().dps(state.gear))
            gain = new_dps / base_dps - 1.0
            out.append({
                'team_index': team_idx,
                'character': name,
                'current_talents': now,
                'target_level': target_level,
                'gain': gain,
                'base_dps': base_dps,
                'new_dps': new_dps,
            })
    out.sort(key=lambda row: -row['gain'])
    return out


def rank_elixir_crafts(states: Sequence[TeamState], *, count: int = 1, four_line_rate: float = 0.25,
                       top_alternatives: int = 4, preserve_bursts: bool = True) -> dict:
    """Greedily pick the highest-impact Sanctifying Elixir crafts across one or more teams."""
    working = [
        TeamState(list(s.members), s.plan, s.scenario, list(s.gear), [list(row) for row in s.pieces])
        for s in states
    ]
    base = [float(s.context().dps(s.gear)) for s in working]
    start = list(base)
    rounds = []

    for rnd in range(count):
        trials = []
        for team_idx, state in enumerate(working):
            if base[team_idx] <= 0:
                continue
            ctx = state.context()
            for member_idx, name in enumerate(state.names):
                worn = state.pieces[member_idx]
                by_slot = {q.slot: q for q in worn}
                elem_goblet = f'{ELEMENT_NAMES[ELEMENT[name]].lower()}_dmg_'
                for slot, current_piece in by_slot.items():
                    if not current_piece.set_good:
                        continue
                    for main_opt in ELIXIR_MAINS[slot]:
                        main_key = elem_goblet if main_opt == 'ELEMENT' else main_opt
                        for pair in combinations(ELIXIR_SUBSTATS, 2):
                            if main_key in pair:
                                continue
                            raw_piece = elixir_piece(
                                current_piece.set_good,
                                slot,
                                main_key,
                                pair,
                                four_line_rate=four_line_rate,
                            )
                            cand = INV.inventory({'artifacts': [dict(raw_piece, id=f'elixir_{rnd}')]})[0]
                            dps = _score_candidate(
                                ctx,
                                state.gear,
                                member_idx,
                                worn,
                                cand,
                                preserve_bursts=preserve_bursts,
                            )
                            if dps is None:
                                continue
                            gain = dps / base[team_idx] - 1.0
                            trials.append((gain, team_idx, member_idx, name, slot, raw_piece, cand, dps, current_piece))
        if not trials:
            break
        trials.sort(key=lambda item: -item[0])
        gain, team_idx, member_idx, name, slot, raw_piece, cand, dps, replaced = trials[0]
        if gain <= 0:
            break
        alts = []
        seen_slots = {(team_idx, member_idx, slot)}
        for g_alt, t_alt, m_alt, n_alt, s_alt, raw_alt, _, dps_alt, _ in trials[1:]:
            key = (t_alt, m_alt, s_alt)
            if key in seen_slots or len(alts) >= top_alternatives:
                continue
            seen_slots.add(key)
            alts.append({
                'team_index': t_alt,
                'character': n_alt,
                'slot': s_alt,
                'set_key': raw_alt['setKey'],
                'main_stat': raw_alt['mainStatKey'],
                'substats': list(next(
                    (p for p in combinations(ELIXIR_SUBSTATS, 2) if f'({p[0]} + {p[1]})' in raw_alt['desc']),
                    (),
                )),
                'gain': g_alt,
                'new_dps': dps_alt,
                'description': raw_alt['desc'],
            })
        chosen_subs = list(next(
            (p for p in combinations(ELIXIR_SUBSTATS, 2) if f'({p[0]} + {p[1]})' in raw_piece['desc']),
            (),
        ))
        rounds.append({
            'round': rnd + 1,
            'team_index': team_idx,
            'character': name,
            'slot': slot,
            'set_key': raw_piece['setKey'],
            'main_stat': raw_piece['mainStatKey'],
            'substats': chosen_subs,
            'gain': gain,
            'base_dps': base[team_idx],
            'new_dps': dps,
            'replaces_id': replaced.id,
            'description': raw_piece['desc'],
            'alternatives': alts,
        })
        state = working[team_idx]
        state.pieces[member_idx] = [cand if q.slot == slot else q for q in state.pieces[member_idx]]
        state.gear[member_idx] = INV.gear_for(state.gear[member_idx].weapon, state.pieces[member_idx])
        base[team_idx] = dps

    return {'start_dps': start, 'end_dps': base, 'rounds': rounds}


def _step_cv(crit_lines: int) -> list[tuple[int, float]]:
    """Distribution of added CRIT tenths in one +4 upgrade on a piece with crit_lines CRIT substats."""
    out = [(0, (4 - crit_lines) / 4.0)] if crit_lines < 4 else []
    out.extend((tier, crit_lines / 4.0 / len(ROLL_TIERS_TENTHS)) for tier in ROLL_TIERS_TENTHS)
    return [(delta, prob) for delta, prob in out if prob > 0]


def optimal_level_policy(*, target_cv: float | None = None, stat_weights: dict[str, float] | None = None,
                         target_rolls: float | None = None, excluded_main: str = 'hp',
                         four_line_rate: float = 0.25, samples: int = 40_000, seed: int = 20261221) -> dict:
    """Dinkelbach-optimal Artifact EXP stop-leveling policy for a target CRIT Value or weighted roll count.

    Either supply `target_cv` (e.g. 35.0 CV = 2*CR + CD), or supply `stat_weights` (mapping engine stat keys like
    'cr', 'cd', 'em', 'er', 'atk_pct', 'hp_pct' to positive weights, e.g. from inventory.stat_weights) together with
    `target_rolls` (target number of max-roll equivalents of the highest-weighted stat).
    """
    if target_cv is None and (stat_weights is None or target_rolls is None):
        raise ValueError('Specify either target_cv, or both stat_weights and target_rolls.')

    rng = random.Random(seed)
    pool = {k: v for k, v in SUBSTAT_WEIGHTS.items() if k != excluded_main}

    if target_cv is not None:
        # Pure CRIT Value mode: exact integer tenths of a max CRIT roll.
        target_units = int(-(-target_cv // CV_PER_TENTH))
        fresh: dict[tuple[int, int, bool], int] = {}
        for _ in range(samples):
            keys = []
            for _ in range(4):
                left = {x: v for x, v in pool.items() if x not in keys}
                draw = rng.random() * sum(left.values())
                for kk, v in left.items():
                    draw -= v
                    if draw <= 0:
                        keys.append(kk)
                        break
            k = sum(1 for x in keys if x in ('critRate_', 'critDMG_'))
            u = sum(rng.choice(ROLL_TIERS_TENTHS) for x in keys if x in ('critRate_', 'critDMG_'))
            three = rng.random() >= four_line_rate
            key = (k, u, three)
            fresh[key] = fresh.get(key, 0) + 1
        dist = {key: count / samples for key, count in fresh.items()}

        def solve(lam):
            @lru_cache(maxsize=None)
            def value(level, u, k):
                if level == 20:
                    return lam - ARTIFACT_EXP[20] if u >= target_units else -(1.0 - EXP_REFUND) * ARTIFACT_EXP[20]
                stop = -(1.0 - EXP_REFUND) * ARTIFACT_EXP[level]
                nxt = BREAKPOINTS[BREAKPOINTS.index(level) + 1]
                go = sum(p * value(nxt, u + d, k) for d, p in _step_cv(k))
                return max(stop, go)

            def start_val(k, u, three):
                if three:
                    return value(4, u, k)
                return sum(p * value(4, u + d, k) for d, p in _step_cv(k))

            return value, start_val

        lo, hi = 1e4, 1e9
        for _ in range(60):
            mid = (lo + hi) / 2.0
            _, start_val = solve(mid)
            if sum(p * max(0.0, start_val(k, u, th)) for (k, u, th), p in dist.items()) > 0.0:
                hi = mid
            else:
                lo = mid
        value, start_val = solve(hi)
        thresholds = {}
        for level in (4, 8, 12, 16):
            nxt = BREAKPOINTS[BREAKPOINTS.index(level) + 1]
            stop = -(1.0 - EXP_REFUND) * ARTIFACT_EXP[level]
            thresholds[level] = {}
            for k in (1, 2):
                need = next(
                    (u for u in range(0, target_units + 1)
                     if sum(p * value(nxt, u + d, k) for d, p in _step_cv(k)) > stop + 1e-9),
                    None,
                )
                thresholds[level][k] = None if need is None else round(need * CV_PER_TENTH, 2)
        starts = sorted({(k, th) for (k, u, th) in dist if start_val(k, u, th) > 0.0})
        return {
            'mode': 'cv',
            'target_cv': float(target_cv),
            'exp_per_success': float(hi),
            'start_if': [{'crit_lines': k, 'starting_lines': 3 if th else 4} for k, th in starts],
            'keep_thresholds_cv': thresholds,
        }

    # Stat-weighted mode: normalize each GOOD substat's max-roll value relative to the best stat (in tenths of a roll).
    tiers = _artifacts()['substat_rolls']['tiers']
    max_engine = {k: max(v) for k, v in tiers.items()}
    stat_to_good = {
        'hp_flat': 'hp', 'flat': 'atk', 'def_flat': 'def',
        'hp_pct': 'hp_', 'atk_pct': 'atk_', 'def_pct': 'def_',
        'em': 'eleMas', 'er': 'enerRech_', 'cr': 'critRate_', 'cd': 'critDMG_',
    }
    raw_gain = {}
    for engine_key, w in stat_weights.items():
        if w <= 0 or engine_key not in stat_to_good:
            continue
        good_key = stat_to_good[engine_key]
        tier_key = _GOOD_TO_TIER[good_key]
        raw_gain[good_key] = float(w) * max_engine[tier_key]
    if not raw_gain:
        raise ValueError('stat_weights must contain at least one positive supported stat weight.')
    top_gain = max(raw_gain.values())
    # Quantize each stat's relative max-roll value into integer fifths (0..5) to keep DP state space compact and exact.
    scale = 5
    rel = {k: int(round(scale * v / top_gain)) for k, v in raw_gain.items()}
    target_units = int(-(-(target_rolls * 10 * scale) // 1))

    fresh_w: dict[tuple[tuple[int, ...], int, bool], int] = {}
    for _ in range(samples):
        keys = []
        for _ in range(4):
            left = {x: v for x, v in pool.items() if x not in keys}
            draw = rng.random() * sum(left.values())
            for kk, v in left.items():
                draw -= v
                if draw <= 0:
                    keys.append(kk)
                    break
        profile = tuple(sorted((rel.get(k, 0) for k in keys), reverse=True))
        if profile[0] == 0:
            continue
        u = sum(r * rng.choice(ROLL_TIERS_TENTHS) for r in profile)
        three = rng.random() >= four_line_rate
        key = (profile, u, three)
        fresh_w[key] = fresh_w.get(key, 0) + 1
    dist_w = {key: count / samples for key, count in fresh_w.items()}
    if not dist_w:
        raise ValueError('No fresh artifacts can gain score under the supplied stat_weights.')

    @lru_cache(maxsize=None)
    def step_profile(profile):
        agg: dict[int, float] = {}
        for r in profile:
            if r == 0:
                agg[0] = agg.get(0, 0.0) + 0.25
            else:
                for tier in ROLL_TIERS_TENTHS:
                    d = r * tier
                    agg[d] = agg.get(d, 0.0) + 0.25 / len(ROLL_TIERS_TENTHS)
        return tuple(agg.items())

    def solve_w(lam):
        @lru_cache(maxsize=None)
        def value(level, u, profile):
            if level == 20:
                return lam - ARTIFACT_EXP[20] if u >= target_units else -(1.0 - EXP_REFUND) * ARTIFACT_EXP[20]
            stop = -(1.0 - EXP_REFUND) * ARTIFACT_EXP[level]
            nxt = BREAKPOINTS[BREAKPOINTS.index(level) + 1]
            go = sum(p * value(nxt, u + d, profile) for d, p in step_profile(profile))
            return max(stop, go)

        def start_val(profile, u, three):
            if three:
                return value(4, u, profile)
            return sum(p * value(4, u + d, profile) for d, p in step_profile(profile))

        return value, start_val

    lo, hi = 1e4, 1e10
    for _ in range(60):
        mid = (lo + hi) / 2.0
        _, start_val = solve_w(mid)
        if sum(p * max(0.0, start_val(prof, u, th)) for (prof, u, th), p in dist_w.items()) > 0.0:
            hi = mid
        else:
            lo = mid
    return {
        'mode': 'weighted',
        'target_rolls': float(target_rolls),
        'exp_per_success': float(hi),
        'relative_roll_weights': {k: round(v / top_gain, 3) for k, v in sorted(raw_gain.items(), key=lambda item: -item[1])},
    }
