"""Regression checks for 7.4 party gating, Cleansing and Pingmo's timed effects."""
from dataclasses import replace

import numpy as np
import pytest

from gdu.constants import CRYO, HYDRO, NEUTRAL, STELLAR, TALENT
from gdu.evaluate import Gear, TeamEval
from gdu.reactions import Aura
from gdu.rotation import BASELINE, Member, Plan, Simulator, simulate


def simulator(*members):
    return Simulator(members, Plan(order=[m.name for m in members], ca_beams=[]))


def test_accord_requires_distinct_characters_and_grand_accord_requires_recent_casts():
    assert not simulator(Member('Pingmo'), Member('Qiqi')).enlightenment_accord
    assert not simulator(Member('Qingping'), Member('Shenhe')).enlightenment_accord
    sim = simulator(Member('Pingmo'), Member('Qingping'))
    assert sim.enlightenment_accord
    for name, ability, time in [('Pingmo', 'skill', 0), ('Pingmo', 'burst', 1), ('Qingping', 'skill', 10)]:
        sim.cast(name, ability, time)
    sim.drive(10)
    assert sim.grand_accord_until < 10
    sim.cast('Pingmo', 'skill', 12)
    sim.drive(12)
    assert sim.grand_accord_until == 42
    sim.cast('Qingping', 'skill', 15)
    sim.drive(15)
    assert sim.grand_accord_until == 42
    sim.cast('Qingping', 'burst', 24)
    sim.cast('Pingmo', 'skill', 30)
    sim.drive(30)
    assert sim.grand_accord_until == 60
    assert sim.snapshot('Qingping', 30, CRYO)['atk'] == pytest.approx(.30)


def test_cleansing_is_independent_and_only_applies_to_eligible_hit_types():
    team = (Member('Qingping'), Member('Qiqi'))
    c0 = simulator(Member('Pingmo'), *team)
    c0.pingmo_gain_cleansing(6)
    assert c0.pingmo_stacks == {'Pingmo': 5, 'Qingping': 5, 'Qiqi': 0}
    assert c0.pingmo_quill_ratio(1, 'Qingping', TALENT, 'skill', True) == 0
    assert c0.pingmo_quill_ratio(1, 'Qingping', TALENT, 'na', False) == 0
    assert c0.pingmo_quill_ratio(1, 'Qingping', STELLAR, 'na', True) == 0
    assert c0.pingmo_quill_ratio(1, 'Qingping', TALENT, 'burst', False) == pytest.approx(.583)
    assert c0.pingmo_quill_ratio(1, 'Pingmo', TALENT, 'na', True) == pytest.approx(1.313)
    assert c0.pingmo_stacks == {'Pingmo': 4, 'Qingping': 4, 'Qiqi': 0}
    assert c0.pingmo_quill_ratio(20, 'Qingping', TALENT, 'burst', False) == 0
    c2 = simulator(Member('Pingmo', 2), *team)
    c2.pingmo_gain_cleansing(3)
    assert c2.pingmo_quill_ratio(1, 'Qiqi', TALENT, 'na', True) == pytest.approx(1.5 * 1.313)
    assert c2.snapshot('Qiqi', 1, CRYO)['atk'] == 0


def test_skill_manifestation_applies_hydro_without_damage_until_burst():
    sim = simulator(Member('Pingmo'), Member('Qiqi'), Member('Beidou'))
    assert sim.pingmo_interval_reduction == pytest.approx(.8)
    sim.pingmo_open_realm(False)
    sim.onfield_segments = [(0., 20., 'Qiqi')]
    sim.now = .1
    sim.add_hit(.1, 'Qiqi', 'N1', TALENT, NEUTRAL, 'na', mv_atk=1.)
    assert sim.aura.element == 'hydro'
    assert not any('Lake Lotus' in row['label'] for row in sim.tl.rows)
    assert sim.pingmo_stacks['Pingmo'] == 1
    sim.drive(1)
    sim.now = 1.
    sim.pingmo_burst_hit()
    sim.drive(5.)
    zithersong = [row for row in sim.tl.rows if 'Arbored Zithersong' in row['label']]
    assert len(zithersong) == 1
    assert zithersong[0]['t'] == pytest.approx(3.6)
    assert zithersong[0]['mv_atk'] == pytest.approx(2.772)


def test_pingmo_e_to_q_manifests_damaging_pavilion_and_e_recast_keeps_burst_realm():
    sim = simulator(Member('Pingmo'), Member('Qingping'), Member('Shenhe'), Member('Hu Tao'))
    sim.onfield_segments = [(0., 30., 'Pingmo')]
    sim.now = 0.0
    sim.pingmo_skill()
    assert sim.pingmo_pending == 1 and not sim.pingmo_burst_realm
    # Burst upgrades to Sub-Space Epiphany BEFORE Burst hit, so E's pending Enigma deals Pavilion DMG.
    sim.now = 1.0
    sim.pingmo_burst_hit()
    pavilions = [row for row in sim.tl.rows if row['label'] == 'Pingmo: Mountain Pavilion']
    assert len(pavilions) == 1
    assert pavilions[0]['mv_atk'] == pytest.approx(2.268)
    # Recasting Skill while Burst realm is active refreshes duration without downgrading Burst realm.
    sim.now = 15.0
    sim.pingmo_open_realm(False)
    assert sim.pingmo_burst_realm is True
    assert sim.pingmo_realm_until == pytest.approx(35.0)


def test_talent_constellations_scale_their_own_damage_and_cleansing():
    c0 = simulator(Member('Pingmo'))
    c3 = simulator(Member('Pingmo', 3))
    c5 = simulator(Member('Pingmo', 5))
    assert c3.mv('Pingmo', 'skill') > c0.mv('Pingmo', 'skill')
    assert c3.mv('Pingmo', 'quill_na') > c0.mv('Pingmo', 'quill_na')
    assert c3.mv('Pingmo', 'lotus') == c0.mv('Pingmo', 'lotus')
    assert c5.mv('Pingmo', 'lotus') > c3.mv('Pingmo', 'lotus')
    assert c5.mv('Pingmo', 'skill') == c3.mv('Pingmo', 'skill')


def test_c6_turn_has_seven_infused_hits_and_shred_changes_ordinary_damage():
    team = [Member('Pingmo', 6), Member('Qingping'), Member('Diona'), Member('Sucrose')]
    sc = replace(BASELINE, fight_seconds=15.)
    tl = simulate(team, scenario=sc)
    a = tl.arrays
    normals = np.char.startswith(tl.labels.astype(str), 'Pingmo: Infused N')
    assert np.count_nonzero(normals) == 7
    assert np.all(a['element'][normals] == HYDRO)
    assert np.all(a['pingmo_c6'][normals] == 3.6)
    assert np.any(a['pingmo_def_shred'][normals] == .30)
    ev = TeamEval(tl)
    gear = [Gear(w, 'ATK2') for w in ('pingmo_sig', 'Favonius Codex', 'Favonius Warbow', 'Favonius Codex')]
    with_shred = ev.damage(gear)
    shredded = a['pingmo_def_shred'] > 0
    a['pingmo_def_shred'][:] = 0.
    without = ev.damage(gear)
    assert np.all(with_shred[normals & shredded] > without[normals & shredded])


def test_pyro_reaction_consumption_and_swirl():
    aura = Aura()
    aura.application('hydro', 1., 0.)
    assert aura.application('pyro', 1., .1)[0] == 'vaporize_1.5'
    assert aura.element == 'hydro'
    assert aura.application('pyro', 1., .2)[0] == 'vaporize_1.5'
    assert aura.element is None
    aura.application('cryo', 2., .3)
    assert aura.application('pyro', 1., .4)[0] == 'melt_2'
    assert aura.element is None
    aura.application('pyro', 1., .5)
    assert aura.application('anemo', 1., .6)[0] == 'swirl_pyro'
    assert aura.application('electro', 1., .7)[0] == 'overloaded'
