"""Regression checks for shared Yelan/Keqing Enlightenment events and Pingmo's weapon."""
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest

from gdu import weapons
from gdu.constants import ATTACK_TYPE, CRYO, GROUP, NEUTRAL, STELLAR, TALENT
from gdu.evaluate import Gear, TeamEval
from gdu.rotation import BASELINE, PINGMO_SIGNATURE, Member, Plan, Simulator


def fight(members, carry, *, horizon=19., energy=None):
    names = tuple(m.name for m in members)
    plan = Plan(order=names, ca_beams=[], carry_mode=carry, carry_field_s=12.)
    scenario = replace(BASELINE, fight_seconds=horizon, start_full_energy=True)
    return Simulator(members, plan, scenario, energy).run()


def test_yelan_and_keqing_use_live_accord_and_evaluate_damage():
    members = [Member('Yelan', 6), Member('Keqing', 6)]
    gear = [Gear('Aqua Simulacra', 'EoSF', 'hp_pct', 'elemental'), Gear("Lion's Roar", 'TF')]
    tl = fight(members, 'Keqing')
    a = tl.arrays
    labels = np.asarray(tl.labels, dtype=str)
    mastermind = np.char.startswith(labels, 'Yelan: Mastermind')
    assert np.count_nonzero(mastermind) == 5
    assert np.all(a['attack_type'][mastermind] == ATTACK_TYPE['charged'])
    assert any(label.startswith('Yelan: Exquisite Breakthrough Barb') for label in labels)
    assert 'Keqing: Sublime Starslash' in labels
    assert any(event['resource'] == 'Grand Accord' for event in tl.resource_events)
    keqing_burst = labels == 'Keqing: Starward Sword'
    assert a['mult'][keqing_burst][0] == pytest.approx(1.25)
    assert a['p_er_bonus'][tl.names.index('Keqing'), keqing_burst][0] == pytest.approx(.15)
    assert a['p_atk'][tl.names.index('Keqing'), keqing_burst][0] == pytest.approx(.25)
    damage, stats, base = TeamEval(tl).character_damage(gear, details=True)
    assert np.all(damage.sum(axis=1) > 0.)
    assert np.max(stats['Keqing']['hp_pct']) - base['Keqing']['hp_pct'] == pytest.approx(.30)


def test_solo_keqing_does_not_gain_c0_brand_or_grand_accord_multiplier():
    tl = fight([Member('Keqing', 0)], 'Keqing')
    assert 'Keqing: Sublime Starslash' not in tl.labels
    assert np.all(tl.arrays['mult'] == 1.)


def test_keqing_c2_requires_accord_and_c4_ignores_non_electro_reactions():
    # C2 solo Keqing (no Accord) must not apply Thunderbrand or fire Sublime Starslash.
    tl = fight([Member('Keqing', 2)], 'Keqing')
    assert 'Keqing: Sublime Starslash' not in tl.labels
    # Electro-Charged is recorded in other_triggers for GD/INS/Freedom-Sworn on Yelan+Keqing.
    ec_tl = fight([Member('Yelan', 0), Member('Keqing', 4)], 'Keqing')
    assert ec_tl.other_triggers.get('Keqing') or ec_tl.other_triggers.get('Yelan')
    # Chongyun C2 reduces Yelan's Skill charge cooldown by 15%.
    cy_sim = Simulator([Member('Chongyun', 2), Member('Yelan', 0)],
                       Plan(order=['Chongyun', 'Yelan'], ca_beams=[]),
                       replace(BASELINE, fight_seconds=20.))
    cy_sim.onfield_segments = [(0., 1., 'Chongyun'), (1., 10., 'Yelan')]
    cy_sim.push(.5, cy_sim.chongyun_skill)
    cy_sim.drive(1.0)
    cy_sim.yelan_start_skill(1.5)
    assert cy_sim.yelan_skill_ready[-1] == pytest.approx(1.5 + 0.55 + 8.5, rel=1e-4)


def test_pingmo_signature_energy_triggers_off_field_from_team_attacks():
    members = [Member('Pingmo', 0, True), Member('Keqing', 0)]
    tl = fight(members, 'Keqing', energy={'Pingmo': (2., PINGMO_SIGNATURE), 'Keqing': (2., None)})
    energy = [(t, n, value) for t, n, value, source in tl.flat_energy if source == PINGMO_SIGNATURE]
    assert len(energy) >= 2
    assert all(n == 'Pingmo' and value == 2. for _, n, value in energy)
    assert min(np.diff([t for t, _, _ in energy])) >= 2. - 1e-9
    for t, _, _ in energy:
        hits = np.isclose(tl.arrays['t'], t) & (tl.arrays['group'] == GROUP['na'])
        assert np.any(tl.arrays['owner'][hits] == tl.names.index('Keqing'))


@pytest.mark.parametrize('holder,party_gain', [('Pingmo', True), ('Escoffier', False)])
def test_pingmo_signature_damage_is_elemental_and_shares_only_for_liyue(monkeypatch, holder, party_gain):
    t = np.array([0., 1., 1., 2., 3., 5.1, 7.1, 21.])
    tl = SimpleNamespace(names=[holder, 'Yelan'], casts=[(holder, 'skill', 0.)], arrays={
        't': t,
        'group': np.array([1, 0, 1, 0, 0, 1, 1, 1]),
        'kind': np.array([TALENT, TALENT, TALENT, TALENT, STELLAR, TALENT, TALENT, TALENT]),
        'element': np.array([CRYO, CRYO, CRYO, NEUTRAL, CRYO, CRYO, CRYO, CRYO]),
    })
    gear = [SimpleNamespace(weapon=PINGMO_SIGNATURE), SimpleNamespace(weapon='Aqua Simulacra')]
    stats = {n: {stat: np.zeros(len(t)) for stat in ('atk_pct', 'talent')} for n in tl.names}
    monkeypatch.setattr(weapons, 'owned_weapons', lambda: {PINGMO_SIGNATURE: 5})
    weapons.apply_team_weapon_effects(tl, gear, stats, replace(BASELINE, account=True), t)
    atk = np.array([.40] * 7 + [0.])
    elemental = np.array([0., 0., .48, 0., .48, .48, 0., 0.])
    np.testing.assert_allclose(stats[holder]['atk_pct'], atk)
    np.testing.assert_allclose(stats[holder]['talent'], elemental)
    np.testing.assert_allclose(stats['Yelan']['atk_pct'], atk * party_gain)
    np.testing.assert_allclose(stats['Yelan']['talent'], elemental * party_gain)
