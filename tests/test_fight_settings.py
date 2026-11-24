"""Fight length and starting Energy are real settings (Scenario.fight_seconds, start_full_energy)."""
from dataclasses import replace

import pytest

from gdu.optimizer import FightContext, initial_gear
from gdu.rotation import BASELINE, Member, Scenario, default_plan

TEAM = [Member('Odette', 2), Member('Sandrone', 0, True), Member('Vody', 2, True), Member('Yae', 1)]


def test_dps_is_damage_over_the_fight_length():
    ctx60 = FightContext(TEAM, default_plan(TEAM), replace(BASELINE, fight_seconds=60.))
    ev = ctx60.ev(initial_gear(ctx60))
    gear = initial_gear(ctx60)
    assert ev.tl.fight == 60. and ev.tl.arrays['t'].max() < 60.
    assert ctx60.dps(gear) == pytest.approx(ev.damage(gear).sum() / 60.)


def test_the_first_60_seconds_match_a_60_second_fight():
    long_ = FightContext(TEAM, default_plan(TEAM), replace(BASELINE, start_full_energy=True))
    short = FightContext(TEAM, default_plan(TEAM), replace(BASELINE, fight_seconds=60., start_full_energy=True))
    gear = initial_gear(long_)
    ev = long_.ev(gear)
    first = ev.damage(gear)[ev.tl.arrays['t'] < 60.].sum() / 60.
    assert short.dps(gear) == pytest.approx(first, rel=0.02)


def test_fight_length_is_validated():
    with pytest.raises(ValueError):
        Scenario(fight_seconds=0.)
