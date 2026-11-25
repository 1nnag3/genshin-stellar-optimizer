"""Beidou C6 as an off-field Electro support for Sandrone."""
import sys
from pathlib import Path
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from gdu.account import SANDRONE_POOL,compositions,member_cost
from gdu.characters import char_gold
from gdu.constants import CRYO,ELECTRO,ELEMENT
from gdu.data import LV13_OVER_LV10,character
from gdu.rotation import BASELINE,Member,Simulator,default_plan


def team():
    return sorted([Member('Sandrone',0),Member('Beidou',6),Member('Odette',2),Member('Tsaritsa',2)],key=lambda m:m.name)


def sim():
    m = team()
    s = Simulator(m,default_plan(m))
    s.onfield_segments = [(0.,100.,'Sandrone')]
    return s


def test_values_match_the_source():
    b = character('Beidou')
    t = b['talents_lv10']
    assert (t['skill_base'],t['skill_bonus'],t['burst'],t['arc'])==(2.19,2.88,2.19,1.728)
    assert (b['energy_cost'],b['burst_cd'],b['skill_cd'],b['burst_duration_s'])==(80,20.,7.5,15.)
    assert b['ascension']=={'stat':'elemental','value':.24} and ELEMENT['Beidou']==ELECTRO


def test_held_skill_uses_two_polaris_stacks():
    s = sim()
    assert s.mv('Beidou','skill_base')==pytest.approx(2.19*LV13_OVER_LV10)
    s.now = 1.
    s.bd_skill(1.,2)
    assert s.tl.flat_energy[-1][2]==16
    s.now = 5.
    s.bd_skill(5.,2)
    assert len(s.tl.flat_energy)==1


def test_lightning_needs_the_burst_the_active_character_and_one_second():
    s = sim()
    s.bd_arc(1.,'Sandrone','na')
    assert s.bd_arc_last<0
    s.bd_until = 20.
    s.bd_arc(1.,'Odette','na')
    assert s.bd_arc_last<0
    s.bd_arc(1.,'Sandrone','skill')
    assert s.bd_arc_last<0
    s.bd_arc(1.,'Sandrone','na')
    assert s.bd_arc_last==1.
    s.bd_arc(1.5,'Sandrone','na')
    assert s.bd_arc_last==1.
    s.bd_arc(2.,'Sandrone','na')
    assert s.bd_arc_last==2.


def test_c6_shreds_and_gives_em_in_radiance():
    s = sim()
    base = s.snapshot('Sandrone',5.,ELECTRO)['res']
    s.bd_until = 20.
    s.pole.active = lambda t:True
    e = s.snapshot('Sandrone',5.,ELECTRO)
    c = s.snapshot('Sandrone',5.,CRYO)
    o = s.snapshot('Odette',5.,CRYO)
    assert e['res']-base>=.15-1e-9 and c['em']-o['em']==pytest.approx(200.)
    s.bd_until = 1.
    assert s.snapshot('Sandrone',5.,CRYO)['em']<c['em']


def test_costs_and_pool():
    assert member_cost('Beidou',6,False)==0 and char_gold('Beidou',6,False)==0
    with pytest.raises(ValueError):
        char_gold('Beidou',5,False)
    # Beidou never made a ladder team, so no carry's search includes her (user, 2026-11-25); her kit stays for Equipped Gear.
    assert 'Beidou' not in SANDRONE_POOL
    assert not any('Beidou' in t for c in ('Sandrone','Vesna','Tsaritsa','Mitya','Mizuki') for t in compositions(c))


def test_a_fight_runs():
    tl = Simulator(team(),default_plan(team())).run()
    assert any('Beidou: Lightning' in l for l in tl.labels)
