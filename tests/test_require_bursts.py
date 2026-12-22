"""Scenario.require_bursts: a rotation sets an ER threshold; builds are raised to it, and a rotation whose threshold can't
be met scores 0 (the player's rule, 2026-11-26)."""
import copy
from dataclasses import replace

from gdu.characters import Member
from gdu.data import character
from gdu.optimizer import FightContext, _timeline, fit_er, initial_gear, normalize_gear
from gdu.rotation import BASELINE, default_plan

SC = replace(BASELINE, require_bursts=True, free_beams=True)
TEAM = [Member('Alyosha', 6, False), Member('Odette', 2, False), Member('Sandrone', 0, False), Member('Yae', 1, False)]


def low_er_gear(ctx):
    gear = [normalize_gear(g) for g in initial_gear(ctx)]
    for g in gear:
        g.rolls['er'] = 0
        if g.sands == 'er':
            g.sands = 'atk_pct'
    return gear


def test_fit_er_meets_every_burst_the_rotation_asks_for():
    ctx = FightContext(TEAM, default_plan(TEAM), SC)
    gear = low_er_gear(ctx)
    # The default claymore cannot make this opener reliably with one Favonius hit.
    # Use a legal ER weapon so raising ER alone still has a feasible solution.
    gear[ctx.names.index('Sandrone')].weapon = 'Skyward Pride'
    fitted = fit_er(ctx, copy.deepcopy(gear))
    assert ctx.ev(fitted).burst_shortfall() == 0
    assert not ctx.ev(fitted).unreliable_favonius()
    assert ctx.dps(gear) > 0   # scored as the build raised to the floor
    assert gear[0].rolls.get('er', 0) == 0   # dps() fits a copy; the caller's gear is unchanged


def test_fit_er_keeps_total_substat_rolls():
    ctx = FightContext(TEAM, default_plan(TEAM), SC)
    gear = low_er_gear(ctx)
    fitted = fit_er(ctx, copy.deepcopy(gear))
    for before, after in zip(gear, fitted):
        if after.sands == before.sands:
            assert sum(after.rolls.values()) == sum(before.rolls.values())


def test_unreachable_threshold_makes_the_rotation_unrealistic():
    cfg = character('Sandrone')
    old = cfg['energy_cost']
    try:
        cfg['energy_cost'] = 100000   # no ER can pay for this Burst
        _timeline.cache_clear()   # fights cached at the normal cost
        ctx = FightContext(TEAM, default_plan(TEAM), SC)
        assert ctx.dps(low_er_gear(ctx)) == 0.
    finally:
        cfg['energy_cost'] = old
        _timeline.cache_clear()


def test_off_by_default():
    ctx = FightContext(TEAM, default_plan(TEAM), BASELINE)
    assert ctx.ev(low_er_gear(ctx)).burst_factor() == 1.


def test_when_available_never_fails_a_burst():
    from gdu.rotation import WHEN_AVAILABLE
    plan = default_plan(TEAM)
    plan.q_every['Sandrone'] = WHEN_AVAILABLE
    ctx = FightContext(TEAM, plan, SC)
    gear = low_er_gear(ctx)
    ev = ctx.ev(gear)
    assert not any(n == 'Sandrone' for _, n in ev.counted_misses())
    assert ctx.dps(gear) > 0


def test_kit_burst_classes():
    from gdu.optimizer import cadences_for
    from gdu.rotation import WHEN_AVAILABLE
    assert cadences_for('Yae') == (0,)
    assert WHEN_AVAILABLE not in cadences_for('Tsaritsa') and WHEN_AVAILABLE not in cadences_for('Alyosha')
    assert WHEN_AVAILABLE in cadences_for('Sandrone') and WHEN_AVAILABLE in cadences_for('Danica')


def test_cadence_fit_never_lowers_a_result():
    from gdu.characters import Allocation
    from gdu.optimizer import _result, cadence_fit
    alloc = Allocation(tuple((m.name, m.cons, m.signature) for m in TEAM))
    ctx = FightContext(TEAM, default_plan(TEAM), SC)
    res = _result(alloc, ctx, low_er_gear(ctx), 'seed')
    out = cadence_fit(alloc, res, SC)
    assert out.dps >= res.dps
    assert cadence_fit(alloc, res, BASELINE) is res   # off without require_bursts


def test_fight_cache_stays_bounded_without_require_bursts():
    """FightContext keeps at most 8 scored fights in every scenario, not only under require_bursts."""
    ctx = FightContext(TEAM, default_plan(TEAM), replace(SC, require_bursts=False))
    gear = low_er_gear(ctx)
    for k in range(10):   # ten ER roll counts, more than the cache keeps
        g = copy.deepcopy(gear)
        g[0].rolls = {'er': k}   # a different ER is a different fight profile
        ctx.ev(g)
    assert len(ctx._ev_cache) <= 8
