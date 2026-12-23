"""Regression tests for simulator and data fixes surfaced by the stygian.moe DPS dummy benchmark."""
from dataclasses import replace

import numpy as np
import pytest

from gdu import data, optimizer
from gdu.constants import ATTACK_TYPE, ELEMENT, HEXEREI, PYRO
from gdu.optimizer import FightContext, HANDOFF_SETS, allowed_sets, initial_gear
from gdu.rotation import BASELINE, Member, Simulator, burst_when_ready, carry_plan, simulate, standard_plan


def test_all_support_team_rotation_trials_do_not_crash():
    """All-support teams with carry_mode == '' must produce valid rotation trials without StopIteration."""
    members = sorted([Member('Columbina', 0), Member('Ineffa', 0), Member('Sucrose', 6), Member('Fischl', 6)], key=lambda m: m.name)
    plan = burst_when_ready(standard_plan(members))
    assert plan.carry_mode == ''
    ctx = FightContext(members, plan, BASELINE)
    gear = initial_gear(ctx)
    best = optimizer._result({}, ctx, gear, 'S0')
    trials = list(optimizer.rotation_trials(members, best.plan))
    assert len(trials) >= 1


def test_hexerei_sets_rw_and_cg_apply_to_all_hexerei_members():
    """RW and CG must recognize all 12 HEXEREI characters, and CG Hexerei buffs both wearer and active element."""
    sets = data.artifacts()['sets']
    assert set(sets['RW']['piece4']['witch_characters']) == set(HEXEREI)
    assert set(sets['CG']['rules'][0]['characters']) == set(HEXEREI)
    assert 'CG' in HANDOFF_SETS
    assert 'RW' in allowed_sets('Varka', BASELINE)

    members = sorted([Member('Varka', 0), Member('Nicole', 0), Member('Bennett', 6), Member('Zhongli', 0)], key=lambda m: m.name)
    plan = carry_plan(members, 'Varka')
    ctx = FightContext(members, plan, BASELINE)
    gear = initial_gear(ctx)
    ni = ctx.names.index('Nicole')
    vi = ctx.names.index('Varka')
    gear_base = [replace(g, artifact_set='NO' if i == ni else g.artifact_set) for i, g in enumerate(gear)]
    gear_cg = [replace(g, artifact_set='CG' if i == ni else g.artifact_set) for i, g in enumerate(gear)]
    ev_cg = ctx.ev(gear_cg)
    st_base, _ = ev_cg.stat_arrays(gear_base)
    st_cg, _ = ev_cg.stat_arrays(gear_cg)
    tl = ev_cg.tl
    a = tl.arrays
    varka_anemo = (a['owner'] == vi) & (a['active_owner'] == vi) & (a['element'] == ELEMENT['Varka'])
    assert varka_anemo.any()
    diff = st_cg['Varka']['talent'][varka_anemo] - st_base['Varka']['talent'][varka_anemo]
    assert np.max(diff) >= 0.39


def test_mavuika_gains_fighting_spirit_from_natlan_teammates_and_melts_burst():
    """Mavuika must receive Fighting Spirit from scripted Natlan teammates and Melt Sunfell Slice off Citlali."""
    members = sorted([Member('Mavuika', 0), Member('Xilonen', 0), Member('Citlali', 0), Member('Bennett', 6)], key=lambda m: m.name)
    plan = burst_when_ready(carry_plan(members, 'Mavuika'))
    tl = simulate(members, plan, BASELINE)
    a = tl.arrays
    mav_i = tl.names.index('Mavuika')
    sunfell = np.array([lbl == 'Mavuika: Sunfell Slice' for lbl in tl.labels])
    assert sunfell.sum() >= 3
    assert (a['amplify'][sunfell] == 2.0).any()
    assert len(tl.nightsoul_consume.get('Xilonen', ())) >= 2
    assert len(tl.nightsoul_consume.get('Citlali', ())) >= 2

    # C6 Citlali also feeds Mavuika Fighting Spirit immediately on gaining Nightsoul points.
    members_c6 = sorted([Member('Mavuika', 0), Member('Xilonen', 0), Member('Citlali', 6), Member('Bennett', 6)], key=lambda m: m.name)
    tl_c6 = simulate(members_c6, burst_when_ready(carry_plan(members_c6, 'Mavuika')), BASELINE)
    assert len(tl_c6.nightsoul_consume.get('Citlali', ())) >= 4
    assert (tl_c6.arrays['owner'] == tl_c6.names.index('Mavuika')).sum() > 20


def test_varesa_opens_nightsoul_and_gets_fiery_passion_bonus_skill():
    """Varesa opens nightsoul on Skill/Plunge, gains bonus Skill charge entering Fiery Passion, and scales NA at C5."""
    assert data.character('Varesa')['constellations']['c5_target'] == 'na'
    members = sorted([Member('Varesa', 0), Member('Iansan', 6), Member('Chevreuse', 6), Member('Mavuika', 0)], key=lambda m: m.name)
    tl = simulate(members, burst_when_ready(carry_plan(members, 'Varesa')), BASELINE)
    assert len(tl.nightsoul_windows.get('Varesa', ())) >= 5
    skill_casts = [t for who, ab, t in tl.casts if who == 'Varesa' and ab == 'skill' and t < 30.0]
    assert len(skill_casts) >= 4


def test_durin_uses_darkness_mode_in_melt_with_xilonen():
    """Durin beside Cryo + Geo (Xilonen) must enter Darkness mode instead of Purity mode."""
    members = sorted([Member('Durin', 0), Member('Citlali', 0), Member('Xilonen', 0), Member('Bennett', 6)], key=lambda m: m.name)
    tl = simulate(members, burst_when_ready(standard_plan(members)), BASELINE)
    assert len(tl.windows.get(('Durin', 'dark'), ())) >= 2
    assert len(tl.windows.get(('Durin', 'white'), ())) == 0


def test_citlali_storm_icd_and_sacrificial_recast():
    """Citlali Frostfall Storm applies Cryo on 1.5 s ICD (~2 s cadence) and Sacrificial Fragments recasts her Skill."""
    members = sorted([Member('Arlecchino', 0), Member('Citlali', 0), Member('Bennett', 6), Member('Sucrose', 6)], key=lambda m: m.name)
    plan = burst_when_ready(carry_plan(members, 'Arlecchino'))
    ctx = FightContext(members, plan, BASELINE)
    gear = initial_gear(ctx)
    ci = ctx.names.index('Citlali')
    gear[ci] = replace(gear[ci], weapon='Sacrificial Fragments', sands='er', rolls={'er': 8})
    ev = ctx.ev(gear)
    tl = ev.tl
    casts = [t for who, ab, t in tl.casts if who == 'Citlali' and ab == 'skill']
    assert any(b - a < 1.5 for a, b in zip(casts, casts[1:]))
    assert data.character('Citlali')['script']['icds']['storm'] == [3, 1.5]


def test_constellation_targets_zibai_def_and_arlecchino_bond_cap():
    """Verified missing c3/c5 targets, Zibai's DEF-scaling hit, and Arlecchino's 200% BoL cap."""
    for name in ('Arlecchino', 'Freminet', 'Lyney', 'Neuvillette', 'Sethos'):
        assert data.character(name)['constellations']['c3_target'] == 'na'
    for name in ('Kachina', 'Lohen', 'Nefer'):
        assert data.character(name)['constellations']['c3_target'] == 'skill'
        assert data.character(name)['constellations']['c5_target'] == 'burst'
    assert data.character('Zibai')['talent_stat']['e_lunar_phase_shift_3_hit_dmga'] == 'def'
    absorb = data.character('Arlecchino')['script']['actions']['absorb']['do']
    bond_caps = [eff['max'] for eff in absorb if eff.get('count') == 'bond']
    assert bond_caps == [2.0, 2.0]


def test_mona_hexerei_extends_omen():
    """Mona with a Hexerei teammate extends Omen with her Normal Attacks."""
    m_mona = sorted([Member('Mualani', 0), Member('Mona', 0), Member('Sucrose', 6), Member('Traveler Pyro', 6)], key=lambda m: m.name)
    tl_mona = simulate(m_mona, burst_when_ready(carry_plan(m_mona, 'Mualani')), BASELINE)
    omen_windows = tl_mona.windows.get(('Mona', 'omen'), ())
    assert any(end - start >= 10.0 for start, end in omen_windows)


def test_cmc_plunges_with_xianyun():
    """Cryo Traveler plunges with Xianyun, and Bennett's C6 turns those plunges Pyro."""
    m_cmc = sorted([Member('CMC', 6), Member('Citlali', 0), Member('Xianyun', 0), Member('Bennett', 6)], key=lambda m: m.name)
    tl_cmc = simulate(m_cmc, burst_when_ready(carry_plan(m_cmc, 'CMC')), BASELINE)
    a = tl_cmc.arrays
    cmc_i = tl_cmc.names.index('CMC')
    plunges = (a['owner'] == cmc_i) & (a['attack_type'] == ATTACK_TYPE['plunge'])
    assert plunges.sum() >= 5
    assert (a['element'][plunges] == PYRO).any()


def test_skirk_particles():
    """Skirk emits 4 Cryo particles in Seven-Phase Flash."""
    members = sorted([Member('Skirk', 0), Member('Furina', 0), Member('Escoffier', 6), Member('Mona', 0)], key=lambda m: m.name)
    tl = simulate(members, burst_when_ready(carry_plan(members, 'Skirk')), BASELINE)
    skirk_particles = [p for p in tl.particles if p[1] == 'Skirk']
    assert len(skirk_particles) >= 4
    assert all(p[2] == 4.0 and p[3] == ELEMENT['Skirk'] for p in skirk_particles)


def test_escoffier_c6():
    """Escoffier C6 fires Special-Grade Frosty Parfaits on the active character's Normal Attacks."""
    members = sorted([Member('Skirk', 0), Member('Furina', 0), Member('Escoffier', 6), Member('Mona', 0)], key=lambda m: m.name)
    tl = simulate(members, burst_when_ready(carry_plan(members, 'Skirk')), BASELINE)
    c6_hits = [lbl for lbl in tl.labels if lbl == 'Escoffier: Special-Grade Frosty Parfait']
    assert len(c6_hits) >= 12


def test_columbina_moondew_cleanse_c2_def_and_lauma_c6():
    """On-field Columbina casts Moondew Cleanse, C2 Columbina buffs active DEF, and C6 Lauma converts NAs to Lunar-Bloom."""
    m_col = sorted([Member('Columbina', 2), Member('Nahida', 0), Member('Lauma', 6), Member('Sucrose', 6)], key=lambda m: m.name)
    tl_col = simulate(m_col, burst_when_ready(carry_plan(m_col, 'Columbina')), BASELINE)
    assert any(lbl == 'Columbina: Charged Attack: Moondew Cleanse' for lbl in tl_col.labels)

    tl_lau = simulate(m_col, burst_when_ready(carry_plan(m_col, 'Lauma')), BASELINE)
    assert any(lbl == 'Lauma: C6 normal' for lbl in tl_lau.labels)

    m_zib0 = sorted([Member('Zibai', 0), Member('Columbina', 0), Member('Linnea', 0), Member('Illuga', 6)], key=lambda m: m.name)
    m_zib2 = sorted([Member('Zibai', 0), Member('Columbina', 2), Member('Linnea', 0), Member('Illuga', 6)], key=lambda m: m.name)
    ctx0 = FightContext(m_zib0, burst_when_ready(carry_plan(m_zib0, 'Zibai')), BASELINE)
    ctx2 = FightContext(m_zib2, burst_when_ready(carry_plan(m_zib2, 'Zibai')), BASELINE)
    g0, g2 = initial_gear(ctx0), initial_gear(ctx2)
    def0 = ctx0.ev(g0).stat_arrays(g0)[0]['Zibai']['def'].max()
    def2 = ctx2.ev(g2).stat_arrays(g2)[0]['Zibai']['def'].max()
    assert def2 > def0 + 250.0


def test_gaming_no_icd_and_mualani_waits_for_an_aura():
    """Gaming's Charmed Cloudstrider has no ICD, and Mualani waits for an aura to Vaporize."""
    skill_do = data.character('Gaming')['script']['actions']['skill']['do']
    plunge_eff = next(e for e in skill_do if e.get('hit') == 'e_plunging_attack_charmed_cloudstrider_dmg')
    assert 'icd' not in plunge_eff

    m_mua = sorted([Member('Mualani', 2), Member('Mona', 6), Member('Sucrose', 6), Member('Traveler Pyro', 6)], key=lambda m: m.name)
    tl_mua = simulate(m_mua, burst_when_ready(carry_plan(m_mua, 'Mualani')), BASELINE)
    a = tl_mua.arrays
    mi = tl_mua.names.index('Mualani')
    vapes = ((a['owner'] == mi) & (a['amplify'] == 2.0)).sum()
    assert vapes >= 10


def test_lynette_plunges_with_xianyun():
    """Lynette plunges with Xianyun, as Anemo at C6."""
    m_lyn = sorted([Member('Lynette', 6), Member('Nicole', 6), Member('Durin', 2), Member('Xianyun', 2)], key=lambda m: m.name)
    tl_lyn = simulate(m_lyn, burst_when_ready(carry_plan(m_lyn, 'Lynette')), BASELINE)
    al = tl_lyn.arrays
    li = tl_lyn.names.index('Lynette')
    plunges = (al['owner'] == li) & (al['attack_type'] == ATTACK_TYPE['plunge'])
    assert plunges.sum() >= 5
    assert (al['element'][plunges] == ELEMENT['Lynette']).any()


def sucrose_turns(monkeypatch, cons):
    """(Skill casts, whether Sacrificial Fragments reset) for each Sucrose turn."""
    turns = []
    original = Simulator.turn_sucrose

    def watched(self, t, cycle):
        before = len(self.tl.casts)
        out = original(self, t, cycle)
        casts = [when for name, ability, when in self.tl.casts[before:] if (name, ability) == ('Sucrose', 'skill')]
        turns.append((len(casts), self.proc_last.get(('Sucrose', 'sacrificial'), -1e9) >= t - 1e-9))
        return out

    monkeypatch.setattr(Simulator, 'turn_sucrose', watched)
    members = sorted([Member('Mitya', 0), Member('Odette', 0), Member('Valeriy', 6), Member('Sucrose', cons)], key=lambda m: m.name)
    ctx = FightContext(members, burst_when_ready(standard_plan(members)), BASELINE)
    gear = initial_gear(ctx)
    i = ctx.names.index('Sucrose')
    gear[i] = replace(gear[i], weapon='Sacrificial Fragments')
    assert ctx.ev(gear).tl.casts
    return turns


@pytest.mark.parametrize('cons', [0, 6])
def test_sucrose_recasts_only_after_a_real_reset(monkeypatch, cons):
    """Her second charge at C1+ must not count as a Sacrificial Fragments reset."""
    turns = sucrose_turns(monkeypatch, cons)
    assert any(casts == 2 for casts, _ in turns)
    assert all(was_reset for casts, was_reset in turns if casts == 2)
    assert any(casts == 1 for casts, was_reset in turns if not was_reset)
