"""Buffs written as data in a character's "script" block (see gdu.kits.scripted), worked out for a whole fight at once.

The simulator only records when each named window was open. Everything here turns those windows into bonuses on the finished hit
table, so buffs add nothing to the cost of simulating a fight.

A buff has
  stat     dmg, atk_pct, flat (ATK), em, cr, cd, hp_pct, hp_flat, def_pct, def_flat, res (enemy RES lost), def_shred (enemy DEF lost), def_ignore,
           stellar, stellar_cd, elevation, mult (multiplies the hit), add (flat damage), amp_dmg, swirl_dmg, overload_dmg,
           superconduct_dmg, and for the hits named by "reactions": reaction_dmg, reaction_cr, reaction_cd, reaction_add (flat damage),
           lunar_base (Lunar base damage), lunar_elev (Lunar elevation).
  value    A number, or {"of": stat, "x": share, "over": threshold, "cap": most, "times": another stat to multiply the result by}.
           Stats: atk, base_atk, em, hp, def, er, cr.
           Scaled values cannot be used for res, def_shred, def_ignore, mult, hp_pct or def_pct.
  to       self, active, party, others, hexerei, moonsign, or a list of elements. Default self. Ignored for res and def_shred.
  while    The window it needs (or a list). "onfield", "offfield", "shielded" (someone is behind a shield) and "ascendant" are always
           known, and so are "hexerei" and party counts such as "anemo>=2" (see party_count). Team windows start with "team:".
           Left out: always active.
  stacks   Most stacks. Each opening of the "while" window counts as one until it runs out.
  reactions  Only damage of these reactions (see gdu.mixed_reactions.reaction_mask).
  uses     Only this many hits per opening of the first "while" window.
  hits     Attack kinds (normal, charged, plunge, skill, burst), el: elements, labels: hit labels ("*: label" for anyone's, "=label" for a reaction's own).
  count    Multiplies by the number of party members of an element (or list of elements), up to max_count. "others" leaves the
           character out. at_least turns the count into yes or no.
  elements Needs at least this many different elements in the party.
  tiers    The value is multiplied by tiers[n], n being the "count", or the number of different "windows" that are open.
  by       "active": only hits of the character on field.
  when     first_half or second_half of the fight, for bonuses that depend on the enemy's HP.
  aura     Elements that must be on the enemy.
  per_cost true: multiplied by the receiving character's Burst cost.
  group    skill or burst: the value grows with that talent's level.
  cons, below, note
"""
from __future__ import annotations

import re

import numpy as np

from .constants import *
from .data import character, talent_ratio
from .mixed_reactions import reaction_mask, team_buffs

ELEMENT_CODE = {label.lower(): code for code, label in ELEMENT_NAMES.items()} | {'phys': NEUTRAL}
# Buff stat -> per-character column of the hit table.
COLUMN = {'dmg': 'p_common', 'atk_pct': 'p_atk', 'em': 'p_em', 'cr': 'p_cr', 'cd': 'p_cd', 'stellar': 'p_stellar',
          'stellar_cd': 'p_stellar_cd', 'elevation': 'p_elevation'}
ENEMY = ('res', 'def_shred')
# Fixed buffs that the stat calculation has to add itself, because the hit table has no column for them.
SHEET = ('hp_pct', 'hp_flat', 'def_pct', 'def_flat', 'flat', 'add', 'amp_dmg', 'swirl_dmg', 'overload_dmg', 'superconduct_dmg',
         'reaction_dmg', 'reaction_cr', 'reaction_cd', 'reaction_add', 'lunar_base', 'lunar_elev')


PHEC = ('pyro', 'hydro', 'electro', 'cryo')
PARTY_COUNT = re.compile(r'(\w+)(>=|<)(\d+)$')


def party_count(names, key):
    """How many party members fit: an element, phec (Pyro, Hydro, Electro or Cryo), phec_types (how many of those elements),
    phec_same (the most members sharing one of them) or hexerei. None for any other word."""
    if key == 'hexerei':
        return sum(n in HEXEREI for n in names)
    elements = [ELEMENT_NAMES[ELEMENT[n]].lower() for n in names]
    if key in ELEMENT_CODE:
        return elements.count(key)
    if key == 'phec':
        return sum(e in PHEC for e in elements)
    if key == 'phec_types':
        return len(set(elements) & set(PHEC))
    if key == 'phec_same':
        return max(elements.count(e) for e in PHEC)
    return None


def _as_list(value):
    return value if isinstance(value, list) else [value]


def active_buffs(tl):
    """(character, buff) for every buff unlocked at the members' constellations."""
    for name in tl.scripted:
        cons = tl.members[name].cons
        for buff in character(name)['script'].get('buffs', ()):
            if buff.get('cons', 0) <= cons < buff.get('below', 7):
                yield name, buff
    yield from team_buffs(tl)


def window_stacks(tl, name, window, t, most=1):
    """How many openings of a window cover each time."""
    out = np.zeros(len(t))
    for start, end in tl.windows.get(tuple(window.split(':')) if window.startswith('team:') else (name, window), ()):
        out += (t >= start) & (t <= end)
    return np.minimum(out, most)


def hit_filter(tl, buff):
    from .passives import hit_mask

    a = tl.arrays
    mask = np.ones(len(a['t']), dtype=bool)
    if 'hits' in buff:
        mask &= hit_mask(tl, buff['hits'])
    if 'el' in buff:
        mask &= np.isin(a['element'], [ELEMENT_CODE[e] for e in _as_list(buff['el'])])
    if 'reactions' in buff:
        mask &= reaction_mask(tl, buff['reactions'])
    if buff.get('by') == 'active':
        mask &= a['owner'] == a['active_owner']
    if 'aura' in buff:
        mask &= np.isin(a['aura'], [ELEMENT_CODE[e] + 1 for e in _as_list(buff['aura'])])
    return mask


def full_labels(tl, name, label):
    """The hit table's names for a label in a buff."""
    if label.startswith('='):
        return [label[1:]]
    if label.startswith('*: '):
        return [f'{other}: {label[3:]}' for other in tl.names]
    return [f'{name}: {label}']


def strength(tl, name, buff):
    """The buff's stacks at each hit, before looking at who receives it."""
    a = tl.arrays
    t = a['t']
    out = hit_filter(tl, buff).astype(float)
    if 'labels' in buff:
        out *= np.isin(tl.labels, [full for label in buff['labels'] for full in full_labels(tl, name, label)])
    most = buff.get('stacks', 1)
    for window in _as_list(buff.get('while', [])):
        count = PARTY_COUNT.match(window)
        if count:
            out *= (party_count(tl.names, count[1]) >= int(count[3])) == (count[2] == '>=')
        elif window == 'hexerei':
            out *= party_count(tl.names, 'hexerei') >= 2
        elif window in ('onfield', 'offfield'):
            out *= (a['active_owner'] == tl.names.index(name)) == (window == 'onfield')
        elif window == 'ascendant':
            out *= tl.ascendant
        elif window == 'shielded':
            out *= shielded(tl)
        elif window.startswith('!'):
            out *= window_stacks(tl, name, window[1:], t) == 0
        else:
            out *= window_stacks(tl, name, window, t, most)
    if 'count' in buff:
        wanted = [ELEMENT_CODE[e] for e in _as_list(buff['count'])]
        members = [n for n in tl.names if not (buff.get('others') and n == name)]
        number = sum(ELEMENT[n] in wanted for n in members)
        if 'at_least' in buff:
            number = float(number >= buff['at_least'])
        if 'tiers' in buff:
            out *= buff['tiers'][min(number, len(buff['tiers']) - 1)]
        else:
            out *= min(number, buff.get('max_count', 4))
    elif 'tiers' in buff:
        number = sum(window_stacks(tl, name, window, t) for window in buff['windows']).astype(int)
        out *= np.array(buff['tiers'])[np.minimum(number, len(buff['tiers']) - 1)]
    if 'when' in buff:
        out *= (t < tl.fight / 2.) == (buff['when'] == 'first_half')
    if 'elements' in buff:
        out *= len({ELEMENT[n] for n in tl.names}) >= buff['elements']
    if 'uses' in buff:
        eligible = np.ones(len(t), dtype=bool)
        if buff['stat'] not in ENEMY:
            eligible = np.zeros(len(t), dtype=bool)
            for i in range(len(tl.names)):
                eligible |= (a['owner'] == i) & (receives(tl, name, buff, i) > 0.)
        if buff['stat'] == 'reaction_add' and 'lunar' in a:
            eligible &= a['kind'] != LUNAR_REACTION
        out = first_uses(tl, name, _as_list(buff['while'])[0], out * eligible, buff['uses'])
    if 'group' in buff:
        out *= talent_ratio(character(name), buff['group'], tl.members[name].cons, _levels(tl, name))
    return out


def shielded(tl):
    """Whether the active character is behind any shield."""
    from .passives import shield_mask

    return np.any([shield_mask(tl, i) for i in range(len(tl.names))], axis=0)


def first_uses(tl, name, window, live, uses):
    """Keep only the first hits in each opening of a window, for buffs that are used up."""
    t = tl.arrays['t']
    out = np.zeros(len(t))
    key = tuple(window.split(':')) if window.startswith('team:') else (name, window)
    for start, end in tl.windows.get(key, ()):
        rows = np.flatnonzero((live > 0.) & (t >= start) & (t <= end))[:uses]
        out[rows] = live[rows]
    return out


def _levels(tl, name):
    scenario = tl.scenario
    if not (scenario.account and scenario.owned_talents):
        return None
    from .owned import talents

    return talents().get(name)


def receives(tl, name, buff, i):
    """1 at the hits where character i has the buff."""
    to = buff.get('to', 'self')
    other = tl.names[i]
    if buff.get('per_cost'):
        plain = {k: v for k, v in buff.items() if k != 'per_cost'}
        return receives(tl, name, plain, i) * character(other)['energy_cost']
    if isinstance(to, list):
        return float(ELEMENT[other] in [ELEMENT_CODE[e] for e in to])
    if to == 'hexerei':
        return float(other in HEXEREI)
    if to == 'moonsign':
        return float(bool(character(other).get('script', {}).get('moonsign')))
    if to == 'active':
        return tl.arrays['active_owner'] == i
    return float({'self': other == name, 'party': True, 'others': other != name}[to])


def apply_fixed(tl):
    """Add every buff with a plain number to the hit table. Runs once per simulated fight."""
    a = tl.arrays
    n = len(a['t'])
    a['kit_def_shred'] = np.zeros(n)
    a['kit_def_ignore'] = np.zeros(n)
    for name, buff in active_buffs(tl):
        if isinstance(buff['value'], dict) or buff['stat'] in SHEET:
            continue
        stat = buff['stat']
        amount = buff['value'] * strength(tl, name, buff)
        if stat == 'res':
            a['p_res'] += amount
        elif stat == 'def_shred':
            a['kit_def_shred'] += amount
        elif stat in ('def_ignore', 'mult'):
            mine = np.zeros(n)
            for i in range(len(tl.names)):
                mine += receives(tl, name, buff, i) * (a['owner'] == i)
            if stat == 'mult':
                a['mult'] *= 1. + amount * mine
            else:
                a['kit_def_ignore'] += amount * mine
        else:
            for i in range(len(tl.names)):
                a[COLUMN[stat]][i] += amount * receives(tl, name, buff, i)


class OneHit:
    """One hit of a fight that is still running, with just enough of a Timeline for the buff filters above."""

    COLUMNS = ('t', 'owner', 'element', 'group', 'kind', 'attack_type', 'aura')

    def __init__(self, tl, hit):
        for key in ('names', 'members', 'scripted', 'windows', 'fight', 'scenario', 'ascendant'):
            setattr(self, key, getattr(tl, key, None))
        self.arrays = {key: np.array([float(hit.get(key, 0.))]) for key in self.COLUMNS}
        self.arrays['active_owner'] = self.arrays['owner']
        self.labels = np.array([hit['label']], dtype=object)


def fixed_cr_buffs(tl):
    """Buffs that add a plain amount of CRIT Rate. Those that scale with a stat are only known once the fight is over."""
    return [(name, buff) for name, buff in active_buffs(tl) if buff['stat'] == 'cr' and not isinstance(buff['value'], dict)]


def live_cr(tl, buffs, hit):
    """CRIT Rate that the given buffs add to a hit its owner lands on field, by the same rules as apply_fixed."""
    if not buffs:
        return 0.
    one = OneHit(tl, hit)
    total = 0.
    for name, buff in buffs:
        got = buff['value'] * strength(one, name, buff) * receives(one, name, buff, int(hit['owner']))
        total += float(got[0])
    return total


def _cached(tl, key, make):
    cache = tl.__dict__.setdefault('_kit_buffs', {})
    if key not in cache:
        cache[key] = make()
    return cache[key]


def add_sheet(tl, i, x):
    """Fixed bonuses that need the stat sheet. Runs before HP is worked out."""
    def rows():
        out = []
        for name, buff in active_buffs(tl):
            if buff['stat'] in SHEET and not isinstance(buff['value'], dict):
                amount = buff['value'] * strength(tl, name, buff) * receives(tl, name, buff, i)
                if np.any(amount):
                    out.append((buff['stat'], amount))
        return out

    for stat, amount in _cached(tl, ('sheet', i), rows):
        key = {'add': 'kit_add', 'hp_flat': 'kit_hp_flat', 'def_flat': 'kit_def_flat'}.get(stat, stat)
        x[key] = x.get(key, 0.) + amount


def add_scaled(tl, out, sources):
    """Bonuses that grow with one of the character's own stats. sources: the stats that are final at this point."""
    def rows():
        found = []
        for name, buff in active_buffs(tl):
            if isinstance(buff['value'], dict) and buff['value'].get('times', buff['value']['of']) in sources:
                live = strength(tl, name, buff)
                share = [live * receives(tl, name, buff, i) for i in range(len(tl.names))]
                found.append((name, buff, share))
        return found

    gains = []
    for name, buff, share in _cached(tl, ('scaled', tuple(sources)), rows):
        value = buff['value']
        have = out[name]['base' if value['of'] == 'base_atk' else value['of']]
        amount = value['x'] * np.maximum(0., have - value.get('over', 0.))
        if 'cap' in value:
            amount = np.minimum(value['cap'], amount)
        if 'times' in value:
            amount = amount * out[name][value['times']]
        gains.append((buff['stat'], amount, share))
    # Added together at the end, so one character's bonus never feeds another's.
    for stat, amount, share in gains:
        key = {'dmg': 'common', 'add': 'kit_add', 'def_flat': 'def'}.get(stat, stat)
        for n, live in zip(tl.names, share):
            out[n][key] = out[n].get(key, 0.) + amount * live
