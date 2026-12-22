"""Five-star weapon passives that need more than one rule of gdu.passives.

Each function adds the bonuses of one weapon to the wielder's per-hit arrays. The numbers are in
data/unified/weapons/five_stars.json. This module reads the Timeline and writes nothing.
"""
from __future__ import annotations

import numpy as np

from .constants import HEXEREI
from .passives import _filtered, accepted, at_refinement, hit_mask, stack_counts, trigger_times


def has_hexerei(tl) -> bool:
    """Hexerei: Secret Rite needs two Hexerei characters in the party."""
    return sum(n in HEXEREI for n in tl.names) >= 2


def after(t, start, end):
    """Hits later than start, up to and including end."""
    return (t > start) & (t <= end)


def left_field(tl, i, start):
    """When the wielder next leaves the field, or the start itself if they aren't on it."""
    for begin, end, who in tl.on_field:
        if who == tl.names[i] and begin <= start < end:
            return end
    return start


def haran(tl, i, rule, r, out):
    """Haran Geppaku Futsu: teammates' Skills store up to two stacks, which the wielder's Skill turns into Normal Attack DMG."""
    t = tl.arrays['t']
    gains = np.array(accepted(trigger_times(tl, i, 'other_skill_cast'), .3))
    normals = hit_mask(tl, ['normal'])
    casts = trigger_times(tl, i, 'skill_cast')
    previous = -np.inf
    events = []
    for cast in casts:
        held = min(rule['stacks'], int(np.sum((gains > previous) & (gains <= cast))))
        previous = cast
        if held:
            events.append((cast, held))
    bonus = np.zeros(len(t))
    for start, held in events:
        bonus[(t >= start) & (t <= start + rule['duration'])] = held
    out['talent'] += at_refinement(rule['value'], r) * bonus * normals


def verdict(tl, i, rule, r, out):
    """Verdict: Seals from Crystallize raise Skill DMG and vanish just after a Skill hit."""
    t = tl.arrays['t']
    seals = [(x, 1) for x in accepted(np.unique(trigger_times(tl, i, 'party_crystallize')), rule['icd'])]
    held = []
    skill = _filtered(tl, {'hits': ['skill']}) & (tl.arrays['owner'] == i)
    bonus = np.zeros(len(t))
    cleared = np.inf
    k = 0
    for row in np.flatnonzero(skill):
        now = t[row]
        if now > cleared:
            held = [x for x in held if x > cleared]
            cleared = np.inf
        while k < len(seals) and seals[k][0] < now:
            held = (held + [seals[k][0]])[-rule['stacks']:]
            k += 1
        held = [x for x in held if now - x <= rule['duration']]
        bonus[row] = len(held)
        if held:
            cleared = min(cleared, now + rule['used_after'])
    out['talent'] += at_refinement(rule['value'], r) * bonus


def surfs_up(tl, i, rule, r, out):
    """Surf's Up: four stacks after a Skill. Normal hits use them up and Vaporize restores them, each once per 1.5 s."""
    t = tl.arrays['t']
    normal = trigger_times(tl, i, 'normal_hit')
    vaporize = np.array([x for x, who, first, second, _ in tl.scroll_reactions
                         if who == tl.names[i] and {first, second} == {'pyro', 'hydro'}], dtype=float)
    bonus = np.zeros(len(t))
    for start in accepted(trigger_times(tl, i, 'skill_cast'), rule['icd']):
        end = start + rule['duration']
        events = [(x, -1) for x in accepted(normal[(normal >= start) & (normal <= end)], rule['every'])]
        events += [(x, 1) for x in accepted(vaporize[(vaporize >= start) & (vaporize <= end)], rule['every'])]
        held = rule['stacks']
        since = start - 1e-9
        for moment, change in [*sorted(events), (end, 0)]:
            bonus[after(t, since, moment)] = held
            held = min(rule['stacks'], max(0, held + change))
            since = moment
    out['talent'] += at_refinement(rule['value'], r) * bonus * hit_mask(tl, ['normal'])


def tulaytullah(tl, i, rule, r, out):
    """Tulaytullah's Remembrance: Normal DMG rises every second and with every Normal hit after a Skill, until the wielder leaves."""
    t = tl.arrays['t']
    normal = trigger_times(tl, i, 'normal_hit')
    casts = trigger_times(tl, i, 'skill_cast')
    bonus = np.zeros(len(t))
    for k, start in enumerate(casts):
        end = min(start + rule['duration'], left_field(tl, i, start))
        if k + 1 < len(casts):
            end = min(end, casts[k + 1])
        hits = np.array(accepted(normal[(normal >= start) & (normal <= end)], rule['icd']))
        live = (t >= start) & (t <= end)
        steps = np.floor(t[live] - start) + 2. * np.searchsorted(hits, t[live], side='left')
        bonus[live] = np.minimum(rule['steps'], steps)
    out['talent'] += at_refinement(rule['value'], r) * bonus * hit_mask(tl, ['normal'])


def polar_star(tl, i, rule, r, out):
    """Polar Star: ATK by how many of the four attack types have hit in the last 12 s."""
    t = tl.arrays['t']
    kinds = ('normal_hit', 'charged_hit', 'skill_hit', 'burst_hit')
    held = sum(stack_counts([(x, 1) for x in trigger_times(tl, i, on)], t, rule['duration'], 1) for on in kinds).astype(int)
    levels = [0.] + [at_refinement(level, r) for level in rule['levels']]
    out['atk'] += np.array(levels)[held]


def silvershower(tl, i, rule, r, out):
    """Silvershower Heartstrings: Max HP by how many of the three Remedy conditions are met, and Burst CRIT Rate at three."""
    t = tl.arrays['t']
    held = np.zeros(len(t))
    for on, seconds in rule['lasts'].items():
        held += stack_counts([(x, 1) for x in trigger_times(tl, i, on)], t, seconds, 1, inclusive=True)
    levels = [0.] + [at_refinement(level, r) for level in rule['levels']]
    out['hp_pct'] += np.array(levels)[held.astype(int)]
    out['cr'] += at_refinement(rule['value'], r) * (held == 3) * hit_mask(tl, ['burst'])


def daybreak(tl, i, rule, r, out):
    """The Daybreak Chronicles: three DMG Bonuses that start full, fade every second and grow with each hit of their type."""
    t = tl.arrays['t']
    step = at_refinement(rule['value'], r)
    most = 6. * step
    shared = has_hexerei(tl)
    kinds = ('normal', 'skill', 'burst')
    hits = sorted((x, kind) for kind in kinds for x in accepted(trigger_times(tl, i, f'{kind}_hit'), .1))
    for kind in kinds:
        moments = np.array([0.] + [x for x, hit in hits if shared or hit == kind])
        level = most
        levels = [level]
        for before, now in zip(moments[:-1], moments[1:]):
            level = min(most, max(0., level - step * (now - before)) + step * (2. if shared else 1.))
            levels.append(level)
        # A hit doesn't benefit from the bonus it adds.
        seen = np.maximum(0, np.searchsorted(moments, t, side='left') - 1)
        bonus = np.maximum(0., np.array(levels)[seen] - step * (t - moments[seen]))
        out['talent'] += bonus * hit_mask(tl, [kind])


def disaster_and_remorse(tl, i, rule, r, out):
    """Disaster and Remorse: two bonuses that keep each other going. Normal and Charged hits extend the Skill and Burst one,
    and Skill and Burst hits extend the Normal and Charged one."""
    t = tl.arrays['t']
    value = at_refinement(rule['value'], r) * (rule['hexerei'] if has_hexerei(tl) else 1.)
    attacks = np.sort(np.concatenate([trigger_times(tl, i, 'normal_hit'), trigger_times(tl, i, 'charged_hit')]))
    talents = np.sort(np.concatenate([trigger_times(tl, i, 'skill_hit'), trigger_times(tl, i, 'burst_hit')]))
    for start in accepted(trigger_times(tl, i, 'skill_cast'), rule['icd']):
        last = min(start + rule['duration'], left_field(tl, i, start))
        for kinds, extenders in ((['normal', 'charged'], talents), (['skill', 'burst'], attacks)):
            end = start + rule['starts']
            for x in accepted(extenders[(extenders >= start) & (extenders <= last)], .1):
                if x > end:
                    break
                end += 1.
            live = (t >= start) & (t <= min(end, last))
            out['talent'] += value * live * hit_mask(tl, kinds)


def vivid_notions(tl, i, rule, r, out):
    """Vivid Notions: CRIT DMG for the Plunging Attack itself, and more for the first one after a Skill or Burst."""
    t = tl.arrays['t']
    plunges = trigger_times(tl, i, 'plunge_hit')
    live = np.zeros(len(t), dtype=bool)
    for start in np.sort(np.concatenate([trigger_times(tl, i, 'skill_cast'), trigger_times(tl, i, 'burst_cast')])):
        impact = plunges[(plunges >= start) & (plunges <= start + rule['duration'])]
        if len(impact):
            live |= (t >= start) & (t <= impact[0] + rule['used_after'])
    first = at_refinement(rule['value'], r)
    second = at_refinement(rule['after_cast'], r)
    out['cd'] += (first + second * live) * hit_mask(tl, ['plunge'])


SPECIAL = {
    'haran': haran,
    'verdict': verdict,
    'surfs_up': surfs_up,
    'tulaytullah': tulaytullah,
    'polar_star': polar_star,
    'silvershower': silvershower,
    'daybreak': daybreak,
    'disaster_and_remorse': disaster_and_remorse,
    'vivid_notions': vivid_notions,
}
