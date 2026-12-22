"""Skip repeated simulation work when a gear change leaves the fight the same.

A gear search simulates the same rotation hundreds of times with slightly different ER, weapons and CRIT Rate. Most of those
fights have exactly the same casts and hits. Two shortcuts keep the results identical to a full simulation:

  with_er       Redoes only the Energy bookkeeping for new ER values. It gives up if any Burst would turn out differently.
  FightMemory   Remembers each hit's buffs by everything that happened before it, so a simulation only works out buffs for a
                history it has not seen.

This module reads and writes no files.
"""
from __future__ import annotations

import copy
from dataclasses import replace
from typing import Dict, Optional

# The buffs of one hit take about 10 KB, so this keeps a memory below roughly 60 MB.
MAX_HITS = 6000
MAX_TABLES = 40


class FightMemory:
    """Hit buffs and finished hit tables for one team, plan and scenario."""

    def __init__(self):
        self.states: Dict[int, tuple] = {}
        self.tables: Dict[tuple, tuple] = {}

    def remember(self, history, states):
        self.states[history] = tuple(s.copy() for s in states)
        if len(self.states) > MAX_HITS:
            self.states.pop(next(iter(self.states)))

    def recall(self, history):
        states = self.states.get(history)
        return None if states is None else [s.copy() for s in states]

    def remember_table(self, key, table):
        self.tables[key] = table
        if len(self.tables) > MAX_TABLES:
            self.tables.pop(next(iter(self.tables)))


def with_er(tl, er: Dict[str, float]) -> Optional[object]:
    """The same fight with other ER values, or None when it needs a new simulation."""
    if not tl.er_replayable:
        return None
    old = tl.er_profile
    capacity = tl.energy_capacity
    state = dict(capacity) if tl.scenario.start_full_energy else dict.fromkeys(capacity, 0.)
    checks = {}
    for index, name, needed, passed in tl.energy_checks:
        checks.setdefault(index, []).append((name, needed, passed))
    events = []
    wasted = {}
    for index, event in enumerate(tl.energy_events):
        for name, needed, passed in checks.get(index, ()):
            if (state[name] >= needed) != passed:
                return None
        name = event['character']
        before = state[name]
        kind = event['event']
        if kind in ('particle', 'refund'):
            amount = event['amount']
            if kind == 'particle':
                bonus = event.get('er_bonus_energy', 0.)
                amount = event['base'] * er[name] + bonus
            after = min(capacity[name], before + amount)
            waste = before + amount - after
            wasted[name] = wasted.get(name, 0.) + waste
            events.append({**event, 'before': before, 'amount': amount, 'after': after, 'wasted': waste})
        else:
            paid = before + 1e-8 >= capacity[name]
            if paid != (kind == 'burst'):
                return None
            after = max(0., before - capacity[name]) if paid else before
            events.append({**event, 'before': before, 'after': after})
        state[name] = after
    for name, needed, passed in checks.get(len(tl.energy_events), ()):
        if (state[name] >= needed) != passed:
            return None

    out = copy.copy(tl)
    # Values worked out from the old Energy (Favonius windows, passive triggers) must be worked out again.
    for key in [k for k in out.__dict__ if k.startswith('_')]:
        del out.__dict__[key]
    out.energy_events = events
    out.energy_wasted = {n: wasted.get(n, 0.) for n in tl.energy_wasted}
    out.er_profile = dict(er)
    out.end_energy = state
    out.favonius_hits = [replace(hit, energy={n: base * er[n] + hit.bonus[n] for n, base in hit.base.items()})
                         for hit in tl.favonius_hits]
    return out
