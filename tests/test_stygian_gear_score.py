"""Compare boss search scores with direct Generic gear replays. No files are read or written by the tests."""
from dataclasses import replace

import pytest

from gdu import stygian
from gdu.optimizer import FightContext, initial_gear
from gdu.rotation import BASELINE, WHEN_AVAILABLE, Member, carry_plan, default_plan


def fight(scenario, sandrone_cons=0, cadence=WHEN_AVAILABLE, include_swirl=False):
    if include_swirl:
        members = sorted([Member('Bennett', 6), Member('Mavuika', 0, True), Member('Sucrose', 6), Member('Xiangling', 6)],
                         key=lambda m: m.name)
        plan = carry_plan(members, 'Mavuika')
        plan.q_every = {m.name: WHEN_AVAILABLE for m in members}
    else:
        members = [Member('Alyosha', 6), Member('Odette', 2), Member('Sandrone', sandrone_cons, True), Member('Yae', 1)]
        plan = default_plan(members)
        plan.q_every = dict(Alyosha=WHEN_AVAILABLE, Odette=0, Sandrone=cadence, Yae=0)
    ctx = FightContext(members, plan, scenario)
    return ctx, initial_gear(ctx)


# These open up to reactions the Stellar teams here cannot cause, or to so much raw damage that it takes most of the fight.
NEEDS_OTHER_REACTIONS = {'Knuckle Duckle', 'Rock Crab'}


@pytest.mark.parametrize('key', stygian.BOSSES)
def test_search_matches_direct_stygian_replay(key):
    scenario = replace(BASELINE, boss=key)
    assert scenario.require_bursts
    ctx, gear = fight(scenario, include_swirl=(key == 'Glacial Wolf'))
    ev = ctx.ev(gear)
    outcome = stygian.BOSSES[key](ev, gear)
    expected = stygian.HP[key] / outcome['kill'] if outcome['kill'] is not None else outcome['damage'] / ev.tl.fight
    if key in NEEDS_OTHER_REACTIONS:
        assert outcome['damage'] < .3 * stygian.HP[key]
    else:
        assert expected > 0.
    assert ctx.dps(gear) == pytest.approx(expected)
    assert ev.scenario is scenario


def test_faster_guardian_clears_outrank_slower_clears_and_surviving_boss():
    scenario = replace(BASELINE, boss='Guardian')
    slow, gear = fight(scenario)
    fast, strong = fight(scenario, sandrone_cons=6)
    weak = [replace(g, artifact_stats={}) for g in gear]
    threshold = stygian.HP['Guardian'] / scenario.fight_seconds
    assert fast.dps(strong) > slow.dps(gear) > threshold > slow.dps(weak) > 0.


def test_uncleared_shellspinner_uses_actual_fight_duration():
    scenario = replace(BASELINE, boss='Shellspinner', fight_seconds=60.)
    ctx, gear = fight(scenario)
    outcome = stygian.shellspinner(ctx.ev(gear), gear, limit=scenario.fight_seconds)
    assert outcome['kill'] is None
    assert outcome['damage'] > 0.
    assert ctx.dps(gear) == pytest.approx(outcome['damage'] / scenario.fight_seconds)


def test_impossible_burst_invalidates_search_but_preserves_fixed_replay():
    # No particles makes Sandrone's Burst impossible regardless of the ER fitted.
    dummy = replace(BASELINE, particle_factor=0.)
    assert not dummy.require_bursts
    scenario = replace(dummy, boss='Shellspinner')
    strict, gear = fight(scenario, cadence=1)
    ev = strict.ev(gear)
    assert ev.burst_shortfall('Sandrone') > 0
    assert strict.dps(gear) == 0.
    direct = stygian.shellspinner(ev, gear)
    baseline, _ = fight(dummy, cadence=1)
    assert baseline.dps(gear) > 0.
    assert stygian.shellspinner(baseline.ev(gear), gear) == direct
    flexible, _ = fight(scenario)
    assert flexible.dps(gear) > 0.
