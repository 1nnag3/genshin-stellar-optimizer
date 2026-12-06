"""Provisional 7.4 Dire encounters, scored over either simulator's hit timeline.

Encounter data comes from the December 3 Stygian leak summarized by GamesAndChill
(gamesandchill.com/es/leaks/genshin-impact-74-una-filtracion-detalla-tres-combates-de-la-conflagracion/).
No files are read or written. The timeline adapters supply RES-aware damage,
grouped-target coverage, shield availability and Geo ward depletion.
"""
from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class Chizhang:
    name: str = 'Rulers of the Chizhang Mountains'
    hp_each: float = 19_870_494.
    own_res: float = .50
    other_res: float = .10
    charge_res: float = .80
    backlash: float = .05
    revive_s: float = 12.
    revive_hp: float = .20  # Assumed from the overworld twins, whose revive timer is different.
    first_charge: tuple[float, float] = (8., 10.)  # Assumed stagger, Yiji then Tianyu.
    charge_every: float = 16.  # Assumed interval; the leak describes frequent charges.

    @property
    def hp(self):
        return 2 * self.hp_each


def chizhang_outcome(times, elements, damage_at_res, *, cleave=None, shield_windows=(),
                      boss=Chizhang(), limit=120.):
    """Score Yiji (Pyro) and Tianyu (Cryo) on separate HP bars.

    The timeline supplies the per-hit fraction that also hits the secondary
    target and shield windows that are assumed to survive a matching charge.
    Target the higher-HP ruler to keep the twins within the revival window.
    Apply the recorded attacks to both twins without recalculating their auras.
    """
    elements = np.asarray(elements)
    coverage = np.zeros(len(times)) if cleave is None else np.asarray(cleave)
    ruler_elements = ('pyro', 'cryo')
    windows = tuple(shield_windows)
    damage = [
        [damage_at_res({element: boss.own_res + extra, 'geo': boss.own_res + extra,
                        'other': boss.other_res + extra})
         for extra in (0., boss.charge_res)]
        for element in ruler_elements
    ]
    events = [(t, 2, i) for i, t in enumerate(times) if t < limit]
    for ruler, first in enumerate(boss.first_charge):
        events.extend((t, ruler, -1) for t in np.arange(first, limit, boss.charge_every))
    events.sort()  # Charges resolve before hits at the same timestamp.

    hp = [boss.hp_each, boss.hp_each]
    fortified = [True, True]
    revive = [None, None]
    revivals = 0
    counters = [0, 0]
    kill = None
    for t, ruler, hit in events:
        for i, at in enumerate(revive):
            if at is not None and t >= at:
                hp[i] = boss.revive_hp * boss.hp_each
                fortified[i] = True  # Assumed that reviving restores the RES bonus.
                revive[i] = None
                revivals += 1
        before = hp.copy()
        if hit < 0:
            if hp[ruler] <= 0.:
                continue
            element = ruler_elements[ruler]
            guarded = any(start <= t < end and shield in ('geo', element) for start, end, shield in windows)
            fortified[ruler] = not guarded
            if guarded:
                hp[ruler] = max(0., hp[ruler] - boss.backlash * boss.hp_each)
                counters[ruler] += 1
        else:
            hits = [damage[i][fortified[i]][hit] for i in range(2)]
            primary = max(range(2), key=lambda i: (hp[i], hits[i], elements[hit] != ruler_elements[i]))
            secondary = 1 - primary
            hp[primary] = max(0., hp[primary] - hits[primary])
            hp[secondary] = max(0., hp[secondary] - hits[secondary] * coverage[hit])

        if not any(hp):
            kill = float(t)
            break
        for i, remaining in enumerate(hp):
            if remaining == 0. < before[i]:
                revive[i] = t + boss.revive_s

    # A twin can revive after the last player hit, so include it in final HP.
    for i, at in enumerate(revive):
        if kill is None and at is not None and at < limit:
            hp[i] = boss.revive_hp * boss.hp_each
            revivals += 1
    return dict(kill=kill, damage=boss.hp - sum(hp), remaining_hp=tuple(hp),
                revivals=revivals, counters=tuple(counters))


@dataclass(frozen=True)
class AncientTree:
    name: str = 'Calamity-Spawned Ancient Tree'
    hp: float = 40_917_311.
    geo_res: float = .30
    other_res: float = .10
    ward_u: float = 48.
    root_hp: float = .80
    root_after_s: float = 30.
    root_ward: float = .40
    regen_per_s: float = .12
    weakened_s: float = 12.
    weakened_res: float = .50


def ancient_tree_outcome(times, damage_at_res, shield_units, *, near=True, boss=AncientTree(), limit=120.):
    """Apply the initial Geo ward and one Taking Root phase.

    Assume the ward blocks HP damage and the breaking hit has no overflow.
    `near=True` assumes the player stays close enough to suppress regeneration.
    The leak does not give a repeat count or how long the jump takes.
    """
    normal = damage_at_res({'geo': boss.geo_res, 'other': boss.other_res})
    weakened = damage_at_res({'geo': boss.geo_res - boss.weakened_res,
                              'other': boss.other_res - boss.weakened_res})
    ward = boss.ward_u
    initial_break = None if ward > 0. else 0.
    root_at = None
    root_break = None
    weakened_until = 0.
    ward_updated = 0.
    hp = boss.hp
    kill = None
    for i, t in enumerate(times):
        if t >= limit:
            break
        if initial_break is not None and root_at is None and t >= initial_break + boss.root_after_s:
            root_at = initial_break + boss.root_after_s
            ward_updated = root_at
            ward = boss.root_ward * boss.ward_u
        if ward > 0.:
            if root_at is not None and not near:
                ward = min(boss.ward_u, ward + (t - ward_updated) * boss.regen_per_s * boss.ward_u)
                ward_updated = t
            ward -= shield_units[i]
            if ward <= 1e-9:
                ward = 0.
                if root_at is None:
                    initial_break = float(t)
                else:
                    root_break = float(t)
                    weakened_until = t + boss.weakened_s
            continue

        hp = max(0., hp - (weakened[i] if t < weakened_until else normal[i]))
        if hp <= 0.:
            kill = float(t)
            break
        if root_at is None and hp < boss.root_hp * boss.hp:
            root_at = float(t)
            ward_updated = t
            ward = boss.root_ward * boss.ward_u

    if kill is None and initial_break is not None and root_at is None:
        scheduled_root = initial_break + boss.root_after_s
        if scheduled_root < limit:
            root_at = scheduled_root
    return dict(kill=kill, damage=boss.hp - hp, initial_break=initial_break,
                root_at=root_at, root_break=root_break)
