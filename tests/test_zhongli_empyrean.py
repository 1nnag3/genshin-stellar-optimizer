"""Tests for Empyrean Sojourn (ID 15050), Zhongli's beta signature (ID 13519), Geo/Crystallize, and Zhongli (v7.3.50)."""
import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from gdu import artifacts as A, weapons
from gdu.characters import char_gold, member_options
from gdu.constants import CRYO, ELECTRO, GEO, GROUP, HYDRO, NEUTRAL, PYRO, TALENT
from gdu.evaluate import Gear, TeamEval, base_stats
from gdu.optimizer import FightContext, SETS_BY_ELEMENT, initial_gear, strip_er
from gdu.reactions import Aura
from gdu.rotation import BASELINE, ZHONGLI_SIGNATURE, Member, Plan, Simulator, carry_plan, simulate
from gdu.stygian import ancient_tree, chizhang

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
import diagnostics as D  # noqa: E402
import engine as E  # noqa: E402


def test_empyrean_sojourn_2pc_4pc_enlightened_only_and_non_stacking():
    # 2pc gives +20% ER, 4pc gives +25% Skill/Burst DMG to wearer and +30% Elemental DMG to Enlightened allies (non-stacking).
    members = sorted([Member('Hu Tao', 0), Member('Pingmo', 0), Member('Qiqi', 2), Member('Zhongli', 0)], key=lambda m: m.name)
    tl = simulate(members, carry_plan(members, 'Hu Tao'), replace(BASELINE, fight_seconds=25., start_full_energy=True))
    a = tl.arrays
    # Verify 2pc ER
    er_es = base_stats('Zhongli', Gear('Favonius Lance', 'ES'), tl)['er']
    er_atk = base_stats('Zhongli', Gear('Favonius Lance', 'ATK2'), tl)['er']
    assert er_es - er_atk == pytest.approx(0.20)
    # Wearer gets +25% Skill/Burst DMG (not NA)
    zi = tl.names.index('Zhongli')
    fx = A.set_effects(tl, zi, 'Zhongli', 'ES', True)
    sb = (a['kind'] == TALENT) & np.isin(a['group'], (GROUP['skill'], GROUP['burst']))
    assert np.allclose(fx['talent'][sb], 0.25)
    assert np.allclose(fx['talent'][~sb], 0.0)
    # Team buff applies +30% Elemental DMG to Enlightened members (Hu Tao, Pingmo, Zhongli), 0% to Qiqi, non-stacking.
    one_es = [Gear('Staff of Homa', 'ATK2', 'hp_pct', 'elemental'),
              Gear('Favonius Lance', 'ATK2'),
              Gear('Favonius Sword', 'ATK2'),
              Gear('Favonius Lance', 'ES', 'hp_pct', 'hp_pct')]
    two_es = [Gear('Staff of Homa', 'ATK2', 'hp_pct', 'elemental'),
              Gear('Favonius Lance', 'ES'),
              Gear('Favonius Sword', 'ATK2'),
              Gear('Favonius Lance', 'ES', 'hp_pct', 'hp_pct')]
    ev = TeamEval(tl)
    _, stats_one, _ = ev.character_damage(one_es, details=True)
    _, stats_two, _ = ev.character_damage(two_es, details=True)
    pyro_hits = (a['owner'] == tl.names.index('Hu Tao')) & (a['element'] == PYRO)
    assert np.any(pyro_hits)
    assert np.max(stats_one['Hu Tao']['talent'][pyro_hits]) == pytest.approx(0.30)
    # Two ES wearers do not stack above 30%.
    assert np.max(stats_two['Hu Tao']['talent'][pyro_hits]) == pytest.approx(0.30)
    # Non-Enlightened Qiqi receives 0% from ES.
    qi = tl.names.index('Qiqi')
    qiqi_cryo = (a['owner'] == qi) & (a['element'] == CRYO)
    if np.any(qiqi_cryo):
        assert np.allclose(stats_one['Qiqi']['talent'][qiqi_cryo], 0.0)
    assert all('ES' in sets for sets in SETS_BY_ELEMENT.values())


def test_zhongli_signature_13519_stats_refinement_geo_contract_and_non_stacking(monkeypatch):
    # Static stats: 476 Base ATK, 110.3% CD, 16% HP at R1; scales linearly to 32% HP / 1.4% per 1k HP / 56% cap at R5.
    w = weapons.weapon_data(ZHONGLI_SIGNATURE)
    assert w['base'] == 476 and w['sub'] == ['cd', 1.103]
    r5 = weapons.account_refined({ZHONGLI_SIGNATURE: 5})[ZHONGLI_SIGNATURE]
    assert r5['hp_pct'] == pytest.approx(0.32)
    assert r5['dmg_per_1000_hp'] == pytest.approx(0.014)
    assert r5['dmg_cap'] == pytest.approx(0.56)

    # Geo Contract: 20s after Shield, buffs wearer (even off-field) and active ally (not off-field ally), x1.5 if Liyue.
    t = np.array([0., 1., 5., 25.])
    tl = SimpleNamespace(names=['Zhongli', 'Hu Tao', 'Yelan'], casts=[('Zhongli', 'shield', 1.0)], triggers={},
                         arrays={'t': t, 'active_owner': np.array([0, 1, 1, 1])})
    gear = [SimpleNamespace(weapon=ZHONGLI_SIGNATURE), SimpleNamespace(weapon=''), SimpleNamespace(weapon='')]
    out = {
        'Zhongli': {'hp': np.full(4, 40000.), 'talent': np.zeros(4)},
        'Hu Tao': {'hp': np.full(4, 30000.), 'talent': np.zeros(4)},
        'Yelan': {'hp': np.full(4, 30000.), 'talent': np.zeros(4)},
    }
    weapons.apply_team_weapon_effects(tl, gear, out, BASELINE, t)
    # Liyue wearer at 40k HP -> min(0.28, 0.007 * 40) * 1.5 = 0.42 during [1.0, 21.0]
    np.testing.assert_allclose(out['Zhongli']['talent'], [0., 0.42, 0.42, 0.])
    np.testing.assert_allclose(out['Hu Tao']['talent'], [0., 0.42, 0.42, 0.])
    np.testing.assert_allclose(out['Yelan']['talent'], [0., 0., 0., 0.])

    # Non-Liyue wearer (Escoffier) does NOT get the 1.5x multiplier (capped at 0.28).
    tl_nl = SimpleNamespace(names=['Escoffier', 'Hu Tao'], casts=[('Escoffier', 'shield', 1.0)], triggers={},
                            arrays={'t': t, 'active_owner': np.array([0, 1, 1, 1])})
    out_nl = {'Escoffier': {'hp': np.full(4, 40000.), 'talent': np.zeros(4)},
              'Hu Tao': {'hp': np.full(4, 30000.), 'talent': np.zeros(4)}}
    weapons.apply_team_weapon_effects(tl_nl, [SimpleNamespace(weapon=ZHONGLI_SIGNATURE), SimpleNamespace(weapon='')],
                                      out_nl, BASELINE, t)
    np.testing.assert_allclose(out_nl['Hu Tao']['talent'], [0., 0.28, 0.28, 0.])

    # Two copies do not stack above 0.42.
    tl_dup = SimpleNamespace(names=['Zhongli', 'Hu Tao'], casts=[('Zhongli', 'shield', 1.0), ('Hu Tao', 'shield', 1.0)],
                             triggers={}, arrays={'t': t, 'active_owner': np.array([0, 1, 1, 1])})
    out_dup = {'Zhongli': {'hp': np.full(4, 40000.), 'talent': np.zeros(4)},
               'Hu Tao': {'hp': np.full(4, 40000.), 'talent': np.zeros(4)}}
    weapons.apply_team_weapon_effects(tl_dup, [SimpleNamespace(weapon=ZHONGLI_SIGNATURE)] * 2, out_dup, BASELINE, t)
    np.testing.assert_allclose(out_dup['Hu Tao']['talent'], [0., 0.42, 0.42, 0.])
    assert E.weapon_label(ZHONGLI_SIGNATURE, generic=True) == 'Zhongli Signature R1'


def test_geo_crystallize_reaction_and_aura_tax():
    aura = Aura()
    assert aura.application('geo', 1., 0.) == (None, ())
    assert aura.element is None  # Geo never leaves an aura
    aura.application('pyro', 1., 0.1)  # 0.8U Pyro
    assert aura.application('geo', 1., 0.2) == ('crystallize_pyro', ())
    assert aura.element == 'pyro' and aura.gauge == pytest.approx(0.3, abs=0.05)


def test_zhongli_c0_to_c6_accord_empyrean_res_shred_c2_c4_c6_and_boss_ward():
    # Dual Yin+Yang alignment activates Accord with any Enlightened partner (e.g. Hu Tao Yang).
    team_c0 = sorted([Member('Zhongli', 0, True), Member('Hu Tao', 0), Member('Yelan', 0), Member('Pingmo', 0)],
                     key=lambda m: m.name)
    tl_c0 = simulate(team_c0, carry_plan(team_c0, 'Hu Tao'), replace(BASELINE, fight_seconds=25., start_full_energy=True))
    assert tl_c0.enlightenment_accord
    assert 'Zhongli: Dominus Lapidis (Hold)' in tl_c0.labels
    assert 'Zhongli: Stone Stele Resonance' in tl_c0.labels
    assert 'Zhongli: Empyrean Resonance' in tl_c0.labels
    # Universal 20% shield RES shred applies to Hu Tao Pyro hits.
    hi = tl_c0.names.index('Hu Tao')
    ht_hits = tl_c0.arrays['owner'] == hi
    assert np.any(tl_c0.arrays['p_res'][hi, ht_hits] >= 0.20 - 1e-9)
    # Dynamic Empyrean Resonance HP-scaled RES shred increases team DPS when active.
    gear_c0 = [Gear('Staff of Homa', 'ATK2', 'hp_pct', 'elemental'),
               Gear('Favonius Lance', 'ATK2'),
               Gear('Favonius Warbow', 'EoSF', 'hp_pct', 'elemental'),
               Gear(ZHONGLI_SIGNATURE, 'ES', 'hp_pct', 'hp_pct', 'hp_pct')]
    ev_c0 = TeamEval(tl_c0)
    with_emp_res = ev_c0.damage(gear_c0).sum()
    assert np.any(tl_c0.arrays['zhongli_empyrean_res'] > 0.)
    tl_c0.arrays['zhongli_empyrean_res'][:] = 0.
    without_emp_res = ev_c0.damage(gear_c0).sum()
    assert with_emp_res > without_emp_res

    # C6 Zhongli: 2 steles (1.30x Empyrean Resonance), C2 +50% shielded DMG, C4 +200% Burst DMG & +50% HP, C6 Splendorous Heavens.
    team_c6 = sorted([Member('Zhongli', 6, True), Member('Hu Tao', 0), Member('Yelan', 0), Member('Pingmo', 0)],
                     key=lambda m: m.name)
    tl_c6 = simulate(team_c6, carry_plan(team_c6, 'Hu Tao'), replace(BASELINE, fight_seconds=25., start_full_energy=True))
    a6 = tl_c6.arrays
    emp_mask = tl_c6.labels == 'Zhongli: Empyrean Resonance'
    assert np.any(emp_mask) and np.any(np.isclose(a6['mult'][emp_mask], 1.30))
    assert 'Zhongli: Splendorous Heavens' in tl_c6.labels
    spear_mask = tl_c6.labels == 'Zhongli: Splendorous Heavens'
    assert np.allclose(a6['mv_hp'][spear_mask], 0.59)
    burst_mask = tl_c6.labels == 'Zhongli: Planet Befall'
    assert np.any(burst_mask)
    zi6 = tl_c6.names.index('Zhongli')
    # Planet Befall gets C4 +200% Burst DMG + C2 Accord +50% Shield DMG = 2.50 in p_common.
    assert np.any(a6['p_common'][zi6, burst_mask] >= 2.50 - 1e-9)
    # C4 +50% HP raises Zhongli's HP after Burst cast in TeamEval.
    ev_c6 = TeamEval(tl_c6)
    _, stats_c6, base_c6 = ev_c6.character_damage(gear_c0, details=True)
    assert np.max(stats_c6['Zhongli']['hp_pct']) - base_c6['Zhongli']['hp_pct'] >= 0.50 - 1e-9

    # Zhongli satisfies protector rule, gold accounting, keeps HP% in strip_er, shows ES & zhongli_sig in diagnostics,
    # counters both Chizhang twins with Geo shield, and breaks Ancient Tree's Geo ward over a full 120s fight.
    assert char_gold('Zhongli', 0, False) == 1 and char_gold('Zhongli', 0, True) == 2 and char_gold('Zhongli', 2, True) == 4
    assert ('Zhongli', 0, True) in member_options('Zhongli', 8)
    assert E.rule_problems([['Zhongli', 0, True], ['Hu Tao', 0, False], ['Yelan', 0, False], ['Pingmo', 0, False]]) == []
    assert strip_er(Gear(ZHONGLI_SIGNATURE, 'ES', 'er', 'hp_pct', 'cr', {'er': 6, 'cd': 14}), 'high', name='Zhongli').sands == 'hp_pct'
    build = dict(members=[[m.name, m.cons, m.signature] for m in team_c0],
                 gear=[dict(g.__dict__) for g in gear_c0], plan=dict(carry_plan(team_c0, 'Hu Tao').__dict__), mode='generic')
    diag = D.rotation_diagnostics(build)
    buff_names = {b['buff'] for b in diag['buffs']}
    assert '4pc Empyrean Sojourn' in buff_names
    assert any('Zhongli Signature' in name for name in buff_names)

    tl_120 = simulate(team_c0, carry_plan(team_c0, 'Hu Tao'), replace(BASELINE, fight_seconds=120., start_full_energy=True))
    ev_120 = TeamEval(tl_120)
    tree = ancient_tree(ev_120, gear_c0)
    assert tree['initial_break'] is not None and tree['damage'] > 0.
    twins = chizhang(ev_120, gear_c0)
    assert twins['counters'][0] > 0 and twins['counters'][1] > 0

    # End-to-end generic Team Calculator smoke test with Zhongli + Empyrean Sojourn + zhongli_sig.
    res, _ = E.find_build_generic([['Hu Tao', 0, False], ['Yelan', 0, False], ['Pingmo', 0, False], ['Zhongli', 0, True]])
    assert res['dps'] > 0.
    z_idx = [m[0] for m in res['members']].index('Zhongli')
    assert res['gear'][z_idx]['weapon'] == ZHONGLI_SIGNATURE
    assert res['gear'][z_idx]['artifact_set'] == 'ES'
