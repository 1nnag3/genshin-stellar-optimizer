"""On-field Danica in Battle Maid."""
import sys
from dataclasses import replace
from pathlib import Path
import numpy as np
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from gdu.account import DANICA_POOL,compositions
from gdu.constants import CRYO,ELECTRO,ELEMENT,STELLAR,TALENT
from gdu.data import character
from gdu.optimizer import FightContext,initial_gear,plan_from_key,plan_key,rotation_trials
from gdu.rotation import BASELINE,Member,Simulator,danica_plan,default_plan


def team(c=0,others=('Odette','Tsaritsa','Yae')):
    cons = {'Odette':2,'Tsaritsa':2,'Yae':1,'Sandrone':0,'Qiqi':2}
    return sorted([Member('Danica',c)]+[Member(n,cons.get(n,0)) for n in others],key=lambda m:m.name)


def run(members,plan=None,scenario=BASELINE):
    s = Simulator(members,plan or danica_plan(members),scenario)
    return s,s.run()


def test_values_match_the_source():
    d = character('Danica')
    t = d['talents_lv10']
    b = d['battle']
    assert (t['anchor_na_1'],t['anchor_na_2'],t['anchor_na_3'],t['anchor_na_4'],t['onfield_sc'])==(1.326,1.213,.791,1.939,1.437)
    assert (b['excitement_per_na'],b['a4_excitement_per_stack'],b['e2_uses'],b['e2_burst_increase'],b['c2_battle_toast_ratio'])==(25,25,5,.703,5.0)   # c2 ratio: V4 beta 500% for up to 2 stacks
    assert b['na_instances']==[1,1,2,1]


def test_defense_maid_is_still_the_default():
    m = team(0,('Sandrone','Odette','Yae'))
    p = default_plan(m)
    assert p.danica_mode=='defense'
    s,tl = run(m,p)
    assert not any('On-Field E2' in l for l in tl.labels)


def test_battle_maid_fires_e2_and_anchor_attacks():
    s,tl = run(team())
    a = tl.arrays
    e2 = [i for i,l in enumerate(tl.labels) if 'On-Field E2' in l]
    na = [i for i,l in enumerate(tl.labels) if 'Anchor N' in l]
    assert len(e2)>=10 and len(na)>=20
    assert (a['kind'][e2]==STELLAR).all() and (a['element'][e2]==ELECTRO).all()
    assert (a['kind'][na]==TALENT).all() and (a['group'][na]==0).all()


def test_five_e2_end_the_anchor():
    members = team()
    s = Simulator(members,danica_plan(members))
    s.dan_e2_count = 0
    s.onfield_segments = [(0.,100.,'Danica')]
    s.now = 0.
    s.dan_battle_skill(0.)
    assert s.danica_anchor_until==pytest.approx(25.)
    s.dan_battle_end(5.)
    assert s.danica_anchor_until==pytest.approx(5.) and s.dan_a4_stacks==0


def test_excitement_gain_grows_with_a4_stacks():
    members = team()
    s = Simulator(members,danica_plan(members))
    s.onfield_segments = [(0.,100.,'Danica')]
    s.danica_anchor_until = 50.
    s.now = 1.
    s.dan_excitement = 0
    s.dan_a4_stacks = 0
    s.dan_anchor_na(1.,0)
    assert s.dan_excitement==25
    s.now = 2.
    s.dan_excitement = 0
    s.dan_a4_stacks = 3
    s.dan_anchor_na(2.,0)
    assert s.dan_excitement==100


def test_burst_boost_on_e2():
    for c,raise_ in ((0,.703),(1,.703*2.2)):
        members = team(c)
        s = Simulator(members,danica_plan(members))
        s.dan_e2_buff_until = 10.
        mv,mult = s.dan_e2_mult(5.)
        assert mv==pytest.approx(s.mv('Danica','onfield_sc')+raise_) and mult==1.
        s2 = Simulator(members,danica_plan(members),replace(BASELINE,danica_e2_boost='multiplier'))
        s2.dan_e2_buff_until = 10.
        mv,mult = s2.dan_e2_mult(5.)
        assert mv==pytest.approx(s2.mv('Danica','onfield_sc')) and mult==pytest.approx(1+raise_)
        assert s.dan_e2_mult(11.)==(pytest.approx(s.mv('Danica','onfield_sc')),1.)


def test_battle_burst_refills_excitement_only_in_battle_maid():
    members = team()
    s = Simulator(members,danica_plan(members))
    s.onfield_segments = [(0.,100.,'Danica')]
    s.danica_anchor_until = 30.
    s.pole.active = lambda t:True
    s.now = 1.
    s.dan_battle_on = False
    s.dan_excitement = 10
    s.dan_burst(1.)
    assert s.dan_excitement==10
    s2 = Simulator(members,danica_plan(members))
    s2.onfield_segments = [(0.,100.,'Danica')]
    s2.danica_anchor_until = 30.
    s2.pole.active = lambda t:True
    s2.now = 1.
    s2.dan_battle_on = True
    s2.dan_excitement = 10
    s2.dan_burst(1.)
    assert s2.dan_excitement==100 and s2.dan_e2_buff_until==pytest.approx(21.)
    assert s2.danica_buff_until<0


def test_c2_battle_toast_spends_two_stacks_at_500_percent():
    # V4 beta C2 (2026-11-23): in Cleaner form Danica uses up to 2 stacks for +500% of her ATK.
    members = team(2)
    s = Simulator(members,danica_plan(members))
    s.dan_battle_on = True
    s.toast = {n:10 for n in s.names}
    row = {'t':1.}
    s.consume_toast('Danica',row)
    assert row['toast']==pytest.approx(5.0) and s.toast['Danica']==8


def test_c2_party_stack_is_80_percent_with_no_bonus_stack():
    # V3 beta C2: 10 stacks, +80% of Danica's ATK each, and the old extra stack per 6 used is gone.
    members = team(2)
    s = Simulator(members,danica_plan(members))
    s.toast = {n:10 for n in s.names}
    other = next(n for n in s.names if n!='Danica')
    for _ in range(6):
        row = {'t':1.}
        s.consume_toast(other,row)
        assert row['toast']==pytest.approx(.8)
    assert s.toast[other]==4 and all(s.toast[n]==10 for n in s.names if n!=other)


def test_c6_adds_crit_to_e2():
    hi = FightContext(team(6),danica_plan(team(6)),BASELINE)
    lo = FightContext(team(5),danica_plan(team(5)),BASELINE)
    g = initial_gear(hi)
    tl = hi.ev(g).tl
    assert tl.arrays['dan_e2_c6'].max()==1.
    assert lo.ev(g).tl.arrays['dan_e2_c6'].max()==0.


def test_plan_key_and_trials():
    p = replace(danica_plan(team()),danica_field_s=8.,danica_q_after_e2=False)
    q = plan_from_key(plan_key(p))
    assert (q.danica_mode,q.danica_field_s,q.danica_q_after_e2)==('battle',8.,False)
    trials = list(rotation_trials(team(),danica_plan(team()),openings=False))
    assert {(x.danica_field_s,x.danica_q_after_e2) for x in trials}>={(6.,True),(20.,False)} and all(x.order[-1]=='Danica' for x in trials)


def test_compositions_need_cryo_include_sucrose_not_valeriy():
    trios = compositions('Danica')
    assert trios and all(any(ELEMENT[n]==CRYO for n in t) for t in trios)
    assert all(set(t)<=set(DANICA_POOL) for t in trios) and not any('Valeriy' in t for t in trios) and any('Sucrose' in t for t in trios)
