"""Yelan collects her Skills' Energy before her Burst, but only when it can pay for the Burst."""
from dataclasses import replace

import pytest

from gdu.data import character, frame
from gdu.rotation import BASELINE, Member, Plan, Simulator

YELAN = character('Yelan')
TIMINGS = YELAN['timings']
COST = YELAN['energy_cost']


def turn(energy, *, cons=1, er=2., burst_ready=None, wants_burst=True):
    """Play one Yelan turn from t = 0 with this much Energy. Returns her casts and the time she leaves the field."""
    members = [Member('Yelan', cons), Member('Hu Tao')]
    plan = Plan(order=['Yelan', 'Hu Tao'], ca_beams=[], carry_mode='Hu Tao', q_every={'Yelan': int(wants_burst)})
    profile = {'Yelan': (er, None), 'Hu Tao': (1., None)}
    sim = Simulator(members, plan, replace(BASELINE, fight_seconds=60.), profile)
    sim.onfield_segments = [(0., 60., 'Yelan')]
    sim.ledger.state['Yelan'] = float(energy)
    if burst_ready is not None:
        sim.cooldown_ready['Yelan', 'burst'] = burst_ready
    end = sim.turn_yelan(0., 0)
    casts = [(ability, t) for name, ability, t in sim.tl.casts if name == 'Yelan' and ability in ('skill', 'burst')]
    return casts, end


def order(casts):
    return [ability for ability, _ in casts]


def test_paid_burst_comes_between_the_two_skills():
    casts, _ = turn(COST)
    assert order(casts) == ['skill', 'burst', 'skill']
    assert casts[1][1] == pytest.approx(TIMINGS['skill_s'])


def test_short_energy_uses_both_skills_and_waits_for_the_particles():
    casts, _ = turn(COST - 40.)
    assert order(casts) == ['skill', 'skill', 'burst']
    landed = casts[1][1] + TIMINGS['skill_hit_s'] + frame('particle_delay_s')
    assert landed <= casts[2][1] < landed + .05


def test_c0_waits_after_her_only_skill():
    casts, _ = turn(COST - 20., cons=0)
    assert order(casts) == ['skill', 'burst']
    assert casts[1][1] >= TIMINGS['skill_hit_s'] + frame('particle_delay_s')


def test_she_does_not_wait_when_the_particles_cannot_pay():
    casts, end = turn(0.)
    assert order(casts) == ['skill', 'skill']
    assert end == pytest.approx(2 * TIMINGS['skill_s'])


def test_she_holds_the_field_for_a_burst_almost_off_cooldown():
    wait = TIMINGS['burst_cd_wait_s']
    soon = TIMINGS['skill_s'] + wait - .1
    casts, _ = turn(COST, burst_ready=soon)
    assert casts[1] == ('burst', pytest.approx(soon))
    late, end = turn(COST, burst_ready=soon + 1.)
    assert order(late) == ['skill', 'skill']
    assert end == pytest.approx(2 * TIMINGS['skill_s'])


def test_no_waiting_when_the_plan_skips_her_burst():
    casts, end = turn(COST - 40., wants_burst=False)
    assert 'burst' not in order(casts)
    assert end == pytest.approx(2 * TIMINGS['skill_s'])
