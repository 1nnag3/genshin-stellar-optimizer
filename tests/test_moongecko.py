import numpy as np
import pytest
from dataclasses import replace
from gdu.moongecko import Case,evaluate,HP


class FakeTL:
    def __init__(self,n=1200):
        self.arrays = {'t':np.linspace(0,120,n,endpoint=False)}
        self.names = ['Sandrone','Odette']


class FakeEv:
    """Each member deals 1 per hit, times its crit term, so the cocoon's -100% CRIT shows up directly."""
    def __init__(self,per_hit=2000.):
        self.tl = FakeTL()
        self.per = per_hit
    def stat_arrays(self,gear):
        n = len(self.tl.arrays['t'])
        return {k:{'cr':np.full(n,.5),'common':np.zeros(n)} for k in self.tl.names},None
    def character_damage(self,gear):
        st,_ = self.stat_arrays(gear)
        return np.array([self.per*(1+np.clip(st[k]['cr'],0,1))*(1+st[k]['common']) for k in self.tl.names])


def test_ward_phase_counts_ten_percent_and_hp_steps():
    ev = FakeEv(0.)
    r = evaluate(ev,None,Case(ward_s=15.,heal={}))
    # No damage at all: the two ward breaks inside 120s give 2 x (6+6+18)% = 60%.
    assert r['share']==pytest.approx(.60) and r['kill'] is None


def test_cocoon_removes_crit_and_halves_talent_damage_until_healed():
    base = evaluate(FakeEv(),None,Case(ward_s=15.,heal={}))
    never = evaluate(FakeEv(),None,Case(ward_s=15.,heal={'Sandrone':None,'Odette':None}))
    quick = evaluate(FakeEv(),None,Case(ward_s=15.,heal={'Sandrone':1.,'Odette':1.}))
    assert never['share']<base['share']<quick['share']


def test_sandrone_damage_during_ward_does_not_count():
    ev = FakeEv()
    r = evaluate(ev,None,Case(ward_s=15.,heal={}))
    # Odette's 10% during [0,15) is in the conversion; Sandrone's is not.
    per_s = ev.per*1.5*np.count_nonzero(ev.tl.arrays['t']<15.)
    assert r['mechanics']==pytest.approx(2*.30*HP+.10*per_s*2,rel=1e-6)
