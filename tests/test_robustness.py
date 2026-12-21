"""Exercise fixed-gear timing verification with synthetic pickups and in-memory teams. No file I/O."""
from copy import deepcopy
from dataclasses import replace

import pytest

from gdu import bosses, stygian
from gdu.artifact_gap import as_stats
from gdu.constants import NEUTRAL
from gdu.optimizer import FightContext, initial_gear
from gdu.robustness import verify_timing
from gdu.rotation import BASELINE, WHEN_AVAILABLE, Member, Plan, Simulator, default_plan


def pickup(*, delay=0, catch=(), duration=1., limit=1.9, arrival=1.05):
    """One neutral particle arrives just after the earliest legal swap."""
    members = [Member('Yae'), Member('Sandrone')]
    plan = Plan(['Yae', 'Sandrone'], [], catch_wait=catch)
    scenario = replace(BASELINE, swap_delay_frames=delay, fight_seconds=limit)
    sim = Simulator(members, plan, scenario, {m.name: (1., None) for m in members})
    sim.plan_turn = lambda name, t, cycle: t + duration
    sim.push(arrival, sim.receive_particle, 'probe', 1., NEUTRAL)
    return sim.run()


def test_swap_delay_follows_cooldown_without_delaying_the_opener():
    nominal = pickup(duration=.9)
    assert nominal.on_field[0] == (0., 1., 'Yae')
    assert nominal.end_energy == pytest.approx({'Sandrone': 2., 'Yae': 1.2})
    delayed = pickup(delay=4, duration=.9)
    assert delayed.on_field[0] == (0., 1. + 4 / 60, 'Yae')
    assert delayed.on_field[1][0] == delayed.on_field[0][1]
    assert delayed.end_energy == pytest.approx({'Yae': 2., 'Sandrone': 1.2})


def test_outgoing_character_stays_on_field_if_delay_exceeds_remaining_fight():
    tl = pickup(delay=4, limit=1.06)
    assert tl.on_field == [(0., 1.06, 'Yae')]
    assert tl.end_energy == pytest.approx({'Yae': 2., 'Sandrone': 1.2})


def test_planned_particle_wait_overlaps_cooldown_and_accepts_json():
    assert Plan([], [], catch_wait=['Yae', 4]).catch_wait == ('Yae', 4)
    assert pickup(catch=['Yae', 4], duration=.9).on_field[1][0] == 1.
    delayed = pickup(catch=['Yae', 4], delay=2)
    assert delayed.on_field[1][0] == pytest.approx(1.1)
    assert delayed.end_energy == pytest.approx({'Yae': 2., 'Sandrone': 1.2})
    assert delayed.on_field[1][1] - delayed.on_field[1][0] == pytest.approx(1.)


@pytest.mark.parametrize('frames', [-1, .1, True, '2'])
def test_invalid_frame_offsets_rejected(frames):
    with pytest.raises(ValueError, match='swap_delay_frames'):
        replace(BASELINE, swap_delay_frames=frames)
    with pytest.raises(ValueError, match='catch_wait'):
        Plan([], [], catch_wait=('Yae', frames))


def test_outgoing_member_stays_on_field_if_cooldown_outlasts_fight():
    tl = pickup(duration=.9, limit=.99, arrival=.95)
    assert tl.on_field == [(0., .99, 'Yae')]
    assert tl.end_energy == pytest.approx({'Yae': 2., 'Sandrone': 1.2})


def team(scenario):
    members = [Member('Alyosha', 6), Member('Odette', 2), Member('Sandrone', 0, True), Member('Yae', 1)]
    plan = default_plan(members)
    plan.q_every = dict(Alyosha=WHEN_AVAILABLE, Odette=0, Sandrone=WHEN_AVAILABLE, Yae=0)
    ctx = FightContext(members, plan, scenario)
    return ctx, initial_gear(ctx)


@pytest.mark.parametrize('strict', [False, True])
def test_delayed_favonius_failure_preserves_fixed_gear_and_scoring_policy(strict):
    ctx, gear = team(replace(BASELINE, require_bursts=strict))
    original = deepcopy((ctx.plan, gear))
    nominal = ctx.ev(gear)
    report = verify_timing(ctx, gear)
    assert report.nominal.score == nominal.dps(gear) > 0
    assert [sample.delay_frames for sample in report.samples] == [0, 2, 4]
    assert report.nominal.reliable and report.samples[1].reliable
    delayed = report.samples[2]
    assert not report.reliable and not delayed.reliable
    assert not delayed.misses
    window, = delayed.unreliable_favonius
    assert window.character == 'Sandrone'
    assert window.holders == ('Alyosha',)
    assert window.probability == pytest.approx(.559)
    assert (delayed.score == 0.) == strict
    scores = [sample.score for sample in report.samples]
    assert report.mean_score == pytest.approx(sum(scores) / 3)
    assert report.worst_score == min(scores)
    assert (ctx.plan, gear) == original
    assert ctx.ev(gear) is nominal
    assert not nominal.unreliable_favonius()


@pytest.mark.parametrize('key', ['Guardian', 'wavebinder_n6_72'])
def test_raw_boss_time_and_strict_score_follow_same_fixed_replay(key):
    ctx, gear = team(replace(BASELINE, boss=key))
    report = verify_timing(ctx, gear, delays=(4, 0, 4))
    assert [s.delay_frames for s in report.samples] == [0, 4]
    for sample in report.samples:
        scenario = replace(ctx.scenario, swap_delay_frames=sample.delay_frames)
        ev = FightContext(ctx.members, ctx.plan, scenario).ev(gear)
        if key == 'Guardian':
            outcome = stygian.guardian(ev, gear)
        else:
            outcome = bosses.evaluate(ev, gear, limit=ev.tl.fight)
        assert sample.kill == outcome['kill']
        assert sample.score == ev.dps(gear)
    assert (report.nominal.kill is not None) == (key == 'Guardian')
    assert report.worst_score == 0.


def test_misses_reported_in_permissive_account_replay():
    ctx, gear = team(replace(BASELINE, account=True, particle_factor=0.))
    gear = [as_stats(name, piece, ctx.holder) for name, piece in zip(ctx.names, gear)]
    original = deepcopy(gear)
    plan = replace(ctx.plan, q_every=dict(ctx.plan.q_every, Sandrone=1))
    ctx = FightContext(ctx.members, plan, ctx.scenario)
    report = verify_timing(ctx, gear)
    assert gear == original
    assert not report.reliable
    for sample in report.samples:
        assert {n for t, n in sample.misses} == {'Sandrone'}
        assert sample.score > 0
        assert sample.kill is None


def test_additive_delay_and_opening_caps_preserved():
    ctx, gear = team(replace(BASELINE, swap_delay_frames=2, require_bursts=True))
    caps = dict.fromkeys(ctx.names, 1.)
    plan = replace(ctx.plan, q_every=dict(ctx.plan.q_every, Sandrone=1))
    nominal = FightContext(ctx.members, plan, ctx.scenario, opening_caps=caps)
    expected = FightContext(ctx.members, plan, replace(ctx.scenario, swap_delay_frames=4), opening_caps=caps)
    report = verify_timing(nominal, gear, delays=(2,))
    delayed = report.samples[1]
    assert delayed.misses == tuple(expected.ev(gear).counted_misses())
    assert delayed.score == expected.ev(gear).dps(gear)
    assert delayed.unreliable_favonius == expected.ev(gear).unreliable_favonius()


def test_bad_timing_request():
    ctx, gear = team(BASELINE)
    with pytest.raises(ValueError, match='delays'):
        verify_timing(ctx, gear, delays=(-2,))
