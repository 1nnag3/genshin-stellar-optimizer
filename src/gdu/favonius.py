"""Favonius reliability on a fixed rotation, from the simulated hits and Energy ledger.

Compute the probability of funding each dependent Burst, with independent hit
rolls and a separate cooldown per weapon. No file input or output.
"""
from collections import defaultdict
from dataclasses import dataclass, field
from math import inf

from .energy import burst_income


@dataclass(frozen=True)
class Opportunity:
    holder: str
    hit_time: float
    chance: float
    cooldown: float
    # Index of the next ledger event when these particles would be collected.
    # This also orders pickups and Burst requests with identical timestamps.
    before_event: int
    energy: dict[str, float]
    # The same Energy before ER, and the part that comes from temporary ER. gdu.replay uses them for other ER values.
    base: dict[str, float] = field(default_factory=dict)
    bonus: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class Window:
    character: str
    time: float
    holders: tuple[str, ...]
    probability: float
    er_without_fav: float


def _distribution(hits, name, start, stop, deficit):
    """Distribution of useful Energy from one weapon between two spends.

    Follow both branches of every eligible hit. On success, skip ahead past
    the weapon's cooldown. Earlier hits affect cooldown readiness, but their
    Energy cannot be carried over from the previous Burst.
    """
    end = 0
    while end < len(hits) and hits[end].before_event <= stop:
        end += 1
    if not end or hits[end - 1].before_event <= start:
        return None
    states = [defaultdict(float) for _ in range(end + 1)]
    states[0][0.] = 1.
    ready = 0
    for i in range(end):
        hit = hits[i]
        ready = max(ready, i + 1)
        while ready < end and hits[ready].hit_time - hit.hit_time < hit.cooldown:
            ready += 1
        gain = hit.energy[name] if hit.before_event > start else 0.
        for energy, weight in states[i].items():
            if hit.chance < 1.:
                states[i + 1][energy] += weight * (1. - hit.chance)
            if hit.chance > 0.:
                after = min(deficit, energy + gain)
                states[ready][after] += weight * hit.chance
    return states[end]


def _window(sources, name, start, stop, time, deficit, er_without_fav):
    """Combine independent holders. Several drops can be needed to pay a single Burst."""
    totals = {0.: 1.}
    holders = []
    for holder, hits in sources.items():
        gains = _distribution(hits, name, start, stop, deficit)
        if gains is None:
            continue
        holders.append(holder)
        updated = defaultdict(float)
        for current, p in totals.items():
            for gain, q in gains.items():
                updated[min(deficit, current + gain)] += p * q
        totals = updated
    chance = sum(p for energy, p in totals.items() if energy + 1e-8 >= deficit)
    return Window(name, time, tuple(holders), min(1., chance), er_without_fav)


def windows(tl):
    """Check the realized Burst schedule, including flexible casts that actually occurred.

    Sum uncapped income since each spend, plus the Energy that a cheaper
    Burst left over. Excess Energy above the cap is lost. Exclude all Favonius packets together so that
    two weapons that can substitute for one another are assessed jointly.
    """
    if not getattr(tl, 'favonius_hits', None):
        return ()
    sources = defaultdict(list)
    collected = 0
    starts = {}
    left = {}
    result = []
    for index, event in enumerate(tl.energy_events):
        if event['event'] != 'burst':
            continue
        name = event['character']
        start = starts.get(name, -1)
        starts[name] = index
        carried = left.get(name, 0.)
        left[name] = event['after']
        if start < 0 and tl.scenario.start_full_energy:
            continue
        # A ready check can precede the cast when the character waits for cooldown.
        stop = event.get('check_index', index)
        raw, flat = burst_income(tl.energy_events, name, start + 1, stop, tl.er_profile[name],
                                 exclude_favonius=True)
        need = -event['amount'] - flat - carried
        deficit = need - raw * tl.er_profile[name]
        if deficit > 1e-8:
            # A potential drop produces no ledger entry. Limit the list to
            # pickups already seen at the check, including same-time events.
            limit = event.get('pickup_count', len(tl.favonius_hits))
            while collected < limit and tl.favonius_hits[collected].before_event <= stop:
                hit = tl.favonius_hits[collected]
                sources[hit.holder].append(hit)
                collected += 1
            required = need / raw if raw > 0. else inf
            result.append(_window(sources, name, start, stop, event['t'], deficit, required))
    return tuple(result)
