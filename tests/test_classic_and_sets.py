"""Tests for Bennett, Xiangling, Furina, Mavuika, WT, BS, GT, Scroll, OC, and their signatures."""
import sys
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from gdu import artifacts as A, diagnostics as D, planner as E, weapons
from gdu.account import has_protection
from gdu.characters import char_gold
from gdu.constants import CRYO, GROUP, HYDRO, PYRO, TALENT
from gdu.evaluate import Gear, TeamEval, base_stats
from gdu.rotation import BASELINE, Member, carry_plan, simulate, standard_plan


def test_wanderers_troupe_and_blizzard_strayer():
    # Ganyu (bow) gets +80 EM and +35% Charged Attack DMG from WT; Hu Tao (polearm) gets 0% CA DMG from 4pc WT.
    members = sorted([Member('Ganyu', 0), Member('Bennett', 6), Member('Mavuika', 0), Member('Zhongli', 0)],
                     key=lambda m: m.name)
    tl = simulate(members, carry_plan(members, 'Ganyu'), replace(BASELINE, fight_seconds=25., start_full_energy=True))
    gi = tl.names.index('Ganyu')
    assert base_stats('Ganyu', Gear("Amos' Bow", 'WT'), tl)['em'] - base_stats('Ganyu', Gear("Amos' Bow", 'ATK2'), tl)['em'] == pytest.approx(80.0)
    fx_ganyu = A.set_effects(tl, gi, 'Ganyu', 'WT', True)
    ca_rows = (tl.arrays['owner'] == gi) & np.isin(tl.labels, ('Ganyu: Frostflake Arrow', 'Ganyu: Frostflake Bloom'))
    assert np.any(ca_rows)
    assert np.allclose(fx_ganyu['talent'][ca_rows], 0.35)
    skill_rows = (tl.arrays['owner'] == gi) & (tl.arrays['group'] == GROUP['skill'])
    assert np.allclose(fx_ganyu['talent'][skill_rows], 0.0)

    # Polearm user (Zhongli) does not get 4pc WT CA DMG.
    zi = tl.names.index('Zhongli')
    fx_zl = A.set_effects(tl, zi, 'Zhongli', 'WT', True)
    assert np.allclose(fx_zl['talent'], 0.0)

    # Blizzard Strayer: 2pc +15% Cryo DMG (Cryo only), 4pc +20% CR vs Cryo aura, +40% CR when freezeable=True + Frozen.
    f_mem = sorted([Member('Ganyu', 0), Member('Escoffier', 0), Member('Furina', 0), Member('Qingping', 6)],
                   key=lambda m: m.name)
    tl_boss = simulate(f_mem, carry_plan(f_mem, 'Ganyu'), replace(BASELINE, fight_seconds=25., start_full_energy=True, freezeable=False))
    tl_frz = simulate(f_mem, carry_plan(f_mem, 'Ganyu'), replace(BASELINE, fight_seconds=25., start_full_energy=True, freezeable=True))
    assert base_stats('Ganyu', Gear("Amos' Bow", 'BS'), tl_boss)['elemental'] - base_stats('Ganyu', Gear("Amos' Bow", 'ATK2'), tl_boss)['elemental'] == pytest.approx(0.15)
    assert base_stats('Furina', Gear('Favonius Sword', 'BS'), tl_boss)['elemental'] == pytest.approx(0.0)
    g_idx_b = tl_boss.names.index('Ganyu')
    bs_boss = A.set_effects(tl_boss, g_idx_b, 'Ganyu', 'BS', True)['cr']
    assert np.max(bs_boss) == pytest.approx(0.20)
    g_idx_f = tl_frz.names.index('Ganyu')
    bs_frz = A.set_effects(tl_frz, g_idx_f, 'Ganyu', 'BS', True)['cr']
    assert np.max(bs_frz) == pytest.approx(0.40)


@pytest.mark.parametrize('full, expected', [(True, ['skill', 'burst']), (False, ['skill'])])
def test_bennett_uses_skill_first_and_only_bursts_when_funded(full, expected):
    team = [Member('Bennett', 6), Member('Xiangling', 6)]
    sc = replace(BASELINE, fight_seconds=1.2, start_full_energy=full)
    profile = {m.name: (1., None) for m in team}
    tl = simulate(team, standard_plan(team), sc, profile)
    assert [ability for name, ability, _ in tl.casts if name == 'Bennett'] == expected
    assert tl.actions[0]['end'] == pytest.approx(1.17 if full else .42)


def test_bennett_base_atk_buff_c6_and_xiangling_pyronado_snapshot():
    assert char_gold('Bennett', 6, False) == 0 and char_gold('Xiangling', 6, False) == 0
    assert has_protection([('Bennett', 6)])

    team = sorted([Member('Ganyu', 0), Member('Bennett', 6), Member('Xiangling', 6), Member('Zhongli', 0)],
                  key=lambda m: m.name)
    tl = simulate(team, carry_plan(team, 'Ganyu'), replace(BASELINE, fight_seconds=30., start_full_energy=True))
    assert 'Bennett: Fantastic Voyage' in tl.labels
    assert 'Xiangling: Pyronado' in tl.labels
    assert 'Xiangling: Guoba Attack' in tl.labels

    # Higher Base ATK sword on Bennett (Aquila Favonia 674 vs Favonius Sword 454) increases team ATK & Xiangling snapshotted Pyronado DPS.
    gear_fav = [Gear('Favonius Sword', 'NO', 'er', 'hp_pct', 'cr'),
                Gear("Amos' Bow", 'WT', 'em', 'elemental', 'cr'),
                Gear('"The Catch"', 'EoSF', 'er', 'elemental', 'cr'),
                Gear('Favonius Lance', 'ES', 'hp_pct', 'hp_pct', 'cr')]
    gear_aquila = [Gear('Aquila Favonia', 'NO', 'er', 'hp_pct', 'cr')] + gear_fav[1:]
    ev = TeamEval(tl)
    dmg_fav, stats_fav, _ = ev.character_damage(gear_fav, details=True)
    dmg_aq, stats_aq, _ = ev.character_damage(gear_aquila, details=True)
    xi = tl.names.index('Xiangling')
    gi = tl.names.index('Ganyu')
    assert dmg_aq[xi].sum() > dmg_fav[xi].sum()
    assert dmg_aq[gi].sum() > dmg_fav[gi].sum()
    # Bennett flat ATK scaling at C5+ (Lv13 Burst 1.19 + C1 0.20 = 1.39x Base ATK): diff = 1.39 * (674 - 454) ~ 305.8 ATK.
    flat_diff = np.max(stats_aq['Ganyu']['flat'] - stats_fav['Ganyu']['flat'])
    assert flat_diff == pytest.approx(1.39 * (674 - 454), rel=0.02)
    # Xiangling C1 applies -15% Pyro RES on Guoba hit.
    bi = tl.names.index('Bennett')
    pyro_rows = tl.arrays['element'] == PYRO
    assert np.any(tl.arrays['p_res'][bi, pyro_rows] >= 0.35 - 1e-9)  # Zhongli 20% + Xiangling C1 15%
    # Pyronado Swing 3 snapshots Bennett C6 (+15% Pyro DMG) BEFORE Xiangling C6 (+15% more) turns on (so 0.15, not 0.30).
    s3 = np.flatnonzero(tl.labels == 'Xiangling: Pyronado Swing 3')
    assert len(s3) > 0
    assert tl.arrays['p_common'][xi, s3[0]] == pytest.approx(0.15)
    guoba_rows = np.flatnonzero(tl.labels == 'Xiangling: Guoba Attack')
    assert len(guoba_rows) > 0 and tl.arrays['p_common'][xi, guoba_rows[0]] == pytest.approx(0.30)


def test_furina_fanfare_drain_golden_troupe_splendor_mh_and_c6():
    assert char_gold('Furina', 0, True) == 2 and char_gold('Furina', 2, True) == 4
    assert not has_protection([('Furina', 0)]) and has_protection([('Furina', 6)])

    team_c0 = sorted([Member('Ganyu', 0), Member('Escoffier', 0), Member('Furina', 0, True), Member('Qingping', 6)],
                     key=lambda m: m.name)
    tl = simulate(team_c0, carry_plan(team_c0, 'Ganyu'), replace(BASELINE, fight_seconds=35., start_full_energy=True))
    assert 'Furina: Gentilhomme Usher' in tl.labels
    assert 'Furina: Mademoiselle Crabaletta' in tl.labels
    # Furina drains party HP and Escoffier heals it back -> HP changes drive MH stacks & Fanfare DMG Bonus.
    assert len(tl.hp_changes.get('Ganyu', [])) >= 3
    gi = tl.names.index('Ganyu')
    fi = tl.names.index('Furina')
    assert np.max(tl.arrays['p_common'][gi]) > 0.30
    # Golden Troupe gives +70% off-field Skill DMG on Salon Members and +45% on-field on Ousia Bubble.
    gt_fx = A.set_effects(tl, fi, 'Furina', 'GT', True)['talent']
    salon_rows = tl.labels == 'Furina: Mademoiselle Crabaletta'
    bubble_rows = tl.labels == 'Furina: Ousia Bubble'
    assert np.any(salon_rows) and np.any(np.isclose(gt_fx[salon_rows], 0.70))
    assert np.any(bubble_rows) and np.allclose(gt_fx[bubble_rows], 0.45)
    # Splendor of Tranquil Waters grants Skill DMG stacks + HP% stacks from own & ally HP changes.
    gear = [Gear('Favonius Lance', 'ToM'),
            Gear('Splendor of Tranquil Waters', 'GT', 'er', 'hp_pct', 'cr'),
            Gear("Amos' Bow", 'MH', 'atk_pct', 'elemental', 'cd'),
            Gear('Favonius Codex', 'NO')]
    ev = TeamEval(tl)
    _, stats, base = ev.character_damage(gear, details=True)
    assert np.max(stats['Furina']['hp_pct']) - base['Furina']['hp_pct'] >= 0.28 - 1e-9
    # Marechaussee Hunter reaches +36% CR on Ganyu thanks to Furina drain + Escoffier heal.
    mh_cr = A.set_effects(tl, gi, 'Ganyu', 'MH', True)['cr']
    assert np.max(mh_cr) == pytest.approx(0.36)

    # C2 Furina reaches higher Fanfare DMG and overflow Max HP%; C6 weaves infused Hydro NAs & party healing.
    team_c6 = sorted([Member('Ganyu', 0), Member('Escoffier', 0), Member('Furina', 6, True), Member('Qingping', 6)],
                     key=lambda m: m.name)
    tl6 = simulate(team_c6, carry_plan(team_c6, 'Ganyu'), replace(BASELINE, fight_seconds=35., start_full_energy=True))
    assert 'Furina: Center of Attention N1' in tl6.labels
    assert np.max(tl6.arrays['furina_c2_hp']) > 0.50
    assert np.max(tl6.arrays['p_common'][tl6.names.index('Ganyu')]) > 0.90


def test_mavuika_subdps_melt_scroll_and_onfield_carry_obsidian_blazing_suns():
    assert char_gold('Mavuika', 0, True) == 2 and char_gold('Mavuika', 2, True) == 4
    # Off-field Pyro sub-DPS in Solo-Cryo Ganyu Melt: Ganyu Melts 400% Lotus Blooms + 759% Giant Ice Shards,
    # Mavuika procs 4pc Scroll (+40% Pyro & Cryo DMG) and C2 -20% DEF shred.
    melt_team = sorted([Member('Ganyu', 0), Member('Bennett', 6), Member('Mavuika', 2, True), Member('Zhongli', 0)],
                       key=lambda m: m.name)
    tl_melt = simulate(melt_team, carry_plan(melt_team, 'Ganyu'), replace(BASELINE, fight_seconds=35., start_full_energy=True))
    assert tl_melt.enlightenment_accord
    assert 'Mavuika: Searing Radiance' in tl_melt.labels
    assert 'Mavuika: Sunfell Slice' in tl_melt.labels
    assert 'Ganyu: Giant Ice Shard' in tl_melt.labels
    bloom_rows = tl_melt.labels == 'Ganyu: Frostflake Bloom'
    assert np.any(np.isclose(tl_melt.arrays['mult'][bloom_rows], 4.0))
    assert np.any(tl_melt.arrays['amplify'][bloom_rows] == 1.5)  # Ganyu Reverse Melt!
    assert np.any(np.isclose(tl_melt.arrays['mavuika_def_shred'], 0.20))

    # 4pc Scroll grants +40% DMG to both Cryo and Pyro when Mavuika triggers Melt in Nightsoul's Blessing.
    gear_melt = [Gear('Aquila Favonia', 'NO', 'er', 'hp_pct', 'cr'),
                 Gear("Amos' Bow", 'WT', 'em', 'elemental', 'cr'),
                 Gear('A Thousand Blazing Suns', 'Scroll', 'atk_pct', 'elemental', 'cr'),
                 Gear('Favonius Lance', 'ES', 'hp_pct', 'hp_pct', 'cr')]
    teamfx = A.team_set_effects(tl_melt, gear_melt)
    cryo_hits = tl_melt.arrays['element'] == CRYO
    assert np.max(teamfx['scroll_dmg'][cryo_hits]) == pytest.approx(0.40)

    # On-field Mavuika carry mode: Flamestrider Charged Spins + Obsidian Codex (+15% DMG, +40% CR) + A Thousand Blazing Suns (x1.75 Nightsoul).
    carry_team = sorted([Member('Mavuika', 2, True), Member('Bennett', 6), Member('Furina', 0), Member('Zhongli', 0)],
                        key=lambda m: m.name)
    tl_carry = simulate(carry_team, carry_plan(carry_team, 'Mavuika'), replace(BASELINE, fight_seconds=35., start_full_energy=True))
    assert 'Mavuika: Flamestrider Charged Spin' in tl_carry.labels
    mi = tl_carry.names.index('Mavuika')
    oc = A.set_effects(tl_carry, mi, 'Mavuika', 'OC', True)
    spin_rows = tl_carry.labels == 'Mavuika: Flamestrider Charged Spin'
    assert np.any(spin_rows)
    assert np.allclose(oc['cr'][spin_rows], 0.40)
    assert np.allclose(oc['common'][spin_rows], 0.15)
    sig_fx = weapons.weapon_effects(tl_carry, mi, 'Mavuika', 'A Thousand Blazing Suns', True)
    assert np.max(sig_fx['atk'][spin_rows]) == pytest.approx(0.28 * 1.75)
    assert np.max(sig_fx['cd'][spin_rows]) == pytest.approx(0.20 * 1.75)

    # End-to-end Generic Team Calculator + Diagnostics smoke test on Ganyu Melt & Ganyu Freeze.
    res_melt, _ = E.find_build_generic([['Ganyu', 0, False], ['Bennett', 6, False], ['Mavuika', 0, False], ['Zhongli', 0, False]])
    assert res_melt['dps'] > 0.
    diag = D.rotation_diagnostics(res_melt)
    assert any('Scroll' in b['buff'] for b in diag['buffs'])
    res_frz, _ = E.find_build_generic([['Ganyu', 0, False], ['Escoffier', 0, False], ['Furina', 0, False], ['Qingping', 6, False]])
    assert res_frz['dps'] > 0.


def test_ayaka_c0_to_c6_mistsplitter_and_team_calc():
    assert char_gold('Ayaka', 0, True) == 2 and char_gold('Ayaka', 6, True) == 8
    # C0 Ayaka: Dash -> N1 -> Q (19 cuts + 1 bloom, 3-stack Mistsplitter = +40% Cryo DMG) -> E -> N2C.
    team_c0 = sorted([Member('Ayaka', 0, True), Member('Escoffier', 0), Member('Furina', 0), Member('Vody', 0)],
                     key=lambda m: m.name)
    tl0 = simulate(team_c0, carry_plan(team_c0, 'Ayaka'), replace(BASELINE, fight_seconds=25., start_full_energy=True))
    assert 'Ayaka: Soumetsu Cut' in tl0.labels
    assert 'Ayaka: Soumetsu Bloom' in tl0.labels
    assert 'Ayaka: Soumetsu Mini Cut' not in tl0.labels
    ai0 = tl0.names.index('Ayaka')
    ms = weapons.weapon_effects(tl0, ai0, 'Ayaka', 'Mistsplitter Reforged', True)['talent']
    cut_rows = tl0.labels == 'Ayaka: Soumetsu Cut'
    assert np.any(cut_rows) and np.max(ms[cut_rows]) == pytest.approx(0.12 + 0.28)
    assert np.allclose(tl0.arrays['ayaka_def_shred'], 0.0)

    # C6R1 Ayaka: C2 mini storms (0.20x mult), C4 -30% DEF shred, C6 +298% CA DMG across all 3 hits of triggering CA.
    team_c6 = sorted([Member('Ayaka', 6, True), Member('Escoffier', 2, True), Member('Furina', 2, True), Member('Vody', 2, True)],
                     key=lambda m: m.name)
    tl6 = simulate(team_c6, carry_plan(team_c6, 'Ayaka'), replace(BASELINE, fight_seconds=25., start_full_energy=True))
    mini_rows = tl6.labels == 'Ayaka: Soumetsu Mini Cut'
    assert np.any(mini_rows) and np.allclose(tl6.arrays['mult'][mini_rows], 0.20)
    assert np.any(np.isclose(tl6.arrays['ayaka_def_shred'], 0.30))
    ai6 = tl6.names.index('Ayaka')
    ca_rows = np.isin(tl6.labels, ('Ayaka: Charged Attack 1', 'Ayaka: Charged Attack 2', 'Ayaka: Charged Attack 3'))
    assert np.any(tl6.arrays['p_common'][ai6, ca_rows] >= 2.98 - 1e-9)
    # Escoffier C1 (+60% Cryo CD) activates in all-Hydro/Cryo Ayaka Freeze.
    assert np.any(tl6.arrays['p_cd'][ai6, ca_rows] >= 0.60 - 1e-9)

    res_ayk, _ = E.find_build_generic([['Ayaka', 6, True], ['Escoffier', 2, True], ['Furina', 2, True], ['Vody', 2, True]])
    assert res_ayk['dps'] > 0.
    a_idx = [m[0] for m in res_ayk['members']].index('Ayaka')
    assert res_ayk['gear'][a_idx]['weapon'] == 'Mistsplitter Reforged'

