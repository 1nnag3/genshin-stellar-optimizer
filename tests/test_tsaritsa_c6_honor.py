"""Tsaritsa C6 in Blessing of Honor (V3 beta, modelled 2026-11-16)."""
from dataclasses import replace

import pytest

from gdu.optimizer import FightContext, initial_gear
from gdu.rotation import BASELINE, Member, honor_plan


def _ev(cons):
    ms = sorted([Member('Tsaritsa', cons), Member('Odette', 2), Member('Danica', 0), Member('Qiqi', 2)], key=lambda m: m.name)
    ctx = FightContext(ms, honor_plan(ms), replace(BASELINE, free_beams=True))
    g = initial_gear(ctx)
    return ctx.ev(g), g


def test_c6_adds_a_doom_hit_at_250_percent_of_doom_3():
    ev, _ = _ev(6)
    a = ev.tl.arrays
    c6 = [i for i, l in enumerate(ev.tl.labels) if l.endswith('C6 Doom')]
    d3 = [i for i, l in enumerate(ev.tl.labels) if l.endswith('Doom 3')]
    assert c6 and d3
    assert a['mv_atk'][c6[0]] == pytest.approx(a['mv_atk'][d3[0]] * 2.5)


def test_c6_elevates_her_stellar_damage_and_beats_c5():
    ev6, g = _ev(6)
    ev5, _ = _ev(5)
    i = ev6.tl.names.index('Tsaritsa')
    assert ev6.tl.arrays['p_elevation'][i].max() >= 0.2
    assert ev6.dps(g) > ev5.dps(g)
