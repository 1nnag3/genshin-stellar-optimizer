"""Plunge attack typing, Starwicker, beta support windows and Xianyun's signature."""
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest

from gdu.constants import ANEMO, HYDRO, TALENT
from gdu.rotation import BASELINE, Member, Plan, Simulator
from gdu.weapons import account_refined, apply_team_weapon_effects


CRANE = "Crane's Echoing Call"


def _sim(cons=0, weapon=None):
    names = ['Xianyun', 'Pingmo', 'Sandrone', 'Yae']
    members = [Member(n, cons if n == 'Xianyun' else 0) for n in names]
    profile = {n: (1., weapon if n == 'Xianyun' else None) for n in names}
    sim = Simulator(members, Plan(order=names, ca_beams=[]), replace(BASELINE, fight_seconds=60.), profile)
    sim.onfield_segments = [(0., .7, 'Xianyun'), (.7, 60., 'Pingmo')]
    return sim


def _plunge(sim, t, label, *, shockwave=True):
    sim.push(t, sim.add_hit, t, 'Pingmo', label, TALENT, HYDRO, 'na', 1., 0., 1.,
             {'attack_type': 'plunge', 'plunge_shockwave': shockwave})
    sim.drive(t + 0.05)


def test_starwicker_counts_only_assisted_shockwaves_and_shreds_active_element():
    sim = _sim()
    sim.cast('Xianyun', 'skill', 0.)
    sim.cast('Pingmo', 'skill', .5)
    sim.xianyun_wave(1)
    sim.push(.6, sim.xianyun_burst)
    _plunge(sim, .9, 'Collision', shockwave=False)
    _plunge(sim, 1., 'Landing')
    _plunge(sim, 2., 'Landing')

    pinion = [row for row in sim.tl.rows if row['label'] == 'Pingmo: Landing']
    assert [r['xianyun_quill'] for r in pinion] == [1., 1.]
    assert [r['xianyun_plunge_cr'] for r in pinion] == [.04, .04]
    assert [r['xianyun_plunge_cd'] for r in pinion] == [.28, .28]
    assert len([r for r in sim.tl.rows if r['label'].endswith('Starwicker')]) == 2
    assert len([r for r in sim.tl.rows if r['label'].endswith('Starwicker follow-up')]) == 1
    assert sim.xianyun_assistance == 5
    assert sim.xianyun_burst_until == 20.6
    assert sim.snapshot('Pingmo', 2.1, HYDRO)['res'] == pytest.approx(.40)
    assert sim.snapshot('Pingmo', 2.1, ANEMO)['res'] == 0.


def test_c6_skill_bypass_gives_no_particles_and_shreds_defense_with_accord():
    sim = _sim(6)
    sim.xianyun_skill_start()
    sim.xianyun_wave(1, c6_free=True)
    assert not sim.tl.particles
    assert sim.snapshot('Pingmo', .1, HYDRO)['xianyun_def_shred'] == .30
    assert sim.snapshot('Pingmo', .1, HYDRO)['atk'] == .50
    assert sim.snapshot('Yae', .1, ANEMO)['atk'] == 0.


def test_crane_refunds_only_plunges_and_buffs_subsequent_plunges():
    sim = _sim(weapon=CRANE)
    sim.xianyun_wave(1)
    _plunge(sim, .8, 'Landing')
    _plunge(sim, .9, 'Collision', shockwave=False)
    sim.push(1., sim.add_hit, 1., 'Pingmo', 'Skill', TALENT, HYDRO, 'skill', 1.)
    sim.drive(1.)
    assert [row[:3] for row in sim.tl.flat_energy] == [(0., 'Xianyun', 2.5), (.8, 'Xianyun', 2.5)]

    sim.tl.finalize()
    t = sim.tl.arrays['t']
    gear = [SimpleNamespace(weapon=CRANE if n == 'Xianyun' else '') for n in sim.names]
    out = {n: {'talent': np.zeros(len(t))} for n in sim.names}
    apply_team_weapon_effects(sim.tl, gear, out, BASELINE, t)
    assert np.allclose(out['Pingmo']['talent'], [0., .28, .28, 0.])
    assert account_refined({CRANE: 5})[CRANE]['plunge_dmg'] == pytest.approx(.80)
    assert account_refined({CRANE: 5})[CRANE]['plunge_energy'] == 3.5


def test_xianyun_c4_cap_skyladder_swirl_c6_opening_particles_and_teameval():
    from gdu.evaluate import Gear, TeamEval
    from gdu.rotation import carry_plan, simulate

    # C4 restores assistance AFTER Driftcloud Wave consumes a stack and never exceeds cap 8.
    sim = _sim(4)
    sim.push(0.5, sim.xianyun_burst)
    sim.drive(0.5)
    assert sim.xianyun_assistance == 8
    sim.onfield_segments = [(0., 5., 'Xianyun')]
    sim.push(1.0, sim.xianyun_wave, 1)
    sim.drive(1.0)
    assert sim.xianyun_assistance <= 8

    # Skyladder has an apply_tag and can Swirl an existing elemental aura.
    sw_sim = _sim(0)
    sw_sim.aura.application('hydro', 1.0, 0.0)
    sw_sim.xianyun_schedule_skill(0.1, 1)
    sw_sim.drive(0.3)
    skyladder = [r for r in sw_sim.tl.rows if r['label'] == 'Xianyun: Skyladder']
    assert len(skyladder) == 1 and skyladder[0]['applied'] == 1.0

    # End-to-end C6 Xianyun emits particles on every rotation's opening Skill and TeamEval scores plunge flat DMG.
    members = [Member('Xiao', 0), Member('Xianyun', 6, True), Member('Pingmo', 0), Member('Shenhe', 0)]
    tl = simulate(members, carry_plan(members, 'Xiao'), replace(BASELINE, fight_seconds=45., start_full_energy=True),
                  {m.name: (1.5, CRANE if m.name == 'Xianyun' else None) for m in members})
    xy_particles = [t for t, src, _, _ in tl.particles if src == 'Xianyun']
    assert len(xy_particles) >= 2
    ev = TeamEval(tl)
    by_name = {
        'Pingmo': Gear('Favonius Lance', 'ATK2'),
        'Shenhe': Gear('Favonius Lance', 'NO'),
        'Xianyun': Gear(CRANE, 'VV', 'atk_pct', 'atk_pct', 'atk_pct'),
        'Xiao': Gear('Primordial Jade Winged-Spear', 'MH'),
    }
    gear = [by_name[n] for n in tl.names]
    dmg = ev.character_damage(gear)
    assert dmg[tl.names.index('Xiao')].sum() > 0.
