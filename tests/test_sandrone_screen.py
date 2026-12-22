"""Exercise the Generic Sandrone screen on shipped kit data without writing files."""
from dataclasses import replace

import pytest

from gdu import optimizer
from gdu.characters import Allocation
from gdu.rotation import BASELINE, WHEN_AVAILABLE, default_plan


TEAM = Allocation((('Alyosha', 6, False), ('Odette', 2, False), ('Sandrone', 0, False), ('Yae', 1, False)))


@pytest.fixture
def seen(monkeypatch):
    seen = []
    original = optimizer._result

    def record(alloc, ctx, gear, stage):
        seen.append(ctx.plan)
        return original(alloc, ctx, gear, stage)

    monkeypatch.setattr(optimizer, '_result', record)
    return seen


@pytest.mark.parametrize('strict', [False, True])
def test_c0_screen_uses_one_combo_and_keeps_support_requests(seen, strict):
    scenario = replace(BASELINE, require_bursts=strict, free_beams=True)
    expected = default_plan(TEAM.as_members())
    expected.q_every['Sandrone'] = WHEN_AVAILABLE
    primary, alternate = optimizer.screen(TEAM, scenario=scenario)
    assert seen == [expected, expected]
    assert expected.ca_beams == [3, 3, 3]
    assert (expected.sandrone_q_mode, expected.sandrone_q_after) == ('ca', 0)
    assert primary.dps > 0 and alternate.dps > 0
    assert any(name == 'Sandrone' and kind == 'burst' for name, kind, _ in primary.tl.casts)
    trials = list(optimizer.rotation_trials(TEAM.as_members(), primary.plan, openings=False))
    assert any(p.ca_beams == [3, 3] for p in trials)
    assert any(p.sandrone_q_mode == 'skill' for p in trials)


def test_c0_screen_preserves_seeded_search(seen):
    members = TEAM.as_members()
    plan = replace(default_plan(members), ca_beams=[3, 3], sandrone_q_mode='skill')
    gear = optimizer.initial_gear(optimizer.FightContext(members, plan))
    optimizer.screen(TEAM, seeds=[(plan, gear)])
    assert plan in seen
    assert any(p.ca_beams == [3, 3] and p.q_every['Sandrone'] == 0 for p in seen)
    assert plan.q_every['Sandrone'] == 1


def test_failed_screen_recovers_original_candidates(seen, monkeypatch):
    original = optimizer._screen_pair

    def fail_first(*args):
        primary, alternate = original(*args)
        if primary.plan.q_every['Sandrone'] == WHEN_AVAILABLE:
            return replace(primary, dps=0.), alternate
        return primary, alternate

    monkeypatch.setattr(optimizer, '_screen_pair', fail_first)
    seed, _ = optimizer.screen(TEAM, scenario=replace(BASELINE, require_bursts=True))
    assert seed.dps > 0
    assert {p.q_every['Sandrone'] for p in seen} == {WHEN_AVAILABLE, 1, 0}


def test_c1_screen_still_compares_no_burst_and_free_beams(seen):
    team = Allocation(tuple((n, 1 if n == 'Sandrone' else c, sig) for n, c, sig in TEAM.members))
    optimizer.screen(team, scenario=replace(BASELINE, free_beams=True))
    assert {p.q_every['Sandrone'] for p in seen} == {0, 1}
    assert {tuple(p.ca_beams) for p in seen} >= {(6, 6), (5, 5), (3.1, 3.1, 3.1)}
