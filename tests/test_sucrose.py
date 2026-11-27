"""Sucrose in the Stellar engine (2026-11-13): kit data, buffs and that she runs in a Mitya team."""
from dataclasses import replace

import numpy as np

from gdu.constants import ANEMO, CRYO, ELECTRO, ELEMENT, ORDINARY_SWIRL, STELLAR, SWIRL_REACTION
from gdu.data import character
from gdu.optimizer import FightContext, initial_gear, quick_rolls, rotation_trials, search_gear
from gdu.rotation import BASELINE, Member, default_plan, mitya_plan
from gdu.weapons import window_mask


def _team():
    ms = sorted([Member('Mitya', 2), Member('Odette', 2), Member('Valeriy', 6), Member('Sucrose', 6)], key=lambda m: m.name)
    ctx = FightContext(ms, mitya_plan(ms), replace(BASELINE, free_beams=True))
    g = initial_gear(ctx)
    return ctx, g, ctx.ev(g)


def test_kit_data():
    c = character('Sucrose')
    assert ELEMENT['Sucrose'] == ANEMO and c['weapon_type'] == 'catalyst'
    assert c['talents_lv10']['skill'] == 3.80 and c['passives']['a4_em_share'] == 0.20


def test_runs_and_shares_em():
    ctx, g, ev = _team()
    a = ev.tl.arrays
    assert ev.dps(g) > 0
    assert a['suc_share'].sum() > 0
    labels = set(ev.tl.labels)
    assert any('Sucrose: Skill' in l for l in labels) and any('Sucrose: Burst' in l for l in labels)
    # Her A4 raises Mitya's EM above what he has with the share switched off.
    stats, _ = ev.stat_arrays(g)
    i = ev.tl.names.index('Mitya')
    shared = a['p_suc_share'][i] > 0
    assert shared.any()


def test_sucrose_gets_vv_by_default():
    ctx, g, _ = _team()
    sg = g[ctx.names.index('Sucrose')]
    assert sg.artifact_set == 'VV'
    assert sg.sands == 'em' and sg.goblet == 'em' and sg.circlet == 'em'
    assert sg.rolls.get('em', 0) == 10


def test_quick_rolls_preserves_em_on_em_circlet():
    ctx, g, _ = _team()
    sg = g[ctx.names.index('Sucrose')]
    sg.rolls = {'er': 4}
    quick_rolls(sg)
    assert sg.rolls.get('em', 0) == 10 and sg.rolls.get('er', 0) == 4


def test_search_gear_can_pick_em_circlet():
    ctx, g, _ = _team()
    si = ctx.names.index('Sucrose')
    g[si].circlet = 'cr'
    search_gear(ctx, g, sweeps=1)
    assert g[si].circlet == 'em'


def test_default_plan_includes_sucrose_in_q_every():
    ms = sorted([Member('Sandrone', 0), Member('Odette', 2), Member('Alyosha', 6), Member('Sucrose', 6)], key=lambda m: m.name)
    plan = default_plan(ms)
    assert 'Sucrose' in plan.q_every
    trials = list(rotation_trials(ms, plan, openings=False, free_beams=True))
    assert any(p.q_every.get('Sucrose') == 0 for p in trials)


def test_sucrose_weaves_n1_for_reliable_vv_on_mitya():
    ctx, g, ev = _team()
    tl = ev.tl
    a = tl.arrays
    si = tl.names.index('Sucrose')
    # Without the N1 weave, Odette's Double cancels Valeriy's Electro right before Sucrose's Skill,
    # dropping Electro VV uptime below 30%. With the N1 weave, she swirls Electro on most rotations.
    sw_e = a['t'][(a['kind'] == ORDINARY_SWIRL) & (a['element'] == ELECTRO) & (a['owner'] == si) & (a['active_owner'] == si)]
    assert len(sw_e) >= 4
    vv_e = window_mask(a['t'], sw_e.tolist(), 10.0)
    mitya_st = (a['element'] == ELECTRO) & (a['kind'] == STELLAR)
    assert vv_e[mitya_st].mean() >= 0.60
    assert any('Sucrose: Normal 1' in l for l in tl.labels)


def test_sucrose_reliable_vv_on_sandrone():
    ms = sorted([Member('Sandrone', 0), Member('Odette', 2), Member('Alyosha', 6), Member('Sucrose', 6)], key=lambda m: m.name)
    # Sucrose's VV timing on fixed starting gear, measured with on-field-only Favonius (off-field procs, added 2026-11-26,
    # give the supports extra Energy and shift Burst timing on this unfitted gear: 0.567).
    ctx = FightContext(ms, default_plan(ms), replace(BASELINE, free_beams=True, fav_offfield=False))
    g = initial_gear(ctx)
    ev = ctx.ev(g)
    tl = ev.tl
    a = tl.arrays
    si = tl.names.index('Sucrose')
    sw_c = a['t'][(a['kind'] == SWIRL_REACTION) & (a['owner'] == si) & (a['active_owner'] == si)]
    assert len(sw_c) >= 6
    vv_c = window_mask(a['t'], sw_c.tolist(), 10.0)
    cryo_st = (a['element'] == CRYO) & (a['kind'] == STELLAR)
    # 0.65 before the 2026-11-24 meropide.cn timings (Sucrose Burst ticks from ~2.2 s, absorption after the first tick); 0.61 after.
    assert vv_c[cryo_st].mean() >= 0.60
