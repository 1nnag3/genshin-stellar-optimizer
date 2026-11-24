import json
from dataclasses import replace
from pathlib import Path
import numpy as np
import pytest
from gdu.bosses import WAVEBINDER_N6,valiant_windows,outcome,evaluate,register,res_array
from gdu.constants import ELECTRO,HYDRO,ANEMO,CRYO

ROOT = Path(__file__).resolve().parents[1]


def grid(n=1200,end=120.):
    t = np.linspace(0,end,n,endpoint=False)
    z = np.zeros(n)
    return t,z.copy(),z.copy(),z.copy()


def test_no_electro_enters_valiant_every_drink_on_schedule():
    t,es,rad,cry = grid()
    b = replace(WAVEBINDER_N6,valiant_s=10.)
    w = valiant_windows(t,es,rad,cry,b)
    assert w[:3]==[(11.,21.),(27.,37.),(43.,53.)]


def test_stellar_field_without_cryo_delays_valiant_one_drink():
    t,es,rad,cry = grid()
    rad[:] = 1
    b = replace(WAVEBINDER_N6,valiant_s=10.)
    assert valiant_windows(t,es,rad,cry,b)[0]==(27.,37.)
    cry[:] = 1
    assert valiant_windows(t,es,rad,cry,b)[0]==(11.,21.)


def test_electro_stellar_hits_shorten_valiant():
    t,es,rad,cry = grid()
    es[(t==12.)|(t==13.)] = 1
    b = replace(WAVEBINDER_N6,valiant_s=10.,valiant_s_per_electro_stellar=.5)
    assert valiant_windows(t,es,rad,cry,b)[0]==pytest.approx((11.,20.))


def test_enough_electro_stellar_between_drinks_prevents_valiant():
    t,es,rad,cry = grid()
    rad[:] = 1
    for x in range(12,120,16):
        es[np.isclose(t,x)] = 1
    b = replace(WAVEBINDER_N6,courage_per_electro_stellar=1.)
    assert valiant_windows(t,es,rad,cry,b)==[]


def test_after_exit_modes():
    t,es,rad,cry = grid()
    b = replace(WAVEBINDER_N6,valiant_s=20.)
    assert valiant_windows(t,es,rad,cry,b)[:2]==[(11.,31.),(43.,63.)]
    assert valiant_windows(t,es,rad,cry,replace(b,after_exit='immediate'))[:2]==[(11.,31.),(33.,53.)]
    assert valiant_windows(t,es,rad,cry,replace(b,after_exit='reset'))[:2]==[(11.,31.),(49.,69.)]


def test_valiant_running_at_the_end_gives_no_backlash():
    t,es,rad,cry = grid()
    b = replace(WAVEBINDER_N6,valiant_s=200.)
    w = valiant_windows(t,es,rad,cry,b)
    assert w==[(11.,None)]
    d = np.ones(len(t))
    r = outcome(t,d,d,np.zeros(len(t),bool),es.astype(bool),rad,cry,b)
    assert r['backlash']==0 and r['damage']==pytest.approx(np.count_nonzero(t<11.))


def test_backlash_and_kill_time():
    t,es,rad,cry = grid()
    b = replace(WAVEBINDER_N6,valiant_s=10.,hp=1e12)
    dn = np.full(len(t),10.)
    dv = np.full(len(t),4.)
    st = np.zeros(len(t),bool)
    st[::2] = True
    r = outcome(t,dn,dv,st,es.astype(bool),rad,cry,b)
    first = (t>=11)&(t<21)
    expect = 1.5*dv[first&st].sum()+.6*dv[first&~st].sum()
    assert r['windows'][0]==(11.,21.)
    total = sum(1.5*dv[(t>=s)&(t<e)&st].sum()+.6*dv[(t>=s)&(t<e)&~st].sum() for s,e in r['windows'] if e)
    assert r['backlash']==pytest.approx(total) and expect>0
    inside = np.zeros(len(t),bool)
    for s,e in r['windows']:
        inside |= (t>=s)&(t<(e or 999))
    assert r['damage']==pytest.approx(dn[~inside].sum()+total)
    killer = replace(b,hp=dn[t<5].sum()+1e-6)
    assert outcome(t,dn,dv,st,es.astype(bool),rad,cry,killer)['kill']==pytest.approx(t[t<5][-1]+.1)


def test_res_array():
    el = np.array([ELECTRO,HYDRO,ANEMO,CRYO])
    assert list(res_array(el,WAVEBINDER_N6.res_normal))==[-.10,.70,.10,.10]
    assert list(res_array(el,WAVEBINDER_N6.res_valiant))==[.10,1.30,.70,.70]


def _vesna():
    from gdu.characters import Allocation
    from gdu.evaluate import Gear
    from gdu.optimizer import FightContext,normalize_gear
    from gdu.rotation import BASELINE,Plan
    rows = json.loads((ROOT/'results/unified/account_vody/no_alyosha.json').read_text())
    r = [x for x in rows if {m[0] for m in x['members']}=={'Vesna','Vody','CMC','Faruzan'}][0]
    ms = sorted(Allocation(tuple((n,4 if n=='CMC' else c,s) for n,c,s in r['members'])).as_members(),key=lambda m:m.name)
    sc = replace(BASELINE,account=True,free_beams=True)
    return FightContext,ms,Plan(**r['plan']),sc,[normalize_gear(Gear(**x)) for x in r['gear']]


NEEDS_RESULTS = pytest.mark.skipif(not (ROOT/'results/unified/account_vody/no_alyosha.json').exists(),reason='needs locally generated results/')


@NEEDS_RESULTS
def test_zero_length_valiant_matches_plain_resistance_rescore():
    FightContext,ms,plan,sc,gear = _vesna()
    ev = FightContext(ms,plan,sc).ev(gear)
    plain = ev.dps(gear)
    b = replace(WAVEBINDER_N6,valiant_s=0.)
    r = evaluate(ev,gear,b)
    assert r['backlash']==0 and r['damage']==pytest.approx(r['normal_only'])
    assert r['normal_only']/120==pytest.approx(plain,rel=.02)
    assert ev.dps(gear)==plain and ev.scenario.enemy_res==.10


@NEEDS_RESULTS
def test_boss_scenario_routes_dps_through_the_boss():
    FightContext,ms,plan,sc,gear = _vesna()
    key = register('test_wb',replace(WAVEBINDER_N6,valiant_s=10.))
    ctx = FightContext(ms,plan,replace(sc,boss=key))
    ev = ctx.ev(gear)
    r = evaluate(ev,gear)
    assert ctx.dps(gear)==pytest.approx(r['damage']/120 if r['kill'] is None else WAVEBINDER_N6.hp/r['kill'])
    assert r['windows'] and all((s-11.)%16.==0 for s,_ in r['windows'])
