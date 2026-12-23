"""Data-driven weapon and artifact passives.

Most passives follow one pattern: something happens (a Skill cast, a Charged Attack hit, a reaction), and the holder gets a
bonus for some seconds, with a cooldown and a stack limit. Those passives are written as rules in the data files
(data/unified/weapons/*.json and data/unified/artifacts/artifacts.json, key "rules") and evaluated here. Passives that don't
fit stay in gdu.weapons and gdu.artifacts. This module reads the Timeline and writes nothing.

A rule is a dict. Any number may be a list of five values, one per refinement (R1 to R5).

  stat       What it raises: atk, em, cr, cd, hp_pct, def_pct, er, talent (DMG Bonus), overload_dmg, superconduct_dmg, amp_dmg,
             add_atk, add_def, add_hp or add_em (extra damage worth this share of that stat), reaction_dmg, reaction_cr or
             reaction_cd (with "reactions"). Stellar hits ignore talent and the add_ stats.
  value      The bonus per stack.
  hits       Only these hits: normal, charged, plunge, skill, burst, elemental. Omitted means all.
  element    Only hits of this element.
  reactions  Only the damage of these reactions (see gdu.mixed_reactions.reaction_mask).
  aura       Only against an opponent already affected by one of these elements.
  on         The trigger or a list of triggers (see trigger_times). Omitted means always active.
  duration, icd, stacks, gain
             Seconds, seconds between triggers, stack limit (default 1), stacks per trigger (default 1).
  each, icds   true: every trigger type keeps its own cooldown (icds: one per trigger) and gain.
  timer      shared (default): a new stack refreshes all of them. independent: each runs out by itself.
             decay: one stack is lost each time the duration passes without a new one.
  when       on_field, off_field, off_field_3s, shielded, unshielded, zero_energy, ascendant (two Moonsign characters), hexerei (two
             Hexerei characters), moondrift, bond (has a Bond of Life), bond_30 (of at least 30% Max HP) or first_half (of the fight).
  full_only  Only at the stack limit, and then the bonus counts once.
  weapons    Only for wielders of these weapon types. elements: only for wielders of these elements.
  hexerei    Multiply the value by this when the party has two Hexerei characters.
  both       A list of {"on", "duration"} windows that all have to be open.
  team       Give it to the party, the active character or the others instead of the wielder. Copies don't stack. With "of" (hp, def
             or atk) the value is multiplied by that stat of the wielder, up to cap.
  within     Only during another window, e.g. {"on": "burst_cast", "duration": 16, "leaves": true}.
  count      Multiply by a party count (see party_count), up to max_count. at_least makes it all or nothing.
  per_1000_hp  Multiply by the holder's Max HP in thousands, up to cap if there is one.
  proc       Deal extra Physical damage worth this share of ATK (or HP with "scale": "hp"). chance, every_hits and max_hits limit
             it. ends deals it when that window closes instead of on a trigger.
  energy     Restore this much Energy. to: self (default) or others. delays: seconds after the trigger. cost: Energy lost first.
  bond       Gain a Bond of Life worth this share of Max HP (followed by the simulator).
  special    A passive with its own function, below or in gdu.five_star_passives.

Assumptions, because the in-game text doesn't settle them:
  - A bonus gained by hitting or reacting starts after that hit. A bonus gained by casting covers the cast's own hits.
  - Stacks share one timer unless the text says otherwise.
  - A chance to trigger is counted as credit, like Favonius: 50% means every second eligible hit.
  - Extra hits use the holder's sheet CRIT, no DMG Bonus except Physical, and the enemy's unreduced RES. A lasting extra hit
    lands at once.
  - Bonuses that need a kill, a sprint, damage taken, a weak point or a reaction that never happens here are left out. Those
    entries carry a "not_modelled" note.
"""
from __future__ import annotations

from types import SimpleNamespace
from typing import Dict, List

import numpy as np

from .constants import ATTACK_TYPE, DENDRO, ELEMENT, ELEMENT_NAMES, GEO, GROUP, HEXEREI, HYDRO, LUNAR, LUNAR_REACTION, NEUTRAL, STELLAR, TALENT
from .data import artifacts, character, has_nightsoul, is_liyue
from .mixed_reactions import DENDRO_REACTIONS, reaction_mask

ELEMENT_CODE = {name.lower(): code for code, name in ELEMENT_NAMES.items()}
SKILL_CASTS = ('skill', 'coda', 'windborne')
RULE_STATS = ('hp_pct', 'def_pct', 'add_hp', 'add_em', 'er', 'overload_dmg', 'superconduct_dmg', 'amp_dmg', 'add_atk', 'add_def', 'reaction_dmg', 'reaction_cr', 'reaction_cd')
# Healers whose heals reach only the active character, and those who heal the whole party. Qiqi's and Diona's heals aren't
# on the timeline, so passives that need healing don't trigger from them.
ACTIVE_HEALERS = ('Vody', 'Alyosha', 'Bennett')
PARTY_HEALERS = ('Xianyun', 'Escoffier', 'Furina')


def healing_reach(name):
    """Who a character's healing reaches: 'party', 'active' or nobody known."""
    if name in PARTY_HEALERS:
        return 'party'
    if name in ACTIVE_HEALERS:
        return 'active'
    script = character(name).get('script')
    return None if script is None else script.get('heals', 'active')


# Bonuses from casts and heals cover hits at the same moment. Bonuses from hits and reactions start afterwards.
INCLUSIVE = {'skill_cast', 'burst_cast', 'shield', 'other_skill_cast', 'healed', 'heals', 'particle', 'paid'}


def at_refinement(value, r):
    """The value at refinement r, for a number or a list of five."""
    return value[r - 1] if isinstance(value, list) else value


def _as_list(value):
    return value if isinstance(value, list) else [value]


# === Triggers =================================================================

def heal_times(tl, name) -> List[float]:
    """When this character is healed."""
    segments = [(start, end) for start, end, who in tl.on_field if who == name]
    out = []
    for healer, ability, t in tl.casts:
        if ability != 'heal':
            continue
        reach = healing_reach(healer)
        if reach == 'party' or healer == name:
            out.append(t)
        elif reach == 'active' and any(start <= t < end for start, end in segments):
            out.append(t)
    return sorted(out)


def hit_mask(tl, kinds) -> np.ndarray:
    """Hits of the given attack types, by anyone."""
    from .weapons import _is_ca

    a = tl.arrays
    attack = a['group'] == GROUP['na']
    charged = _is_ca(tl) & attack
    plunge = attack & (a['attack_type'] == ATTACK_TYPE['plunge'])
    masks = {
        'normal': attack & ~charged & ~plunge,
        'charged': charged,
        'plunge': plunge,
        'skill': a['group'] == GROUP['skill'],
        'burst': a['group'] == GROUP['burst'],
        'elemental': a['element'] != NEUTRAL,
    }
    out = np.zeros(len(a['t']), dtype=bool)
    for kind in kinds:
        out |= masks[kind]
    return out


def open_window(tl, window, t) -> np.ndarray:
    """Whether a window of the whole team (burning, moondrift) is open at each time."""
    out = np.zeros(len(t), dtype=bool)
    for start, end in getattr(tl, 'windows', {}).get(('team', window), ()):
        out |= (t >= start) & (t <= end)
    return out


def _reactions_with(tl, elements, owner=None) -> List[float]:
    """Reactions involving one of the element pairs or single elements, by one character or the whole party."""
    out = []
    for t, name, first, second, _ in getattr(tl, 'scroll_reactions', ()):
        if owner is not None and name != owner:
            continue
        pair = {first, second}
        if any(set(want.split('+')) <= pair for want in elements):
            out.append(t)
    return out


def trigger_times(tl, i, on) -> np.ndarray:
    """Sorted times of one trigger for character i."""
    cache = tl.__dict__.setdefault('_passive_triggers', {})
    if (i, on) not in cache:
        cache[i, on] = np.array(sorted(_find_triggers(tl, i, on)), dtype=float)
    return cache[i, on]


def _find_triggers(tl, i, on):
    a = tl.arrays
    name = tl.names[i]
    if on == 'active_geo_hit':
        return a['t'][(a['owner'] == a['active_owner']) & (a['element'] == GEO) & np.isin(a['kind'], (TALENT, STELLAR, LUNAR))]
    if on in ('lunar_crystallize_hit', 'lunar_bloom_hit'):
        return a['t'][(a['owner'] == i) & reaction_mask(tl, [on[:-len('_hit')]])]
    if on == 'burning_or_dendro_on_burning':
        own = (a['owner'] == i) & (a['element'] == DENDRO) & (a['kind'] == TALENT)
        burning = open_window(tl, 'burning', a['t'])
        return [*a['t'][own & burning], *trigger_times(tl, i, 'reaction:burning')]
    if on.endswith('hit') and on != 'lunar_hit':
        own = (a['owner'] == i) & np.isin(a['kind'], (TALENT, STELLAR)) & (a['group'] != GROUP['none'])
        if on == 'offfield_hit':
            own &= a['active_owner'] != i
        elif on == 'elemental_normal_hit':
            own &= hit_mask(tl, ['normal']) & (a['element'] != NEUTRAL)
        elif on != 'hit':
            own &= hit_mask(tl, [on[:-len('_hit')]])
        return a['t'][own]
    if on == 'skill_cast':
        return [t for who, ability, t in tl.casts if who == name and ability in SKILL_CASTS]
    if on == 'burst_cast':
        return [t for who, ability, t in tl.casts if who == name and ability == 'burst']
    if on == 'other_skill_cast':
        return [t for who, ability, t in tl.casts if who != name and ability in SKILL_CASTS]
    if on == 'reaction':
        return tl.triggers.get(name, []) + getattr(tl, 'other_triggers', {}).get(name, [])
    if on.startswith(('reaction:', 'party_reaction:')):
        whose, wanted = on.split(':')
        kinds = DENDRO_REACTIONS if wanted == 'dendro' else tuple(wanted.split(','))
        return [t for t, who, reaction in tl.mixed_reactions if reaction.startswith(kinds) and (who == name or whose == 'party_reaction')]
    if on == 'lunar_hit':
        own = (a['kind'] == LUNAR) & (a['owner'] == i)
        shared = np.array([name in c for c in tl.contributors], dtype=bool) & (a['kind'] == LUNAR_REACTION)
        return a['t'][own | shared]
    if on == 'electro_reaction':
        return _reactions_with(tl, ('electro',), name)
    if on.endswith('_reaction_no_geo'):
        # Reactions of one element, except Crystallize.
        first = on.split('_')[0]
        return _reactions_with(tl, [f'{first}+{other}' for other in ELEMENT_CODE if other not in (first, 'geo')], name)
    if on == 'party_pyro_reaction':
        return _reactions_with(tl, ('pyro',))
    if on == 'charged_or_crystallize':
        return _reactions_with(tl, ('electro+hydro', 'geo'), name)
    if on == 'party_crystallize':
        return [*_reactions_with(tl, ('geo',)), *trigger_times(tl, i, 'party_reaction:crystallize,lunar_crystallize')]
    if on == 'shield':
        starts = [start for start, _ in getattr(tl, 'windows', {}).get((name, 'shield'), ())]
        return starts + [t for who, ability, t in tl.casts if who == name and ability == 'shield']
    if on == 'bond_gain':
        return getattr(tl, 'bond_gains', {}).get(name, [])
    if on == 'healed':
        return heal_times(tl, name)
    if on == 'heals':
        return [t for who, ability, t in tl.casts if who == name and ability == 'heal']
    if on == 'bond_change':
        return getattr(tl, 'bond_changes', {}).get(name, [])
    if on == 'hp_change':
        return getattr(tl, 'hp_changes', {}).get(name, [])
    if on == 'hp_loss':
        return getattr(tl, 'hp_losses', {}).get(name, [])
    if on == 'particle':
        # Particles reach the party, but only the active character picks them up.
        segments = [(start, end) for start, end, who in tl.on_field if who == name]
        return [p[0] for p in tl.particles if any(start <= p[0] < end for start, end in segments)]
    if on == 'swap_in':
        # Blazing Lionfang needs five seconds off field first. The fight's opening does not count.
        out = []
        left = np.inf
        for start, end, who in sorted(tl.on_field):
            if who == name:
                if start - left >= 5.:
                    out.append(start)
                left = end
        return out
    if on == 'on_field_4s':
        return _field_ticks(tl, name, 4.)
    if on == 'paid':
        # Shimenawa's Reminiscence. Without an Energy ledger, every eligible Skill counts as paid.
        if getattr(tl, 'energy_events', None):
            return [e['t'] for e in tl.resource_events if e['character'] == name and e['resource'] == 'Shimenawa']
        return accepted(trigger_times(tl, i, 'skill_cast'), 10.)
    raise ValueError(f'Unknown passive trigger {on!r}')


def _field_ticks(tl, name, period):
    """Times when the total time spent on field reaches each multiple of the period."""
    out = []
    spent = 0.
    for start, end, who in sorted(tl.on_field):
        if who != name:
            continue
        end = min(end, tl.fight)
        tick = (np.floor(spent / period + 1e-9) + 1.) * period
        while start + tick - spent <= end:
            out.append(start + tick - spent)
            tick += period
        spent += max(0., end - start)
    return out


def accepted(times, icd, chance=1.) -> list:
    """The triggers that count, given a cooldown and a chance."""
    out = []
    credit = 0.
    for t in times:
        if out and t - out[-1] < icd - 1e-9:
            continue
        credit += chance
        if credit >= 1. - 1e-9:
            out.append(t)
            credit = 0.
    return out


def windows(tl, i, gate, r=1) -> list:
    """(start, end) of each window opened by a gate. A new window replaces the one before it."""
    starts = np.sort(np.concatenate([trigger_times(tl, i, on) for on in _as_list(gate['on'])]))
    starts = accepted(starts, at_refinement(gate.get('icd', 0.), r))
    out = []
    for k, start in enumerate(starts):
        end = start + gate['duration']
        if k + 1 < len(starts):
            end = min(end, starts[k + 1])
        if gate.get('leaves'):
            field = [stop for begin, stop, who in tl.on_field if who == tl.names[i] and begin <= start < stop]
            end = min(end, field[0] if field else start)
        out.append((start, end))
    return out


# === Stacks and conditions ====================================================

def stack_counts(events, t, duration, cap, timer='shared', inclusive=False) -> np.ndarray:
    """Stacks held at each time in t. events is a sorted list of (time, stacks gained)."""
    if not len(events):
        return np.zeros(len(t))
    times = np.array([x for x, _ in events], dtype=float)
    gains = np.array([g for _, g in events], dtype=float)
    seen = np.searchsorted(times, t, side='right' if inclusive else 'left')
    if timer == 'independent':
        total = np.concatenate([[0.], np.cumsum(gains)])
        expired = np.searchsorted(times, t - duration, side='left')
        return np.minimum(cap, total[seen] - total[np.minimum(expired, seen)])
    held = []
    count = 0.
    last = -np.inf
    for x, gain in zip(times, gains):
        if timer == 'decay':
            if np.isfinite(last):
                count = max(0., count - np.floor((x - last) / duration + 1e-9))
        elif x - last > duration:
            count = 0.
        count = min(cap, count + gain)
        held.append(count)
        last = x
    index = np.maximum(seen - 1, 0)
    count = np.where(seen > 0, np.array(held)[index], 0.)
    age = np.where(seen > 0, t - times[index], np.inf)
    if timer == 'decay':
        lost = np.where(seen > 0, np.floor(np.where(seen > 0, age, 0.) / duration + 1e-9), 0.)
        return np.maximum(0., count - lost)
    return np.where(age <= duration, count, 0.)


def shield_mask(tl, i) -> np.ndarray:
    """Whether character i is on field behind Diona's, Zhongli's or C4 Yanfei's shield, assumed unbroken."""
    from .stygian import _diona_shields, _zhongli_shields
    from .weapons import window_mask

    t = tl.arrays['t']
    ev = SimpleNamespace(tl=tl, scenario=tl.scenario)
    out = np.zeros(len(t), dtype=bool)
    for start, end, _ in (*_diona_shields(ev), *_zhongli_shields(ev)):
        out |= (t >= start) & (t <= end)
    if 'Yanfei' in tl.names:
        shields = [x for who, ability, x in tl.casts if (who, ability) == ('Yanfei', 'shield')]
        out |= window_mask(t, shields, character('Yanfei')['constellations']['c4_shield_s'])
    for (_, window), spans in getattr(tl, 'windows', {}).items():
        if window == 'shield':
            for start, end in spans:
                out |= (t >= start) & (t <= end)
    return out & (tl.arrays['active_owner'] == i)


def condition(tl, i, when) -> np.ndarray:
    from .weapons import zero_energy_mask

    a = tl.arrays
    if when == 'on_field':
        return a['active_owner'] == i
    if when == 'off_field':
        return a['active_owner'] != i
    if when == 'shielded':
        return shield_mask(tl, i)
    if when == 'unshielded':
        return ~shield_mask(tl, i)
    if when == 'hexerei':
        return np.full(len(a['t']), sum(n in HEXEREI for n in tl.names) >= 2)
    if when == 'moondrift':
        return open_window(tl, 'moondrift', a['t'])
    if when in ('bond', 'bond_30'):
        levels = getattr(tl, 'bond_levels', {}).get(tl.names[i], [])
        times = np.array([x for x, _ in levels])
        bond = np.array([0.] + [level for _, level in levels])[np.searchsorted(times, a['t'], side='left')]
        return bond >= .3 if when == 'bond_30' else bond > 1e-6
    if when == 'zero_energy':
        return zero_energy_mask(tl, tl.names[i], a['t'])
    if when == 'ascendant':
        return np.full(len(a['t']), tl.ascendant)
    if when == 'off_field_3s':
        # Aubade of Morningstar and Moon lasts until its wearer has been on field for three seconds.
        out = np.ones(len(a['t']), dtype=bool)
        for start, end, who in tl.on_field:
            if who == tl.names[i]:
                out &= ~((a['t'] >= start + 3.) & (a['t'] < end))
        return out
    if when == 'first_half':
        return a['t'] < tl.fight / 2.
    raise ValueError(f'Unknown passive condition {when!r}')


def party_count(tl, name, what) -> float:
    if what == 'liyue':
        return sum(is_liyue(n) for n in tl.names)
    if what == 'hydro':
        return sum(ELEMENT[n] == HYDRO for n in tl.names)
    if what == 'same_element':
        return sum(ELEMENT[n] == ELEMENT[name] for n in tl.names)
    if what == 'elements':
        return len({ELEMENT[n] for n in tl.names})
    if what == 'natlan_or_other_element':
        return sum(has_nightsoul(n) or ELEMENT[n] != ELEMENT[name] for n in tl.names)
    if what == 'party_energy':
        return sum(character(n)['energy_cost'] for n in tl.names)
    if what == 'energy_up_to_60':
        return float(40 < character(name)['energy_cost'] <= 60)
    if what == 'energy_up_to_40':
        return float(character(name)['energy_cost'] <= 40)
    raise ValueError(f'Unknown party count {what!r}')


def _events(tl, i, rule, r):
    """Sorted (time, stacks gained) for a rule. Each trigger type keeps its own cooldown when "each" is set."""
    icd = at_refinement(rule.get('icd', 0.), r)
    chance = at_refinement(rule.get('chance', 1.), r)
    triggers = _as_list(rule['on'])
    gains = _as_list(rule.get('gain', 1))
    if rule.get('each'):
        gains = gains * len(triggers) if len(gains) == 1 else gains
        icds = rule.get('icds', [icd] * len(triggers))
        rows = [(x, gain) for on, gain, wait in zip(triggers, gains, icds) for x in accepted(trigger_times(tl, i, on), wait, chance)]
        return sorted(rows)
    times = np.sort(np.concatenate([trigger_times(tl, i, on) for on in triggers]))
    return [(x, gains[0]) for x in accepted(times, icd, chance)]


def rule_stacks(tl, i, rule, r) -> np.ndarray:
    """How many stacks of a rule are active at each hit, before hit filters."""
    t = tl.arrays['t']

    def count(events, times):
        if 'on' not in rule:
            return np.ones(len(times))
        inclusive = set(_as_list(rule['on'])) <= INCLUSIVE
        return stack_counts(events, times, rule.get('duration', np.inf), rule.get('stacks', 1),
                            rule.get('timer', 'shared'), inclusive)

    events = _events(tl, i, rule, r) if 'on' in rule else []
    if 'within' in rule:
        amount = np.zeros(len(t))
        for start, end in windows(tl, i, rule['within'], r):
            inside = (t >= start) & (t <= end)
            amount[inside] = count([e for e in events if start <= e[0] <= end], t[inside])
    else:
        amount = count(events, t)
    if rule.get('full_only'):
        amount = (amount >= rule['stacks']).astype(float)
    if 'weapons' in rule:
        amount = amount * (character(tl.names[i])['weapon_type'] in rule['weapons'])
    if 'elements' in rule:
        amount = amount * (ELEMENT_NAMES[ELEMENT[tl.names[i]]].lower() in rule['elements'])
    if 'hexerei' in rule and condition(tl, i, 'hexerei').any():
        amount = amount * rule['hexerei']
    for part in rule.get('both', ()):
        ons = _as_list(part['on'])
        starts = [(x, 1) for on in ons for x in trigger_times(tl, i, on)]
        amount = amount * stack_counts(sorted(starts), t, part['duration'], 1, inclusive=set(ons) <= INCLUSIVE)
    for when in _as_list(rule.get('when', [])):
        amount = amount * condition(tl, i, when)
    if 'count' in rule:
        number = party_count(tl, tl.names[i], rule['count'])
        if 'at_least' in rule:
            number = float(number >= rule['at_least'])
        amount = amount * min(number, rule.get('max_count', np.inf))
    return amount


def _filtered(tl, rule) -> np.ndarray:
    a = tl.arrays
    mask = np.ones(len(a['t']), dtype=bool)
    if 'hits' in rule:
        mask &= hit_mask(tl, rule['hits']) & (a['kind'] == TALENT)
    if 'element' in rule:
        mask &= a['element'] == ELEMENT_CODE[rule['element']]
    if 'aura' in rule:
        mask &= np.isin(a['aura'], [ELEMENT_CODE[e] + 1 for e in rule['aura']])
    if 'reactions' in rule:
        mask &= reaction_mask(tl, rule['reactions'])
    return mask


# === Bonuses ==================================================================

def rule_effects(tl, i, rules, r=1) -> Dict[str, np.ndarray]:
    """Per-hit bonuses for one holder. Rules that depend on final stats wait for late_effects."""
    from .weapons import zero_effects

    out = zero_effects(len(tl.arrays['t']))
    for rule in rules:
        if 'special' in rule:
            if rule['special'] in _SPECIAL:
                _SPECIAL[rule['special']](tl, i, rule, r, out)
            continue
        # The simulator tracks ER for Energy. Here it only feeds passives that read ER.
        if 'stat' not in rule or 'per_1000_hp' in rule or rule.get('to') == 'party' or 'team' in rule:
            continue
        bonus = at_refinement(rule['value'], r) * rule_stacks(tl, i, rule, r)
        if 'cap' in rule:
            bonus = np.minimum(bonus, at_refinement(rule['cap'], r))
        if 'every' in rule:
            bonus = bonus * _spaced(tl, i, rule)
        out[rule['stat']] += bonus * _filtered(tl, rule)
    return out


def _spaced(tl, i, rule):
    """Only the first eligible hit in each cooldown, plus any within 0.1 s of it (Cinnabar Spindle)."""
    a = tl.arrays
    t = a['t']
    eligible = _filtered(tl, rule) & (a['owner'] == i)
    starts = accepted(t[eligible], rule['every'])
    out = np.zeros(len(t))
    for start in starts:
        out[eligible & (t >= start) & (t <= start + .1)] = 1.
    return out


def late_effects(tl, i, rules, r, x) -> None:
    """Bonuses that read the holder's Max HP or CRIT Rate, applied once those are known."""
    for rule in rules:
        if rule.get('special') == 'royal':
            x['cr'] = x['cr'] + royal_crit(x['cr'], at_refinement(rule['value'], r))
        elif rule.get('special') == 'bond':
            t = tl.arrays['t']
            cleared = rule['hp_share'] * x['hp'] / 1000.
            bonus = np.minimum(at_refinement(rule['cap'], r), at_refinement(rule['value'], r) * cleared)
            events = [(s, 1) for s in bond_clears(tl, i, rule['icd'])]
            live = stack_counts(events, t, rule['duration'], 1, inclusive=True)
            x['talent'] = x['talent'] + bonus * live * hit_mask(tl, ['elemental'])
        elif 'per_1000_hp' in rule:
            bonus = at_refinement(rule['value'], r) * x['hp'] / 1000.
            if 'cap' in rule:
                bonus = np.minimum(at_refinement(rule['cap'], r), bonus)
            x[rule['stat']] = x[rule['stat']] + bonus * rule_stacks(tl, i, rule, r) * _filtered(tl, rule)


def royal_crit(base, per_stack, cap=5):
    """Average CRIT Rate from the Royal weapons: a stack per hit, all lost on a CRIT.

    The stack count is a Markov chain. This is its long-run average, given the CRIT Rate from everything else.
    """
    base = np.clip(base, 0., 1.)
    chances = [np.minimum(1., base + k * per_stack) for k in range(cap + 1)]
    weight = np.ones_like(base)
    total = np.zeros_like(base)
    bonus = np.zeros_like(base)
    for k, chance in enumerate(chances):
        share = weight / np.maximum(chance, 1e-9) if k == cap else weight
        total = total + share
        bonus = bonus + share * k * per_stack
        weight = weight * (1. - chance)
    return bonus / total


def bond_clears(tl, i, icd):
    """When a Bond of Life from the holder's Skill is healed away."""
    heals = heal_times(tl, tl.names[i])
    out = []
    for cast in accepted(trigger_times(tl, i, 'skill_cast'), icd):
        heal = next((h for h in heals if h >= cast), None)
        if heal is not None:
            out.append(heal)
    return out


def symbol_windows(tl, i, limit=3, lifetime=30., icd=15.):
    """(time, symbols spent) for the healing weapons: a symbol per heal given or taken, spent by a Skill or Burst."""
    heals = np.unique(np.concatenate([trigger_times(tl, i, 'healed'), trigger_times(tl, i, 'heals')]))
    uses = np.sort(np.concatenate([trigger_times(tl, i, 'skill_cast'), trigger_times(tl, i, 'burst_cast')]))
    out = []
    spent = -np.inf
    for use in uses:
        if out and use - out[-1][0] < icd - 1e-9:
            continue
        held = np.sum((heals > spent) & (heals <= use) & (heals >= use - lifetime))
        if held:
            out.append((use, min(limit, int(held))))
            spent = use
    return out


def _symbols(tl, i, rule, r, out):
    stacks = stack_counts(symbol_windows(tl, i), tl.arrays['t'], 10., 3, inclusive=True)
    for stat in ('em', 'atk'):
        if stat in rule:
            out[stat] += at_refinement(rule[stat], r) * stacks
    if 'talent' in rule:
        out['talent'] += at_refinement(rule['talent'], r) * stacks * hit_mask(tl, ['elemental'])


def _echoes(tl, i, rule, r, out):
    """Echoes of an Offering. 36% chance, +20% per failure: one Normal Attack in 1.99 on average."""
    chance = rule['chance']
    reach = 1.
    expected = 0.
    while reach > 1e-9:
        expected += reach
        reach *= 1. - min(1., chance)
        chance += rule['chance_step']
    out['add_atk'] += rule['value'] / expected * _filtered(tl, rule)


def _alley_hunter(tl, i, rule, r, out):
    """DMG builds up each second off field, and fades each second after four on field."""
    t = tl.arrays['t']
    rise = at_refinement(rule['value'], r)
    cap = at_refinement(rule['cap'], r)
    fall = 2. * rise
    level = 0.
    previous = 0.
    for start, end, who in sorted(tl.on_field):
        if who != tl.names[i]:
            continue
        away = (t >= previous) & (t < start)
        out['talent'][away] += np.minimum(cap, level + rise * np.floor(t[away] - previous))
        level = min(cap, level + rise * np.floor(start - previous))
        here = (t >= start) & (t < end)
        out['talent'][here] += np.maximum(0., level - fall * np.ceil(np.maximum(0., t[here] - start - 4.)))
        level = max(0., level - fall * np.ceil(max(0., min(end, tl.fight) - start - 4.)))
        previous = end
    away = t >= previous
    out['talent'][away] += np.minimum(cap, level + rise * np.floor(t[away] - previous))


def _fading_twilight(tl, i, rule, r, out):
    """Three states in turn, moving on when a hit lands, at most every seven seconds."""
    switches = accepted(trigger_times(tl, i, 'hit'), rule['icd'])
    state = np.searchsorted(switches, tl.arrays['t'], side='left') % 3
    out['talent'] += np.array([at_refinement(v, r) for v in rule['states']])[state]


def _nymph(tl, i, rule, r, out):
    """Nymph's Dream: one stack per attack type that hit in the last eight seconds."""
    t = tl.arrays['t']
    kinds = ('normal_hit', 'charged_hit', 'plunge_hit', 'skill_hit', 'burst_hit')
    stacks = sum(stack_counts([(x, 1) for x in trigger_times(tl, i, on)], t, rule['duration'], 1) for on in kinds)
    stacks = np.minimum(3, stacks).astype(int)
    out['atk'] += np.array([0.] + rule['atk_by_stack'])[stacks]
    out['talent'] += np.array([0.] + rule['hydro_by_stack'])[stacks] * (tl.arrays['element'] == HYDRO)


def _husk(tl, i, rule, r, out):
    """Husk of Opulent Dreams: stacks from Geo hits on field, and one every three seconds off field."""
    a = tl.arrays
    own_geo = (a['owner'] == i) & (a['element'] == GEO) & (a['active_owner'] == i)
    gains = accepted(a['t'][own_geo], .3)
    previous = 0.
    segments = [(start, end) for start, end, who in sorted(tl.on_field) if who == tl.names[i]]
    for start, end in segments + [(tl.fight, tl.fight)]:
        gains.extend(np.arange(previous + 3., start, 3.))
        previous = end
    stacks = stack_counts([(x, 1) for x in sorted(gains)], a['t'], rule['duration'], rule['stacks'], 'decay')
    out['def_pct'] += rule['value'] * stacks
    out['talent'] += rule['value'] * stacks * (a['element'] == GEO)


def _reverie(tl, i, rule, r, out):
    """Unfinished Reverie: full bonus at the start, fading once nothing has burned for some seconds, back while something burns."""
    t = tl.arrays['t']
    spans = getattr(tl, 'windows', {}).get(('team', 'burning'), ())
    levels = []
    level = rule['value']
    burned = 0.
    for second in range(int(tl.fight) + 1):
        if any(start < second + 1. and end > second for start, end in spans):
            burned = second + 1.
            level = min(rule['value'], level + rule['fade_per_s'])
        elif second >= burned + rule['hold_s']:
            level = max(0., level - rule['fade_per_s'])
        levels.append(level)
    out['talent'] += np.array(levels)[np.minimum(t.astype(int), len(levels) - 1)]


def _deep_galleries(tl, i, rule, r, out):
    """Finale of the Deep Galleries: at zero Energy, Normal and Burst DMG rise, each blocked by dealing the other."""
    t = tl.arrays['t']
    empty = condition(tl, i, 'zero_energy')
    for kind, blocker in (('normal', 'burst_hit'), ('burst', 'normal_hit')):
        blocked = stack_counts([(x, 1) for x in trigger_times(tl, i, blocker)], t, rule['block_s'], 1) > 0
        out['talent'] += rule['value'] * (empty & ~blocked & _filtered(tl, {'hits': [kind]}))


_SPECIAL = {
    'symbols': _symbols,
    'echoes': _echoes,
    'alley_hunter': _alley_hunter,
    'fading_twilight': _fading_twilight,
    'nymph': _nymph,
    'husk': _husk,
    'reverie': _reverie,
    'deep_galleries': _deep_galleries,
}
SPECIAL_RULES = frozenset(_SPECIAL) | {'royal', 'bond', 'em_to_er'}


def add_special(functions) -> None:
    """Register passives written in another module."""
    global SPECIAL_RULES
    _SPECIAL.update(functions)
    SPECIAL_RULES = SPECIAL_RULES | frozenset(functions)


def apply_party_rules(tl, holders, stats) -> None:
    """Elemental DMG bonuses shared with the party. holders lists (character index, rules, refinement).

    Copies of one passive don't stack, so the strongest wins for each source.
    """
    a = tl.arrays
    t = a['t']
    active_el = np.array([ELEMENT[n] for n in tl.names])[a['active_owner'].astype(int)]
    best = {}
    same_element = {}
    for i, rules, r in holders:
        for rule in rules:
            if rule.get('to') != 'party' or 'stat' not in rule:
                continue
            hex_active = bool(condition(tl, i, 'hexerei').any())
            val = at_refinement(rule['value'], r)
            if 'hexerei' in rule and hex_active:
                val = val * rule['hexerei']
            if rule.get('active_element_on_hexerei') and hex_active:
                wearer_el = ELEMENT_NAMES[ELEMENT[tl.names[i]]].lower()
                events = [(x, 1) for x in _shared_times(tl, i, rule, wearer_el)]
                inclusive = rule['on'] in INCLUSIVE
                live = stack_counts(events, t, rule['duration'], 1, inclusive=inclusive)
                for element, code in ELEMENT_CODE.items():
                    if code == NEUTRAL:
                        continue
                    if element == wearer_el:
                        mask = a['element'] == code
                    else:
                        mask = (a['element'] == code) & (active_el == code)
                    if not mask.any():
                        continue
                    bonus = val * live * mask
                    key = rule['source'], element
                    best[key] = np.maximum(best.get(key, 0.), bonus)
                    same_element[key] = rule.get('recipients') == 'same_element'
                continue
            for element in _shared_elements(tl, i, rule):
                events = [(x, 1) for x in _shared_times(tl, i, rule, element)]
                inclusive = rule['on'] in INCLUSIVE
                live = stack_counts(events, t, rule['duration'], 1, inclusive=inclusive)
                bonus = val * live * (a['element'] == ELEMENT_CODE[element])
                key = rule['source'], element
                best[key] = np.maximum(best.get(key, 0.), bonus)
                same_element[key] = rule.get('recipients') == 'same_element'
    for (source, element), bonus in best.items():
        for name, x in stats.items():
            if not same_element[source, element] or ELEMENT[name] == ELEMENT_CODE[element]:
                x['talent'] = x['talent'] + bonus


def apply_team_rules(tl, holders, stats, after_atk=False) -> None:
    """Bonuses a weapon gives to other characters ("team"). Those that grow with ATK wait until everyone's ATK is known."""
    best = {}
    for i, rules, r in holders:
        for k, rule in enumerate(rules):
            if 'team' not in rule or (rule.get('of') == 'atk') != after_atk:
                continue
            key = 'team rule', i, k, rule['source'], r
            cache = tl.__dict__.setdefault('_team_rules', {})
            if key not in cache:
                cache[key] = at_refinement(rule['value'], r) * rule_stacks(tl, i, rule, r) * _filtered(tl, rule)
            bonus = cache[key]
            if 'of' in rule:
                bonus = bonus * stats[tl.names[i]][rule['of']]
                if 'cap' in rule:
                    bonus = np.minimum(bonus, at_refinement(rule['cap'], r) * (cache[key] > 0.))
            for j, name in enumerate(tl.names):
                share = _team_share(tl, rule, i, j)
                stat = 'atk_pct' if rule['stat'] == 'atk' else rule['stat']
                place = name, stat, rule['source'], k
                best[place] = np.maximum(best.get(place, 0.), bonus * share)
    for (name, stat, _, _), bonus in best.items():
        stats[name][stat] = stats[name][stat] + bonus


def _team_share(tl, rule, i, j):
    """How much of a team bonus character j gets from holder i, at each hit."""
    active = tl.arrays['active_owner'] == j
    if rule['team'] == 'active':
        # Angelos' Heptades: Hexerei characters off field get half.
        half = rule.get('offfield_hexerei', 0.) * (tl.names[j] in HEXEREI) * condition(tl, i, 'hexerei')
        return np.where(active, 1., half)
    if rule['team'] == 'active_others':
        return active * float(i != j)
    return float(rule['team'] == 'party' or i != j)


def _shared_elements(tl, i, rule):
    if rule['on'] == 'skill_cast':
        return [ELEMENT_NAMES[ELEMENT[tl.names[i]]].lower()]
    return ['electro', 'cryo', 'hydro', 'pyro', 'anemo', 'geo'] if rule['on'] == 'electro_reaction' else ['cryo', 'electro', 'hydro', 'pyro']


def _shared_times(tl, i, rule, element):
    name = tl.names[i]
    if rule['on'] == 'skill_cast':
        only = rule.get('characters')
        return trigger_times(tl, i, 'skill_cast') if only is None or name in only else []
    if rule['on'] == 'electro_reaction':
        if element == 'electro':
            return trigger_times(tl, i, 'electro_reaction')
        return sorted(_reactions_with(tl, (f'electro+{element}',), name))
    # Archaic Petra. The wearer has to pick up the shard, taken as Crystallize happening while they are on field.
    segments = [(start, end) for start, end, who in tl.on_field if who == name]
    return sorted(x for x in _reactions_with(tl, (f'geo+{element}',)) if any(start <= x < end for start, end in segments))


# === Extra hits ===============================================================

def proc_hits(tl, i, rules, r):
    """(rows, share, scaling stat) for each extra-damage rule. Each extra hit is added to the row that triggered it."""
    a = tl.arrays
    t = a['t']
    out = []
    for rule in rules:
        if 'proc' not in rule:
            continue
        icd = at_refinement(rule.get('icd', 0.), r)
        if 'ends' in rule:
            times = [end for _, end in windows(tl, i, rule['ends'], r) if end < tl.fight]
        elif 'within' in rule:
            hits = np.sort(np.concatenate([trigger_times(tl, i, on) for on in _as_list(rule['on'])]))
            times = []
            for start, end in windows(tl, i, rule['within'], r):
                times.extend(accepted(hits[(hits > start) & (hits <= end)], icd)[:rule.get('max_hits')])
        else:
            times = [x for x, _ in _events(tl, i, rule, r)]
        if 'every_hits' in rule:
            times = times[rule['every_hits'] - 1::rule['every_hits']]
        rows = np.searchsorted(t, np.asarray(times, dtype=float) - 1e-9)
        rows = rows[rows < len(t)]
        share = np.full(len(rows), float(at_refinement(rule['proc'], r)))
        if 'cryo_proc' in rule:
            share[a['aura'][rows] == ELEMENT_CODE['cryo'] + 1] = at_refinement(rule['cryo_proc'], r)
        out.append((rows, share, rule.get('scale', 'atk')))
    return out


# === Energy ===================================================================

def simulated(rules) -> list:
    """Rules the simulator has to follow live, because they change Energy, Energy Recharge or a Bond of Life."""
    return [rule for rule in rules if 'energy' in rule or 'bond' in rule or rule.get('stat') == 'er']


def weapon_rules(name) -> list:
    from .weapons import weapon_data

    return weapon_data(name).get('rules', [])


def set_rules(key, mixed_pairs=()) -> list:
    """A set's conditional bonuses: two-piece ones for pairs and full sets, four-piece ones for full sets."""
    sets = artifacts()['sets']
    out = [rule for pair in mixed_pairs if pair != key for rule in sets[pair].get('rules_2pc', ())]
    if key:
        out += [*sets[key].get('rules_2pc', ()), *sets[key].get('rules', ())]
    return out


def simulated_sets() -> frozenset:
    return frozenset(k for k, v in artifacts()['sets'].items() if simulated(v.get('rules', ())))


from .five_star_passives import SPECIAL as FIVE_STAR_SPECIAL  # noqa: E402  (it needs the functions above)

add_special(FIVE_STAR_SPECIAL)
