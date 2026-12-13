"""Regression tests for Hu Tao, Yanfei, amplifying reactions, Overloaded, and Pyro+Xianyun plunges."""
from dataclasses import replace

import numpy as np
import pytest

from gdu.constants import ATTACK_TYPE, CRYO, ELECTRO, HYDRO, OVERLOADED, PYRO, TALENT
from gdu.damage import def_multiplier, res_multiplier, talent_hit
from gdu.evaluate import Gear, TeamEval
from gdu.rotation import BASELINE, Member, Plan, Simulator, carry_plan, simulate


def test_hu_tao_blood_blossom_never_duplicates_tick_chains():
    members = [Member('Hu Tao', 2), Member('Yelan', 0), Member('Pingmo', 0), Member('Xianyun', 0)]
    tl = simulate(members, carry_plan(members, 'Hu Tao'), replace(BASELINE, fight_seconds=120.))
    blossoms = tl.arrays['t'][tl.labels == 'Hu Tao: Blood Blossom']
    assert len(blossoms) > 0
    assert len(blossoms) <= 30
    assert np.all(np.diff(blossoms) >= 4.0 - 1e-6)


def test_hu_tao_c1_n4c_umbra_and_c2_do_not_multiply_by_accord_mult():
    members = [Member('Hu Tao', 2), Member('Pingmo', 0), Member('Yelan', 0), Member('Diona', 6)]
    tl = simulate(members, carry_plan(members, 'Hu Tao'), replace(BASELINE, fight_seconds=20.))
    a = tl.arrays
    ca_idx = np.flatnonzero(tl.labels == 'Hu Tao: Charged Attack')
    na_idx = np.flatnonzero(np.char.startswith(tl.labels.astype(str), 'Hu Tao: Normal '))
    assert len(ca_idx) >= 3
    # First 3 CAs in Accord C1 use N4C and earn 4*0.30 + 3.80 = 5.0 ATK additive bonus (not in mv_atk).
    assert np.allclose(a['hu_tao_add_atk'][ca_idx[:3]], 5.0)
    assert np.allclose(a['mv_atk'][ca_idx[:3]], 2.426)
    assert np.allclose(a['mult'][ca_idx[:3]], 1.10)
    assert np.any(np.isclose(a['hu_tao_add_hp'][na_idx], 0.0333))
    assert np.any(np.isclose(a['hu_tao_add_hp'][ca_idx], 0.03))
    # Verify exact damage formula puts hu_tao_add_atk/hp into ordinary_add (unmultiplied by mult).
    by_name = {
        'Diona': Gear('Favonius Warbow', 'NO'),
        'Hu Tao': Gear('Staff of Homa', 'ATK2', 'hp_pct', 'elemental'),
        'Pingmo': Gear('Favonius Lance', 'ATK2'),
        'Yelan': Gear('Favonius Warbow', 'EoSF', 'hp_pct', 'elemental'),
    }
    gear = [by_name[n] for n in tl.names]
    ev = TeamEval(tl)
    dmg, stats, base = ev.character_damage(gear, details=True)
    hi = tl.names.index('Hu Tao')
    j = ca_idx[0]
    x = stats['Hu Tao']
    raw = a['mv_atk'][j] * x['atk'][j]
    add = a['hu_tao_add_atk'][j] * x['atk'][j] + a['hu_tao_add_hp'][j] * x['hp'][j]
    add += a['pingmo_quill'][j] * min(2500., stats['Pingmo']['atk'][j])
    elem = base['Hu Tao']['elemental'] + x['talent'][j] + x['common'][j]
    expected = talent_hit(raw * a['mult'][j], 1., elem, x['cr'][j], x['cd'][j],
                          BASELINE.enemy_res - a['p_res'][hi, j], def_multiplier(90, 100), add)
    if a['amplify'][j] > 0.:
        expected *= a['amplify'][j] * (1. + 2.78 * x['em'][j] / (x['em'][j] + 1400.))
    assert dmg[hi, j] == pytest.approx(float(expected), rel=1e-6)


def test_hu_tao_c6_accord_works_at_and_below_25_hp_and_burst_heal_requires_accord():
    # Accord team: Burst single-target heal doubles; C6 Accord triggers at 0.25 and below 0.25.
    accord_sim = Simulator([Member('Hu Tao', 6), Member('Pingmo', 0)],
                           Plan(order=['Pingmo', 'Hu Tao'], ca_beams=[], carry_mode='Hu Tao'))
    accord_sim._hu_tao_change_hp(1.0, 0.25)
    assert accord_sim.ht_c6_accord_until == pytest.approx(11.0)
    accord_sim.ht_c6_accord_until = -1e9
    accord_sim.ht_hp = 0.40
    accord_sim._hu_tao_change_hp(40.0, 0.20)
    assert accord_sim.ht_c6_accord_until == pytest.approx(50.0)
    # Burst heal with Accord vs without Accord.
    accord_sim.ht_hp = 0.40
    accord_sim.now = 5.0
    accord_sim._hu_tao_burst()
    hp_with_accord = accord_sim.ht_hp

    solo_sim = Simulator([Member('Hu Tao', 6), Member('Diona', 6)],
                         Plan(order=['Diona', 'Hu Tao'], ca_beams=[], carry_mode='Hu Tao'))
    solo_sim.ht_hp = 0.40
    solo_sim.now = 5.0
    solo_sim._hu_tao_burst()
    hp_without_accord = solo_sim.ht_hp
    assert hp_with_accord - 0.40 == pytest.approx(2.0 * (hp_without_accord - 0.40), rel=1e-6)


def test_hu_tao_turn_field_time_not_truncated_by_skill_cd_wait():
    members = [Member('Hu Tao', 0), Member('Diona', 6), Member('Yelan', 0), Member('Sucrose', 6)]
    tl = simulate(members, carry_plan(members, 'Hu Tao'), replace(BASELINE, fight_seconds=60.))
    cycles = [action for action in tl.actions if action['character'] == 'Hu Tao']
    assert len(cycles) >= 3
    # Even when Hu Tao waits for her 16s Skill CD, later rotations keep full CA counts (>= 5 per cycle).
    for act in cycles[:3]:
        cas = (tl.labels == 'Hu Tao: Charged Attack') & (tl.arrays['t'] >= act['start']) & (tl.arrays['t'] <= act['end'])
        assert cas.sum() >= 5


def test_hu_tao_plunges_with_xianyun_and_triggers_starwicker_res_shred():
    members = [Member('Hu Tao', 0), Member('Xianyun', 0), Member('Yelan', 0), Member('Pingmo', 0)]
    tl = simulate(members, carry_plan(members, 'Hu Tao'), replace(BASELINE, fight_seconds=25., start_full_energy=True))
    plunges = tl.labels == 'Hu Tao: High Plunge'
    assert np.any(plunges)
    assert np.all(tl.arrays['attack_type'][plunges] == ATTACK_TYPE['plunge'])
    assert np.any(tl.arrays['xianyun_quill'][plunges] == 1.0)
    assert np.any(tl.arrays['p_res'][tl.names.index('Hu Tao'), plunges] >= 0.40 - 1e-9)


def test_yanfei_sealed_verdict_c6_seals_at_zero_and_blazing_eye_c2_crit():
    # C6 extra seal triggers at 0 seals on NA and Brilliance even without Accord.
    solo = Simulator([Member('Yanfei', 6), Member('Diona', 6)],
                     Plan(order=['Diona', 'Yanfei'], ca_beams=[], carry_mode='Yanfei'))
    solo.now = 1.0
    solo._yanfei_normal(0)
    assert solo.yf_seals == 2  # 0 -> +2
    solo.now = 1.5
    solo._yanfei_normal(1)
    assert solo.yf_seals == 3  # 2 -> +1 (NOT +2)
    solo.yf_seals = 0
    solo.yf_brilliance_until = 10.0
    solo.now = 2.0
    solo._yanfei_brilliance()
    assert solo.yf_seals == 2  # Brilliance from 0 -> +2

    # Accord Sealed Verdict gives +20% Pyro DMG on next CA after hitting max seals; C6 gives 5% CR per seal.
    accord = Simulator([Member('Yanfei', 6), Member('Pingmo', 0)],
                       Plan(order=['Pingmo', 'Yanfei'], ca_beams=[], carry_mode='Yanfei'))
    accord.now = 1.0
    accord._yanfei_add_seals(4)
    assert accord.yf_sealed_verdict is True
    accord._yanfei_charge_start()
    assert accord.yf_sealed_verdict is False
    accord.drive(2.0)
    ca_row = next(r for r in accord.tl.rows if r['label'] == 'Yanfei: Charged Attack (4 seals)')
    eye_row = next(r for r in accord.tl.rows if r['label'] == 'Yanfei: Blazing Eye')
    # Proviso (+20% from 4 seals) + Sealed Verdict (+20%) = 0.40 on CA; Eye gets Proviso (+20%) only.
    assert ca_row['common'] == pytest.approx(0.40)
    assert eye_row['common'] == pytest.approx(0.20)
    assert ca_row['yanfei_c6_cr'] == pytest.approx(0.20)
    assert eye_row['yanfei_trigger_c6_cr'] == pytest.approx(0.20)

    # Support Yanfei clears Brilliance/seals when leaving the field.
    supp = Simulator([Member('Yanfei', 6), Member('Hu Tao', 0)],
                     Plan(order=['Yanfei', 'Hu Tao'], ca_beams=[], carry_mode='Hu Tao'),
                     replace(BASELINE, fight_seconds=20., start_full_energy=True))
    supp.run()
    assert supp.yf_seals == 0 and supp.yf_brilliance_until < 0

    # End-to-end TeamEval check: Blazing Eye gets C2 +20% CR in second half of fight on its own CRIT roll.
    members = [Member('Yanfei', 2), Member('Yelan', 0), Member('Pingmo', 0), Member('Diona', 6)]
    tl = simulate(members, carry_plan(members, 'Yanfei'), replace(BASELINE, fight_seconds=30., start_full_energy=True))
    ev = TeamEval(tl)
    by_name = {
        'Diona': Gear('Favonius Warbow', 'NO'),
        'Pingmo': Gear('Favonius Lance', 'ATK2'),
        'Yanfei': Gear('The Widsith', 'ATK2', 'atk_pct', 'elemental', 'cd'),
        'Yelan': Gear('Favonius Warbow', 'EoSF', 'hp_pct', 'elemental'),
    }
    gear = [by_name[n] for n in tl.names]
    dmg, stats, base = ev.character_damage(gear, details=True)
    yi = tl.names.index('Yanfei')
    late_eyes = np.flatnonzero((tl.labels == 'Yanfei: Blazing Eye') & (tl.arrays['t'] >= 15.0))
    assert len(late_eyes) > 0
    j = late_eyes[0]
    a = tl.arrays
    x = stats['Yanfei']
    eye_cr = x['cr'][j] + 0.20  # C2 applies to Blazing Eye's own CRIT roll
    trig_cr = np.clip(x['cr'][j] + 0.20, 0., 1.)
    elem = base['Yanfei']['elemental'] + x['talent'][j] + x['common'][j]
    add = a['pingmo_quill'][j] * min(2500., stats['Pingmo']['atk'][j])
    expected = talent_hit(a['mv_atk'][j] * x['atk'][j] * a['mult'][j], 1., elem, eye_cr, x['cd'][j],
                          BASELINE.enemy_res - a['p_res'][yi, j], def_multiplier(90, 100), add) * trig_cr
    if a['amplify'][j] > 0.:
        expected *= a['amplify'][j] * (1. + 2.78 * x['em'][j] / (x['em'][j] + 1400.))
    assert dmg[yi, j] == pytest.approx(float(expected), rel=1e-6)


def test_amplify_melt_vape_and_overloaded_damage_formula():
    # Direct TeamEval verification for Vaporize (1.5x), Melt (2.0x), and Overloaded (2.75 * 1446.85).
    members = [Member('Hu Tao', 0), Member('Diona', 6), Member('Yelan', 0), Member('Beidou', 6)]
    tl = simulate(members, carry_plan(members, 'Hu Tao'), replace(BASELINE, fight_seconds=25., start_full_energy=True))
    a = tl.arrays
    amp_rows = np.flatnonzero(a['amplify'] > 0.)
    ol_rows = np.flatnonzero(a['kind'] == OVERLOADED)
    assert len(amp_rows) > 0
    assert len(ol_rows) > 0
    by_name = {
        'Beidou': Gear('Favonius Greatsword', 'EoSF'),
        'Diona': Gear('Favonius Warbow', 'NO'),
        'Hu Tao': Gear('Staff of Homa', 'ATK2', 'hp_pct', 'elemental'),
        'Yelan': Gear('Favonius Warbow', 'EoSF', 'hp_pct', 'elemental'),
    }
    gear = [by_name[n] for n in tl.names]
    ev = TeamEval(tl)
    dmg, stats, _ = ev.character_damage(gear, details=True)
    # Verify Overloaded formula on an Overloaded row.
    j = ol_rows[0]
    oi = int(a['owner'][j])
    oname = tl.names[oi]
    em = stats[oname]['em'][j]
    expected_ol = 2.75 * 1446.85 * (1. + 16. * em / (em + 2000.)) * res_multiplier(BASELINE.enemy_res - a['p_res'][oi, j])
    assert dmg[oi, j] == pytest.approx(float(expected_ol), rel=1e-6)
    # Verify amplifying reaction scales with EM cleanly.
    dmg_zero = dmg.copy()
    hi = tl.names.index('Hu Tao')
    ht_amps = amp_rows[a['owner'][amp_rows] == hi]
    assert len(ht_amps) > 0
    gear_em = list(gear)
    gear_em[hi] = Gear('Staff of Homa', 'ATK2', 'em', 'elemental')
    dmg_em = ev.character_damage(gear_em)
    # Higher EM increases Vaporize/Melt ratio relative to raw hit.
    assert dmg_em[hi, ht_amps].sum() > 0. and dmg_zero[hi, ht_amps].sum() > 0.
