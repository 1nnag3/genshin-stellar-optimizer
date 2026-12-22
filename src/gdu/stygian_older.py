"""Stygian Onslaught bosses from 5.7 to 7.2, played from one data file on top of a simulated team fight.

Reads data/unified/mechanics/stygian_bosses.json and writes nothing. gdu.stygian adds these bosses to its own table, so
every tool that takes a boss name can use them.

A boss is a set of named phases. The fight starts in "start" and moves between them. HP is counted as a share of Max HP.

Phase keys
  res       RES by element ("other" for the rest). "immune" lists elements that deal nothing.
  take      Share of each hit that reaches the boss's HP: a number, or weights (see below). A shield is 0.
  seconds   How long the phase lasts, then "after" happens.
  after     An outcome (see below).
  meters    What the team can break. Each has:
    size      How much is needed. "hp" means the HP the boss has left.
    count     "damage" (share of Max HP), "hits", "gauge" (elemental units) or "record" (hits of the most used element).
    weights   What each kind of hit is worth. The first kind that fits wins, and "other" is everything else.
    per_unit  Extra per elemental unit applied, by element.
    res       RES of the thing being hit, when it is not the boss itself.
    rate      Added every second (negative drains). "pause" = {"of": kinds, "s": seconds} stops it after such a hit.
    nightsoul {"rate": per second while anyone has Nightsoul's Blessing, "enter": each time someone gains it}
    bonus     {"of": kinds, "every": n, "amount": x} adds x on every n-th such hit.
    every     Least seconds between two hits that count.
    each      {"times": x, "cap": damage}: every counted hit also deals x times its damage to the boss, up to the cap.
    layers    How many times it must break before "to" happens. "again_s" makes it come back forever after that delay.
    do        An outcome.
  teams     Changes for some teams: {"nightsoul": {...}} or {"ascendant": {...}} replace keys of the phase.
  absorb    true to forget the last absorbed element and start counting damage by element again.

Outcome keys
  lose / lose_left / heal   Share of Max HP, or of the HP left, that changes.
  back      Weights: the share of the damage the meter took that the boss takes at once, up to "cap" of Max HP.
  cut       [meter number, amount] also filled on another meter.
  absorb    RES added against the element that dealt the most damage since counting began ("immune" for full immunity).
  records   Share of Max HP lost for the first, second, ... recorded element.
  to        The next phase.

A boss can also have "locks": {"at": [HP shares], "absorb": RES}, which stop its HP there once and absorb an element.
"""
from __future__ import annotations

from functools import lru_cache

import numpy as np

from .constants import (
    ANEMO, ATTACK_TYPE, BLOOM, CRYO, DENDRO, ELECTRO, ELECTRO_CHARGED, GEO, HYDRO, HYPERBLOOM, NEUTRAL, PYRO, TALENT,
)
from .data import DATA, _load, has_nightsoul

ELEMENTS = dict(cryo=CRYO, electro=ELECTRO, anemo=ANEMO, hydro=HYDRO, pyro=PYRO, geo=GEO, dendro=DENDRO, physical=NEUTRAL)
IMMUNE = 1e9
LUNAR_KIND = dict(lunar_charged=1, lunar_bloom=2, lunar_crystallize=3)


@lru_cache(maxsize=1)
def older_bosses():
    """Every boss of the data file, by its short key."""
    return _load(DATA / 'mechanics' / 'stygian_bosses.json')['bosses']


def hit_kinds(tl):
    """Boolean array per kind of hit a boss can care about."""
    a = tl.arrays
    count = len(a['t'])
    lunar = a.get('lunar', np.zeros(count))
    kinds = {name: a['element'] == code for name, code in ELEMENTS.items()}
    kinds.update({name: lunar == code for name, code in LUNAR_KIND.items()})
    kinds['lunar'] = lunar > 0
    kinds['electro_charged'] = a['kind'] == ELECTRO_CHARGED
    # Burgeon is left out on purpose: the one boss that cares punishes it.
    kinds['bloom'] = np.isin(a['kind'], (BLOOM, HYPERBLOOM)) | kinds['lunar_bloom']
    kinds['plunge'] = a.get('attack_type', np.zeros(count)) == ATTACK_TYPE['plunge']
    nightsoul = np.zeros(count, dtype=bool)
    for name, windows in getattr(tl, 'nightsoul_windows', {}).items():
        if not has_nightsoul(name):
            continue
        own = (a['owner'] == tl.names.index(name)) & (a['kind'] == TALENT)
        for start, end in windows:
            nightsoul |= own & (a['t'] >= start) & (a['t'] < end)
    kinds['nightsoul'] = nightsoul
    return kinds


def weigh(weights, kinds, count):
    """One number per hit from a weights dictionary. A plain number is the same for every hit."""
    if not isinstance(weights, dict):
        return np.full(count, float(weights))
    out = np.full(count, float(weights.get('other', 1.)))
    for name in reversed(list(weights)):
        if name != 'other':
            out[kinds[name]] = weights[name]
    return out


class Fight:
    """One boss against one simulated fight."""

    def __init__(self, ev, gear, boss, limit):
        from .stygian import damage_under

        self.boss = boss
        self.limit = limit
        self.tl = ev.tl
        a = ev.tl.arrays
        self.order = [i for i in np.argsort(a['t'], kind='stable') if a['t'][i] < limit]
        self.times = a['t']
        self.count = len(self.times)
        self.kinds = hit_kinds(ev.tl)
        units = a.get('aura_units', np.zeros(self.count))
        # Hand-written characters do not record how strong an application is, so theirs count as 1U.
        self.units = np.where(units > 0., units, 1.) * a.get('applied', np.zeros(self.count))
        self.damage_at = lambda res: damage_under(ev, gear, res) / boss['hp']
        self.damages = {}
        self.shares = {}
        self.names = np.full(self.count, None, dtype=object)
        for name in ELEMENTS:
            self.names[self.kinds[name]] = name
        self.names[self.kinds['lunar'] | self.kinds['physical']] = None
        self.windows = [w for name, rows in getattr(ev.tl, 'nightsoul_windows', {}).items() if has_nightsoul(name) for w in rows]
        self.teams = {'nightsoul': bool(self.windows), 'ascendant': bool(getattr(ev.tl, 'ascendant', False))}
        self.hp = 1.
        self.dealt = 0.
        self.kill = None
        self.extra = {}
        self.tally = {}
        self.records = []
        self.log = []
        self.locks = list(boss.get('locks', {}).get('at', ()))

    # ---- numbers per hit ---------------------------------------------------------
    def damage(self, res, immune=()):
        """Damage of every hit, as a share of Max HP, with this RES table and whatever the boss has absorbed."""
        table = {ELEMENTS.get(k, k): v for k, v in res.items()}
        for name in immune:
            table[ELEMENTS[name]] = IMMUNE
        for name, more in self.extra.items():
            table[ELEMENTS[name]] = table.get(ELEMENTS[name], table['other']) + more
        key = tuple(sorted(table.items(), key=str))
        if key not in self.damages:
            self.damages[key] = self.damage_at(table)
        return self.damages[key]

    def share(self, weights):
        key = repr(weights)
        if key not in self.shares:
            self.shares[key] = weigh(weights, self.kinds, self.count)
        return self.shares[key]

    def nightsoul_progress(self, rule, t):
        """Meter filled by Nightsoul's Blessing since the fight began."""
        entered = sum(start <= t for start, _ in self.windows)
        active = 0.
        reach = 0.
        for start, end in sorted(self.windows):
            start = max(start, reach)
            end = min(end, t)
            if end > start:
                active += end - start
                reach = end
        return rule['rate'] * active + rule['enter'] * entered

    # ---- moving between phases ---------------------------------------------------
    def enter(self, name, t):
        phase = dict(self.boss['phases'][name])
        for team, changes in phase.get('teams', {}).items():
            if self.teams[team]:
                phase.update(changes)
        if phase.get('absorb'):
            self.extra = {}
            self.tally = {}
        self.phase = phase
        self.log.append((t, name))
        self.deadline = t + phase['seconds'] if 'seconds' in phase else np.inf
        self.take = self.share(phase.get('take', 1.))
        self.meters = [self.new_meter(spec, t) for spec in phase.get('meters', ())]
        self.refresh()

    def new_meter(self, spec, t):
        meter = dict(spec=spec, fill=0., back=0., layers=spec.get('layers', 1), ready=t, seen=0, last=-1e9, paused=-1e9, by={})
        meter['size'] = self.hp if spec['size'] == 'hp' else spec['size']
        meter['weights'] = self.share(spec.get('weights', 1.))
        meter['back_weights'] = self.share(spec['do']['back']) if 'back' in spec['do'] else None
        return meter

    def refresh(self):
        """Look the damage up again after the phase or the absorbed element changed."""
        self.now = self.damage(self.phase['res'], self.phase.get('immune', ()))
        for meter in self.meters:
            meter['damage'] = self.damage(meter['spec']['res']) if 'res' in meter['spec'] else self.now

    def absorb(self, more, keep=False):
        winner = max(self.tally, key=self.tally.get, default=None)
        if not keep:
            self.extra = {}
        if winner is not None:
            self.extra[winner] = IMMUNE if more == 'immune' else more
        self.tally = {}

    def lose(self, amount, t):
        if self.kill is not None:
            return
        if self.locks and self.hp - amount <= self.locks[0]:
            amount = self.hp - self.locks.pop(0)
            self.absorb(self.boss['locks']['absorb'], keep=True)
            self.refresh()
        self.hp -= amount
        self.dealt += amount
        if self.hp <= 1e-9:
            self.kill = float(t)

    def apply(self, outcome, t, back=0., leave=True):
        self.lose(outcome.get('lose', 0.) + self.hp * outcome.get('lose_left', 0.) + min(back, outcome.get('cap', np.inf)), t)
        self.lose(sum(outcome.get('records', ())[:len(self.records)]), t)
        if 'records' in outcome:
            self.records = []
        if 'heal' in outcome:
            healed = min(outcome['heal'], 1. - self.hp)
            self.hp += healed
            self.dealt -= healed
        if 'cut' in outcome:
            number, amount = outcome['cut']
            self.meters[number]['fill'] += amount
        if 'absorb' in outcome:
            self.absorb(outcome['absorb'])
        if leave and 'to' in outcome:
            self.enter(outcome['to'], t)
            return True
        return False

    # ---- one hit -------------------------------------------------------------------
    def fill(self, meter, i, t):
        spec = meter['spec']
        if 'rate' in spec:
            start = max(self.clock, meter['paused'])
            if t > start:
                meter['fill'] = max(0., meter['fill'] + spec['rate'] * (t - start))
            pause = spec.get('pause')
            if pause and any(self.kinds[k][i] for k in pause['of']):
                meter['paused'] = t + pause['s']
        if 'nightsoul' in spec:
            meter['fill'] += self.nightsoul_progress(spec['nightsoul'], t) - self.nightsoul_progress(spec['nightsoul'], self.clock)
        weight = meter['weights'][i]
        if weight == 0. or t < meter['last'] + spec.get('every', 0.) - 1e-9:
            weight = 0.
        else:
            meter['last'] = t
        damage = meter['damage'][i]
        if spec['count'] == 'record':
            name = self.names[i]
            if weight and name:
                meter['by'][name] = meter['by'].get(name, 0.) + (1 / 3 if name in self.records else 1.)
                meter['fill'] = meter['by'][name]
        else:
            meter['fill'] = max(0., meter['fill'] + weight * {'damage': damage, 'hits': 1., 'gauge': self.units[i]}[spec['count']])
        meter['fill'] = max(0., meter['fill'] + spec.get('per_unit', {}).get(self.names[i], 0.) * self.units[i])
        if 'bonus' in spec and any(self.kinds[k][i] for k in spec['bonus']['of']):
            meter['seen'] += 1
            if meter['seen'] % spec['bonus']['every'] == 0:
                meter['fill'] += spec['bonus']['amount']
        if meter['back_weights'] is not None:
            meter['back'] += damage * meter['back_weights'][i]
        if weight and 'each' in spec:
            self.lose(min(spec['each']['times'] * damage, spec['each']['cap'] / self.boss['hp']), t)

    def _trigger_meter(self, meter, i, t):
        spec = meter['spec']
        back = meter['back']
        if spec['count'] == 'record':
            self.records.append(self.names[i])
        meter['layers'] -= 1
        meter['fill'] = 0.
        meter['back'] = 0.
        done = meter['layers'] <= 0
        if 'again_s' in spec:
            meter['ready'] = t + spec['again_s']
        elif done:
            meter['ready'] = np.inf
        return self.apply(spec['do'], t, back, leave=done)

    def hit(self, i, t):
        damage = self.now[i]
        name = self.names[i]
        if not self.kinds['physical'][i]:
            self.tally[name] = self.tally.get(name, 0.) + damage
        self.lose(damage * self.take[i], t)
        current = self.meters
        for meter in list(current):
            if self.meters is not current or t < meter['ready']:
                continue
            self.fill(meter, i, t)
            if meter['fill'] < meter['size'] - 1e-9:
                continue
            if self._trigger_meter(meter, i, t):
                return
            # A cut outcome can finish an earlier meter on the same hit.
            for other in list(current):
                if self.meters is not current:
                    return
                if t >= other['ready'] and other['fill'] >= other['size'] - 1e-9:
                    if self._trigger_meter(other, i, t):
                        return

    def timers(self, t):
        """End every phase whose time is up by t."""
        while self.deadline <= t and self.kill is None:
            when = self.deadline
            self.deadline = np.inf
            self.clock = when
            self.apply(self.phase.get('after', {}), when)

    def run(self):
        self.clock = 0.
        self.enter('start', 0.)
        for i in self.order:
            t = float(self.times[i])
            self.timers(t)
            if self.kill is not None:
                break
            self.hit(i, t)
            self.clock = t
            if self.kill is not None:
                break
        self.timers(self.limit - 1e-9)
        hp = self.boss['hp']
        return dict(kill=self.kill, damage=max(0., self.dealt) * hp, phases=self.log)


def score_older(key, ev, gear, limit=120.):
    """Kill time (or None) and damage done against one boss of the data file."""
    return Fight(ev, gear, older_bosses()[key], limit).run()
