"""Danica's swap-in attack: what charges it, and swapping back early in the first rotation. No files are read or written."""
from dataclasses import replace

import pytest

from gdu import optimizer as opt
from gdu.constants import CRYO, HYDRO, STELLAR
from gdu.rotation import BASELINE, Member, Simulator, simulate, standard_plan

CONS = {'Odette': 2, 'Vesna': 2, 'Yae': 1}


def team(*others, danica=0):
    return sorted([Member('Danica', danica), *(Member(n, CONS.get(n, 0)) for n in others)], key=lambda m: m.name)


def danica_casts(sim):
    return [kind for name, kind, _ in sim.tl.casts if name == 'Danica']


def with_anchor(active='Odette'):
    """A fight with the Storm Anchor out and one teammate on field."""
    members = team('Odette', 'Tsaritsa', 'Sandrone')
    sim = Simulator(members, standard_plan(members), BASELINE)
    sim.onfield_segments.append((0., 100., active))
    sim.dan_skill(0.)
    sim.dan_plan_anchor = 25.
    return sim


def hit(sim, t, name, element):
    sim.drive(t)
    sim.now = t
    sim.add_hit(t, name, 'test', STELLAR, element, 'skill', mv_atk=1.)


def test_two_active_cryo_hits_charge_the_swap_in_attack():
    sim = with_anchor()
    hit(sim, 1., 'Odette', CRYO)
    hit(sim, 1.05, 'Odette', CRYO)   # Inside the 0.1 s cooldown.
    assert sim.danica_cleanse == 50.
    hit(sim, 1.2, 'Odette', CRYO)
    hit(sim, 1.4, 'Odette', CRYO)
    assert sim.danica_cleanse == 100.


@pytest.mark.parametrize('name, element', [('Odette', HYDRO), ('Tsaritsa', CRYO)])
def test_other_elements_and_off_field_hits_do_not_charge_it(name, element):
    sim = with_anchor()
    hit(sim, 1., name, element)
    assert sim.danica_cleanse == 0.


def test_hits_without_an_anchor_do_not_charge_it_and_a_new_anchor_starts_empty():
    sim = with_anchor()
    sim.danica_anchor_until = .5
    hit(sim, 1., 'Odette', CRYO)
    assert sim.danica_cleanse == 0.
    sim.danica_cleanse = 50.
    sim.dan_skill(1.)
    assert sim.danica_cleanse == 0.


@pytest.mark.parametrize('cleanse, casts', [(50., ['burst']), (100., ['entry', 'burst'])])
def test_swapping_in_needs_a_full_charge_and_spends_it(cleanse, casts):
    sim = with_anchor()
    sim.danica_cleanse = cleanse
    sim.turn_danica(5., 1)
    assert danica_casts(sim) == casts
    assert sim.danica_cleanse == (0. if 'entry' in casts else cleanse)
    assert sim.dan_plan_anchor == (30. if 'entry' in casts else 25.)


@pytest.mark.parametrize('between, charged', [('Alyosha', False), ('Odette', True)])
def test_one_hit_between_her_visits_is_not_enough(between, charged):
    """Alyosha's short turn lands a single Electro hit, Odette's several Cryo ones."""
    members = team('Alyosha', 'Odette', 'Tsaritsa')
    last = 'Odette' if between == 'Alyosha' else 'Alyosha'
    plan = replace(standard_plan(members), opening_order=['Danica', between, 'Danica', last, 'Tsaritsa'],
                   opening_actions={'Danica': 'setup_then_burst'})
    tl = simulate(members, plan, BASELINE)
    first = [kind for name, kind, t in tl.casts if name == 'Danica' and t < tl.cycle_starts[1]]
    assert ('entry' in first) == charged


@pytest.mark.parametrize('others, danica', [(('Odette', 'Tsaritsa', 'Vesna'), 1), (('Odette', 'Tsaritsa', 'Vesna'), 0)])
def test_standard_rotation_keeps_the_best_opener_and_the_repeating_turns(others, danica):
    members = team(*others, danica=danica)
    plain = standard_plan(members)
    plan = opt.standard_rotation(members, BASELINE)
    assert plan.order == plain.order and plan.q_every == plain.q_every
    assert plan.opening_order.count('Danica') == 2
    score = {}
    for trial in (plain, plan):
        ctx = opt.FightContext(members, trial, replace(BASELINE, require_bursts=False))
        score[trial is plan] = ctx.dps(opt._rebalance(ctx, opt.initial_gear(ctx)))
    assert score[True] > score[False]


def test_standard_rotation_compares_openers_on_the_gear_it_is_given():
    members = team('Odette', 'Tsaritsa', 'Sandrone')
    gear = opt.initial_gear(opt.FightContext(members, standard_plan(members), BASELINE))
    scenario = replace(BASELINE, require_bursts=False)
    chosen = opt.standard_rotation(members, BASELINE, gear)
    trials = [t for t in opt.opening_trials(members, standard_plan(members)) if set(t.opening_actions) <= {'Danica'}
              and (t.opening_actions or not t.opening_order)]
    best = max(opt.FightContext(members, t, scenario).dps(gear) for t in trials)
    assert opt.FightContext(members, chosen, scenario).dps(gear) == pytest.approx(best)


def test_standard_rotation_is_the_plain_plan_without_danica():
    members = [Member('Odette', 2), Member('Qiqi'), Member('Sandrone'), Member('Yae', 1)]
    assert opt.standard_rotation(members, BASELINE) == standard_plan(members)
