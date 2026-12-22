"""Reads what actually happened to energy during a simulated fight."""
from __future__ import annotations

from typing import Dict, List

from typing import TYPE_CHECKING
if TYPE_CHECKING:
    from .rotation import Timeline


class EnergyLedger:
    """One chronological capped store, shared by both optimization targets."""

    def __init__(self, capacities, er, horizon=120.):
        self.capacity = dict(capacities)
        self.er = dict(er)
        self.horizon = horizon
        self.state = {n: 0. for n in capacities}
        self.events = []
        self.time = -1e-9

    def _time(self, t):
        if t < self.time - 1e-8:
            raise ValueError(f'Energy moved backwards: {t} < {self.time}')
        self.time = max(t, self.time)

    def gain(self, t, name, amount, source, particle=False, *, er_bonus=0.):
        self._time(t)
        if not 0 <= t < self.horizon:
            return 0.
        before = self.state[name]
        incoming = amount * (self.er[name] + er_bonus if particle else 1.)
        self.state[name] = min(self.capacity[name], before + incoming)
        event = dict(t=t, character=name, event='particle' if particle else 'refund', source=source, base=amount,
                     before=before, amount=incoming, after=self.state[name], wasted=before + incoming - self.state[name])
        if particle and er_bonus:
            event['er_bonus_energy'] = amount * er_bonus
        self.events.append(event)
        return self.state[name] - before

    def spend(self, t, name, cost=None):
        self._time(t)
        if not 0 <= t < self.horizon:
            return False
        before = self.state[name]
        cost = self.capacity[name] if cost is None else cost
        success = before + 1e-8 >= cost
        if success:
            self.state[name] = max(0., before - cost)
        self.events.append(dict(t=t, character=name, event='burst' if success else 'missed_burst', source='Burst request',
                                before=before, amount=-cost if success else 0., after=self.state[name], wasted=0.))
        return success


def burst_income(events, name, start, stop, er, *, exclude_favonius=False):
    """Return base particle income and ER-independent Energy up to the binding check.

    The interval starts just after the previous spend. Any income between a
    successful early check and the actual cast is lost to the Energy cap.
    """
    raw = flat = 0.
    for event in events[start:stop]:
        if event['character'] != name:
            continue
        if event['event'] == 'refund':
            flat += event['amount']
        elif event['event'] == 'particle':
            if exclude_favonius and event['source'].startswith('Favonius ('):
                continue
            bonus = event.get('er_bonus_energy', 0.)
            raw += (event['amount'] - bonus) / max(er, 1e-9)
            flat += bonus
    return raw, flat


def burst_summary(tl: Timeline) -> Dict[str, dict]:
    """Bursts cast and missed inside the fight window, per character."""
    out = {}
    for name in tl.names:
        casts = sorted(t for t, n in tl.energy_requests if n == name and t < tl.fight)
        missed = [t for t, n in tl.burst_missed if n == name and t < tl.fight]
        gaps = [b - a for a, b in zip(casts, casts[1:])]
        out[name] = dict(
            cast=len(casts),
            missed=len(missed),
            first_cast=round(casts[0], 1) if casts else None,
            average_gap=round(sum(gaps) / len(gaps), 1) if gaps else None,
            wasted_energy=round(tl.energy_wasted.get(name, 0.0), 1),
        )
    return out


def energy_sources(tl: Timeline, name: str) -> List[tuple]:
    """Energy a character received by source during the fight, before Energy Recharge."""
    rows = [(source, value) for (who, source), value in tl.energy_by_source.items() if who == name]
    return sorted(rows, key=lambda r: -r[1])
