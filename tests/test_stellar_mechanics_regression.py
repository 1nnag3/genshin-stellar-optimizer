"""Regression coverage for Linchpin routing, Polestar, Vesna's stance, and Mitya's Core."""

from dataclasses import replace

import pytest

from gdu.constants import ANEMO, CRYO, ELECTRO, NEUTRAL, ORDINARY_SWIRL, STELLAR, SUPERCONDUCT, TALENT
from gdu.evaluate import TeamEval
from gdu.optimizer import FightContext, initial_gear
from gdu.rotation import BASELINE, Member, Plan, Simulator, default_plan


def simulator(*characters, scenario=BASELINE):
    members = [Member(*member) for member in sorted(characters)]
    return Simulator(members, Plan([member.name for member in members], []), scenario)


def apply(sim, t, name, element):
    sim.push(t, sim.add_hit, t, name, 'Application', TALENT, element, 'skill', 1., 0., 1., None, 'free')
    sim.drive(t)


def test_superconduct_without_linchpin_preserves_damage_shred_and_resonance():
    sim = simulator(('Alyosha', 0), ('Qiqi', 0), ('Vesna', 0), ('Yae', 0))
    apply(sim, 0., 'Qiqi', CRYO)
    apply(sim, 1., 'Yae', ELECTRO)
    assert not sim.pole.active(1.)
    assert sim.tl.conduct_triggers == []
    assert sim.tl.other_triggers == {'Yae': [1.]}
    assert sim.snapshot('Yae', 2., NEUTRAL)['res'] == pytest.approx(.4)
    assert sim.snapshot('Yae', 2., CRYO)['res'] == 0.
    assert sim.snapshot('Yae', 13., NEUTRAL)['res'] == 0.
    sim.drive(3.)
    assert any(source == 'electro_resonance' for _, source, _, _ in sim.tl.particles)

    sim.tl.finalize()
    eval_ = TeamEval(sim.tl, BASELINE)
    gear = initial_gear(FightContext(list(sim.members.values()), sim.plan, BASELINE))
    matrix, stats, _ = eval_.character_damage(gear, details=True)
    hit = sim.tl.arrays['kind'] == SUPERCONDUCT
    assert hit.sum() == 1
    em = stats['Yae']['em'][hit].item()
    assert matrix[sim.owner_id['Yae'], hit].item() == pytest.approx(1.5 * 1446.85 * (1 + 16 * em / (em + 2000)) * .9)


def test_linchpins_are_reaction_specific():
    sim = simulator(('Diona', 0), ('Mitya', 0), ('Qiqi', 0), ('Sucrose', 0))
    apply(sim, 0., 'Qiqi', CRYO)
    apply(sim, 1., 'Sucrose', ANEMO)
    assert sim.swirl_until < 1.
    assert sim.tl.swirl_triggers == {'Sucrose': [1.]}
    assert sim.tl.other_triggers == {'Sucrose': [1.]}
    swirl = next(row for row in sim.tl.rows if row['kind'] == ORDINARY_SWIRL)
    assert swirl['element'] == CRYO
    assert not sim.tl.swirl_events

    apply(sim, 2., 'Mitya', ELECTRO)
    assert sim.pole.active(2.)
    assert sim.tl.conduct_triggers_by_owner == {'Mitya': [2.]}
    assert sim.tl.conduct_triggers == [2.]


def test_tsaritsa_polestar_grants_one_stack_before_first_window_ends():
    sim = simulator(('Tsaritsa', 0), ('Yae', 0), ('Odette', 2), ('Qiqi', 0))
    apply(sim, 0., 'Tsaritsa', CRYO)
    apply(sim, 1., 'Yae', ELECTRO)
    assert sim.tl.rows[-1]['in_field'] == 0.
    assert sim.pole.state(1.) == (1.45, .29, True)
    sim.push(2., sim.ts_evernight, 2.)
    sim.drive(2.5)
    burst = next(row for row in sim.tl.rows if 'Evernight' in row['label'])
    assert burst['react'] == 1.45
    # Neither the creating hit nor Lament's initial stack is a recorded application.
    assert sim.pole.state(5.) == (1.45, .29, True)


def test_tsaritsa_polestar_refresh_preserves_window_and_expiry_restarts_it():
    sim = simulator(('Tsaritsa', 0), ('Yae', 0), ('Odette', 2), ('Qiqi', 0))
    pole = sim.pole
    pole.trigger(0.)
    pole.record(1.)
    pole.trigger(2.)
    pole.record(3.)
    assert pole.state(3.99) == (1.45, .29, True)
    assert pole.state(4.) == (1.55, .31, True)
    pole.record(5.)
    assert pole.state(8.) == (1.5, .30, True)
    pole.trigger(9.5)  # The field ended at 9s, but Radiance still holds.
    assert pole.state(9.5) == (1.5, .30, True)
    assert pole.state(12.) == (1.45, .29, True)
    assert pole.state(18.) == (1., 0., False)
    pole.trigger(18.)
    assert pole.state(18.) == (1.45, .29, True)


@pytest.mark.parametrize('cryo, electro, lament, after_window', [
    ('Tsaritsa', 'Mitya', 'plus_one', (1.45, .29, True)),
    ('Tsaritsa', 'Yae', 'off', (1., .2, True)),
    ('Qiqi', 'Yae', 'plus_one', (1., .2, True)),
])
def test_polestar_waits_for_first_window_without_tsaritsa_prism_buff(cryo, electro, lament, after_window):
    sim = simulator((cryo, 0), (electro, 0), ('Odette', 2), ('Diona', 0), scenario=replace(BASELINE, lament=lament))
    sim.pole.trigger(0.)
    assert sim.pole.state(0.) == (1., 0., True)
    assert sim.pole.state(4.) == after_window


def test_cumulative_lament_counts_the_initial_polestar_grant_once():
    sim = simulator(('Tsaritsa', 0), ('Yae', 0), ('Odette', 2), ('Qiqi', 0),
                    scenario=replace(BASELINE, lament='cumulative'))
    sim.pole.trigger(0.)
    sim.pole.trigger(1.)
    assert sim.pole.state(1.) == (1.45, .29, True)
    assert sim.pole.state(4.) == (1.5, .30, True)


def test_vesna_blades_need_swirl_and_keep_its_type_in_polestar():
    sim = simulator(('Danica', 1), ('Odette', 2), ('Vesna', 1), ('Vody', 2))
    sim.pole.trigger(0.)
    sim.push(1., sim.vesna_spirit, 2., 'Blade probe', 'skill')
    sim.drive(1.)
    assert sim.tl.rows[-1]['kind'] == TALENT

    sim.swirl_until = 8.
    sim.push(5., sim.vesna_spirit, 2., 'Blade probe', 'skill')
    sim.drive(5.)
    blade = sim.tl.rows[-1]
    assert blade['kind'] == STELLAR and blade['element'] == ANEMO
    assert blade['reaction'] == blade['react'] == 1.
    assert blade['atk'] == pytest.approx(.12)  # Vesna and Odette count toward Truth Prevails.


def test_fixed_conduct_hit_does_not_become_swirl_outside_polestar():
    sim = simulator(('Diona', 0), ('Mitya', 0), ('Qiqi', 0), ('Vesna', 0))
    sim.swirl_until = 8.
    sim.beacons = 1
    sim.beacon_last = 1.
    sim.push(1., sim.mitya_gd_beacon, 1.)
    sim.drive(1.)
    assert sim.tl.rows[-1]['kind'] == STELLAR
    assert sim.tl.rows[-1]['reaction'] == 0.


@pytest.mark.parametrize('constellation, finisher_count', [(0, 3), (1, 4)])
def test_vesna_extra_chains_fit_before_the_finisher(constellation, finisher_count):
    members = [Member('Odette', 2), Member('Vesna', constellation), Member('Vody', 2), Member('Qiqi', 0)]
    plan = replace(default_plan(members), vesna_extra_normals=2)
    sim = Simulator(members, plan)
    end = sim.turn_vesna(0., 0)
    sim.drive(end)
    finishers = [row['t'] for row in sim.tl.rows if row['label'] == 'Vesna: Windborne 3']
    assert len(finishers) == finisher_count
    pinions = [row['t'] for row in sim.tl.rows if row['label'] == 'Vesna: Wind pinion']
    assert pinions and max(pinions) < finishers[-1]
    assert sim.vesna_stance_until == pytest.approx(end)
    assert sim.vesna_essence == 0.


@pytest.mark.parametrize('recast', [None, 24.1])
def test_mitya_steady_core_detonates_once_at_expiry_or_recast(recast):
    sim = simulator(('Mitya', 2), ('Odette', 2), ('Qiqi', 0), ('Tsaritsa', 0))
    sim.mitya_skill(0.)
    sim.push(24., sim.beacon_add, 24., 3)
    if recast is not None:
        sim.push(recast, sim.mitya_skill, recast)
    sim.drive(26.)
    hits = [row for row in sim.tl.rows if row['label'] == 'Mitya: Core detonation']
    assert len(hits) == 1
    assert hits[0]['t'] == pytest.approx(recast if recast is not None else 25.)
    assert hits[0]['mv_em'] == pytest.approx(4.968)
    assert sim.beacons == (1 if recast is not None else 0)
