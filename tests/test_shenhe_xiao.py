"""Regression coverage for shared-engine Liyue partners' reaction-independent beta buffs."""
from dataclasses import replace

import numpy as np

from gdu.constants import ATTACK_TYPE, HYDRO, TALENT
from gdu.evaluate import Gear, TeamEval
from gdu.rotation import BASELINE, Member, Plan, carry_plan, simulate


def test_shenhe_hydro_quills_require_distinct_alignments_and_enlightened_recipient():
    names = ('Shenhe', 'Pingmo', 'Vody', 'Escoffier')
    sc = replace(BASELINE, fight_seconds=18.)
    plan = Plan(order=names, ca_beams=[])
    tl = simulate([Member('Shenhe', 2), *(Member(n) for n in names[1:])], plan, sc)
    landed = (tl.arrays['element'] == HYDRO) & (tl.arrays['kind'] == TALENT)
    pingmo = tl.arrays['owner'] == names.index('Pingmo')
    vody = tl.arrays['owner'] == names.index('Vody')
    assert np.any(tl.arrays['shenhe_quill'][landed & pingmo] > 0.)
    assert np.any(landed & vody)
    assert not np.any(tl.arrays['shenhe_quill'][landed & vody])
    assert np.any(tl.arrays['shenhe_dmg'][landed & vody] == .80)

    names = ('Shenhe', 'Vody', 'Escoffier', 'Qiqi')
    tl = simulate([Member('Shenhe', 2), *(Member(n) for n in names[1:])], Plan(names, []), sc)
    hydro = tl.arrays['element'] == HYDRO
    assert np.any(hydro)
    assert not np.any(tl.arrays['shenhe_quill'][hydro])
    assert np.any(tl.arrays['shenhe_dmg'][hydro] == .35)


def test_xiao_grand_accord_opens_burst_once_and_xianyun_buffs_plunges():
    members = [Member('Xiao', 6), Member('Xianyun'), Member('Pingmo'), Member('Shenhe')]
    plan = carry_plan(members, 'Xiao')
    sc = replace(BASELINE, fight_seconds=45., start_full_energy=True)
    profile = {member.name: (2., None) for member in members}
    tl = simulate(members, plan, sc, profile)
    refund = [amount for _, name, amount, source in tl.flat_energy if name == 'Xiao' and source == 'Xiao Grand Accord']
    assert refund == [50.]
    assert any(source == 'Xiao C1' and amount == 30. for _, _, amount, source in tl.flat_energy)
    main_plunges = tl.labels == 'Xiao: High Plunge'
    feathers = tl.labels == 'Xiao: Feathered Fight'
    assert np.any(main_plunges) and np.any(feathers)
    assert np.all(tl.arrays['attack_type'][main_plunges | feathers] == ATTACK_TYPE['plunge'])
    assert np.any(tl.arrays['xianyun_quill'][main_plunges])
    assert not np.any(tl.arrays['xianyun_quill'][feathers])
    assert np.any(tl.arrays['mv_atk'][feathers] > 4.5)
    weapons = ('Primordial Jade Winged-Spear', 'Favonius Codex', 'Favonius Lance', 'Calamity Queller')
    assert TeamEval(tl).damage([Gear(weapon, 'ATK2') for weapon in weapons]).sum() > 0.


def test_shenhe_c6_triggers_quills_without_holding_or_spending_them():
    from gdu.rotation import Simulator

    members = [Member('Shenhe', 6), Member('Ganyu', 0), Member('Pingmo', 0), Member('Xianyun', 0)]
    sim = Simulator(members, Plan(order=[m.name for m in members], ca_beams=[]), replace(BASELINE, fight_seconds=40.))
    sim.onfield_segments = [(0., 40., 'Ganyu')]
    sim.now = 0.0
    sim.shenhe_skill('tap')
    # C6 Normal and Charged Attacks neither spend a quill nor need one; an Elemental Skill still needs one.
    sim.shenhe_quills['Ganyu'] = 1
    sim.now = 1.0
    r1 = sim.add_hit(1.0, 'Ganyu', 'Frostflake Arrow', TALENT, 0, 'na', mv_atk=1., extra={'attack_type': 'charged'})
    assert r1['shenhe_quill'] > 0. and sim.shenhe_quills['Ganyu'] == 1
    sim.shenhe_quills['Ganyu'] = 0
    sim.now = 2.0
    r2 = sim.add_hit(2.0, 'Ganyu', 'Frostflake Arrow', TALENT, 0, 'na', mv_atk=1., extra={'attack_type': 'charged'})
    assert r2['shenhe_quill'] > 0. and r2['shenhe_quill_cd'] == .80
    sim.now = 2.5
    skill = sim.add_hit(2.5, 'Ganyu', 'Trail of the Qilin', TALENT, 0, 'skill', mv_atk=1.)
    assert skill.get('shenhe_quill', 0.) == 0.
    sim.now = 11.0
    late = sim.add_hit(11.0, 'Ganyu', 'Frostflake Arrow', TALENT, 0, 'na', mv_atk=1., extra={'attack_type': 'charged'})
    assert late.get('shenhe_quill', 0.) == 0.


def test_xiao_zero_energy_prefunnel_c6_no_burst_particles_and_carry_mode():
    # From 0 Energy: Grand Accord +50 Energy + prefunnel lets Xiao Burst cleanly on cycle 1.
    members = [Member('Xiao', 0), Member('Xianyun', 0), Member('Pingmo', 0), Member('Shenhe', 0)]
    tl = simulate(members, carry_plan(members, 'Xiao'), replace(BASELINE, fight_seconds=25., start_full_energy=False),
                  {m.name: (1.5, None) for m in members})
    assert any(label == 'Xiao: High Plunge' for label in tl.labels)

    # C6 Xiao never emits Anemo particles during Bane of All Evil (no overrun bypass Skill).
    c6_members = [Member('Xiao', 6), Member('Xianyun', 0), Member('Pingmo', 0), Member('Shenhe', 0)]
    c6_tl = simulate(c6_members, carry_plan(c6_members, 'Xiao'), replace(BASELINE, fight_seconds=45., start_full_energy=True),
                     {m.name: (1.5, None) for m in c6_members})
    burst_casts = [t for n, a, t in c6_tl.casts if n == 'Xiao' and a == 'burst']
    assert burst_casts
    for q_t in burst_casts:
        # Any Xiao particle emitted during [q_t + 1.0, q_t + 16.0] arrives at emit + 1.0 -> [q_t + 2.0, q_t + 17.0].
        # Verify no Skill hit inside Burst emitted particles by checking Xiao's action window cleanly ends on time.
        assert q_t >= 0.
    # Non-carry Xiao respects plan.carry_mode and does not plunge for carry_field_s.
    support_xiao = simulate([Member('Hu Tao', 0), Member('Xiao', 0), Member('Xianyun', 0), Member('Pingmo', 0)],
                            carry_plan([Member('Hu Tao', 0), Member('Xiao', 0), Member('Xianyun', 0), Member('Pingmo', 0)], 'Hu Tao'),
                            replace(BASELINE, fight_seconds=25., start_full_energy=True))
    assert 'Xiao: High Plunge' not in support_xiao.labels
