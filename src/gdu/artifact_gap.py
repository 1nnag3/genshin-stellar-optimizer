"""How far each character's real artifacts are from the theorycrafted optimum, with everything else held fixed.

Reads: a Stellar team (members, rotation plan, scenario) and its gear, where every character carries the exact stats of
the artifacts equipped in a GOOD snapshot (Gear.artifact_stats, see gdu.equipped). Writes nothing.

For each character i, one at a time:
- Held fixed: the four characters, their constellations and talents (the scenario), every weapon and refinement, the
  rotation plan, the fight, and the other three characters' real artifacts.
- Changed: only character i's artifacts. They are replaced by the best theorycrafted artifacts for that spot: the 4-piece
  set, the three main stats and the substat rolls, under the optimizer's standard KQM-style budget
  (gdu.artifacts.budget('high'): 2 fixed rolls of every substat plus 20 liquid rolls, at most 10 in one stat).
- The optimum is searched with the teammates on their real gear and character i on their real weapon, so it is the best
  standard-budget artifact set for that exact spot (a coordinate search over set, main stats and Energy Recharge rolls,
  with a greedy allocation of the remaining rolls; a local optimum, like the rest of the optimizer).

Theorycrafted artifacts are turned into exact stat totals (as_stats) before scoring, so both sides go through the same
damage rules as real gear: per-element DMG Bonus and the exact Stellar Swirl CRIT ranking. Energy is simulated for
every candidate, so Energy Recharge is valued through the real Burst timings, not a rule of thumb.
"""
from __future__ import annotations

import copy
from concurrent.futures import ProcessPoolExecutor, as_completed
from concurrent.futures.process import BrokenProcessPool
from dataclasses import replace

from .artifacts import budget
from .constants import ELEMENT, ELEMENT_NAMES
from .data import artifacts, character
from .evaluate import Gear, base_stats, roll_choices
from .optimizer import DEF_DAMAGE_KITS, HP_DAMAGE_KITS, FightContext, allowed_sets, initial_gear, normalize_gear
from .unified_pipeline import lower_priority

SANDS = ('atk_pct', 'em', 'er')
GOBLETS = ('atk_pct', 'em', 'elemental')
CIRCLETS = ('atk_pct', 'cr', 'cd', 'em')
# Vody scales on HP; these are the same per-slot options the theorycrafted gear search (gdu.optimizer.search_gear) uses.
VODY_SLOTS = (('hp_pct', 'er', 'em'), ('hp_pct', 'em', 'elemental'), ('hp_pct', 'cr', 'cd'))
ROLL_CHOICES = ('atk_pct', 'cr', 'cd', 'em')
VODY_ROLL_CHOICES = ('hp_pct', 'cr', 'cd', 'em', 'atk_pct')
EPSILON = 1e-5


def as_stats(name, gear, holder, roll_budget='high'):
    """A theorycrafted Gear (set, main stats, rolls) turned into the exact artifact totals real gear carries.

    The artifact part is what base_stats adds on top of the character and weapon. The theorycrafted 'elemental' bonus
    (Elemental DMG goblet, Thundering Fury or Viridescent 2-piece) becomes the character's own element, as a real goblet
    does (gdu.equipped.STAT_KEYS)."""
    if gear.artifact_stats is not None:
        return copy.deepcopy(gear)
    full = base_stats(name, gear, holder, roll_budget)
    # Use artifact_set='' on bare and strip EoSF's 4pc Burst DMG from full so base_stats doesn't apply emblem_bonus twice.
    bare = base_stats(name, replace(gear, artifact_set='', artifact_stats={}), holder, roll_budget)
    if gear.artifact_set == 'EoSF':
        p4 = artifacts()['sets']['EoSF']['piece4']
        full['burst_dmg'] -= min(p4['burst_dmg_cap'], p4['burst_dmg_per_er'] * full['er'])
    stats = {}
    for key, value in full.items():
        delta = value - bare.get(key, 0.)
        if abs(delta) > 1e-12:
            stats[key] = delta
    elemental = stats.pop('elemental', 0.)
    if elemental:
        label = ELEMENT_NAMES[ELEMENT[name]].lower()
        stats[label] = stats.get(label, 0.) + elemental
    return Gear(gear.weapon, gear.artifact_set, gear.sands, gear.goblet, gear.circlet, dict(gear.rolls), stats)


def _with(ctx, gear, i, candidate):
    trial = list(gear)
    trial[i] = as_stats(ctx.names[i], candidate, ctx.holder, ctx.roll_budget)
    return trial


def _score(ctx, gear, i, candidate):
    return ctx.dps(_with(ctx, gear, i, candidate))


def _allocate_rolls(ctx, gear, i, candidate, memo):
    """Greedy: hand out the liquid rolls one at a time to the stat that adds the most team DPS.

    Energy Recharge rolls stay as they are (they change the simulated Energy, so they are searched separately); the
    timeline is held for the other stats and the result is re-scored on its own simulation afterwards."""
    b = budget(ctx.roll_budget)
    er = candidate.rolls.get('er', 0)
    key = (candidate.artifact_set, candidate.sands, candidate.goblet, candidate.circlet, er)
    if key in memo:
        return replace(candidate, rolls=memo[key].copy())
    g = replace(candidate)
    g.rolls = {'er': er} if er else {}
    ev = ctx.ev(_with(ctx, gear, i, g))
    choices = roll_choices(ctx.names[i])
    for _ in range(b['liquid'] - er):
        best = None
        best_value = None
        for stat in choices:
            if g.rolls.get(stat, 0) >= b['max_per_type']:
                continue
            g.rolls[stat] = g.rolls.get(stat, 0) + 1
            value = ev.dps(_with(ctx, gear, i, g))
            g.rolls[stat] -= 1
            if best_value is None or value > best_value:
                best_value = value
                best = stat
        if best is None:
            break
        g.rolls[best] = g.rolls.get(best, 0) + 1
    g.rolls = {k: v for k, v in g.rolls.items() if v}
    memo[key] = g.rolls.copy()
    return g


def _fields(ctx, i):
    name = ctx.names[i]
    b = budget(ctx.roll_budget)
    sets = allowed_sets(name, ctx.scenario)
    if name == 'Vody':
        sands, goblets, circlets = VODY_SLOTS
    elif name in HP_DAMAGE_KITS or name in DEF_DAMAGE_KITS:
        extra = ('hp_pct',) if name in HP_DAMAGE_KITS else ('def_pct',)
        sands = SANDS + extra
        goblets = GOBLETS + extra
        circlets = CIRCLETS + extra
    else:
        sands, goblets, circlets = SANDS, GOBLETS, CIRCLETS
    if character(name).get('gear', {}).get('goblet') == 'phys':
        goblets = (*goblets, 'phys')
    er_rolls = [x for x in (0, 2, 4, 6, 8, 10) if x <= b['max_per_type']]
    return [('artifact_set', sets), ('sands', list(sands)), ('goblet', list(goblets)), ('circlet', list(circlets)),
            ('er_rolls', er_rolls)]


def _try(ctx, gear, i, original, field, option, memo):
    trial = copy.deepcopy(original)
    if field == 'er_rolls':
        trial.rolls['er'] = option
    else:
        setattr(trial, field, option)
    trial = _allocate_rolls(ctx, gear, i, trial, memo)
    return trial, _score(ctx, gear, i, trial)


def optimal_artifacts(ctx, gear, i, starts=(), sweeps=3):
    """(best theorycrafted Gear for character i, team DPS) with everyone else's gear and i's weapon fixed.

    starts: extra theorycrafted Gears to begin from (for example the saved Theorycrafted build's pieces for i); their
    weapon is replaced by character i's real weapon."""
    weapon = gear[i].weapon
    seeds = [replace(initial_gear(ctx)[i], weapon=weapon)]
    seeds.extend(replace(normalize_gear(g, ctx.roll_budget), weapon=weapon, artifact_stats=None) for g in starts)
    real_set = gear[i].artifact_set
    if real_set:
        seeds.append(replace(seeds[0], artifact_set=real_set))
    best = None
    best_score = None
    memo = {}
    # Each seed is scored as given and with its free rolls re-allocated, so the result never loses to a seed.
    for seed in seeds:
        for g in (seed, _allocate_rolls(ctx, gear, i, seed, memo)):
            value = _score(ctx, gear, i, g)
            if best_score is None or value > best_score + EPSILON:
                best = g
                best_score = value
    for _ in range(sweeps):
        changed = False
        for field, options in _fields(ctx, i):
            original = best
            for option in options:
                if field != 'er_rolls' and getattr(original, field) == option:
                    continue
                if field == 'er_rolls' and original.rolls.get('er', 0) == option:
                    continue
                trial, value = _try(ctx, gear, i, original, field, option, memo)
                if value > best_score + EPSILON:
                    best = trial
                    best_score = value
                    changed = True
        if not changed:
            break
    return best, best_score


def describe(gear):
    """{'set', 'sands', 'goblet', 'circlet', 'rolls'} of a theorycrafted Gear, for display."""
    return dict(set=gear.artifact_set, sands=gear.sands, goblet=gear.goblet, circlet=gear.circlet,
                rolls=dict(sorted(gear.rolls.items(), key=lambda item: -item[1])))


def _own(ctx, gear):
    ev = ctx.ev(gear)
    damage = ev.character_damage(gear).sum(axis=1) / ev.tl.fight
    return dict(zip(ev.tl.names, (float(x) for x in damage)))


def _change(value, reference):
    return (value / reference - 1.) * 100. if reference else 0.


def _search_one(members, plan, scenario, gear, i, starts):
    """One character's optimum in a worker process (top level so it can be pickled)."""
    ctx = FightContext(members, plan, scenario)
    best, best_dps = optimal_artifacts(ctx, gear, i, starts)
    return i, best, best_dps


def _optima(members, plan, scenario, gear, names, starts, workers, progress):
    """Every character's optimum: in up to `workers` processes at below-normal priority, or here when workers <= 1."""
    jobs = [(members, plan, scenario, gear, i, tuple((starts or {}).get(name, ()))) for i, name in enumerate(names)]
    found = {}
    if workers > 1:
        try:
            with ProcessPoolExecutor(min(workers, len(jobs)), initializer=lower_priority) as pool:
                futures = [pool.submit(_search_one, *job) for job in jobs]
                for future in as_completed(futures):
                    i, best, best_dps = future.result()
                    found[i] = (best, best_dps)
                    if progress:
                        progress(len(found), len(jobs), names[i])
        except (BrokenProcessPool, OSError):
            found = {}
    for job in jobs:
        i = job[4]
        if i in found:
            continue
        _, best, best_dps = _search_one(*job)
        found[i] = (best, best_dps)
        if progress:
            progress(len(found), len(jobs), names[i])
    return [found[i] for i in range(len(jobs))]


def compare(members, plan, scenario, gear, starts=None, reverse=True, workers=8, progress=None):
    """Real artifacts against the theorycrafted optimum, one character at a time.

    members, plan, scenario: the team as scored; gear: one Gear per member (sorted by name) with exact real stats.
    starts: optional {name: [theorycrafted Gear, ...]} to seed each search. workers: processes for the four searches
    (below-normal priority; 1 runs them here). progress(done, total, name) is called as each search finishes.
    Returns dict(real_dps, rows, all_optimal_dps). Each row: name, optimal (describe()), real/optimal team DPS and the
    character's own DPS with only that character changed, and their % changes (negative: the real artifacts are worse).
    With reverse=True each row also has the team DPS with every character on their optimum except this one, whose
    real artifacts go back on (each optimum was searched with the teammates on real gear, so this is an estimate)."""
    ctx = FightContext(members, plan, scenario)
    gear = [copy.deepcopy(g) for g in gear]
    if any(g.artifact_stats is None for g in gear):
        raise ValueError('Every character needs real equipped stats (Gear.artifact_stats) for this comparison.')
    real_dps = ctx.dps(gear)
    real_own = _own(ctx, gear)
    found = _optima(ctx.members, plan, scenario, gear, ctx.names, starts, workers, progress)
    optima = []
    rows = []
    for i, name in enumerate(ctx.names):
        best, best_dps = found[i]
        optima.append(best)
        optimal_own = _own(ctx, _with(ctx, gear, i, best))
        rows.append(dict(
            name=name, optimal=describe(best), real_set=gear[i].artifact_set,
            real_team_dps=real_dps, optimal_team_dps=best_dps, team_change=_change(real_dps, best_dps),
            real_own_dps=real_own[name], optimal_own_dps=optimal_own[name],
            own_change=_change(real_own[name], optimal_own[name]),
        ))
    out = dict(real_dps=real_dps, rows=rows, all_optimal_dps=None)
    if reverse:
        all_optimal = [as_stats(n, g, ctx.holder, ctx.roll_budget) for n, g in zip(ctx.names, optima)]
        out['all_optimal_dps'] = ctx.dps(all_optimal)
        for i, row in enumerate(rows):
            trial = list(all_optimal)
            trial[i] = gear[i]
            value = ctx.dps(trial)
            row['reverse_team_dps'] = value
            row['reverse_change'] = _change(value, out['all_optimal_dps'])
    return out
