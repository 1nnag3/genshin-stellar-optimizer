"""Sandrone under Radiance: Stellar Swirl (2026-11-13): her beams, Prism Shot and Ray become Stellar Swirl hits."""
from dataclasses import replace

import numpy as np

from gdu.constants import STELLAR
from gdu.optimizer import FightContext, initial_gear
from gdu.rotation import BASELINE, Member, default_plan


def test_stellar_swirl_beams_without_a_polestar_field():
    # No Electro, so no Stellar-Conduct field: any Stellar hit from Sandrone has to come from Stellar Swirl Radiance.
    ms = sorted([Member('Sandrone', 0), Member('Odette', 2), Member('Sucrose', 6), Member('Qiqi', 2)], key=lambda m: m.name)
    ctx = FightContext(ms, default_plan(ms), replace(BASELINE, free_beams=True))
    ev = ctx.ev(initial_gear(ctx))
    a = ev.tl.arrays
    i = ev.tl.names.index('Sandrone')
    swirl_stellar = (a['owner'] == i) & (a['kind'] == STELLAR) & (a['reaction'] == 1)
    assert swirl_stellar.any()
    assert len(ev.tl.__dict__.get('conduct_triggers', [])) == 0
