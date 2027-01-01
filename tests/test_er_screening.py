"""Unit tests for ER-cost rotation screening (#8). Reads no external files and writes no files."""
from copy import deepcopy
from dataclasses import replace
from math import inf, isfinite

import pytest

from gdu import optimizer as opt
from gdu.artifact_gap import as_stats
from gdu.characters import Allocation
from gdu.rotation import BASELINE, WHEN_AVAILABLE, default_plan
from gdu.rotation_search import (
    ScreenCandidate,
    er_delta_cost,
    er_need_cost,
    estimate_er_prices,
    rank_candidates,
    screen_rotation_candidate,
)


def _sample_team():
    alloc = Allocation((('Alyosha', 6, False), ('Odette', 2, False), ('Sandrone', 0, True), ('Yae', 1, False)))
    members = alloc.as_members()
    plan = replace(default_plan(members), sandrone_q_after=2)
    scenario = replace(BASELINE, require_bursts=True)
    ctx = opt.FightContext(members, plan, scenario)
    gear = opt._rebalance(ctx, opt.initial_gear(ctx))
    assert ctx.ev(gear).dps(gear) > 0.
    return alloc, members, plan, scenario, ctx, gear


def test_er_prices_bound_savings_handle_sands_optional_deadlines_and_fixed_gear():
    _, _, _, _, ctx, gear = _sample_team()
    prices = estimate_er_prices(ctx, gear)
    assert set(prices) == set(ctx.names)
    san = prices['Sandrone']
    assert not san.fixed
    assert san.roll_cost > 0.
    assert san.sands_cost > 0.
    assert san.cap >= san.current_er

    # Savings cannot exceed movable ER rolls (and worn ER sands if any).
    max_saving = (san.sands_cost if san.worn_er_sands else 0.) + san.movable_rolls * san.roll_cost
    # Dropping to 100% ER frees what the cheapest way to her current ER costs, which can be ER sands she does not wear.
    assert er_delta_cost(san, 1.0, cadence=0) == pytest.approx(-min(max_saving, er_need_cost(san, san.current_er)))
    assert er_delta_cost(san, 0.5, cadence=1) >= -max_saving - 1e-9

    # Optional Burst (WHEN_AVAILABLE) assigns zero speculative ER delta.
    assert er_delta_cost(san, 2.5, cadence=WHEN_AVAILABLE) == 0.
    assert er_delta_cost(san, 1.0, cadence=WHEN_AVAILABLE) == 0.

    # Impossible deadline or ER above cap is explicitly infinite.
    assert er_delta_cost(san, inf, cadence=1) == inf
    assert er_delta_cost(san, san.cap + 0.05, cadence=1) == inf

    # Changing to ER sands is priced when need exceeds plain-roll capacity.
    need_sands = san.floor + (san.max_rolls_plain + 2) * san.er_step
    assert need_sands <= san.cap
    sands_need_cost = er_need_cost(san, need_sands)
    assert isfinite(sands_need_cost)
    assert sands_need_cost >= san.sands_cost - 1e-9

    # Fixed equipped artifacts never get freed-roll credit and cannot exceed current ER.
    fixed_gear = [as_stats(n, g, ctx.holder) for n, g in zip(ctx.names, gear)]
    fixed_original = deepcopy(fixed_gear)
    fixed_prices = estimate_er_prices(ctx, fixed_gear)
    assert fixed_gear == fixed_original
    for n, p in fixed_prices.items():
        assert p.fixed
        assert p.movable_rolls == 0
        assert er_delta_cost(p, 1.0, cadence=0) == 0.
        assert er_delta_cost(p, p.current_er + 0.05, cadence=1) == inf


def test_initially_unfunded_rotation_becomes_viable_and_high_estimate_fails_replay():
    alloc, members, viable_plan, scenario, ctx, gear = _sample_team()
    # Incumbent skips Sandrone's Burst and has stripped ER on Sandrone.
    no_q_plan = replace(viable_plan, q_every={**viable_plan.q_every, 'Sandrone': 0})
    si = ctx.names.index('Sandrone')
    start_gear = deepcopy(gear)
    start_gear[si] = opt.strip_er(start_gear[si], 'high', name='Sandrone')
    inc_ctx = opt.FightContext(members, no_q_plan, scenario)
    incumbent = opt._result(alloc, inc_ctx, opt._rebalance(inc_ctx, start_gear), 'seed')
    assert incumbent.dps > 0.

    # Candidate viable_plan requires Sandrone's Burst, so it initially misses on incumbent.gear.
    cand_ctx = opt.FightContext(members, viable_plan, scenario)
    assert cand_ctx.ev(incumbent.gear).counted_misses()
    prices = estimate_er_prices(inc_ctx, incumbent.gear)
    screened = screen_rotation_candidate(members, viable_plan, incumbent.gear, scenario, 'high', prices, mode='er')
    assert screened.had_misses
    assert screened.fundable
    assert screened.adjusted_score > 0.

    # Unreliable Favonius candidate (sandrone_q_after=0) has a positive screening estimate
    # but fails full Favonius replay (scores 0 on replay); full replay must still select viable_plan.
    fav_fail_plan = replace(viable_plan, sandrone_q_after=0)
    fav_fail_screened = screen_rotation_candidate(members, fav_fail_plan, incumbent.gear, scenario, 'high', prices, mode='er')
    assert fav_fail_screened.raw_score > 0.

    # Impossible timing deadline is marked unfundable and never wins.
    impossible_plan = replace(viable_plan, sandrone_q_mode='ca', sandrone_q_after=9)
    impossible_screened = screen_rotation_candidate(members, impossible_plan, incumbent.gear, scenario, 'high', prices, mode='er')
    assert not impossible_screened.fundable
    assert impossible_screened.adjusted_score == -inf

    picked = opt._evaluate_rotation_candidates(
        alloc, incumbent, [impossible_plan, fav_fail_plan, viable_plan],
        scenario, 'high', rotation_screen='er', shortlist=3,
    )
    assert picked.plan == viable_plan
    assert picked.dps > incumbent.dps
    replay_ev = opt.FightContext(members, picked.plan, scenario).ev(picked.gear)
    assert replay_ev.dps(picked.gear) == pytest.approx(picked.dps)


def test_rank_candidates_orders_fundable_ahead_of_unfundable():
    _, _, plan, _, _, _ = _sample_team()
    p1 = replace(plan, sandrone_q_after=0)
    p2 = replace(plan, sandrone_q_after=1)
    c_bad = ScreenCandidate(p1, 999999., inf, -inf, False, True, {})
    c_good = ScreenCandidate(p2, 100000., 5000., 95000., True, False, {})
    ranked = rank_candidates([c_bad, c_good], mode='er')
    assert ranked[0].plan == p2
    assert ranked[1].plan == p1
