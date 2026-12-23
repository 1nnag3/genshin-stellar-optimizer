"""Regression tests for simulator and data fixes surfaced by the stygian.moe DPS dummy benchmark."""
from dataclasses import replace

import numpy as np

from gdu import data
from gdu.constants import ELEMENT, HEXEREI
from gdu.optimizer import FightContext, HANDOFF_SETS, allowed_sets, initial_gear
from gdu.rotation import BASELINE, Member, carry_plan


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
