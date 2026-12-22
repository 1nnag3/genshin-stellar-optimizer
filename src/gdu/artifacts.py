"""Artifact sets, main stats and the substat roll budget."""
from __future__ import annotations

import math
from typing import Dict, List

import numpy as np

from . import passives
from .constants import ATTACK_TYPE, ELEMENT_NAMES, GROUP, NEUTRAL, SWIRL_REACTION, TALENT, VORTEX
from .data import artifacts as _artifacts, character
from .rotation import CRYO, ELEMENT, STELLAR, Timeline
from .weapons import _ca_mask, casts, stellar_times, window_mask, zero_effects

_ELEM_CODE = {name.lower(): code for code, name in ELEMENT_NAMES.items()}

ROLL_TYPES = ["atk_pct", "cr", "cd", "em", "er"]
SETS = list(_artifacts()["sets"].keys())


def roll_value(stat: str) -> float:
    tiers = _artifacts()["substat_rolls"]["tiers"][stat]
    return sum(tiers) / len(tiers)


def budget(name: str = "high") -> dict:
    b = dict(_artifacts()["roll_budgets"][name])
    b['total_per_type'] = b['max_per_type']
    b['max_per_type'] -= b['fixed_per_type']
    return b


def four_star_scales(set_key: str):
    """(main stat, fixed substat, liquid substat) multipliers for a 4-star set such as Instructor; (1, 1, 1) for 5-star sets."""
    s = _artifacts()["sets"].get(set_key) or {}
    if s.get("rarity", 5) == 3:
        raise ValueError(f"{s['name']} has no five-star or four-star pieces, so there are no theory stats for it")
    if s.get("rarity", 5) != 4:
        return 1., 1., 1.
    f = _artifacts()["four_star"]
    return f["main_scale"], f["sub_value_scale"], f["sub_value_scale"] * f["liquid_scale"]


def set_static(set_key: str) -> Dict[str, float]:
    return dict(_artifacts()["sets"][set_key]["piece2"])


def _proc_starts(times, cooldown):
    starts = []
    for time in sorted(times):
        if not starts or time - starts[-1] >= cooldown - 1e-9:
            starts.append(time)
    return starts


def _marechaussee_stacks(tl: Timeline, name: str, times: np.ndarray, duration: float, cap: int) -> np.ndarray:
    """Gain stacks on field and keep them until the shared timer runs out."""
    segments = [(start, end) for start, end, owner in tl.on_field if owner == name]
    hp_changes = getattr(tl, 'hp_changes', {}).get(name, [])
    changes = sorted(time for time in hp_changes if any(start <= time < end for start, end in segments))
    counts = []
    previous = -np.inf
    count = 0
    for time in changes:
        if time - previous >= duration:
            count = 0
        count = min(cap, count + 1)
        counts.append(count)
        previous = time
    stacks = np.zeros(len(times))
    active = window_mask(times, changes, duration)
    indices = np.searchsorted(changes, times[active], side='right') - 1
    stacks[active] = np.asarray(counts)[indices]
    return stacks


def _set_window(tl, name, key, p4, a):
    """Window for one live hit or the finalized damage arrays, including the triggering hit."""
    t = a['t']
    duration = p4['frozen_duration_s'] if key == 'BS' else p4['duration_s']
    if key == 'SP':
        starts = [e['t'] for e in tl.swirl_events if e['event'] == 'trigger' and e['owner'] == name]
    elif key == 'OC':
        starts = getattr(tl, 'nightsoul_consume', {}).get(name, ())
        if name in tl.scripted:
            # Nightsoul's Blessing uses points all the time.
            starts = [start + k for start, end in tl.nightsoul_windows.get(name, ()) for k in range(math.ceil(end - start))]
    elif key == 'BS':
        starts = getattr(tl, 'freeze_times', ())
    else:  # Rising Winds is triggered only by the wearer's own attacks.
        owner = tl.names.index(name)
        groups = (GROUP['na'], GROUP['skill'], GROUP['burst'])
        if np.isscalar(t):
            return any(r['owner'] == owner and r['group'] in groups and 0. <= t - r['t'] <= duration
                       for r in reversed(tl.rows))
        starts = t[(a['owner'] == owner) & np.isin(a['group'], groups)]
    if np.isscalar(t):
        return any(0. <= t - x <= duration for x in reversed(starts))
    return window_mask(t, starts, duration)


# Sets with conditional CRIT Rate, which changes how often Favonius procs.
CRIT_SETS = ('DDS', 'Starspark', 'SP', 'RW', 'MH', 'BS', 'OC', 'NotSU')


def set_crit_bonus(tl: Timeline, name: str, key: str, *, hit=None, normals=()):
    """Apply the same set conditions to a live Favonius hit and to damage after the fight."""
    if key not in CRIT_SETS:
        return 0.
    p4 = _artifacts()['sets'][key]['piece4']
    a = tl.arrays if hit is None else hit
    if key == 'DDS':
        return p4['cr_vs_affected'] * ((a['in_field'] == 1.) & (a['reaction'] == 0.))
    if key == 'Starspark' and ELEMENT[name] == CRYO:
        stellar = (STELLAR, SWIRL_REACTION, VORTEX)
        if hit is None:
            active = starspark_mask(tl, name, p4)
            is_stellar = np.isin(a['kind'], stellar)
        else:
            active = _starspark_active(tl, name, p4, normals, a['t'])
            is_stellar = a['kind'] in stellar
        if p4.get('on_field_only'):
            active &= a['onfield'] == 1.
        return (active & (a['element'] == CRYO)) * (p4['cryo_cr'] + p4['cryo_stellar_cr'] * is_stellar)
    if key == 'MH':
        stacks = _marechaussee_stacks(tl, name, np.atleast_1d(a['t']), p4['duration_s'], p4['max_stacks'])
        return p4['cr_per_stack'] * (stacks if hit is None else stacks[0])
    if key == 'BS':
        bonus = p4['cryo_cr'] * (a.get('cryo_aura', 0.) == 1.)
        if getattr(getattr(tl, 'scenario', None), 'freezeable', False):
            bonus += p4['frozen_cr'] * _set_window(tl, name, key, p4, a)
        return bonus
    if key == 'SP':
        return p4['cr_on_trigger'] * _set_window(tl, name, key, p4, a)
    if key == 'RW' and name in p4['witch_characters']:
        return p4['witch_cr'] * _set_window(tl, name, key, p4, a)
    if key == 'OC':
        return p4['cr'] * _set_window(tl, name, key, p4, a)
    if key == 'NotSU' and hit is not None:
        moonsigns = getattr(tl, 'moonsigns', 2 if getattr(tl, 'ascendant', False) else 0)
        if not moonsigns:
            return 0.
        lunar = [x for x, _, rxn in getattr(tl, 'mixed_reactions', ())
                 if rxn.startswith('lunar_') and any(s <= x < e for s, e, who in tl.on_field if who == name)]
        return .15 * min(2, moonsigns) if any(0. < a['t'] - x <= 4. for x in reversed(lunar)) else 0.
    return 0.


def set_effects(tl: Timeline, owner_idx: int, name: str, set_key: str, full_self=False, *,
                mixed_pairs=()) -> Dict[str, np.ndarray]:
    """Conditional wearer effects. Shared team buffs are handled in team_set_effects."""
    a = tl.arrays
    n = len(a["t"])
    out = zero_effects(n)
    t = a["t"]
    own = a["owner"] == owner_idx
    if full_self:
        own = np.ones(n, dtype=bool)
    # The data stores conditional two-piece bonuses beside the four-piece
    # effects. Apply each once on both mixed and complete sets.
    sets = _artifacts()['sets']
    if set_key == 'MH' or 'MH' in mixed_pairs:
        na_ca = (a['group'] == GROUP['na']) & (a.get('attack_type', 0.) != ATTACK_TYPE['plunge'])
        out['talent'][own & (a['kind'] == TALENT) & na_ca] += sets['MH']['piece4']['na_ca_bonus']
    if set_key == 'GT' or 'GT' in mixed_pairs:
        p4 = sets['GT']['piece4']
        skill = own & (a['kind'] == TALENT) & (a['group'] == GROUP['skill'])
        out['talent'][skill] += p4['skill_dmg_2pc']
        if set_key == 'GT':
            out['talent'][skill] += p4['skill_dmg_4pc']
            offfield = (a['active_owner'] != owner_idx) if 'active_owner' in a else (a.get('onfield', np.ones(n)) == 0.)
            out['talent'][skill & offfield] += p4['offfield_skill_dmg']
    if set_key == 'OC' or 'OC' in mixed_pairs:
        segs = getattr(tl, 'nightsoul_windows', {}).get(name, ())
        if segs:
            in_ns = np.zeros(n, dtype=bool)
            for s0, s1 in segs:
                in_ns |= (t >= s0) & (t < s1)
            onfield = (a['active_owner'] == owner_idx) if 'active_owner' in a else (a.get('onfield', np.zeros(n)) == 1.)
            out['common'][own & in_ns & onfield] += sets['OC']['piece4']['nightsoul_onfield_dmg']
    rules = passives.set_rules(set_key, mixed_pairs)
    if rules:
        for key, bonus in passives.rule_effects(tl, owner_idx, rules).items():
            out[key][own] += bonus[own]
    if not set_key:
        return out
    p4 = sets[set_key]['piece4']
    out['cr'] += own * set_crit_bonus(tl, name, set_key)
    if set_key == "DDS":
        out["sc_only_stellar"][own] += p4["sc_bonus"]
    elif set_key == "HotF":
        starts = stellar_times(tl, owner_idx) + tl.triggers.get(name, [])
        out["atk"][own & window_mask(t, starts, p4["self_duration_s"])] += p4["self_atk_pct"]
    elif set_key == "TF":
        out["sc_only_stellar"][own] += p4["sc_bonus"]
    elif set_key == "GD":
        same = sum(1 for x in tl.names if x != name and ELEMENT[x] == ELEMENT[name])
        other = len(tl.names) - 1 - same
        reactions = tl.triggers.get(name, []) + tl.other_triggers.get(name, [])
        starts = _proc_starts(reactions, p4["trigger_icd_s"])
        # The triggering hit and its immediate reactions share a timestamp and miss the new buff.
        mask = own & window_mask(t, starts, p4["duration_s"]) & ~np.isin(t, starts)
        out["atk"][mask] += p4["atk_per_same"] * same
        out["em"][mask] += p4["em_per_other"] * other
    elif set_key == 'SP':
        mask = own & _set_window(tl, name, set_key, p4, a)
        out['sw_only_stellar'][mask] += p4['swirl_bonus']
    elif set_key == 'VV':
        out['sw_only_stellar'][own] += .20
    elif set_key == 'RW':
        mask = own & _set_window(tl, name, set_key, p4, a)
        out['atk'][mask] += p4['atk_pct']
    elif set_key == 'ES':
        out['talent'][own & (a['kind'] == TALENT) & np.isin(a['group'], (GROUP['skill'], GROUP['burst']))] += p4['skill_burst_dmg']
    elif set_key == 'WT':
        if character(name)['weapon_type'] in p4['weapon_types']:
            ca = (a['group'] == GROUP['na']) & ((a.get('attack_type', 0.) == ATTACK_TYPE['charged']) | _ca_mask(tl.labels))
            out['talent'][own & (a['kind'] == TALENT) & ca] += p4['ca_dmg']
    return out


def starspark_normal(a, labels):
    """On-field Normal Attacks only. Sandrone's C6 clusters come from Charged Attacks."""
    charged = _ca_mask([labels])[0] if isinstance(labels, str) else _ca_mask(labels)
    return ((a['group'] == GROUP['na']) & (a['onfield'] == 1.)
            & (a.get('attack_type', 0.) == ATTACK_TYPE['normal'])
            & ~charged & (labels != 'Sandrone: C6 cluster'))


def starspark_mask(tl: Timeline, name: str, p4: dict) -> np.ndarray:
    """Starspark uptime. Sparks come from skill and burst casts and drain only while on field."""
    t = tl.arrays["t"]
    normals = []
    if p4.get("spark_on_normal_attack"):
        own = tl.arrays['owner'] == tl.names.index(name)
        normals = t[own & starspark_normal(tl.arrays, tl.labels)].tolist()
    return _starspark_active(tl, name, p4, normals, t)


def _starspark_active(tl, name, p4, normals, t):
    gains = casts(tl, name, "skill", "burst", "coda", "triumph", "doom", "entry")
    if p4.get("spark_on_normal_attack"):
        gains.extend(normals)
    # A live turn has an open-ended on-field segment. Only drain up to the hit in progress.
    until = t if np.isscalar(t) else np.max(t, initial=0.)
    segments = sorted((a, b) for a, b, who in tl.on_field if who == name)
    events = [(g, "gain") for g in gains]
    drain = p4["lose_per_s_on_field"]
    for a, b in segments:
        x = a + drain
        while x < b and x <= until:
            events.append((x, "drain"))
            x += drain
    events.sort()
    sparks = 0
    times, states = [-1e9], [False]
    for time, kind in events:
        sparks = min(sparks + 1, p4["max_sparks"]) if kind == "gain" else max(sparks - 1, 0)
        times.append(time)
        states.append(sparks > 0)
    idx = np.searchsorted(np.array(times), t, side="right") - 1
    return np.array(states)[idx]


def team_set_effects(tl: Timeline, gear) -> Dict[str, np.ndarray]:
    """Shared buffs that do not stack with a second copy of the same set."""
    a = tl.arrays
    n = len(a["t"])
    t = a["t"]
    out = zero_effects(n)
    sets = _artifacts()["sets"]
    furnace = np.zeros(n, dtype=bool)
    millelith = np.zeros(n, dtype=bool)
    noblesse = np.zeros(n, dtype=bool)
    instructor = np.zeros(n, dtype=bool)
    sojourn = np.zeros(n, dtype=bool)
    for i, name in enumerate(tl.names):
        key = gear[i].artifact_set
        if key == "HotF":
            starts = stellar_times(tl, i) + tl.triggers.get(name, [])
            furnace |= window_mask(t, starts, sets["HotF"]["piece4"]["self_duration_s"])
        elif key == "ToM":
            p4 = sets["ToM"]["piece4"]
            hits = t[(a["owner"] == i) & (a["group"] == GROUP['skill'])]
            starts = _proc_starts(hits, p4["trigger_icd_s"])
            millelith |= window_mask(t, starts, p4["duration_s"])
        elif key == "NO":
            noblesse |= window_mask(t, casts(tl, name, "burst"), sets["NO"]["piece4"]["duration_s"])
        elif key == "INS":
            # 4pc Instructor only triggers when the holder triggers an elemental reaction while on field (not direct Stellar hits).
            on_segs = [(a0, b0) for a0, b0, who in tl.on_field if who == name]
            reactions = tl.triggers.get(name, []) + getattr(tl, "other_triggers", {}).get(name, [])
            starts = [x for x in reactions if any(a0 <= x < b0 for a0, b0 in on_segs)]
            instructor |= window_mask(t, starts, sets["INS"]["piece4"]["duration_s"])
        elif key == "ES":
            # 4pc Empyrean Sojourn: Skill/Burst hits (including off-field) buff nearby Enlightened allies for 10s (non-stacking).
            hits = t[(a["owner"] == i) & np.isin(a["group"], (GROUP['skill'], GROUP['burst']))]
            sojourn |= window_mask(t, hits, sets["ES"]["piece4"]["duration_s"])
    out["stellar"][furnace] += sets["HotF"]["piece4"]["team_stellar_bonus"]
    out["atk"][millelith] += sets["ToM"]["piece4"]["team_atk_pct"]
    out["atk"][noblesse] += sets["NO"]["piece4"]["team_atk_pct"]
    if "INS" in sets:
        out["em"][instructor] += sets["INS"]["piece4"]["team_em"]
    if "ES" in sets:
        elem_mask = (a["element"] != NEUTRAL) if "element" in a else np.ones(n, dtype=bool)
        out["es_enlightened"] = sets["ES"]["piece4"]["enlightened_elemental_dmg"] * (sojourn & elem_mask)
    if "Scroll" in sets and "element" in a:
        p4 = sets["Scroll"]["piece4"]
        scroll_holders = {name for i, name in enumerate(tl.names) if gear[i].artifact_set == "Scroll"}
        scroll_dmg = np.zeros(n)
        if scroll_holders:
            rxns = getattr(tl, "scroll_reactions", ())
            by_elem_base: Dict[int, List[float]] = {}
            by_elem_ns: Dict[int, List[float]] = {}
            for rt, r_owner, e1, e2, in_ns in rxns:
                if r_owner not in scroll_holders:
                    continue
                for ename in (e1, e2):
                    code = _ELEM_CODE.get(ename)
                    if code is None or code == NEUTRAL:
                        continue
                    by_elem_base.setdefault(code, []).append(rt)
                    if in_ns:
                        by_elem_ns.setdefault(code, []).append(rt)
            for code in set(by_elem_base) | set(by_elem_ns):
                emask = a["element"] == code
                if not np.any(emask):
                    continue
                b = np.zeros(n)
                if code in by_elem_base:
                    b += p4["team_dmg"] * window_mask(t, by_elem_base[code], p4["duration_s"])
                if code in by_elem_ns:
                    b += p4["nightsoul_extra_dmg"] * window_mask(t, by_elem_ns[code], p4["nightsoul_duration_s"])
                scroll_dmg = np.where(emask, np.maximum(scroll_dmg, b), scroll_dmg)
        out["scroll_dmg"] = scroll_dmg
    return out
