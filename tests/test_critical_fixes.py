"""Regression tests for the critical engine, optimizer, boss, planner, equipped-gear, and CLI fixes."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path
import sys
from types import SimpleNamespace

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]

from gdu import artifact_gap as AG
from gdu import cli
from gdu import diagnostics as D
from gdu import equipped
from gdu import equipped_score as Q
from gdu import moongecko as MG
from gdu import owned
from gdu import planner as E
from gdu import stygian as ST
from gdu import weapons as W
from gdu.constants import ANEMO, CRYO, ELECTRO, GROUP, HYDRO, ORDINARY_SWIRL, SWIRL_REACTION, TALENT, VORTEX
from gdu.evaluate import Gear, base_stats, optimize_rolls
from gdu.optimizer import FightContext, fit_er, initial_gear, normalize_gear
from gdu.rotation import BASELINE, Member, default_plan, mizuki_plan, simulate


def test_snapshot_taken_before_element_application_and_matches_row():
    members = sorted([Member('Odette', 2), Member('Sandrone', 2, True), Member('Tsaritsa', 2), Member('Yae', 1)], key=lambda m: m.name)
    tl = simulate(members, default_plan(members), BASELINE)
    a = tl.arrays
    owners = a['owner'].astype(int)
    idx = np.arange(len(a['t']))
    # Row-level snapshot and owner entry in p_* must match identically on every hit.
    assert np.allclose(a['cr'], a['p_cr'][owners, idx])
    assert np.allclose(a['in_field'], a['p_in_field'][owners, idx])
    assert np.allclose(a['cryo_aura'], a['p_cryo_aura'][owners, idx])
    # First Cryo talent hit onto a clean enemy must not grant itself Cryo Resonance.
    first_cryo = int(np.nonzero((a['kind'] == TALENT) & (a['element'] == CRYO) & (a['applied'] == 1.))[0][0])
    assert a['cryo_aura'][first_cryo] == 0.
    assert a['p_cryo_aura'][owners[first_cryo], first_cryo] == 0.
    # First triggering hit that creates Polestar must not already see in_field == 1.
    first_trigger_t = tl.conduct_triggers[0]
    trig_idx = int(np.nonzero((np.isclose(a['t'], first_trigger_t)) & (a['applied'] == 1.))[0][0])
    assert a['in_field'][trig_idx] == 0.
    assert a['p_in_field'][owners[trig_idx], trig_idx] == 0.


def test_danica_res_shred_and_polestar_bonus_do_not_leak_to_anemo_or_hydro():
    members = sorted([Member('Danica', 0), Member('Sandrone', 2, True), Member('Sucrose', 6), Member('Vody', 2)], key=lambda m: m.name)
    plan = default_plan(members)
    tl = simulate(members, plan, BASELINE)
    tl_no_cryo = simulate(members, plan, replace(BASELINE, danica_cryo_res_scale=0.))
    a = tl.arrays
    a0 = tl_no_cryo.arrays
    in_pole = (a['in_field'] == 1.) & (a['reaction'] == 0.)
    non_ce = np.isin(a['element'], [ANEMO, HYDRO])
    assert np.any(in_pole & non_ce)
    # Polestar Cryo/Electro DMG bonus must never leak to Anemo or Hydro hits.
    assert np.all(a['polestar'][non_ce] == 0.)
    assert np.all(a['p_polestar'][:, non_ce] == 0.)
    # Danica A1 Radiance Cryo RES shred (+30%) must affect Cryo hits and never leak to Anemo or Hydro hits.
    cryo_in_pole = in_pole & (a['element'] == CRYO)
    assert np.any(a['res'][cryo_in_pole] - a0['res'][cryo_in_pole] > 0.25)
    assert np.allclose(a['res'][non_ce], a0['res'][non_ce])
    assert np.allclose(a['p_res'][:, non_ce], a0['p_res'][:, non_ce])


def test_swirl_reaction_rows_have_group_none_not_skill():
    members = sorted([Member('Mizuki', 0), Member('Odette', 2), Member('Sucrose', 6), Member('Vody', 2)], key=lambda m: m.name)
    tl = simulate(members, mizuki_plan(members), BASELINE)
    a = tl.arrays
    rxn = np.isin(a['kind'], [SWIRL_REACTION, VORTEX, ORDINARY_SWIRL])
    assert np.any(rxn)
    assert np.all(a['group'][rxn] == GROUP['none'])


def test_require_bursts_fits_er_before_roll_optimization():
    sc = replace(BASELINE, require_bursts=True, free_beams=True)
    members = sorted([Member('Alyosha', 6), Member('Odette', 2), Member('Sandrone', 0), Member('Yae', 1)], key=lambda m: m.name)
    ctx = FightContext(members, default_plan(members), sc)
    gear = [normalize_gear(g) for g in initial_gear(ctx)]
    for g in gear:
        g.rolls['er'] = 0
        if g.sands == 'er':
            g.sands = 'atk_pct'
    # Let this team meet the new reliability rule before comparing damage rolls.
    # The default claymore leaves a single, unreliable Favonius hit as the only way to pay.
    gear[ctx.names.index('Sandrone')].weapon = 'Skyward Pride'
    # Before fit_er, shortfall > 0 makes raw ev.dps(gear) == 0.
    assert ctx.ev(gear).burst_shortfall() > 0
    fit_er(ctx, gear)
    ev = ctx.ev(gear)
    assert ev.burst_shortfall() == 0
    before = ctx.dps(gear)
    assert before > 0 and not ev.unreliable_favonius()
    optimize_rolls(ev, gear, passes=1)
    assert ctx.dps(gear) >= before
    sandrone = gear[ctx.names.index('Sandrone')]
    assert sandrone.rolls.get('cd', 0) > 0


def test_as_stats_does_not_double_count_emblem_of_severed_fate():
    members = sorted([Member('Odette', 2), Member('Sandrone', 2, True), Member('Vody', 2, True), Member('Yae', 1)], key=lambda m: m.name)
    ctx = FightContext(members, default_plan(members), BASELINE)
    g = Gear('Favonius Sword', 'EoSF', 'er', 'elemental', 'cr', {'er': 10, 'cr': 5, 'cd': 5})
    before = base_stats('Odette', g, ctx.holder)
    exact = AG.as_stats('Odette', g, ctx.holder)
    after = base_stats('Odette', exact, ctx.holder)
    assert before['burst_dmg'] <= 0.75 + 1e-9
    assert after['burst_dmg'] == pytest.approx(before['burst_dmg'])
    assert after['er'] == pytest.approx(before['er'])
    assert 'burst_dmg' not in exact.artifact_stats


def test_best_team_by_gold_tsaritsa_c6_owned_sig_and_buy_filter(monkeypatch):
    scripts_dir = str(ROOT / 'scripts')
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    import best_team_by_gold as btg

    old_mode = dict(btg.MODE)
    try:
        btg.MODE.update(account=True, tsaritsa_c6=True, roster={'Tsaritsa': (2, True)})
        monkeypatch.delenv('BTBG_BUY', raising=False)
        opts = btg.account_options('Tsaritsa', 'Tsaritsa')
        assert all(sig for _, _, sig in opts)
        assert any(c == 6 and sig for _, c, sig in opts)
        for name, cons, sig in opts:
            assert btg.account_cost(name, cons, sig) >= 0

        monkeypatch.setenv('BTBG_BUY', 'Odette')
        filtered = btg.account_options('Tsaritsa', 'Tsaritsa')
        assert filtered == [('Tsaritsa', 2, True)]
    finally:
        btg.MODE.clear()
        btg.MODE.update(old_mode)


def test_shellspinner_does_not_penalize_sucrose_conduct_team():
    members = sorted([Member('Odette', 2), Member('Sandrone', 2, True), Member('Sucrose', 6), Member('Yae', 1)], key=lambda m: m.name)
    ctx = FightContext(members, default_plan(members), BASELINE)
    gear = initial_gear(ctx)
    ev = ctx.ev(gear)
    a = ev.tl.arrays
    assert np.any(np.isin(a['kind'], [SWIRL_REACTION, VORTEX]))
    assert np.any((a['kind'] == 1) & (a['element'] == CRYO) & (a['reaction'] == 0))
    res_sc = ST.shellspinner(ev, gear, ST.Shellspinner(rage_reading='superconduct'))
    res_all = ST.shellspinner(ev, gear, ST.Shellspinner(rage_reading='all'))
    # Sucrose swirls should not suppress Sandrone/Odette's Cryo Stellar-Conduct Rage gain.
    assert res_sc['cycles'] == res_all['cycles']
    assert res_sc['damage'] == pytest.approx(res_all['damage'], rel=0.02)


def test_moongecko_default_case_cocoon_anchor_and_limit():
    class _FakeTL:
        def __init__(self, names):
            self.arrays = {'t': np.linspace(0., 120., 1200, endpoint=False)}
            self.names = names
            self.on_field = [(0., 120., names[0])]

    class _FakeEv:
        def __init__(self, names, per_hit=2000.):
            self.tl = _FakeTL(names)
            self.per = per_hit
            self.scenario = BASELINE

        def stat_arrays(self, gear):
            n = len(self.tl.arrays['t'])
            return {k: {'cr': np.full(n, .5), 'common': np.zeros(n)} for k in self.tl.names}, None

        def character_damage(self, gear):
            st, _ = self.stat_arrays(gear)
            res_mult = 1. - self.scenario.enemy_res if self.scenario.enemy_res < 0.75 else 1. / (4 * self.scenario.enemy_res + 1)
            return np.array([self.per * res_mult * (1. + np.clip(st[k]['cr'], 0., 1.)) * (1. + st[k]['common']) for k in self.tl.names])

    ev_san = _FakeEv(['Sandrone', 'Odette'])
    no_cocoon = MG.evaluate(ev_san, None, MG.Case(ward_s=15., heal={}))
    default_cocoon = MG.evaluate(ev_san, None, MG.Case(ward_s=15., heal=None))
    assert default_cocoon['share'] < no_cocoon['share']

    # Limit must clip hit damage and kill times.
    short = MG.evaluate(_FakeEv(['Sandrone', 'Odette'], per_hit=50_000.), None, MG.Case(ward_s=15., heal={}, limit=40.))
    assert short['kill'] is None or short['kill'] <= 40.

    # Non-blunt team cannot break the anchor -> ward_s=None, 70% RES, 0 mechanics HP loss.
    ev_vesna = _FakeEv(['Vesna', 'Odette', 'Faruzan', 'Vody'])
    c_vesna = MG.default_case(ev_vesna, ward_s=34.)
    assert c_vesna.ward_s is None
    r_vesna = MG.evaluate(ev_vesna, None, c_vesna)
    assert r_vesna['mechanics'] == 0.

    # Party healer frees all; active healer frees carry only; shielder-only frees none.
    c_qiqi = MG.default_case(_FakeEv(['Sandrone', 'Odette', 'Yae', 'Qiqi']), ward_s=34.)
    assert all(v == MG.DEFAULT_HEAL_S for v in c_qiqi.heal.values())
    c_vody = MG.default_case(_FakeEv(['Sandrone', 'Odette', 'Yae', 'Vody']), ward_s=34.)
    assert c_vody.heal['Sandrone'] == MG.DEFAULT_HEAL_S and c_vody.heal['Odette'] is None
    c_dan = MG.default_case(_FakeEv(['Sandrone', 'Odette', 'Yae', 'Danica']), ward_s=34.)
    assert all(v is None for v in c_dan.heal.values())


def test_non_stygian_fight_modes_consistent_in_breakdown_diagnostics_and_bosses(monkeypatch):
    team = [['Odette', 2, False], ['Sandrone', 2, True], ['Vody', 2, True], ['Yae', 1, False]]
    monkeypatch.setattr(E, 'my_builds', lambda: {})
    monkeypatch.setattr(E, 'library', lambda: {'teams': {}})
    build, source = E.find_build(team, fight='full60')
    assert source == 're-scored'
    assert build['fight'] == 'full60'
    assert E.scenario_of(build).fight_seconds == 60.
    assert E.scenario_of(build).start_full_energy is True
    assert E.boss_scenario_of(build).fight_seconds == 120.
    assert E.boss_scenario_of(build).start_full_energy is False
    rows = E.breakdown(build)
    assert sum(r['dps'] for r in rows) == pytest.approx(build['dps'], rel=1e-5)
    diag = D.rotation_diagnostics(build)
    assert all(r['first_cast'] is None or r['first_cast'] < 60. for r in diag['characters'])


def test_equipped_stellar_gear_accepts_owned_refinements_and_exaiphanes_scales(monkeypatch):
    monkeypatch.setattr(owned, 'weapons', lambda: {'Freedom-Sworn': 2, 'Exaiphanes Blade': 3, 'Amenoma Kageuchi': 1})
    W._REFINED_CACHE.clear()
    refined = W.account_refined()
    assert 'Exaiphanes Blade' in refined
    assert refined['Exaiphanes Blade']['atk_pct'] == pytest.approx(0.4 * 1.5 / 2.0)

    table = W._weapons()
    names = {equipped.norm(w['name']): w['name'] for w in table['alternatives']}
    names.update({equipped.norm(w): w for w in table['signature_weapons']})
    from collections import Counter
    for char, wkey, rank in [('Odette', 'FreedomSworn', 2), ('CMC', 'ExaiphanesBlade', 3), ('Odette', 'AmenomaKageuchi', 1)]:
        ld = equipped.Loadout(char, 2, dict(key=wkey, refinement=rank), {}, Counter())
        g = equipped.stellar_gear(ld, names)
        assert g.weapon == names[equipped.norm(wkey)]

    bad = equipped.Loadout('Odette', 2, dict(key='FreedomSworn', refinement=4), {}, Counter())
    with pytest.raises(ValueError, match='uses R2'):
        equipped.stellar_gear(bad, names)


def test_equipped_score_engine_build_and_saved_inventory_lookup(monkeypatch):
    team = [['Odette', 2, False], ['Sandrone', 2, True], ['Vody', 2, True], ['Yae', 1, False]]
    inv_stub = dict(
        dps=420_000., start_dps=400_000., members=team,
        gear=[dict(weapon='Favonius Sword', artifact_set='NO', sands='er', goblet='cryo', circlet='cr',
                   rolls={}, artifact_stats={'er': 0.8, 'cr': 0.5, 'cd': 1.0, 'flat': 311, 'hp_flat': 4780}),
              dict(weapon='A Teaspoon of Transcendence', artifact_set='DDS', sands='atk_pct', goblet='cryo', circlet='cd',
                   rolls={}, artifact_stats={'atk_pct': 0.5, 'cr': 0.6, 'cd': 1.4, 'flat': 311, 'hp_flat': 4780}),
              dict(weapon='Hymn of the Maelstrom', artifact_set='ToM', sands='hp_pct', goblet='hp_pct', circlet='hp_pct',
                   rolls={}, artifact_stats={'hp_pct': 1.5, 'er': 0.4, 'flat': 311, 'hp_flat': 4780}),
              dict(weapon="Kagura's Verity", artifact_set='GD', sands='atk_pct', goblet='electro', circlet='cr',
                   rolls={}, artifact_stats={'atk_pct': 0.5, 'cr': 0.6, 'cd': 1.2, 'flat': 311, 'hp_flat': 4780})],
        plan=default_plan([Member(*m) for m in team]).__dict__,
        pieces=[dict(character='Sandrone', slot='flower', set='DisenchantmentInDeepShadow', main='hp_flat', level=20, id='1', from_='(unequipped)', move=True)],
    )
    monkeypatch.setattr(E, 'my_builds', lambda: {E.key(team) + '@inventory': inv_stub})
    assert E.saved_inventory_build(team) is inv_stub
    scored = Q.score_engine_build(inv_stub)
    assert scored['dps'] > 0 and len(scored['builds']) == 4 and len(scored['bosses']) > 0
    assert scored['pieces'] == inv_stub['pieces']


def test_cli_forwards_flags_for_best_team_fit_and_test(monkeypatch):
    seen = []
    monkeypatch.setattr(cli, '_run', lambda cmd: seen.append(cmd))

    cli.main(['best', '--gold', '8', '--account', '--help'])
    cli.main(['best', '--', '--gold', '6'])
    cli.main(['team', '--gold', '8', 'Sandrone:2:1'])
    cli.main(['fit', 'export.json', 'Odette,Tsaritsa,Vesna,Vody', '--lock', 'Tsaritsa=Jade Vista'])
    cli.main(['test', '-k', 'foo', '-n', '4'])
    cli.main(['test', '--all', '-n', '8'])

    assert seen[0][1].endswith('best_team_by_gold.py') and seen[0][2:] == ['--gold', '8', '--account', '--help']
    assert seen[1][2:] == ['--gold', '6']
    assert seen[2][1].endswith('team_check.py') and seen[2][2:] == ['--gold', '8', 'Sandrone:2:1']
    assert seen[3][1].endswith('fit_artifacts.py') and seen[3][2:] == ['export.json', 'Odette,Tsaritsa,Vesna,Vody', '--lock', 'Tsaritsa=Jade Vista']
    assert seen[4][1:] == ['-m', 'pytest', '-q', '-m', 'not slow', '-k', 'foo', '-n', '4']
    assert seen[5][1:] == ['-m', 'pytest', '-q', '-n', '8']
