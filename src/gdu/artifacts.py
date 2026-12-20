"""Artifact sets, main stats and the substat roll budget."""
from __future__ import annotations

from typing import Dict, List

import numpy as np

from .constants import ATTACK_TYPE, ELEMENT_NAMES, GROUP, NEUTRAL, TALENT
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


def set_effects(tl: Timeline, owner_idx: int, name: str, set_key: str, full_self=False) -> Dict[str, np.ndarray]:
    """Time-dependent 4-piece effects, excluding shared team buffs handled in team_set_effects."""
    a = tl.arrays
    n = len(a["t"])
    out = zero_effects(n)
    t = a["t"]
    own = a["owner"] == owner_idx
    if full_self:
        own = np.ones(n, dtype=bool)
    if not set_key:
        return out
    p4 = _artifacts()["sets"][set_key]["piece4"]
    if set_key == "DDS":
        out["sc_only_stellar"][own] += p4["sc_bonus"]
        out["cr"][own & (a["in_field"] == 1.0) & (a["reaction"] == 0.0)] += p4["cr_vs_affected"]
    elif set_key == "HotF":
        starts = stellar_times(tl, owner_idx) + tl.triggers.get(name, [])
        out["atk"][own & window_mask(t, starts, p4["self_duration_s"])] += p4["self_atk_pct"]
    elif set_key == "Starspark":
        if ELEMENT[name] == CRYO:
            mask = starspark_mask(tl, name, p4) & own
            # on_field_only (off by default since 2026-11-12): only hits dealt while the holder is the active character get the CRIT Rate.
            if p4.get("on_field_only"):
                mask &= a["onfield"] == 1.0
            cryo_hit = a['element'] == CRYO
            out["cr"][mask & cryo_hit] += p4["cryo_cr"]
            out["cr"][mask & cryo_hit & np.isin(a["kind"], [1, 2, 3])] += p4["cryo_stellar_cr"]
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
        starts = [event['t'] for event in tl.swirl_events if event['event'] == 'trigger' and event['owner'] == name]
        mask = own & window_mask(t, starts, p4['duration_s'])
        out['cr'][mask] += p4['cr_on_trigger']
        out['sw_only_stellar'][mask] += p4['swirl_bonus']
    elif set_key == 'VV':
        out['sw_only_stellar'][own] += .20
    elif set_key == 'MH':
        na_ca = (a['group'] == GROUP['na']) & (a.get('attack_type', 0.) != ATTACK_TYPE['plunge'])
        out['talent'][own & (a['kind'] == TALENT) & na_ca] += p4['na_ca_bonus']
        stacks = _marechaussee_stacks(tl, name, t, p4['duration_s'], p4['max_stacks'])
        out['cr'][own] += p4['cr_per_stack'] * stacks[own]
    elif set_key == 'RW':
        attacks = np.isin(a['group'], (GROUP['na'], GROUP['skill'], GROUP['burst']))
        hits = t[(a['owner'] == owner_idx) & attacks]
        mask = own & window_mask(t, hits, p4['duration_s'])
        out['atk'][mask] += p4['atk_pct']
        if name in p4['witch_characters']:
            out['cr'][mask] += p4['witch_cr']
    elif set_key == 'ES':
        out['talent'][own & (a['kind'] == TALENT) & np.isin(a['group'], (GROUP['skill'], GROUP['burst']))] += p4['skill_burst_dmg']
    elif set_key == 'WT':
        if character(name)['weapon_type'] in p4['weapon_types']:
            ca = (a['group'] == GROUP['na']) & ((a.get('attack_type', 0.) == ATTACK_TYPE['charged']) | _ca_mask(tl.labels))
            out['talent'][own & (a['kind'] == TALENT) & ca] += p4['ca_dmg']
    elif set_key == 'BS':
        if 'cryo_aura' in a:
            out['cr'][own & (a['cryo_aura'] == 1.0)] += p4['cryo_cr']
        sc = getattr(tl, 'scenario', None)
        if sc is not None and getattr(sc, 'freezeable', False):
            frozen = window_mask(t, getattr(tl, 'freeze_times', []), p4['frozen_duration_s'])
            out['cr'][own & frozen] += p4['frozen_cr']
    elif set_key == 'GT':
        skill = own & (a['kind'] == TALENT) & (a['group'] == GROUP['skill'])
        out['talent'][skill] += p4['skill_dmg_2pc'] + p4['skill_dmg_4pc']
        offfield = (a['active_owner'] != owner_idx) if 'active_owner' in a else (a.get('onfield', np.ones(n)) == 0.)
        out['talent'][skill & offfield] += p4['offfield_skill_dmg']
    elif set_key == 'OC':
        segs = getattr(tl, 'nightsoul_windows', {}).get(name, ())
        if segs:
            in_ns = np.zeros(n, dtype=bool)
            for s0, s1 in segs:
                in_ns |= (t >= s0) & (t < s1)
            onfield = (a['active_owner'] == owner_idx) if 'active_owner' in a else (a.get('onfield', np.zeros(n)) == 1.)
            out['common'][own & in_ns & onfield] += p4['nightsoul_onfield_dmg']
        consumes = getattr(tl, 'nightsoul_consume', {}).get(name, ())
        if consumes:
            out['cr'][own & window_mask(t, consumes, p4['duration_s'])] += p4['cr']
    return out


def starspark_mask(tl: Timeline, name: str, p4: dict) -> np.ndarray:
    """Starspark uptime. Sparks come from skill and burst casts and drain only while on field."""
    t = tl.arrays["t"]
    gains = sorted(casts(tl, name, "skill", "burst", "coda", "triumph", "doom", "entry"))
    if p4.get("spark_on_normal_attack"):
        # A Normal Attack also gives a Starspark (v7.2.51). Each of the holder's on-field Normal Attack hits counts, but not
        # Charged Attacks, which share the Normal Attack group in the timeline: the set text says "perform a Normal Attack"
        # (Gachabase v7.2.54). Sandrone's C6 clusters come from her Charged Attack beams, so they don't count either.
        idx = tl.names.index(name)
        a = tl.arrays
        normal = (a.get('attack_type', 0.) == ATTACK_TYPE['normal']) & ~_ca_mask(tl.labels)
        normal &= tl.labels != 'Sandrone: C6 cluster'
        gains = sorted(gains + t[(a['owner'] == idx) & (a['group'] == GROUP['na']) & (a['onfield'] == 1.) & normal].tolist())
    segments = sorted((a, b) for a, b, who in tl.on_field if who == name)
    events = [(g, "gain") for g in gains]
    drain = p4["lose_per_s_on_field"]
    for a, b in segments:
        x = a + drain
        while x < b:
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
