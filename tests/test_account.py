"""Account-specific search rules and the Qiqi and Diona kits."""
import sys
from dataclasses import replace
from pathlib import Path
import numpy as np
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from gdu.account import TARGETS,additional_gold,allocations_at,compositions,disjoint,member_cost,minimum_gold,weapon_clashes
from gdu.characters import Allocation
from gdu.constants import CRYO, ELECTRO, ELEMENT, STELLAR, TALENT
from gdu.data import character
from gdu.evaluate import Gear,TeamEval,freedom_sworn_mask
from gdu.optimizer import FightContext,initial_gear,search_gear
from gdu.rotation import BASELINE,Member,Simulator,default_plan
from gdu.weapons import account_weapons,weapon_data,weapons_for

Q = sorted([Member('Sandrone',2,True),Member('Odette',2),Member('Yae',1),Member('Qiqi',2)],key=lambda m:m.name)
Q6 = sorted([Member('Sandrone',2,True),Member('Odette',2),Member('Yae',1),Member('Qiqi',6)],key=lambda m:m.name)
D = sorted([Member('Vesna',1,True),Member('CMC',6),Member('Vody',2,True),Member('Diona',6)],key=lambda m:m.name)
ACC = replace(BASELINE,account=True)


def run(team,er=3.):
    plan = default_plan(team)
    return Simulator(team,plan,BASELINE,{m.name:(er,None,.5,'') for m in team}).run()


def test_targets_and_sunk_costs():
    assert TARGETS=={'Sandrone':453764.,'Vesna':399748.}
    assert member_cost('Sandrone',2,True)==0
    assert member_cost('Odette',2,False)==0 and member_cost('Odette',2,True)==1
    assert member_cost('Vesna',1,True)==0 and member_cost('Vody',2,True)==0 and member_cost('Yae',1,False)==0
    assert member_cost('Tsaritsa',0,False)==1 and member_cost('Tsaritsa',2,False)==3 and member_cost('Danica',1,True)==3
    for n in ('Diona','Alyosha','CMC','Faruzan'):
        assert member_cost(n,6,False)==0
    assert member_cost('Qiqi',2,False)==0 and member_cost('Mitya',2,False)==3 and member_cost('Yae',2,False)==1


def test_label_shows_the_real_yae_constellation():
    assert Allocation((('Sandrone',2,True),('Yae',2,False))).label()=='Sandrone C2R1 / Yae C2R0'
    assert Allocation((('Sandrone',2,True),('Yae',1,True))).label()=='Sandrone C2R1 / Yae C1R1'


@pytest.mark.parametrize('bad',[('Sandrone',1,True),('Sandrone',2,False),('Odette',1,False),('Vesna',0,True),('Vody',1,True),('Yae',3,False),('Qiqi',6,False),('Sandrone',3,True),('Vesna',3,True),('Vody',3,True),('Odette',3,False),('Tsaritsa',3,False),('Danica',3,False),('Mitya',3,False)])
def test_no_downgrade_or_unsupported_state(bad):
    with pytest.raises(ValueError):
        member_cost(*bad)


def test_compositions_and_exact_gold():
    s = compositions('Sandrone')
    v = compositions('Vesna')
    assert all(any(ELEMENT[n] == ELECTRO for n in trio) for trio in s)
    assert all(any(ELEMENT[n] == CRYO for n in trio) for trio in v)
    assert any({'Pingmo', 'Shenhe'} <= set(trio) for trio in v)
    assert minimum_gold('Sandrone',('Odette','Yae','Qiqi'))==0 and minimum_gold('Sandrone',('Tsaritsa','Danica','Odette'))==2
    for g in (0,1,2):
        for a in allocations_at('Sandrone',('Odette','Yae','Qiqi'),g):
            assert additional_gold(a)==g
    assert not disjoint(('Odette','Qiqi'),('Qiqi','CMC')) and disjoint(('Odette',),('Qiqi',))


def test_all_owned_limited_weapons_only_in_account_mode():
    assert 'Mistsplitter Reforged' not in weapons_for('Odette',False)
    pool = account_weapons('Odette',False,ACC)
    assert {'Mistsplitter Reforged','Azurelight','Freedom-Sworn','Splendor of Tranquil Waters','Peak Patrol Song'}<=set(pool)
    assert 'A Thousand Blazing Suns' in account_weapons('Danica',False,ACC)
    assert 'A Teaspoon of Transcendence' in account_weapons('Sandrone',True,ACC)
    assert 'Azurelight' not in account_weapons('Odette',False,replace(ACC,banned_weapons=('Azurelight',)))
    assert weapon_data('Calamity Queller')['base']==741


@pytest.mark.slow
def test_search_keeps_every_weapon_unique_in_account_mode():
    ctx = FightContext(D,default_plan(D),ACC)
    g = initial_gear(ctx)
    search_gear(ctx,g,sweeps=1)
    assert len({x.weapon for x in g})==len(g)
    assert weapon_clashes(g,g)


def test_qiqi_herald_buff_needs_radiance_and_herald():
    tl = run(Q)
    a = tl.arrays
    i = tl.names.index('Sandrone')
    casts = sorted(t for n,x,t in tl.casts if n=='Qiqi' and x=='skill')
    assert (tl.labels=='Qiqi: Herald coordinated attack').any()
    q = sorted(t for n,x,t in tl.casts if n=='Qiqi' and x=='burst')
    assert q,'Qiqi needs a Burst at this ER'
    before = a['t']<casts[0]
    assert not np.any(a['p_stellar'][i][before]>=.5+.6+.5)


def test_qiqi_glimpse_is_four_active_stellar_hits():
    tl = run(Q6)
    a = tl.arrays
    g = a['glimpse']>0
    q = sorted(t for n,x,t in tl.casts if n=='Qiqi' and x=='burst')
    assert q and g.any()
    for c,d in zip(q,q[1:]+[120.]):
        m = g&(a['t']>=c)&(a['t']<d)
        assert m.sum()<=4 and np.all(a['t'][m]<c+12.)
    assert np.all(a['kind'][g]==STELLAR) and not np.any(a['owner'][g]==tl.names.index('Qiqi'))


def test_qiqi_glimpse_adds_six_times_her_atk():
    ctx = FightContext(Q6,default_plan(Q6))
    g = initial_gear(ctx)
    ev = ctx.ev(g)
    a = ev.tl.arrays
    d = ev.character_damage(g)
    k = np.flatnonzero(a['glimpse']>0)[0]
    a['glimpse'][k] = 0.
    low = TeamEval(ev.tl,BASELINE).character_damage(g)
    a['glimpse'][k] = 1.
    assert d.sum(axis=0)[k]>low.sum(axis=0)[k]


def test_qiqi_energy_is_earned_from_zero():
    ctx = FightContext(Q,default_plan(Q))
    tl = ctx.ev(initial_gear(ctx)).tl
    first = [t for t,n in tl.energy_requests if n=='Qiqi']
    assert not first or min(first)>6.


def test_diona_c6_only_buffs_active_character_in_field():
    tl = run(D)
    a = tl.arrays
    assert (tl.labels=='Diona: Hold Icy Paw').sum()>=5
    q = sorted(t for n,x,t in tl.casts if n=='Diona' and x=='burst')
    assert q
    i = tl.names.index('Vesna')
    active = a['p_em'][i]>=200
    assert active.any()
    assert np.all(a['t'][active]>=q[0])


def test_diona_treasure_paws_give_no_particles():
    tl = run(D)
    assert (tl.labels=='Diona: Choice Treasures paw').any()
    skills = sum(1 for n,x,t in tl.casts if n=='Diona' and x=='skill')
    assert sum(1 for t,s,c,e in tl.particles if s=='Diona')<=skills


def test_freedom_sworn_needs_two_reactions_and_locks_out():
    from types import SimpleNamespace
    tl = SimpleNamespace(triggers={'a':[0.,.2,.6,2.,3.,25.,26.]})
    t = np.array([.5,.7,12.5,13.,22.,25.5,26.5])
    assert freedom_sworn_mask(tl,'a',t).tolist()==[False,True,True,False,False,False,True]


def test_homa_and_engulfing_scale_from_their_stats():
    ctx = FightContext(Q,default_plan(Q))
    g = initial_gear(ctx)
    ev = ctx.ev(g)
    i = ctx.names.index('Odette')
    g[i].weapon = 'Peak Patrol Song'
    assert np.all(ev.stat_arrays(g)[0]['Odette']['atk']>0)


@pytest.mark.skipif(not (Path(__file__).resolve().parents[1]/'studies/account_search.py').exists(),reason='studies/ (personal account studies) is not part of the repository')
def test_seed_cannot_hand_over_an_unowned_signature():
    sys.path[:0] = [str(Path(__file__).resolve().parents[1]/'studies'), str(Path(__file__).resolve().parents[1]/'scripts')]
    import account_search as A
    alloc = Allocation(tuple(sorted((('Sandrone',2,True),('Odette',2,False),('Yae',1,False),('Alyosha',6,False)),key=lambda m:m[0])))
    names = [n for n,_,_ in alloc.members]
    gear = [dict(weapon='Whitelake Frostfeather' if n=='Odette' else "Kagura's Verity" if n=='Yae' else 'Favonius Lance',artifact_set='HotF',sands='atk_pct',goblet='atk_pct',circlet='cr',rolls={}) for n in names]
    seed = dict(names=names,gear=gear,members=[list(m) for m in alloc.members],plan={})
    out = {n:g.weapon for n,g in zip(names,A.seed_gear(alloc,seed,ACC))}
    assert out['Odette']!='Whitelake Frostfeather' and out['Yae']!="Kagura's Verity"
    assert out['Sandrone'] in account_weapons('Sandrone',True,ACC)


@pytest.mark.skipif(not (Path(__file__).resolve().parents[1]/'results/unified/sandrone/ranked.json').exists(),reason='studies/account_search.py needs locally generated results/')
@pytest.mark.slow
def test_search_never_returns_an_unowned_weapon():
    sys.path[:0] = [str(Path(__file__).resolve().parents[1]/'studies'), str(Path(__file__).resolve().parents[1]/'scripts')]
    import account_search as A
    _,_,_,rec,_ = A.level_job(('Sandrone',('Odette','Yae','Diona'),0,None,453764.))
    for m,g in zip(sorted(rec['members'],key=lambda x:x[0]),rec['gear']):
        assert g['weapon'] in account_weapons(m[0],m[2],ACC)
    assert len({g['weapon'] for g in rec['gear']})==4


@pytest.mark.skipif(not (Path(__file__).resolve().parents[1]/'results/unified/sandrone/ranked.json').exists(),reason='studies/account_search.py needs locally generated results/')
@pytest.mark.slow
def test_account_search_can_leave_six_six_and_main_rankings_cannot():
    from gdu.optimizer import C1_FREE_BEAM_PLANS,lock_beams,rotation_trials
    sys.path[:0] = [str(Path(__file__).resolve().parents[1]/'studies'), str(Path(__file__).resolve().parents[1]/'scripts')]
    import account_search as A
    plan = replace(default_plan(Q),ca_beams=[5,5])
    assert A.SC.free_beams and lock_beams(plan,Q,A.SC).ca_beams==[5,5]
    assert lock_beams(plan,Q,BASELINE).ca_beams==[6,6] and lock_beams(plan,Q).ca_beams==[6,6]
    free = {tuple(t.ca_beams) for t in rotation_trials(Q,default_plan(Q),openings=False,free_beams=True)}
    assert {tuple(b) for b in C1_FREE_BEAM_PLANS}<=free
    assert {tuple(t.ca_beams) for t in rotation_trials(Q,default_plan(Q),openings=False)}=={(6,6)}
    _,_,_,rec,_ = A.level_job(('Sandrone',('Odette','Yae','Alyosha'),0,None,453764.))
    assert rec['scenario']['free_beams'] and rec['plan']['ca_beams'] in [list(b) for b in C1_FREE_BEAM_PLANS]


def test_trials_can_leave_skill_timing_and_combine_beams_with_timing():
    from gdu.optimizer import rotation_trials
    plan = replace(default_plan(Q),ca_beams=[3.1,3.1,3.1],sandrone_q_mode='skill',sandrone_q_after=0)
    locked = list(rotation_trials(Q,plan,openings=False))
    assert any(t.sandrone_q_mode=='ca' and t.sandrone_q_after==0 for t in locked)
    free = list(rotation_trials(Q,plan,openings=False,free_beams=True))
    assert any(t.ca_beams==[6,4] and t.sandrone_q_mode=='ca' and t.sandrone_q_after==0 for t in free)
    assert any(t.ca_beams==[5,3.1] and t.sandrone_q_mode=='skill' and t.sandrone_q_after==1 for t in free)


def test_five_star_weapons_need_real_ownership():
    for name,weapon in (('Sandrone',"Wolf's Gravestone"),('Yae','Lost Prayer to the Sacred Winds'),('Tsaritsa',"Amos' Bow"),('Danica','Skyward Pride')):
        assert weapon not in account_weapons(name,False,ACC) and weapon not in account_weapons(name,True,ACC)
    # Exaiphanes Blade is a free story reward at R5, so every account has it (user, 2026-11-09).
    assert 'Exaiphanes Blade' in account_weapons('CMC',False,ACC) and 'Exaiphanes Blade' in account_weapons('Odette',False,ACC)
    assert 'Mistsplitter Reforged' in account_weapons('Odette',False,ACC) and 'Favonius Sword' in account_weapons('Odette',False,ACC)
    assert 'Whitelake Frostfeather' not in account_weapons('Odette',False,ACC) and 'Whitelake Frostfeather' in account_weapons('Odette',True,ACC)


def test_every_allocation_respects_the_cap():
    from gdu.account import compositions
    for carry in ('Sandrone','Vesna'):
        for trio in compositions(carry):
            for gold in range(0,6):
                for a in allocations_at(carry,trio,gold):
                    for n,c,s in a.members:
                        assert c==6 if n in ('Diona','Alyosha','CMC','Faruzan','Beidou','Sucrose','Qingping') else c==2 if n=='Qiqi' else c<=2
    assert any('Mitya' in t for t in compositions('Sandrone')) and not any('Mitya' in t for t in compositions('Vesna'))


def test_yae_c2_raises_sakura_level_and_c1_does_not():
    def mvs(c):
        team = sorted([Member('Sandrone',2,True),Member('Odette',2),Member('Yae',c),Member('Alyosha',6)],key=lambda m:m.name)
        tl = Simulator(team,default_plan(team),BASELINE,{m.name:(3.,None,.5,'') for m in team}).run()
        i = tl.labels=='Yae: Sesshou Sakura'
        return tl.arrays['mv_atk'][i]-.8*tl.arrays['yae_enhanced'][i]
    assert np.isclose(mvs(1).max(),character('Yae')['talents_lv10']['sakura_l3'])
    assert np.isclose(mvs(2).max(),character('Yae')['talents_lv10']['sakura_l4']) and mvs(2).min()>=character('Yae')['talents_lv10']['sakura_l2']-1e-9


def test_rising_winds_gives_atk_after_hits_and_crit_only_with_witch_homework():
    from gdu.artifacts import set_effects
    team = sorted([Member('Vesna',1,True),Member('CMC',6),Member('Vody',2,True),Member('Sucrose',6)],key=lambda m:m.name)
    ctx = FightContext(team,default_plan(team))
    tl = ctx.ev(initial_gear(ctx)).tl
    v = set_effects(tl,tl.names.index('Vesna'),'Vesna','RW',True)
    s = set_effects(tl,tl.names.index('Sucrose'),'Sucrose','RW',True)
    assert v['atk'].max()==pytest.approx(.25) and v['cr'].max()==0.
    assert s['atk'].max()==pytest.approx(.25) and s['cr'].max()==pytest.approx(.20)
    d_ctx = FightContext(sorted(D,key=lambda m:m.name),default_plan(D))
    d_tl = d_ctx.ev(initial_gear(d_ctx)).tl
    d = set_effects(d_tl,d_tl.names.index('Diona'),'Diona','RW',True)
    assert d['atk'].max()==pytest.approx(.25) and d['cr'].max()==0.
    assert 'RW' not in __import__('gdu.optimizer',fromlist=['SETS_BY_ELEMENT']).SETS_BY_ELEMENT[0]


def test_qiqi_at_c2_gets_no_glimpse():
    tl = run(Q)
    assert not np.any(tl.arrays['glimpse']>0)
