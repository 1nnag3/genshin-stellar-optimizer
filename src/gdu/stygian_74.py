"""Provisional 7.4 Dire encounters, scored over either simulator's hit timeline.

Encounter data comes from the December 3 Stygian leak summarized by GamesAndChill
(gamesandchill.com/es/leaks/genshin-impact-74-una-filtracion-detalla-tres-combates-de-la-conflagracion/).
No files are read or written. The timeline adapters supply RES-aware damage,
grouped-target coverage, shield availability and Geo ward depletion.
UndyingDerivative and Devourer name their own, later sources.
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


@dataclass(frozen=True)
class UndyingDerivative:
    """7.4 beta 2 Stellar Dire boss, also translated as Immortal Construct: Petrified Delusion.

    Rules from public research notes on the beta 2 game files (s-naveen/stellar-optimizer,
    tools/stygian/research/1015062.md, 2026-12-28); not confirmed by a second source. They replace
    the V1 leak card, which gave a 15 s stun at -50% RES when the shield broke.
    """
    name: str = 'Undying Derivative'
    hp: float = 38_414_388.
    pyro_res: float = .50
    other_res: float = .10
    shield_res_bonus: float = .50
    first_shield_s: float = 5.
    next_shield_s: float = 20.  # After the previous shield ends.
    shield_pay_s: float = 2.5  # Into the shield's entry: it pays HP and the layers appear.
    stellar_until_s: float = 4.6  # Into the entry: Radiance counts until then.
    entry_s: float = 6.
    shield_window_s: float = 35.  # After the entry.
    shield_pay_hp: float = .09
    layers: int = 9
    layer_hp: float = .04
    stellar_drop_layers: int = 2
    layer_break_hp: float = .01
    hit_heal_hp: float = .03
    stellar_hit_heal_hp: float = .01
    max_shields: int = 2
    finisher_s: float = 4.  # Estimated in the notes: from one layer left, or the window's end, to the heal.
    finisher_heal_hp: float = .15


def derivative_outcome(times, damage_at_res, in_stellar_field, *, hits_taken=0,
                       boss=UndyingDerivative(), limit=120.):
    """Score Undying Derivative on any simulator's timeline.

    hits_taken counts the damaging boss hits on an unshielded character per shield.
    Assumed: those hits are evenly spread over the shield window, shield damage never
    reaches HP, and breaking the last layer passes no overflow to HP.
    """
    times = np.asarray(times, dtype=float)
    in_field = np.asarray(in_stellar_field, dtype=bool)
    normal = damage_at_res({'pyro': boss.pyro_res, 'other': boss.other_res})
    shielded = damage_at_res({'pyro': boss.pyro_res + boss.shield_res_bonus,
                              'other': boss.other_res + boss.shield_res_bonus})

    def radiant(start, end):
        """Radiance on any hit in [start, end], or on the latest earlier hit when none lands then."""
        first = np.searchsorted(times, start, side='left')
        last = np.searchsorted(times, end, side='right')
        if first == last:
            first = max(0, first - 1)
        return bool(in_field[first:last].any())

    hp = boss.hp
    before = boss.hp
    entered = boss.first_shield_s
    shields = 0
    layers = 0
    layer = 0.
    finish_at = None
    boss_hits = []
    log = []
    for i, t in enumerate(times):
        if t >= limit:
            break
        if not layers and shields < boss.max_shields and t >= entered + boss.shield_pay_s:
            shields += 1
            before = hp
            layers = boss.layers
            if hp > boss.shield_pay_hp * boss.hp:
                hp -= boss.shield_pay_hp * boss.hp
            else:
                # Too little HP left to pay: it only puts up the layers that HP covers.
                layers = max(1, int(hp / (boss.layer_hp * boss.hp)))
            if radiant(entered + boss.shield_pay_s, entered + boss.stellar_until_s):
                dropped = min(boss.stellar_drop_layers, layers - 1)
                layers -= dropped
                hp -= dropped * boss.layer_break_hp * boss.hp
            layer = boss.layer_hp * boss.hp
            active = entered + boss.entry_s
            finish_at = active + boss.shield_window_s + boss.finisher_s
            boss_hits = [active + boss.shield_window_s * (k + .5) / hits_taken for k in range(hits_taken)]
        while layers and boss_hits and boss_hits[0] <= min(t, finish_at):
            hit_at = boss_hits.pop(0)
            heal = boss.stellar_hit_heal_hp if radiant(hit_at, hit_at) else boss.hit_heal_hp
            hp = min(before, hp + heal * boss.hp)
        if layers and t >= finish_at:
            hp = min(before, hp + boss.finisher_heal_hp * boss.hp)
            log.append(f'finisher_heal@{finish_at:.1f}')
            layers = 0
            entered = finish_at + boss.next_shield_s
        if layers:
            layer -= shielded[i]
            while layer <= 0. and layers > 0:
                layers -= 1
                hp -= boss.layer_break_hp * boss.hp
                layer += boss.layer_hp * boss.hp
            if layers == 1:
                finish_at = min(finish_at, max(t, entered + boss.entry_s) + boss.finisher_s)
            elif not layers:
                log.append(f'break@{entered:.1f}-{t:.1f}')
                entered = t + boss.next_shield_s
        else:
            hp -= normal[i]
        if hp <= 0.:
            return dict(kill=float(t), damage=boss.hp, log=tuple(log))
    return dict(kill=None, damage=max(0., boss.hp - hp), log=tuple(log))


@dataclass(frozen=True)
class Devourer:
    """7.5 Stygian Dire leak (2026-12-16): rough parameterized model; reaction count and cycle gap are assumed."""
    name: str = 'Devourer'
    hp: float = 45_308_172.
    hydro_res_offset: float = -.20
    normal_res: float = .10
    enraged_res: float = .30
    stunned_res: float = -.40
    first_summon_s: float = 10.
    summon_window_s: float = 25.
    stun_s: float = 15.
    stun_hp_loss: float = .10
    fail_heal_hp: float = .15
    cycle_gap_s: float = 5.


def devourer_outcome(times, damage_at_res, *, paralyze_s=15., boss=Devourer(), limit=120.):
    """Score the 7.5 Devourer under a chosen reaction-paralyze time (None = never paralysed)."""
    t = np.asarray(times)
    levels = {
        r: np.asarray(damage_at_res({'hydro': r + boss.hydro_res_offset, 'other': r}), dtype=float)
        for r in (boss.normal_res, boss.enraged_res, boss.stunned_res)
    }
    hp = boss.hp
    x = boss.first_summon_s
    segments = []
    cur = boss.normal_res
    start = 0.
    while x < limit:
        if paralyze_s is None:
            end = x + boss.summon_window_s
            segments.append((start, end, cur, 0.))
            start = end
            cur = boss.enraged_res
            segments.append((end, end, cur, boss.fail_heal_hp))
            x = end + boss.cycle_gap_s
            segments.append((start, x, cur, 0.))
            start = x
            cur = boss.normal_res
        else:
            hit = x + paralyze_s
            segments.append((start, hit, boss.normal_res, 0.))
            segments.append((hit, hit, boss.normal_res, -boss.stun_hp_loss))
            segments.append((hit, hit + boss.stun_s, boss.stunned_res, 0.))
            start = hit + boss.stun_s
            x = start + boss.cycle_gap_s
    segments.append((start, limit, cur, 0.))
    for a, b, res_val, jump in segments:
        if a >= limit:
            break
        if jump:
            hp = min(boss.hp, hp + jump * boss.hp)
            if hp <= 0.:
                return dict(kill=float(a), damage=boss.hp)
            continue
        mask = (t >= a) & (t < min(b, limit))
        dealt = np.cumsum(levels[res_val][mask])
        hit_idx = np.nonzero(dealt >= hp)[0]
        if len(hit_idx):
            return dict(kill=float(t[mask][hit_idx[0]]), damage=boss.hp)
        if len(dealt):
            hp -= float(dealt[-1])
    return dict(kill=None, damage=max(0., boss.hp - hp))


def glacial_wolf_outcome(times, elements, damage_at_res, swirls, *, boss=None, limit=120.):
    """Engine-agnostic adapter over gdu.wolf.evaluate for both Stellar and specialized timelines."""
    from . import wolf as W

    b = boss or W.Wolf()
    res_n, res_b = W.res_tables(b)
    d_n = damage_at_res(res_n)
    d_b = damage_at_res(res_b)
    pyro_anemo = np.isin(elements, ('pyro', 'anemo'))
    out = W.evaluate(times, d_n, d_b, pyro_anemo, swirls, b=b, limit=limit)
    return dict(kill=out['kill'], damage=out['share'] * b.hp, break_s=out['break_s'], converted=out['converted'])
