"""Rotation screening by ER cost (#8) and diverse bounded beam search (#9).

Reads no files and writes no files. Operates on FightContext, Plan and Gear
using the shared simulator and evaluator.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, replace
from math import isfinite, inf
from time import perf_counter
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from .artifacts import budget, four_star_scales, roll_value
from .data import artifacts, character
from .evaluate import Gear, base_stats, roll_choices
from .rotation import WHEN_AVAILABLE


@dataclass(frozen=True)
class ErPrice:
    """Marginal team DPS cost of Energy Recharge for one team member."""
    name: str
    fixed: bool
    roll_cost: float
    er_step: float
    floor: float
    current_er: float
    current_rolls: int
    movable_rolls: int
    max_rolls_plain: int
    max_rolls_sands: int
    worn_er_sands: bool
    sands_er: float
    sands_cost: float
    cap: float


@dataclass(frozen=True)
class ScreenCandidate:
    """Screening record for one candidate rotation before full refitting."""
    plan: object
    raw_score: float
    er_delta: float
    adjusted_score: float
    fundable: bool
    had_misses: bool
    floors: Dict[str, float]


def _sands_options(name: str, gear: Gear) -> Tuple[str, ...]:
    from .optimizer import DEF_DAMAGE_KITS, HP_DAMAGE_KITS

    options = ['hp_pct' if name == 'Vody' else 'atk_pct', 'em']
    if name in HP_DAMAGE_KITS and 'hp_pct' not in options:
        options.append('hp_pct')
    if name in DEF_DAMAGE_KITS and 'def_pct' not in options:
        options.append('def_pct')
    if gear.sands != 'er' and gear.sands not in options:
        options.append(gear.sands)
    return tuple(options)


def _continuous_dps(ev, gear) -> float:
    """Continuous team DPS independent of boss kill-frame quantization or Burst penalties."""
    return float(ev.damage(gear).sum() / ev.tl.fight)


def raw_rotation_score(ev, gear) -> float:
    """Unpenalized rotation score on the current gear (dummy DPS or raw boss score)."""
    if ev.scenario.boss:
        return float(ev.boss_score_and_kill(gear)[0])
    return _continuous_dps(ev, gear)


def estimate_er_prices(ctx, gear) -> Dict[str, ErPrice]:
    """Estimate each member's marginal team DPS cost per ER roll and ER sands on incumbent gear.

    Fixed equipped artifacts (gear.artifact_stats is not None) are kept immutable:
    no freed-ER credit is assigned and their cap equals their current ER.
    """
    ev = ctx.ev(gear)
    base_cont = _continuous_dps(ev, gear)
    if ctx.scenario.boss and base_cont > 0.:
        boss_raw = raw_rotation_score(ev, gear)
        scale = boss_raw / base_cont if boss_raw > 0. else 1.
    else:
        scale = 1.

    b = budget(ctx.roll_budget)
    caps = ctx.er_cap(gear)
    sands_main_er = artifacts()['main_stats']['er']
    prices: Dict[str, ErPrice] = {}

    for i, (name, g) in enumerate(zip(ctx.names, gear)):
        stats = base_stats(name, g, ctx.holder, ctx.roll_budget)
        current_er = float(stats['er'])
        main_k, _, liquid_k = four_star_scales(g.artifact_set) if g.artifact_set else (1., 1., 1.)
        er_step = roll_value('er') * liquid_k
        zero_energy = character(name)['energy_cost'] == 0

        if g.artifact_stats is not None or zero_energy:
            prices[name] = ErPrice(
                name=name,
                fixed=True,
                roll_cost=0.,
                er_step=er_step,
                floor=current_er,
                current_er=current_er,
                current_rolls=0,
                movable_rolls=0,
                max_rolls_plain=0,
                max_rolls_sands=0,
                worn_er_sands=False,
                sands_er=0.,
                sands_cost=0.,
                cap=current_er,
            )
            continue

        def dps_for(piece: Gear) -> float:
            trial = list(gear)
            trial[i] = piece
            return _continuous_dps(ev, trial) * scale

        base_scaled = base_cont * scale
        choices = roll_choices(name)
        gains: Dict[str, float] = {}
        donor = next((k for k, v in g.rolls.items() if v > 0), None)
        if donor is not None:
            minus_rolls = dict(g.rolls)
            minus_rolls[donor] -= 1
            if not minus_rolls[donor]:
                del minus_rolls[donor]
            minus_piece = replace(g, rolls=minus_rolls)
            ref_dps = dps_for(minus_piece)
        else:
            minus_rolls = {}
            ref_dps = base_scaled

        for stat in (*choices, 'er'):
            if minus_rolls.get(stat, 0) < b['max_per_type']:
                plus_rolls = dict(minus_rolls)
                plus_rolls[stat] = plus_rolls.get(stat, 0) + 1
                gains[stat] = dps_for(replace(g, rolls=plus_rolls)) - ref_dps
            elif g.rolls.get(stat, 0) > 0:
                less = dict(g.rolls)
                less[stat] -= 1
                if not less[stat]:
                    del less[stat]
                gains[stat] = base_scaled - dps_for(replace(g, rolls=less))
            else:
                gains[stat] = 0.

        best_dmg = max((gains.get(stat, 0.) for stat in choices), default=0.)
        er_gain = gains.get('er', 0.)
        roll_cost = max(0., best_dmg - er_gain)

        worn_er_sands = g.sands == 'er'
        sands_er = sands_main_er * main_k
        if worn_er_sands:
            plain_options = _sands_options(name, g)
            best_plain = max(plain_options, key=lambda s: dps_for(replace(g, sands=s)))
            best_plain_dps = dps_for(replace(g, sands=best_plain))
            sands_cost = max(0., best_plain_dps - base_scaled)
            plain_no_er = replace(g, sands=best_plain, rolls={k: v for k, v in g.rolls.items() if k != 'er'})
        else:
            er_sands_dps = dps_for(replace(g, sands='er'))
            sands_cost = max(0., base_scaled - er_sands_dps)
            plain_no_er = replace(g, rolls={k: v for k, v in g.rolls.items() if k != 'er'})

        floor = float(base_stats(name, plain_no_er, ctx.holder, ctx.roll_budget)['er'])
        current_rolls = int(g.rolls.get('er', 0))
        max_rolls = min(b['max_per_type'], b['liquid'])
        prices[name] = ErPrice(
            name=name,
            fixed=False,
            roll_cost=roll_cost,
            er_step=er_step,
            floor=floor,
            current_er=current_er,
            current_rolls=current_rolls,
            movable_rolls=current_rolls,
            max_rolls_plain=max_rolls,
            max_rolls_sands=max_rolls,
            worn_er_sands=worn_er_sands,
            sands_er=sands_er,
            sands_cost=sands_cost,
            cap=float(caps[name]),
        )
    return prices


def er_need_cost(price: ErPrice, need: float) -> float:
    """Estimated team DPS cost of meeting an ER requirement above price.floor."""
    if not isfinite(need):
        return inf
    if price.fixed:
        return inf if need > price.current_er + 1e-8 else 0.
    if need > price.cap + 1e-8:
        return inf
    over = max(0., need - price.floor)
    if over <= 1e-9 or price.er_step <= 0.:
        return 0.
    plain_cap = price.max_rolls_plain * price.er_step
    plain = (price.roll_cost * (over / price.er_step)) if over <= plain_cap + 1e-9 else inf
    if price.sands_er <= 0.:
        return plain
    over_sands = max(0., over - price.sands_er)
    sands_cap = price.max_rolls_sands * price.er_step
    sands = (price.sands_cost + price.roll_cost * (over_sands / price.er_step)) if over_sands <= sands_cap + 1e-9 else inf
    return min(plain, sands)


def er_delta_cost(price: ErPrice, need: float, *, cadence: int) -> float:
    """Estimated DPS cost change (positive = costs DPS, negative = frees DPS) vs incumbent gear.

    Handles fixed gear, optional Bursts (WHEN_AVAILABLE), skipped Bursts (0),
    impossible deadlines (inf), sands changes, and bounds savings by movable ER.
    """
    if cadence == WHEN_AVAILABLE:
        return 0.
    if cadence == 0:
        need = 1.
    if price.fixed:
        if not isfinite(need) or need > price.current_er + 1e-8:
            return inf
        return 0.
    target_cost = er_need_cost(price, need)
    if not isfinite(target_cost):
        return inf
    incumbent_movable = (price.sands_cost if price.worn_er_sands else 0.) + price.movable_rolls * price.roll_cost
    baseline_cost = min(er_need_cost(price, price.current_er), incumbent_movable)
    delta = target_cost - baseline_cost
    return max(-incumbent_movable, delta)


def _probe_raised_gear(ctx, gear, floors, prices):
    """Build a quick ER-bumped copy of theory gear for one probe replay when misses are fundable."""
    from .optimizer import _copy_theory_gear, _raise_er

    probe = _copy_theory_gear(gear)
    changed = False
    for i, name in enumerate(ctx.names):
        need = floors.get(name, 1.)
        price = prices[name]
        if price.fixed or not isfinite(need) or need > price.cap + 1e-8:
            continue
        if need > price.current_er + 1e-6:
            changed |= _raise_er(ctx, name, probe[i], ctx.roll_budget, need + 1e-6)
    return probe if changed else None


def screen_rotation_candidate(members, plan, start_gear, scenario, quality, prices: Dict[str, ErPrice],
                              *, mode: str = 'er', probe_misses: bool = False) -> ScreenCandidate:
    """Score one rotation candidate without full refitting."""
    from .optimizer import FightContext, energy_requirements

    ctx = FightContext(members, plan, scenario, quality)
    ev = ctx.ev(start_gear)
    raw = raw_rotation_score(ev, start_gear)
    if mode == 'raw':
        return ScreenCandidate(plan, raw, 0., raw, True, bool(ev.counted_misses()), {})

    floors = energy_requirements(ctx, start_gear)
    misses = ev.counted_misses()
    fundable = True
    for name in ctx.names:
        cadence = plan.q_every.get(name, 1)
        if cadence <= 0:
            continue
        need = floors.get(name, 1.)
        price = prices[name]
        if not isfinite(need) or need > price.cap + 1e-8:
            fundable = False
            break
    if probe_misses and misses and fundable:
        # When an initially unfunded rotation is within reachable ER caps, probe once at the
        # estimated ER floor so missed Bursts (and their buffs) are represented in raw damage.
        probe = _probe_raised_gear(ctx, start_gear, floors, prices)
        if probe is not None:
            ev_probe = ctx.ev(probe)
            raw = raw_rotation_score(ev_probe, start_gear)
            floors = energy_requirements(ctx, probe)
            for name in ctx.names:
                cadence = plan.q_every.get(name, 1)
                if cadence <= 0:
                    continue
                need = floors.get(name, 1.)
                if not isfinite(need) or need > prices[name].cap + 1e-8:
                    fundable = False
                    break

    total_delta = 0.
    for name in ctx.names:
        cadence = plan.q_every.get(name, 1)
        need = floors.get(name, 1.) if cadence > 0 else 1.
        delta = er_delta_cost(prices[name], need, cadence=cadence)
        if not isfinite(delta):
            fundable = False
            total_delta = inf
            break
        total_delta += delta

    adjusted = (raw - total_delta) if fundable else -inf
    return ScreenCandidate(plan, raw, total_delta, adjusted, fundable, bool(misses), floors)


def rank_candidates(candidates: Sequence[ScreenCandidate], *, mode: str = 'er') -> List[ScreenCandidate]:
    """Order screened candidates best first, placing unfundable plans after fundable ones."""
    if mode == 'raw':
        return sorted(candidates, key=lambda c: c.raw_score, reverse=True)
    return sorted(candidates, key=lambda c: (c.fundable, c.adjusted_score, c.raw_score), reverse=True)


def shortlist_rotations(members, plans: Iterable, start_gear, scenario, quality, *,
                        mode: str = 'er', shortlist: int = 8,
                        prices: Optional[Dict[str, ErPrice]] = None,
                        probe_misses: bool = False) -> List[ScreenCandidate]:
    """Screen plans by raw damage or ER-adjusted score and return the ranked shortlist."""
    from .optimizer import FightContext

    if mode not in ('raw', 'er'):
        raise ValueError(f'Unknown screening mode: {mode}')
    if shortlist < 1:
        raise ValueError('shortlist must be positive')
    plans_list = list(plans)
    if not plans_list:
        return []
    if mode == 'er' and prices is None:
        base_ctx = FightContext(members, plans_list[0], scenario, quality)
        prices = estimate_er_prices(base_ctx, start_gear)
    screened = [
        screen_rotation_candidate(members, plan, start_gear, scenario, quality, prices or {},
                                  mode=mode, probe_misses=probe_misses)
        for plan in plans_list
    ]
    return rank_candidates(screened, mode=mode)[:shortlist]
