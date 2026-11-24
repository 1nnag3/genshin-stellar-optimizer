"""Team-wide gear optimizer over a GOOD inventory (Account mode): real artifacts, owned weapons and the rotation.

The theorycrafted optimizer (gdu.optimizer) works with a standard substat budget. This one picks actual pieces from your
Genshin Optimizer export, so results reflect your artifacts.

How it searches (coordinate ascent, judged by team DPS):
1. Start from what each character has equipped (or nothing).
2. For one character at a time: estimate how much each stat of that character is worth to the team's DPS (finite
   differences on the real simulation, so Energy Recharge is valued through the simulated Energy, not a rule of thumb).
3. From those weights, build candidates: for every 4-piece set the model knows, the best four pieces of that set plus the
   best off-piece, and the best piece per slot with no 4-piece set. Score each candidate exactly (4-piece effects and
   Energy included) and keep the best.
4. Try every owned weapon the character can hold (within copies owned).
5. After a pass over the team, re-tune the rotation for the new gear. Repeat until nothing improves.

Limits: a piece can only be worn by one character; two-piece bonuses of sets the model doesn't know are not counted;
character and weapon levels are taken as 90.
"""
from __future__ import annotations

import copy
from collections import Counter
from dataclasses import dataclass

from .constants import ELEMENT, ELEMENT_NAMES
from .data import artifacts
from .equipped import SET_KEYS, STAT_KEYS, artifact_stats, norm
from .evaluate import Gear
from .optimizer import SETS_BY_ELEMENT, FightContext, rotation_trials, weapon_room
from .owned import GOOD_KEY
from .weapons import account_weapons

SLOTS = ('flower', 'plume', 'sands', 'goblet', 'circlet')
# Finite-difference steps per stat (a little more than one average roll).
STEPS = {'atk_pct': .05, 'flat': 40., 'cr': .033, 'cd': .066, 'em': 20., 'er': .055, 'hp_pct': .05, 'hp_flat': 300.,
         'def_pct': .062, 'def_flat': 23., 'healing': .1}


@dataclass(frozen=True)
class Piece:
    id: str
    slot: str
    set_good: str
    set_key: str | None   # the model's set key, None for sets the model doesn't know
    main: str
    stats: tuple
    location: str
    level: int


def inventory(export, min_rarity=5):
    """Every usable artifact in a GOOD export as Pieces (5-star by default)."""
    out = []
    for i, p in enumerate(export.get('artifacts', [])):
        if int(p.get('rarity', 0)) < min_rarity or p.get('slotKey') not in SLOTS:
            continue
        try:
            stats = artifact_stats(p)
        except (ValueError, KeyError):
            continue
        out.append(Piece(str(p.get('id', f'artifact_{i}')), p['slotKey'], p.get('setKey', ''), SET_KEYS.get(norm(p.get('setKey', ''))),
                         STAT_KEYS[p['mainStatKey']], tuple(sorted(stats.items())), p.get('location', '') or '', int(p.get('level', 0))))
    return out


def location_key(name):
    return norm(GOOD_KEY.get(name, name))


def gear_for(weapon, pieces):
    """A Gear with exact stats for these pieces (two-piece bonuses of known sets included)."""
    stats = Counter()
    for p in pieces:
        stats.update(dict(p.stats))
    sets = Counter(p.set_key for p in pieces if p.set_key)
    full = ''
    for key, count in sets.items():
        if count >= 2:
            stats.update(artifacts()['sets'][key].get('piece2', {}))
        if count >= 4:
            full = key
    by_slot = {p.slot: p for p in pieces}
    main = {s: (by_slot[s].main if s in by_slot else 'atk_pct') for s in ('sands', 'goblet', 'circlet')}
    return Gear(weapon, full, main['sands'], main['goblet'], main['circlet'], artifact_stats=dict(stats))


def _dps(members, plan, scenario, gear):
    return FightContext(members, plan, scenario).dps(gear)


def stat_weights(members, plan, scenario, gear, i, base):
    """Team DPS per unit of each stat on character i (finite differences on the full simulation)."""
    element = ELEMENT_NAMES[ELEMENT[members[i].name]].lower()
    steps = dict(STEPS, **{element: .058})
    out = {}
    for key, step in steps.items():
        trial = copy.deepcopy(gear)
        stats = dict(trial[i].artifact_stats or {})
        stats[key] = stats.get(key, 0.) + step
        trial[i].artifact_stats = stats
        out[key] = (_dps(members, plan, scenario, trial) - base) / step
    return out


def _score(piece, w):
    return sum(w.get(k, 0.) * v for k, v in piece.stats)


def candidates(pool, w, top_sets=6, sets=None):
    """Candidate five-piece loadouts: best four of each allowed set plus the best off-piece, and best-per-slot.

    sets: the 4-piece sets this character may use (the same per-element lists the theorycrafted optimizer uses)."""
    by_slot = {s: sorted((p for p in pool if p.slot == s), key=lambda p: -_score(p, w)) for s in SLOTS}
    if any(not by_slot[s] for s in SLOTS):
        return []
    # Best piece per slot, but never four pieces of a set this character may not use as a 4-piece.
    rainbow, counts = [], Counter()
    for slot in SLOTS:
        pick = next((p for p in by_slot[slot] if not (p.set_key and sets is not None and p.set_key not in sets
                                                       and counts[p.set_key] >= 3)), by_slot[slot][0])
        rainbow.append(pick)
        counts[pick.set_key] += 1
    out = [rainbow]
    per_set = []
    for key in {p.set_key for p in pool if p.set_key and (sets is None or p.set_key in sets)}:
        best_of_set = {s: next((p for p in by_slot[s] if p.set_key == key), None) for s in SLOTS}
        options = []
        for off in SLOTS:
            if any(best_of_set[s] is None for s in SLOTS if s != off):
                continue
            pieces = [best_of_set[s] if s != off else by_slot[s][0] for s in SLOTS]
            options.append((sum(_score(p, w) for p in pieces), pieces))
        if options:
            per_set.append(max(options, key=lambda x: x[0]))
    per_set.sort(key=lambda x: -x[0])
    out += [pieces for _, pieces in per_set[:top_sets]]
    return out


def optimise(members, plan, scenario, export, weapons=None, passes=3, allow_others=True, progress=None):
    """Best gear from the inventory for this team, plus weapons and rotation. Returns a result dict.

    members: gdu.rotation.Member list (sorted by name as the engine expects); plan: the starting rotation;
    weapons: starting weapon per member (defaults to each member's first owned option); allow_others: pieces worn by
    characters outside the team may be taken."""
    pool = inventory(export)
    team_locs = {location_key(m.name) for m in members} | ({'traveler'} if any(m.name == 'CMC' for m in members) else set())
    if not allow_others:
        pool = [p for p in pool if not p.location or norm(p.location) in team_locs]
    worn = {}
    for i, m in enumerate(members):
        locs = {location_key(m.name)} | ({'traveler'} if m.name == 'CMC' else set())
        worn[i] = [p for p in pool if norm(p.location) in locs]
    if weapons is None:
        weapons = []
        for m in members:
            options = account_weapons(m.name, m.signature, scenario)
            weapons.append(options[0])
    gear = [gear_for(weapons[i], worn[i]) for i in range(len(members))]
    start = _dps(members, plan, scenario, gear)
    best = start
    assigned = dict(worn)
    evaluations = 0
    for step in range(passes):
        improved = False
        shares = FightContext(members, plan, scenario).ev(gear).character_damage(gear).sum(axis=1)
        for i in sorted(range(len(members)), key=lambda j: -shares[j]):
            used = {p.id for j, ps in assigned.items() if j != i for p in ps}
            free = [p for p in pool if p.id not in used]
            w = stat_weights(members, plan, scenario, gear, i, best)
            evaluations += len(w)
            allowed = SETS_BY_ELEMENT[ELEMENT[members[i].name]] + (['RW'] if scenario.account else [])
            for pieces in candidates(free, w, sets=allowed):
                trial = list(gear)
                trial[i] = gear_for(gear[i].weapon, pieces)
                d = _dps(members, plan, scenario, trial)
                evaluations += 1
                if d > best * 1.0001:
                    best, gear, assigned[i], improved = d, trial, pieces, True
            for weapon in account_weapons(members[i].name, members[i].signature, scenario):
                if weapon == gear[i].weapon or not weapon_room(weapon, gear, i, scenario):
                    continue
                trial = list(gear)
                trial[i] = copy.deepcopy(gear[i])
                trial[i].weapon = weapon
                d = _dps(members, plan, scenario, trial)
                evaluations += 1
                if d > best * 1.0001:
                    best, gear, improved = d, trial, True
            if progress:
                progress(step, i, best)
        for p in rotation_trials(members, plan, openings=True, free_beams=scenario.free_beams):
            d = _dps(members, p, scenario, gear)
            evaluations += 1
            if d > best * 1.0001:
                best, plan, improved = d, p, True
        if not improved:
            break
    moves = []
    for i, m in enumerate(members):
        home = {location_key(m.name)} | ({'traveler'} if m.name == 'CMC' else set())
        for p in sorted(assigned[i], key=lambda p: SLOTS.index(p.slot)):
            moves.append(dict(character=m.name, slot=p.slot, set=p.set_good, main=p.main, level=p.level, id=p.id,
                              from_=p.location or '(unequipped)', move=norm(p.location) not in home))
    return dict(start_dps=start, dps=best, gear=gear, plan=plan, pieces=moves, evaluations=evaluations)


def rotation_only(members, plan, scenario, gear):
    """Re-tune only the rotation for fixed gear (e.g. exactly what is equipped)."""
    best, best_plan = _dps(members, plan, scenario, gear), plan
    start = best
    for p in rotation_trials(members, plan, openings=True, free_beams=scenario.free_beams):
        d = _dps(members, p, scenario, gear)
        if d > best * 1.0001:
            best, best_plan = d, p
    return dict(start_dps=start, dps=best, plan=best_plan)
