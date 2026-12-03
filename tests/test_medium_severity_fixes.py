"""Regression tests for the audit's refinement, buff recipient, and batched damage fixes."""
from dataclasses import replace

import numpy as np
import pytest

from gdu import owned
from gdu.artifact_gap import as_stats
from gdu.constants import ANEMO, CRYO, ELECTRO, HYDRO
from gdu.data import character
from gdu.evaluate import TeamEval
from gdu.optimizer import FightContext, initial_gear
from gdu.rotation import BASELINE, Member, Simulator, default_plan, mizuki_plan, simulate
from gdu.weapons import casts, window_mask


def test_account_prototype_amber_refunds_the_imported_rank(monkeypatch):
    monkeypatch.setattr(owned, 'weapons', lambda: {'Prototype Amber': 1})
    members = [Member('Mizuki', 0), Member('Odette', 2), Member('Sucrose', 6), Member('Vody', 2)]
    plan = mizuki_plan(members)
    sc = replace(BASELINE, account=True, start_full_energy=True)
    profile = {m.name: (1., 'Prototype Amber' if m.name == 'Mizuki' else None) for m in members}
    timeline = simulate(members, plan, sc, profile)
    amounts = [amount for _, _, amount, weapon in timeline.flat_energy if weapon == 'Prototype Amber']
    assert amounts and set(amounts) == {4.}


def test_mitya_c2_shred_only_applies_to_cryo_and_electro_in_polestar():
    members = [Member('Mitya', 2), Member('Sandrone', 0), Member('Vody', 0), Member('Sucrose', 0)]
    sim = Simulator(members, default_plan(members), BASELINE)
    sim.mitya_core_until = 50.
    sim.pole.trigger(0.)
    for element in (CRYO, ELECTRO, HYDRO, ANEMO):
        assert sim.snapshot('Sandrone', 1., element)['res'] == pytest.approx(
            character('Mitya')['constellations']['c2_res'] if element in (CRYO, ELECTRO) else 0.)
    sim.swirl_until = 30.
    assert sim.snapshot('Sandrone', 20., CRYO)['res'] == 0.


def test_danica_c6_royal_guard_atk_bonus_goes_to_the_active_character(monkeypatch):
    members = [Member('Danica', 6), Member('Sandrone', 2, True), Member('Vody', 2), Member('Yae', 1)]
    ctx = FightContext(members, default_plan(members))
    gear = initial_gear(ctx)
    ev = ctx.ev(gear)
    stats, _ = ev.stat_arrays(gear)
    cfg = character('Danica')
    c6 = cfg['constellations']
    guard = window_mask(ev.tl.arrays['t'], casts(ev.tl, 'Danica', 'entry'), cfg['anchor_duration_s'])
    scaled = np.minimum(c6['c6_cap'], c6['c6_per_1000_atk'] * stats['Danica']['atk'] / 1000.) * guard
    assert (scaled > 0).any() and (~guard).any()
    monkeypatch.setitem(c6, 'c6_per_1000_atk', 0.)
    without, _ = ev.stat_arrays(gear)
    for i, name in enumerate(ctx.names):
        active = ev.tl.arrays['active_owner'] == i
        conduct = ev.tl.arrays['reaction'] == 0.
        assert stats[name]['stellar'] - without[name]['stellar'] == pytest.approx(scaled * active * conduct)


def test_batched_resistance_damage_matches_independent_equipped_swirl_scores(monkeypatch):
    members = [Member('Mizuki', 0), Member('Odette', 2), Member('Sucrose', 6), Member('Vody', 2)]
    ctx = FightContext(members, mizuki_plan(members))
    gear = [as_stats(n, g, ctx.holder) for n, g in zip(ctx.names, initial_gear(ctx))]
    ev = ctx.ev(gear)
    elements = ev.tl.arrays['element']
    resistances = (.10, np.where(elements == ELECTRO, -.15, .95))
    expected = [TeamEval(ev.tl, replace(BASELINE, enemy_res=res)).damage(gear) for res in resistances]
    calls = []
    original = ev.stat_arrays

    def stats_once(value):
        calls.append(value)
        return original(value)

    monkeypatch.setattr(ev, 'stat_arrays', stats_once)
    result = ev.damage_at_resistances(gear, *resistances)
    assert len(calls) == 1
    np.testing.assert_allclose(result, expected, rtol=1e-12, atol=1e-12)
