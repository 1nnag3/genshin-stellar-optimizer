"""Propose real artifact combinations for a fixed four-piece or 2pc + 2pc ATK build.

Read in-memory inventory pieces and team evaluations. Return candidate loadouts
for the caller to replay. This module does not read account files or write results.
"""
from collections import defaultdict
from dataclasses import replace
from itertools import chain, combinations
from operator import itemgetter

from . import inventory
from .artifacts import roll_value, set_static
from .constants import ELEMENT_NAMES, NEUTRAL
from .evaluate import TeamEval, base_stats

_CR = roll_value('cr')
_CD = roll_value('cd')
_ER = roll_value('er')
_EXTRA_STEPS = {stat: roll_value(stat) for stat in ('atk_pct', 'hp_pct', 'em', 'def_pct')}


def _extra_axis(weights):
    """Pick the highest-value per-roll non-ER/CRIT stat for DP cell diversity."""
    best = 'atk_pct'
    top = 0.
    for stat, step in _EXTRA_STEPS.items():
        gain = weights.get(stat, 0.) * step
        if gain > top:
            best = stat
            top = gain
    return best, _EXTRA_STEPS[best]


def _combine(left, right):
    """Combine states from disjoint slots. Only offensive stats use roll-sized bins."""
    for er, cr, cd, extra, value, row in left:
        for e, r, d, x, v, pieces in right:
            yield er + e, cr + r, cd + d, extra + x, value + v, row + pieces


def _thin(states, width, rank, extra_step=_EXTRA_STEPS['atk_pct']):
    """Keep damage leaders, maximum ER and a spread of ER values, once each."""
    cells = {}
    for state in states:
        er, cr, cd, extra, value, _ = state
        # GOOD ER is much coarser than 1e-8. Ignore addition-order noise only.
        key = round(er, 8), round(cr / _CR), round(cd / _CD), round(extra / extra_step)
        if key not in cells or rank(state) > rank(cells[key]):
            cells[key] = state
    if len(cells) <= width:
        return list(cells.values())

    ranked = sorted(cells.values(), key=rank, reverse=True)
    keep = ranked[:width // 2]
    high = max(ranked, key=lambda x: x[0])
    if high not in keep:
        keep.append(high)
    # Coarse ER levels only guide diversity. Retained states keep actual ER.
    bins = {round(x[0] / _ER) for x in keep}
    rest = []
    for state in ranked[width // 2:]:
        if len(keep) == width:
            break
        if state is high:
            continue
        level = round(state[0] / _ER)
        if level in bins:
            rest.append(state)
        else:
            bins.add(level)
            keep.append(state)
    return keep + rest[:width - len(keep)]


def fixed_set(pool, key, weights, width=0, rank=None):
    """Return (artifact ER, estimated value, pieces) for five slots meeting the theory set.

    Width zero returns the full linear ER frontier, highest ER first. With a
    positive width, bound the number of states per stage and use rank on the
    six-tuples (ER, CR, CD, primary scaling stat, weighted value, pieces),
    where the fourth stat is the highest-weighted per-roll stat among ATK%,
    HP%, EM and DEF% (defaulting to ATK%). The default rank uses weighted
    value. The constant two-piece ER bonus is included in output.
    """
    if not isinstance(width, int) or width < 0:
        raise ValueError('Artifact search width must be a nonnegative integer')
    if not key:
        raise ValueError('An artifact set is required')
    bonus = set_static(key).get('er', 0.)
    matches = inventory.ATK_PAIR_SETS if key == 'ATK2' else (key,)
    extra_stat, extra_step = _extra_axis(weights)
    slots = {s: defaultdict(list) for s in inventory.SLOTS}
    seen = set()
    for p in pool:
        if p.id in seen:
            raise ValueError(f'Duplicate artifact ID {p.id}')
        seen.add(p.id)
        stats = dict(p.stats)
        er = stats.get('er', 0.)
        value = inventory._score(p, weights)
        if width:
            state = (er, stats.get('cr', 0.), stats.get('cd', 0.), stats.get(extra_stat, 0.), value, (p,))
        else:
            state = (er, value, (p,))
        if p.set_key in matches:
            slots[p.slot][p.set_key].append(state)
        slots[p.slot][None].append(state)
    if not all(slots.values()):
        return []

    if rank is None:
        rank = itemgetter(4)

    def prune(states):
        return _thin(states, width, rank, extra_step) if width else inventory._frontier(states)

    join = _combine if width else inventory._join
    empty = [(0., 0., 0., 0., 0., ())] if width else [(0., 0., ())]
    # Each state lists the remaining set requirements. None can use any
    # piece, including a third member of a pair or a fifth on-set piece.
    if key == 'ATK2':
        states = {(None, a, a, b, b): empty for a, b in combinations(matches, 2)}
    else:
        states = {(None, key, key, key, key): empty}
    for slot in slots.values():
        choices = {k: prune(rows) for k, rows in slot.items()}
        following = defaultdict(list)
        for remaining, prior in states.items():
            for i, k in enumerate(remaining):
                if k not in choices or (i and k == remaining[i - 1]):
                    continue
                rest = remaining[:i] + remaining[i + 1:]
                following[rest].append(join(prior, choices[k]))
        states = {rest: prune(chain.from_iterable(groups)) for rest, groups in following.items()}
        if not states:
            return []
    free = states[()]
    if width:
        return [(state[0] + bonus, rank(state), state[-1]) for state in free]
    return [(er + bonus, value, row) for er, value, row in free]


def proxy(ctx, gear, i):
    """Estimate local team damage weights and CR/CD interaction for real piece proposals.

    Use the current hit list with a continuous damage objective, including for
    boss fights. Particle timing, Favonius procs and caps on individual hits
    are checked in the caller's replay of each complete loadout.
    """
    g = gear[i]
    if g.artifact_stats is None:
        raise ValueError('Artifact proposal weights require real artifact stats')
    sc = replace(ctx.scenario, boss='', require_bursts=False)
    ev = TeamEval(ctx.ev(gear).tl, sc, ctx.roll_budget)
    dps = ev.dps(gear)
    weights = inventory.stat_weights(ctx.members, ctx.plan, sc, gear, i, dps, ev)
    # GOOD uses the actual element key for a goblet. stat_weights already
    # covers the native element. Include physical or infused hits if present.
    for element in set(ev.tl.arrays['element'][ev.owner == i]):
        key = 'phys' if element == NEUTRAL else ELEMENT_NAMES[element].lower()
        if key not in weights:
            step = .058  # same finite-difference step as the native goblet
            stats = dict(g.artifact_stats)
            stats[key] = stats.get(key, 0.) + step
            trial = list(gear)
            trial[i] = replace(g, artifact_stats=stats)
            weights[key] = (ev.dps(trial) - dps) / step

    bare = base_stats(ctx.names[i], replace(g, artifact_stats={}), ctx.holder)
    cr0 = g.artifact_stats.get('cr', 0.)
    cd0 = g.artifact_stats.get('cd', 0.)
    cap = max(0., 1. - bare['cr'])
    # For expected damage proportional to 1 + CR * CD, dD/dCR divided
    # by total CD estimates the coefficient of the missing cross term.
    slope = max(0., weights['cr']) / max(.5, bare['cd'] + cd0)

    def rank(state):
        _, cr, cd, _, value, _ = state
        excess = max(0., cr - cap)
        cross = (min(cr, cap) - min(cr0, cap)) * (cd - cd0)
        return value - excess * weights['cr'] + slope * cross

    return weights, rank
