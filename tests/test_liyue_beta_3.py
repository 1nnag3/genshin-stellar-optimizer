"""Rules that changed for the Enlightened Liyue characters in the third 7.4 beta (v7.3.52)."""
from dataclasses import replace

import numpy as np
import pytest

from gdu.constants import CRYO, NEUTRAL, TALENT
from gdu.data import character
from gdu.evaluate import Gear, TeamEval
from gdu.rotation import BASELINE, ZHONGLI_SIGNATURE, Member, Plan, Simulator, carry_plan, simulate

WEAPON = {'sword': 'Favonius Sword', 'claymore': 'Favonius Greatsword', 'polearm': 'Favonius Lance', 'bow': 'Favonius Warbow', 'catalyst': 'Favonius Codex'}


def simulator(*members, on_field=None, energy=None, seconds=60.):
    sim = Simulator(list(members), Plan(order=[m.name for m in members], ca_beams=[]), replace(BASELINE, fight_seconds=seconds), energy)
    sim.onfield_segments = [(0., seconds, on_field or members[0].name)]
    return sim


def rows(sim, label):
    return [row for row in sim.tl.rows if row['label'] == label]


def test_planet_befall_scales_with_other_liyue_members_and_leaves_steles():
    for others, expected, cons, steles in ((('Hu Tao',), .33 + .49, 0, 1), (('Hu Tao', 'Yelan'), .33 + .59, 1, 1),
                                           (('Hu Tao', 'Yelan', 'Qiqi'), .33 + .69, 2, 2)):
        sim = simulator(Member('Zhongli', cons), *(Member(n) for n in others))
        sim.zhongli_burst()
        assert rows(sim, 'Zhongli: Planet Befall')[0]['mv_hp'] == pytest.approx(expected)
        assert len(rows(sim, 'Zhongli: Stone Stele')) == steles
        assert sim.zhongli_stele_count(0.) == steles
    # Without Accord there is no bonus and no Stele.
    alone = simulator(Member('Zhongli', 2), Member('Qiqi'))
    alone.zhongli_burst()
    assert rows(alone, 'Zhongli: Planet Befall')[0]['mv_hp'] == pytest.approx(.33)
    assert alone.zhongli_stele_count(0.) == 0


def test_lithic_unity_reaches_zhongli_and_the_active_character_only_while_a_stele_stands():
    sim = simulator(Member('Zhongli', 6), Member('Hu Tao'), Member('Yelan'), on_field='Hu Tao')
    before = {n: sim.snapshot(n, 0., NEUTRAL) for n in sim.names}
    sim.zhongli_place_stele(0.)
    after = {n: sim.snapshot(n, 0., NEUTRAL) for n in sim.names}
    for name, share in (('Zhongli', 1.), ('Hu Tao', 1.), ('Yelan', 0.)):
        assert after[name]['common'] - before[name]['common'] == pytest.approx(.50 * share)
        assert after[name]['cd'] - before[name]['cd'] == pytest.approx(.80 * share)
    assert sim.snapshot('Hu Tao', 31., NEUTRAL)['cd'] == before['Hu Tao']['cd']


def test_splendorous_heavens_waits_for_its_holder():
    sim = simulator(Member('Zhongli', 6), Member('Hu Tao'), Member('Yelan'), on_field='Hu Tao')
    sim.zhongli_place_stele(0.)
    sim.drive(2.)
    assert sim.zhongli_c6_holder == 'Hu Tao'
    for t, name in ((2.1, 'Yelan'), (2.2, 'Hu Tao'), (2.3, 'Hu Tao')):
        sim.push(t, sim.add_hit, t, name, 'Test hit', TALENT, NEUTRAL, 'skill', 1.)
        sim.drive(t)
        assert len(rows(sim, 'Zhongli: Splendorous Heavens')) == (0 if name == 'Yelan' else 1)


def test_grand_accord_raises_max_hp_of_enlightened_members():
    members = [Member('Zhongli'), Member('Hu Tao'), Member('Yelan'), Member('Qiqi')]
    tl = simulate(members, carry_plan(members, 'Hu Tao'), replace(BASELINE, fight_seconds=20., start_full_energy=True))
    gear = [Gear(w, 'ATK2') for w in ('Favonius Lance', 'Staff of Homa', 'Favonius Warbow', 'Favonius Sword')]
    _, stats, _ = TeamEval(tl).character_damage(gear, details=True)
    late = tl.arrays['t'] > 15.
    share = tl.arrays['p_accord_hp']
    tl.arrays['p_accord_hp'] = np.zeros_like(share)
    _, plain, _ = TeamEval(tl).character_damage(gear, details=True)
    for name in tl.names:
        gain = stats[name]['hp_pct'][late] - plain[name]['hp_pct'][late]
        assert np.allclose(gain, 0. if name == 'Qiqi' else .25)


def test_goldbound_pact_refunds_energy_on_a_liyue_shield_every_18_seconds():
    profile = {'Zhongli': (1., ZHONGLI_SIGNATURE), 'Hu Tao': (1., None)}
    sim = simulator(Member('Zhongli', 0, True), Member('Hu Tao'), energy=profile)
    for t in (0., 12., 24.):
        sim.cast('Zhongli', 'shield', t)
    sim.drive(24.)
    assert [(t, amount) for t, _, amount, source in sim.tl.flat_energy if source == ZHONGLI_SIGNATURE] == [(0., 14.), (24., 14.)]


def test_xiao_c1_attack_and_c2_crit_from_losing_hp_on_field():
    sim = simulator(Member('Xiao', 2), Member('Pingmo'))
    assert sim.xiao_buffs(0., 'Xiao') == (0., 0.)
    sim.xiao_grant_feather()
    assert sim.xiao_buffs(9.9, 'Xiao')[0] == pytest.approx(.50)
    assert sim.xiao_buffs(10., 'Xiao')[0] == 0.
    for t in (1., 2., 3., 4.):
        sim.hp_change('Xiao', t)
        assert sim.xiao_buffs(t, 'Xiao')[1] == pytest.approx(.40 * min(3, t))
    assert sim.xiao_buffs(17.5, 'Xiao')[1] == pytest.approx(.80)
    assert sim.xiao_buffs(4., 'Pingmo') == (0., 0.)
    # HP lost off the field does not count, and C0 has neither effect.
    bench = simulator(Member('Xiao', 2), Member('Pingmo'), on_field='Pingmo')
    bench.hp_change('Xiao', 1.)
    assert bench.xiao_buffs(1., 'Xiao')[1] == 0.
    c0 = simulator(Member('Xiao'), Member('Pingmo'))
    c0.xiao_grant_feather()
    c0.hp_change('Xiao', 1.)
    assert c0.xiao_buffs(1., 'Xiao') == (0., 0.)


def test_keqing_c4_team_bonus_needs_an_off_field_hit_on_a_marked_enemy():
    sim = simulator(Member('Keqing', 4), Member('Yelan'))
    sim.keqing_apply_mark()
    assert sim.keqing_team_talent_bonus(0., 'Yelan', TALENT, 'burst') == 0.
    sim.keqing_after_hit(1., 'Yelan', TALENT, 'burst', False, None, False)
    assert sim.keqing_team_talent_bonus(10.9, 'Yelan', TALENT, 'burst') == pytest.approx(.20)
    assert sim.keqing_team_talent_bonus(11., 'Yelan', TALENT, 'burst') == 0.
    assert sim.keqing_team_talent_bonus(2., 'Yelan', TALENT, 'na') == 0.


def test_pingmo_c2_shares_grand_accord_attack_with_everyone():
    for cons, expected in ((0, 0.), (2, .30)):
        sim = simulator(Member('Pingmo', cons), Member('Qingping'), Member('Qiqi'))
        sim.grand_accord_until = 30.
        assert sim.snapshot('Qiqi', 1., CRYO)['atk'] == pytest.approx(expected)
        assert sim.snapshot('Qingping', 1., CRYO)['atk'] == pytest.approx(.30)


def test_chongyun_grand_accord_bonus_no_longer_needs_his_field():
    sim = simulator(Member('Chongyun'), Member('Yelan'))
    sim.grand_accord_until = 30.
    assert sim.chongyun_field_until < 0.
    assert sim.chongyun_grand_accord_damage(1., 'Chongyun', 'skill') == pytest.approx(1.)
    assert sim.chongyun_grand_accord_damage(30., 'Chongyun', 'skill') == 0.


@pytest.mark.parametrize('name,partner,carry', [('Zhongli', 'Hu Tao', 'Hu Tao'), ('Xiao', 'Xianyun', 'Xiao'), ('Ganyu', 'Shenhe', 'Ganyu'),
                                                ('Keqing', 'Yelan', 'Keqing'), ('Yanfei', 'Yelan', 'Yanfei')])
def test_every_constellation_still_runs_a_full_fight(name, partner, carry):
    for cons in range(7):
        members = [Member(name, cons), Member(partner), Member('Pingmo'), Member('Qiqi')]
        tl = simulate(members, carry_plan(members, carry), replace(BASELINE, fight_seconds=40., start_full_energy=True))
        damage = TeamEval(tl).character_damage([Gear(WEAPON[character(n)['weapon_type']], 'ATK2') for n in tl.names])
        assert np.all(np.isfinite(damage))
        assert damage[tl.names.index(name)].sum() > 0.
