"""Verify cooldown deadlines and Energy checks with in-memory teams and event logs."""
from dataclasses import replace
from math import inf

import pytest

from gdu import favonius, optimizer as opt, translation
from gdu.constants import TALENT
from gdu.rotation import BASELINE, WHEN_AVAILABLE, Member, Plan, Simulator, default_plan
from gdu.unified_reporting import conditional_er


def _honor(cadence):
    members = [Member('Alyosha', 6), Member('Odette', 2), Member('Diona', 6), Member('Tsaritsa', 2, True)]
    plan = Plan([m.name for m in members], [], dict(Alyosha=0, Odette=1, Diona=cadence, Tsaritsa=cadence),
                tsaritsa_mode='honor', honor_pre=2)
    ctx = opt.FightContext(members, plan, replace(BASELINE, start_full_energy=True, require_bursts=True))
    gear = opt.initial_gear(ctx)
    weapons = ['Primordial Jade Winged-Spear', 'The Stringless', 'Skyward Blade', 'Silverdawn']
    for name, g, w in zip(ctx.names, gear, weapons):
        g.weapon = w
        g.sands = 'atk_pct' if name == 'Odette' else 'er'
        g.rolls = {'er': 5 if name == 'Odette' else 10}
        opt.quick_rolls(g)
    return ctx, gear


def test_cooldown_rejects_strict_rotation_before_freezing():
    ctx, gear = _honor(1)
    ev = ctx.ev(gear)
    assert len([a for a in ev.tl.actions if a['character'] == 'Diona']) == 8
    assert len([t for t, n in ev.tl.energy_requests if n == 'Diona']) == 4
    assert ev.counted_misses() == ev.tl.burst_timing_misses
    assert ev.burst_shortfall('Diona') == ev.burst_shortfall('Tsaritsa') == 4
    assert opt.energy_requirements(ctx, gear)['Diona'] == inf
    fitted, replay = ctx.fitted_eval(gear)
    assert fitted == gear
    assert replay.dps(fitted) == 0.
    with pytest.raises(ValueError, match='Unpaid scheduled Bursts'):
        translation.freeze_theory(ctx, gear)

    # The exact same four casts are legal under either of these other policies.
    for cadence in (2, WHEN_AVAILABLE):
        other, gear = _honor(cadence)
        assert not other.ev(gear).counted_misses()
        assert translation.freeze_theory(other, gear).bursts == tuple(ev.tl.energy_requests)


def test_er_requirement_ends_at_check_and_resets_at_spend():
    ctx, gear = _honor(2)
    ev = ctx.ev(gear)
    assert not ev.counted_misses()
    floor = 60 / 31.2  # Odette has received 31.2 raw Energy at 31.6s, before Alyosha's 32s pickup.
    assert opt.energy_requirements(ctx, gear)['Odette'] == pytest.approx(floor)
    assert conditional_er(ev.tl, 'Odette', ev.tl.er_profile['Odette']) == pytest.approx(floor)
    assert translation.freeze_theory(ctx, gear).floors['Odette'] == pytest.approx(floor)
    gear[2].rolls = {'er': 4}
    opt.quick_rolls(gear[2])
    lower = ctx.ev(gear)
    assert lower.tl.er_profile['Odette'] == pytest.approx(1.881)
    assert [t for t, n in lower.counted_misses() if n == 'Odette'] == pytest.approx([31.6, 62.6, 93.6])


def test_hypothetical_pickup_during_wait_cannot_pass_earlier_check():
    members = [Member('Yae'), Member('Sandrone')]
    profile = {'Yae': (1., 'Favonius Codex', .65), 'Sandrone': (1., 'Favonius Greatsword', .60)}
    sim = Simulator(members, default_plan(members), BASELINE, profile)
    sim.onfield_segments = [(0., 2., 'Yae'), (2., 6., 'Sandrone')]
    sim.ledger.gain(0., 'Sandrone', sim.ledger.capacity['Sandrone'] - 3.6, 'prior')
    sim.cooldown_ready['Sandrone', 'burst'] = 4.5
    for t, n in [(.2, 'Yae'), (.3, 'Yae'), (2.9, 'Sandrone')]:
        sim.drive(t)
        sim.energy_hooks(t, n, TALENT, False)
    assert sim.try_burst('Sandrone', 3.) == 4.5
    tl = sim.tl
    tl.er_profile = sim.er
    tl.energy_events = sim.ledger.events
    assert tl.favonius_hits[-1].before_event == tl.energy_events[-1]['check_index']
    window, = favonius.windows(tl)
    assert window.holders == ('Yae',)
    assert window.probability == pytest.approx(1 - .35**2)
    assert window.probability < BASELINE.min_fav_probability


@pytest.mark.parametrize('mode,after', [('ca', 2), ('skill', 2), ('ca', -1), ('invalid', 0)])
def test_sandrone_cannot_skip_a_planned_burst_by_selecting_a_missing_attack(mode, after):
    members = [Member('Alyosha', 6), Member('Odette', 2), Member('Sandrone', 2, True), Member('Yae', 1)]
    sc = replace(BASELINE, require_bursts=True, start_full_energy=True)
    cadence = dict(Alyosha=0, Odette=0, Sandrone=1, Yae=0)
    plan = replace(default_plan(members), q_every=cadence, ca_beams=[3, 3, 3],
                   sandrone_q_mode=mode, sandrone_q_after=after)
    locked = opt.lock_beams(plan, members, sc)
    ctx = opt.FightContext(members, locked, sc)
    gear = opt.initial_gear(ctx)
    ev = ctx.ev(gear)
    assert not ev.tl.energy_requests
    assert ev.burst_shortfall('Sandrone') == sum(a['character'] == 'Sandrone' for a in ev.tl.actions) > 0
    assert opt.energy_requirements(ctx, gear)['Sandrone'] == inf
    assert ev.dps(gear) == 0.
    with pytest.raises(ValueError, match='Unpaid scheduled Bursts'):
        translation.freeze_theory(ctx, gear)
    trials = list(opt.rotation_trials(members, locked, free_beams=True))
    assert any(p.sandrone_q_mode == 'start' for p in trials)
    assert all(not p.q_every['Sandrone'] or p.has_sandrone_burst_slot() for p in trials)
    off = replace(locked, q_every=dict(cadence, Sandrone=0))
    assert not opt.FightContext(members, off, sc).ev(gear).counted_misses()


@pytest.mark.parametrize('carry', ['Mavuika', 'Ganyu'])
def test_mavuika_checks_fighting_spirit_and_cooldown_on_each_requested_turn(carry):
    from gdu.rotation import carry_plan

    members = [Member('Mavuika'), Member('Ganyu'), Member('Bennett', 6), Member('Xianyun', 2)]
    sc = replace(BASELINE, require_bursts=True, fight_seconds=60.)
    cadence = {m.name: int(m.name == 'Mavuika') for m in members}
    plan = replace(carry_plan(members, carry), q_every=cadence)
    ctx = opt.FightContext(members, plan, sc)
    gear = opt.initial_gear(ctx)
    ev = ctx.ev(gear)
    assert ev.burst_shortfall('Mavuika') > 0
    assert ev.dps(gear) == 0.
    assert opt.energy_requirements(ctx, gear)['Mavuika'] == inf
    flex = replace(plan, q_every=dict(cadence, Mavuika=WHEN_AVAILABLE))
    optional = opt.FightContext(members, flex, sc).ev(gear)
    assert optional.tl.energy_requests == ev.tl.energy_requests
    assert not optional.counted_misses()
    assert optional.dps(gear) > 0.


def test_explicit_yae_burst_is_unavailable_in_skill_only_kit():
    members = [Member('Vesna'), Member('Yae'), Member('Alyosha', 6), Member('Odette', 2)]
    plan = default_plan(members)
    assert plan.q_every['Yae'] == 0
    plan = replace(plan, q_every={m.name: int(m.name == 'Yae') for m in members})
    ctx = opt.FightContext(members, plan, replace(BASELINE, start_full_energy=True, require_bursts=True))
    assert ctx.ev(opt.initial_gear(ctx)).burst_shortfall('Yae') > 0


def test_danica_setup_does_not_waive_later_expired_anchors():
    from gdu.rotation import honor_plan

    members = [Member('Danica', 0, True), Member('Odette', 2), Member('Tsaritsa', 2, True), Member('Yae', 1)]
    plan = replace(honor_plan(members), honor_tail=20, q_every=dict(Danica=1, Odette=0, Tsaritsa=1, Yae=0))
    sc = replace(BASELINE, start_full_energy=True, require_bursts=True)
    ctx = opt.FightContext(members, plan, sc)
    gear = opt.initial_gear(ctx)
    ev = ctx.ev(gear)
    setup, *later = [a['end'] for a in ev.tl.actions if a['character'] == 'Danica']
    assert len(later) >= 2 and (setup, 'Danica') not in ev.counted_misses()
    assert [t for t, n in ev.counted_misses() if n == 'Danica'] == later
    with pytest.raises(ValueError, match='Unpaid scheduled Bursts'):
        translation.freeze_theory(ctx, gear)
    flex = replace(plan, q_every=dict(plan.q_every, Danica=WHEN_AVAILABLE))
    assert not opt.FightContext(members, flex, sc).ev(gear).burst_shortfall('Danica')


def test_late_vesna_burst_must_fit_the_stance_but_can_fall_outside_the_fight():
    members = [Member('Vesna', 6), Member('Yae'), Member('Odette', 2), Member('Danica')]
    plan = replace(default_plan(members), vesna_q_early=False, q_every={m.name: int(m.name == 'Vesna') for m in members})
    sc = replace(BASELINE, start_full_energy=True, require_bursts=True, timing_scale=1.4)
    ctx = opt.FightContext(members, plan, sc)
    gear = opt.initial_gear(ctx)
    ev = ctx.ev(gear)
    assert not ev.tl.energy_requests
    assert ev.burst_shortfall('Vesna') > 0
    cut = replace(sc, fight_seconds=ev.counted_misses()[0][0] - 1.)
    assert not opt.FightContext(members, plan, cut).ev(gear).counted_misses()


def test_xiao_support_cannot_schedule_a_carry_only_burst():
    from gdu.rotation import mizuki_plan

    members = [Member('Xiao'), Member('Yae', 1), Member('Odette', 2), Member('Mizuki', 2)]
    plan = replace(mizuki_plan(members), q_every={m.name: int(m.name == 'Xiao') for m in members})
    sc = replace(BASELINE, start_full_energy=True, require_bursts=True)
    ctx = opt.FightContext(members, plan, sc)
    assert ctx.ev(opt.initial_gear(ctx)).burst_shortfall('Xiao') > 0
