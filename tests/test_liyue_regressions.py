"""Cross-cutting regressions for weapons, optimizer, Stygian 7.4 bosses, diagnostics, and shared supports."""
import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from gdu import artifact_gap, diagnostics as D, planner as E, weapons
from gdu.characters import Allocation, member_options
from gdu.constants import ANEMO, ATTACK_TYPE, CRYO, ELECTRO, ELEMENT, GROUP, HYDRO, NEUTRAL, PYRO, STELLAR, TALENT
from gdu.evaluate import Gear, TeamEval
from gdu.optimizer import FightContext, SETS_BY_ELEMENT, alt_gear_seeds, er_sweep, initial_gear, policy_refit, screen, strip_er
from gdu.rotation import BASELINE, PINGMO_SIGNATURE, Member, Plan, Simulator, carry_plan, simulate
from gdu.stygian import ancient_tree


def test_elemental_goblet_does_not_leak_onto_physical_or_chongyun_infused_hits():
    # Keqing on Physical NAs and Chongyun-infused Cryo NAs should NOT receive her own Electro goblet.
    members = [Member('Keqing', 0), Member('Chongyun', 6)]
    plan = Plan(order=['Chongyun', 'Keqing'], ca_beams=[], carry_mode='Keqing', carry_field_s=10.)
    tl = simulate(members, plan, replace(BASELINE, fight_seconds=18.))
    a = tl.arrays
    ki = tl.names.index('Keqing')
    cryo_na = (a['owner'] == ki) & (a['group'] == GROUP['na']) & (a['element'] == CRYO)
    assert np.any(cryo_na), 'Chongyun Cryo infusion must override Keqing A1 Electro infusion'
    ev = TeamEval(tl)
    g_elem = [Gear("Lion's Roar", 'ATK2', 'atk_pct', 'elemental'), Gear('Favonius Greatsword', 'NO')]
    g_atk = [Gear("Lion's Roar", 'ATK2', 'atk_pct', 'atk_pct'), Gear('Favonius Greatsword', 'NO')]
    d_elem = ev.character_damage(g_elem)[ki]
    d_atk = ev.character_damage(g_atk)[ki]
    # On Cryo-infused hits, an Electro goblet adds 0 DMG% while an ATK% goblet increases damage.
    assert np.all(d_atk[cryo_na] > d_elem[cryo_na])


def test_weapons_ca_normal_pjws_cq_lions_roar_amos_pingmo_sig():
    # 1. Astral Vulture & Thundering Pulse distinguish Charged Attacks from Normal Attacks on Ganyu.
    tl = simulate([Member('Ganyu', 0), Member('Pingmo', 0), Member('Yae', 0), Member('Sucrose', 6)],
                  carry_plan([Member('Ganyu', 0), Member('Pingmo', 0), Member('Yae', 0), Member('Sucrose', 6)], 'Ganyu'),
                  replace(BASELINE, fight_seconds=15.))
    gi = tl.names.index('Ganyu')
    arrows = (tl.labels == 'Ganyu: Frostflake Arrow') | (tl.labels == 'Ganyu: Frostflake Bloom')
    assert np.any(arrows)
    av = weapons.weapon_effects(tl, gi, 'Ganyu', "Astral Vulture's Crimson Plumage", True)['talent']
    tp = weapons.weapon_effects(tl, gi, 'Ganyu', 'Thundering Pulse', True)['talent']
    amos = weapons.weapon_effects(tl, gi, 'Ganyu', "Amos' Bow", True)['talent']
    assert np.allclose(av[arrows], 0.48)
    assert np.allclose(tp[arrows], 0.0)
    assert np.allclose(amos[tl.labels == 'Ganyu: Frostflake Arrow'], 0.20)
    assert np.allclose(amos[tl.labels == 'Ganyu: Frostflake Bloom'], 0.36)

    # 2. PJWS refreshes a shared 6s timer and applies stacks after the triggering hit.
    t = np.array([0., 4., 8., 12., 16., 20., 24., 28.])
    synth = SimpleNamespace(names=['Xiao'], casts=[], triggers={}, labels=np.full(len(t), 'Xiao: High Plunge'), arrays={
        't': t, 'owner': np.zeros(len(t), dtype=int), 'active_owner': np.zeros(len(t), dtype=int),
        'kind': np.full(len(t), TALENT), 'group': np.zeros(len(t)), 'element': np.full(len(t), ANEMO),
        'attack_type': np.full(len(t), ATTACK_TYPE['plunge']),
    })
    pjws = weapons.weapon_effects(synth, 0, 'Xiao', 'Primordial Jade Winged-Spear', True)
    # 4s spacing < 6s keeps refreshing all stacks cleanly to 7 (+12% DMG on hit 8).
    np.testing.assert_allclose(pjws['atk'], np.arange(8) * 0.032)
    assert pjws['talent'][-1] == pytest.approx(0.12) and np.all(pjws['talent'][:-1] == 0.)

    # 3. Calamity Queller gains 1 stack per elapsed second (0 at t=s, 6 at t=s+6).
    cq_t = np.array([0., 1., 5., 6.])
    cq_tl = SimpleNamespace(names=['Shenhe'], casts=[('Shenhe', 'skill', 0.)], triggers={}, labels=np.full(4, 'Shenhe: Skill'), arrays={
        't': cq_t, 'owner': np.zeros(4, dtype=int), 'active_owner': np.ones(4, dtype=int),
        'kind': np.full(4, TALENT), 'group': np.ones(4), 'element': np.full(4, CRYO),
    })
    cq = weapons.weapon_effects(cq_tl, 0, 'Shenhe', 'Calamity Queller', True)['atk']
    np.testing.assert_allclose(cq, np.array([0., 1., 5., 6.]) * 0.032 * 2.)

    # 4. Lion's Roar needs an enemy already affected by Pyro or Electro (aura column: element code plus one).
    lr_tl = SimpleNamespace(names=['Keqing', 'Hu Tao'], casts=[], triggers={}, labels=np.array(['Keqing: N1']), arrays={
        't': np.array([0.]), 'owner': np.array([0]), 'active_owner': np.array([0]),
        'kind': np.array([TALENT]), 'group': np.array([0]), 'element': np.array([PYRO]),
    })
    lr_pyro = SimpleNamespace(names=['Hu Tao', 'Yanfei'], casts=[], triggers={}, labels=np.array(['Hu Tao: N1']), arrays=lr_tl.arrays)
    for aura, bonus in ((0., 0.), (PYRO + 1., .36), (HYDRO + 1., 0.)):
        lr_pyro.arrays['aura'] = np.array([aura])
        assert weapons.weapon_effects(lr_pyro, 0, 'Hu Tao', "Lion's Roar", True)['talent'][0] == pytest.approx(bonus)

    # 5. pingmo_sig does not stack with two holders; Melody requires Skill/Burst while Cadence triggers on party NA/CA/Plunge.
    p_t = np.array([0., 1., 2.])
    p_tl = SimpleNamespace(names=['Pingmo', 'Shenhe'], casts=[], triggers={}, arrays={
        't': p_t, 'group': np.array([0, 1, 1]), 'kind': np.array([TALENT, TALENT, TALENT]),
        'element': np.array([HYDRO, CRYO, CRYO]),
    })
    two_sig = [SimpleNamespace(weapon=PINGMO_SIGNATURE), SimpleNamespace(weapon=PINGMO_SIGNATURE)]
    out_nocast = {n: {'atk_pct': np.zeros(3), 'talent': np.zeros(3)} for n in p_tl.names}
    weapons.apply_team_weapon_effects(p_tl, two_sig, out_nocast, BASELINE, p_t)
    assert np.all(out_nocast['Pingmo']['atk_pct'] == 0.)
    np.testing.assert_allclose(out_nocast['Pingmo']['talent'], [0., 0.20, 0.20])
    p_tl.casts = [('Pingmo', 'skill', 0.), ('Shenhe', 'skill', 0.)]
    out_cast = {n: {'atk_pct': np.zeros(3), 'talent': np.zeros(3)} for n in p_tl.names}
    weapons.apply_team_weapon_effects(p_tl, two_sig, out_cast, BASELINE, p_t)
    np.testing.assert_allclose(out_cast['Pingmo']['atk_pct'], [0.20, 0.20, 0.20])
    np.testing.assert_allclose(out_cast['Pingmo']['talent'], [0., 0.20, 0.20])

    # 6. Symphonist of Scents on Hu Tao does not buff teammates (self-only heal).
    ht_tl = SimpleNamespace(names=['Hu Tao', 'Yelan'], casts=[('Hu Tao', 'heal', 1.0)], triggers={}, arrays={
        't': np.array([1.0, 2.0]), 'active_owner': np.array([0, 1]),
    })
    sym_out = {n: {'atk_pct': np.zeros(2)} for n in ht_tl.names}
    weapons.apply_team_weapon_effects(ht_tl, [SimpleNamespace(weapon='Symphonist of Scents'), SimpleNamespace(weapon='')],
                                      sym_out, BASELINE, ht_tl.arrays['t'])
    np.testing.assert_allclose(sym_out['Hu Tao']['atk_pct'], [0.32, 0.32])
    np.testing.assert_allclose(sym_out['Yelan']['atk_pct'], [0., 0.])

    # 7. Xianyun heals activate Tidal Shadow, Finale of the Deep, and Harbinger of Dawn.
    xy_tl = SimpleNamespace(names=['Xianyun', 'Chongyun'], casts=[('Xianyun', 'heal', 1.0), ('Chongyun', 'skill', 0.5)],
                            triggers={}, on_field=[(0., 0.8, 'Chongyun'), (0.8, 5.0, 'Xianyun')],
                            labels=np.array(['Chongyun: Skill', 'Chongyun: N1']),
                            arrays={'t': np.array([0.5, 2.0]), 'owner': np.array([1, 1]), 'active_owner': np.array([1, 0]),
                                    'kind': np.array([TALENT, TALENT]), 'group': np.array([1, 0]), 'element': np.array([CRYO, CRYO])})
    assert weapons.weapon_effects(xy_tl, 1, 'Chongyun', 'Tidal Shadow', True)['atk'][1] > 0.
    assert weapons.weapon_effects(xy_tl, 1, 'Chongyun', 'Harbinger of Dawn', True)['cr'][1] == pytest.approx(0.28)
    assert weapons.finale_flat_atk(xy_tl, 'Chongyun', xy_tl.arrays['t'], np.full(2, 20000.))[1] > 0.


def test_optimizer_hp_kits_mh_sets_atk_supports_screen_and_member_options():
    assert 'MH' in SETS_BY_ELEMENT[ANEMO]
    assert 'MH' in SETS_BY_ELEMENT[PYRO]
    assert all(not sig for _, _, sig in member_options('Ganyu', 8))

    # strip_er preserves hp_pct sands and rolls for Hu Tao and Yelan.
    for name in ('Hu Tao', 'Yelan'):
        g = Gear('Favonius Warbow', 'EoSF', 'er', 'elemental', 'cr', {'er': 6, 'cd': 14})
        stripped = strip_er(g, 'high', name=name)
        assert stripped.sands == 'hp_pct'
        assert stripped.rolls.get('hp_pct', 0) > 0

    # Shenhe and Xianyun get atk_pct rolls in initial_gear.
    members = sorted([Member('Xiao', 0), Member('Xianyun', 0), Member('Shenhe', 0), Member('Pingmo', 0)], key=lambda m: m.name)
    ctx = FightContext(members, carry_plan(members, 'Xiao'), BASELINE)
    gear = initial_gear(ctx)
    for name in ('Shenhe', 'Xianyun'):
        assert gear[ctx.names.index(name)].rolls.get('atk_pct', 0) > 0

    # alt_gear_seeds keeps hp_pct rolls for Yelan when switching to ER sands.
    y_members = sorted([Member('Hu Tao', 0), Member('Yelan', 0), Member('Pingmo', 0), Member('Xianyun', 0)], key=lambda m: m.name)
    y_ctx = FightContext(y_members, carry_plan(y_members, 'Hu Tao'), BASELINE)
    alts = alt_gear_seeds(y_ctx)
    assert alts and alts[0][y_ctx.names.index('Yelan')].rolls.get('hp_pct', 0) > 0

    # screen() works on Liyue carry teams without crashing.
    alloc = Allocation(tuple((m.name, m.cons, m.signature) for m in y_members))
    best, _ = screen(alloc, scenario=replace(BASELINE, fight_seconds=25.))
    assert best.dps > 0.

    # artifact_gap exposes hp_pct slots and roll choices for Hu Tao / Yelan.
    fields = dict(artifact_gap._fields(y_ctx, y_ctx.names.index('Yelan')))
    assert 'hp_pct' in fields['sands'] and 'hp_pct' in fields['goblet'] and 'hp_pct' in fields['circlet']


def test_xiao_xianyun_breaks_ancient_tree_ward_and_sucrose_no_mono_anemo_idle():
    # Xiao + Xianyun blunt plunges break the Ancient Tree Geo ward and deal HP damage.
    members = sorted([Member('Xiao', 0), Member('Xianyun', 0), Member('Pingmo', 0), Member('Shenhe', 0)], key=lambda m: m.name)
    ctx = FightContext(members, carry_plan(members, 'Xiao'), BASELINE)
    gear = initial_gear(ctx)
    res = ancient_tree(ctx.ev(gear), gear)
    assert res['damage'] > 0.

    # Sucrose does not stand idle ~1s per cycle on a mono-Anemo Xiao team.
    mono = sorted([Member('Xiao', 0), Member('Xianyun', 0), Member('Faruzan', 6), Member('Sucrose', 6)], key=lambda m: m.name)
    tl = simulate(mono, carry_plan(mono, 'Xiao'), replace(BASELINE, fight_seconds=25.))
    suc_turns = [a['end'] - a['start'] for a in tl.actions if a['character'] == 'Sucrose']
    assert suc_turns and max(suc_turns) < 1.8

    # Beidou Stormbreaker does not trigger on Plunging Attacks.
    bd_team = sorted([Member('Xiao', 0), Member('Beidou', 6), Member('Xianyun', 0), Member('Pingmo', 0)], key=lambda m: m.name)
    bd_tl = simulate(bd_team, carry_plan(bd_team, 'Xiao'), replace(BASELINE, fight_seconds=25., start_full_energy=True))
    plunge_t = set(np.round(bd_tl.arrays['t'][bd_tl.labels == 'Xiao: High Plunge'], 3))
    arc_t = bd_tl.arrays['t'][bd_tl.labels == 'Beidou: Lightning']
    assert not any(round(t - 0.05, 3) in plunge_t for t in arc_t)


def test_diagnostics_pyro_vv_crane_pingmo_sig_and_yelan_driver():
    # Pyro VV uptime + Crane + Pingmo Signature show up in diagnostics.
    members = sorted([Member('Hu Tao', 0), Member('Xianyun', 0, True), Member('Pingmo', 0, True), Member('Yelan', 0)], key=lambda m: m.name)
    plan = carry_plan(members, 'Hu Tao')
    gear = [
        Gear('Staff of Homa', 'ATK2', 'hp_pct', 'elemental'),
        Gear(PINGMO_SIGNATURE, 'EoSF', 'atk_pct', 'atk_pct'),
        Gear("Crane's Echoing Call", 'VV', 'atk_pct', 'atk_pct', 'atk_pct'),
        Gear('Favonius Warbow', 'EoSF', 'hp_pct', 'elemental'),
    ]
    build = dict(members=[[m.name, m.cons, m.signature] for m in members],
                 gear=[dict(g.__dict__) for g in gear], plan=dict(plan.__dict__), mode='generic')
    diag = D.rotation_diagnostics(build)
    buff_map = {b['buff']: b['uptime_pct'] for b in diag['buffs']}
    assert buff_map.get('4pc Viridescent Venerer', 0.) > 0.
    assert any("Crane's Echoing Call" in k for k in buff_map)
    assert any('Pingmo Signature' in k for k in buff_map)

    # Yelan driver mode is reachable via carry_start_plan and matches in _matches_carry.
    y_mem = [Member('Yelan', 6), Member('Pingmo', 0), Member('Shenhe', 0), Member('Qingping', 6)]
    p = E.carry_start_plan(y_mem)
    assert p.carry_mode == 'Yelan'
    assert E._matches_carry([[m.name, m.cons, m.signature] for m in y_mem], dict(p.__dict__), 'Yelan')
