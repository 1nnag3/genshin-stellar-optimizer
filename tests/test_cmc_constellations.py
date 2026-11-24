"""Cryo Traveler below C6: the player's is C4, so C5 and C6 must switch off."""
import sys
from pathlib import Path
import numpy as np
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from gdu.account import member_cost
from gdu.characters import char_gold
from gdu.data import LV13_OVER_LV10
from gdu.rotation import Member,Simulator,default_plan


def team(c):
    return sorted([Member('Vesna',1,True),Member('CMC',c),Member('Vody',2,True),Member('Odette',2)],key=lambda m:m.name)


def sim(c):
    s = Simulator(team(c),default_plan(team(c)))
    s.onfield_segments = [(0.,30.,'Vesna')]
    return s


def test_c6_keeps_its_frostglow_bonus():
    s = sim(6)
    s.now = 1.
    s.cmc_frost = 8
    s.cmc_burst()
    assert s.cmc_bonus==pytest.approx(.4)


def test_c4_has_no_frostglow_bonus():
    s = sim(4)
    s.now = 1.
    s.cmc_frost = 8
    s.cmc_burst()
    assert s.cmc_bonus==0.


def test_c4_keeps_the_longer_skill():
    for c in (4,6):
        s = sim(c)
        s.now = 2.
        s.cmc_skill()
        assert s.cmc_star_until==pytest.approx(17.)


def test_c5_skill_levels_only_from_c5():
    assert sim(4).mv('CMC','skill')==pytest.approx(1.65)
    assert sim(6).mv('CMC','skill')==pytest.approx(1.65*LV13_OVER_LV10)
    assert sim(4).mv('CMC','crystal')==pytest.approx(.385)


def test_c4_scores_lower_than_c6():
    tl4 = Simulator(team(4),default_plan(team(4))).run()
    tl6 = Simulator(team(6),default_plan(team(6))).run()
    assert tl4.arrays['cmc_stellar'].max()==0. and tl6.arrays['cmc_stellar'].max()>0.


def test_costs():
    # The account plans with C6, which the player will have by the time the plan first uses him. C4 is scored separately.
    assert member_cost('CMC',6,False)==0 and char_gold('CMC',4,False)==0 and char_gold('CMC',6,False)==0
    with pytest.raises(ValueError):
        member_cost('CMC',4,False)
    with pytest.raises(ValueError):
        char_gold('CMC',5,False)


def test_star_stays_quiet_in_stellar_conduct_radiance():
    s = sim(6)
    s.now = 1.
    s.cmc_star_until = 20.
    s.cmc_token = 1
    s.pole.active = lambda t:True
    before = len(s.tl.rows)
    s.cmc_crystal(1)
    assert len(s.tl.rows)==before and s.cmc_frost==0
    s.pole.active = lambda t:False
    s.cmc_crystal(1)
    s.drive(1.2)  # the second crystal lands 0.1 s after the first
    # meropide.cn: each volley is two crystals, one Frostglow each.
    assert s.cmc_frost==2 and len(s.tl.rows)==before+2


def test_javelin_uses_stellar_conduct_values_in_the_field():
    s = sim(6)
    s.now = 1.
    s.pole.active = lambda t:True
    s.cmc_javelin(8)
    assert s.tl.rows[-1]['mv_atk']==pytest.approx((.662+.033*8)*85/72)
    s.pole.active = lambda t:False
    s.swirl_until = 5.
    s.cmc_javelin(8)
    assert s.tl.rows[-1]['mv_atk']==pytest.approx((.992+.05*8)*85/72)
