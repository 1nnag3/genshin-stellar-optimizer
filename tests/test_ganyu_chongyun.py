"""Regression checks for the two Cryo carries and their 7.4 beta mechanic branches."""
from dataclasses import replace

import numpy as np
import pytest

from gdu.constants import CRYO, GROUP, HYDRO, NEUTRAL, STELLAR, TALENT
from gdu.damage import def_multiplier, talent_hit
from gdu.evaluate import Gear, TeamEval
from gdu.rotation import BASELINE, Member, Plan, Simulator, carry_plan, simulate


def test_ganyu_single_cryo_consumes_lotus_and_boosts_same_bloom():
    members = [Member('Ganyu'), Member('Pingmo'), Member('Yae'), Member('Sucrose')]
    fight = simulate(members, carry_plan(members, 'Ganyu'), replace(BASELINE, fight_seconds=25.))
    assert 'Ganyu: Giant Ice Shard' in fight.labels
    assert 'Ganyu: Ice Shard' not in fight.labels
    assert 'Ganyu: Sagefrost Codex' not in fight.labels
    blooms = fight.arrays['mult'][fight.labels == 'Ganyu: Frostflake Bloom']
    assert 3. in blooms and 1. in blooms


def test_ganyu_multiple_cryo_adds_codex_bloom_and_ramps_shards():
    members = [Member('Ganyu', 4), Member('Pingmo'), Member('Shenhe'), Member('Yae')]
    fight = simulate(members, carry_plan(members, 'Ganyu'), replace(BASELINE, fight_seconds=25.))
    codex = fight.labels == 'Ganyu: Sagefrost Codex'
    assert codex.any() and all(fight.arrays['mult'][codex] == 2.)
    assert 'Ganyu: Giant Ice Shard' not in fight.labels
    shards = fight.labels == 'Ganyu: Ice Shard'
    assert max(fight.arrays['ganyu_burst_ramp'][shards]) == pytest.approx(.4)
    assert max(fight.arrays['ganyu_vulnerability'][shards]) == pytest.approx(.5)


def test_chongyun_field_mutates_eligible_attacks_and_cooldowns():
    members = [Member('Chongyun', 6), Member('Pingmo'), Member('Ganyu'), Member('Shenhe')]
    plan = Plan(order=[m.name for m in members], ca_beams=[])
    sim = Simulator(members, plan, replace(BASELINE, fight_seconds=18.))
    sim.onfield_segments = [(0., 1., 'Chongyun'), (1., 18., 'Pingmo')]
    sim.push(.6, sim.chongyun_skill)
    sim.drive(1.)
    assert sim.chongyun_infuses('Pingmo', 1.)
    assert not sim.chongyun_infuses('Ganyu', 1.)
    assert sim.chongyun_recovery('Pingmo', 'burst', 1., 18.) == pytest.approx(15.3)
    assert sim.chongyun_recovery('Pingmo', 'burst', 11., 18.) == 18.
    assert sim.chongyun_infuses('Pingmo', 12.)
    assert not sim.chongyun_infuses('Pingmo', 14.)
    sim.drive(12.)
    assert sim.chongyun_buffs(12., 'Pingmo', CRYO)[1] == pytest.approx(.1)
    assert sim.chongyun_buffs(12., 'Pingmo', HYDRO)[1] == 0.


def test_chongyun_c6_blades_crit_and_c4_energy_in_a_rotation():
    members = [Member('Chongyun', 6), Member('Pingmo'), Member('Shenhe'), Member('Ganyu')]
    fight = simulate(members, carry_plan(members, 'Chongyun'), replace(BASELINE, fight_seconds=18.))
    blades = fight.labels == 'Chongyun: Cloud-Parting Star'
    assert blades.sum() == 4
    assert min(fight.arrays['cd'][blades]) >= .6
    assert any(source == 'Chongyun C4' for _, _, _, source in fight.flat_energy)


def test_chongyun_accord_spirit_blades_need_accord_and_use_40pct_skill_mv():
    sc = replace(BASELINE, fight_seconds=18.)
    team = [Member('Chongyun'), Member('Pingmo'), Member('Shenhe'), Member('Qiqi')]
    tl = simulate(team, carry_plan(team, 'Chongyun'), sc)
    blade_mask = tl.labels == 'Chongyun: Accord spirit blade'
    followups = tl.arrays['t'][blade_mask]
    assert len(followups) >= 2
    assert all(b - a >= 3. - 1e-9 for a, b in zip(followups, followups[1:]))
    assert np.all(tl.arrays['group'][blade_mask] == GROUP['skill'])
    assert np.allclose(tl.arrays['mv_atk'][blade_mask], 0.40 * 3.0967, rtol=1e-4)
    # C1 Ice Unleashed is ungrouped ('none') with no ICD.
    c1_mask = tl.labels == 'Chongyun: Ice Unleashed'
    if np.any(c1_mask):
        assert np.all(tl.arrays['group'][c1_mask] == GROUP['none'])
        assert np.all(tl.arrays['applied'][c1_mask] == 1.)
    team = [Member('Chongyun', 6), Member('Diona', 6), Member('Beidou', 6), Member('Qiqi')]
    tl = simulate(team, carry_plan(team, 'Chongyun'), sc)
    assert 'Chongyun: Accord spirit blade' not in tl.labels
    # Chongyun C6 +60% CD requires Accord.
    assert np.all(tl.arrays['cd'][tl.labels == 'Chongyun: Cloud-Parting Star'] == 0.)


def test_ganyu_c4_is_additive_talent_dmg_only_and_a4_c6_require_accord():
    # Solo Ganyu C6 (no Accord): A4 gives only +20% Cryo DMG (not +40%), C6 gives no +60% CD.
    solo = [Member('Ganyu', 6), Member('Diona', 6), Member('Beidou', 6), Member('Sucrose', 6)]
    tl_solo = simulate(solo, carry_plan(solo, 'Ganyu'), replace(BASELINE, fight_seconds=20., start_full_energy=True))
    gi = tl_solo.names.index('Ganyu')
    arrows_solo = tl_solo.labels == 'Ganyu: Frostflake Arrow'
    assert np.all(tl_solo.arrays['cd'][arrows_solo] == 0.)
    shards_solo = tl_solo.labels == 'Ganyu: Ice Shard'
    assert np.all(tl_solo.arrays['p_common'][gi, shards_solo] <= 0.20 + 1e-9)

    # Accord Ganyu C6: C6 +60% CD applies to BOTH Frostflake Arrow and Frostflake Bloom.
    acc = [Member('Ganyu', 6), Member('Pingmo', 0), Member('Shenhe', 0), Member('Diona', 6)]
    tl_acc = simulate(acc, carry_plan(acc, 'Ganyu'), replace(BASELINE, fight_seconds=20., start_full_energy=True))
    assert np.any(tl_acc.arrays['cd'][tl_acc.labels == 'Ganyu: Frostflake Arrow'] >= 0.60 - 1e-9)
    assert np.any(tl_acc.arrays['cd'][tl_acc.labels == 'Ganyu: Frostflake Bloom'] >= 0.60 - 1e-9)

    # Ganyu C4 vulnerability is additive in talent_hit DMG%, NOT a post-damage multiplier on Stellar hits.
    team = [Member('Ganyu', 4), Member('Sandrone', 0), Member('Odette', 0), Member('Yae', 1)]
    tl = simulate(team, Plan(order=['Odette', 'Yae', 'Ganyu', 'Sandrone'], ca_beams=[3, 3, 3]),
                  replace(BASELINE, fight_seconds=25., start_full_energy=True))
    by_name = {
        'Ganyu': Gear('Favonius Warbow', 'NO'),
        'Odette': Gear('Favonius Sword', 'NO'),
        'Sandrone': Gear('Favonius Greatsword', 'ATK2'),
        'Yae': Gear('The Widsith', 'ATK2'),
    }
    gear = [by_name[n] for n in tl.names]
    ev = TeamEval(tl)
    with_c4 = ev.damage(gear)
    vuln = tl.arrays['ganyu_vulnerability'] > 0.
    stellar = tl.arrays['kind'] == STELLAR
    talent = tl.arrays['kind'] == TALENT
    assert np.any(vuln & stellar) and np.any(vuln & talent)
    tl.arrays['ganyu_vulnerability'][:] = 0.
    without_c4 = ev.damage(gear)
    np.testing.assert_allclose(with_c4[vuln & stellar], without_c4[vuln & stellar])
    assert np.all(with_c4[vuln & talent] > without_c4[vuln & talent])


def test_chongyun_a4_snapshots_grand_accord_skill_dmg_and_sacrificial_resets():
    team = [Member('Chongyun', 6), Member('Pingmo', 0), Member('Shenhe', 0), Member('Xianyun', 0)]
    plan = carry_plan(team, 'Chongyun')
    sc = replace(BASELINE, fight_seconds=25., start_full_energy=True)
    tl = simulate(team, plan, sc, {m.name: (2., 'Sacrificial Greatsword' if m.name == 'Chongyun' else None) for m in team})
    # Sacrificial Greatsword triggers a second Skill cast inside Chongyun's turn.
    assert np.count_nonzero(tl.labels == "Chongyun: Chonghua's Layered Frost") >= 2
    # Rimechaser Blade inherits Grand Accord +100% Skill DMG from its source Skill cast.
    ev = TeamEval(tl)
    by_name = {
        'Chongyun': Gear('Sacrificial Greatsword', 'NO'),
        'Pingmo': Gear('Favonius Lance', 'ATK2'),
        'Shenhe': Gear('Favonius Lance', 'NO'),
        'Xianyun': Gear('Favonius Codex', 'VV'),
    }
    gear = [by_name[n] for n in tl.names]
    a4_rows, src_rows = ev._chongyun_skill_source_rows
    assert np.any(a4_rows)
    with_ga = ev.damage(gear)[a4_rows]
    tl.arrays['chongyun_grand_skill'][:] = 0.
    without_ga = ev.damage(gear)[a4_rows]
    if np.any(tl.arrays['t'][src_rows] >= 0.):
        assert np.any(with_ga > without_ga)


def test_support_ganyu_burst_snapshots_onfield_before_swap():
    team = [Member('Ganyu', 6), Member('Pingmo', 0), Member('Shenhe', 0), Member('Hu Tao', 0)]
    plan = Plan(order=['Shenhe', 'Pingmo', 'Ganyu', 'Hu Tao'], ca_beams=[], carry_mode='Hu Tao')
    tl = simulate(team, plan, replace(BASELINE, fight_seconds=20., start_full_energy=True))
    shards = tl.labels == 'Ganyu: Ice Shard'
    assert np.any(shards)
    gi = tl.names.index('Ganyu')
    first_shard = np.flatnonzero(shards)[0]
    # First shard carries Ganyu's on-field snapshot from 1.833s before swapping out at 2.07s.
    assert tl.arrays['p_onfield'][gi, first_shard] == 1.0
