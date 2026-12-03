"""Regression tests from the independent audit. Each pins one confirmed mechanic."""
import copy,sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import numpy as np
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from gdu.characters import Allocation
from gdu.constants import STELLAR,TALENT,SWIRL_REACTION,VORTEX
from gdu.damage import em_bonus_stellar as stellar_em,res_multiplier
from gdu.data import character
from gdu.evaluate import TeamEval,finale_flat_atk,sacrificial_jade_mask
from gdu.optimizer import C1_BEAM_PLANS,C1_FREE_BEAM_PLANS,FightContext,initial_gear,rotation_trials,screen,search_gear
from gdu.rotation import BASELINE,HIGHEST_ONLY,Member,Simulator,default_plan,simulate
from gdu.weapons import weapon_effects

S = sorted([Member('Odette',2),Member('Sandrone',1),Member('Tsaritsa',2),Member('Yae',1)],key=lambda m:m.name)
V = sorted([Member('CMC',6),Member('Odette',2),Member('Vesna',2,True),Member('Vody',0)],key=lambda m:m.name)


def fight(members,plan=None,scenario=BASELINE):
    plan = plan or default_plan(members)
    ctx = FightContext(members,plan,scenario)
    gear = initial_gear(ctx)
    ev = ctx.ev(gear)
    return ctx,gear,ev,ev.tl


def test_jubilee_terms_count_each_holder_once():
    ctx,gear,ev,tl = fight(S)
    stats,_ = ev.stat_arrays(gear)
    expected = [np.minimum(.14,.007*stats[n]['atk']/100) for n in ('Odette','Sandrone','Tsaritsa')]
    assert np.allclose(TeamEval(tl,BASELINE).jubilee(stats,False),sum(expected))
    assert np.allclose(TeamEval(tl,HIGHEST_ONLY).jubilee(stats,False),np.maximum.reduce(expected))


def test_additive_jubilee_scales_only_stellar_damage_by_the_exact_ratio():
    ctx,gear,ev,tl = fight(S)
    a = tl.arrays
    stats,_ = ev.stat_arrays(gear)
    low = TeamEval(tl,HIGHEST_ONLY)
    high = TeamEval(tl,BASELINE)
    d = low.character_damage(gear)
    e = high.character_damage(gear)
    ratio = (1+high.jubilee(stats,False))/(1+low.jubilee(stats,False))
    stellar = a['kind']==STELLAR
    assert stellar.any() and np.allclose(e[:,stellar].sum(axis=0),d[:,stellar].sum(axis=0)*ratio[stellar])
    talent = a['kind']==TALENT
    assert np.allclose(e[:,talent],d[:,talent])


def test_lost_prayer_stacks_only_while_on_field():
    ctx,gear,ev,tl = fight(S)
    i = tl.names.index('Yae')
    t = tl.arrays['t']
    fx = weapon_effects(tl,i,'Yae','Lost Prayer to the Sacred Winds',True)['talent']
    on = np.zeros(len(t),dtype=bool)
    for a,b,who in tl.on_field:
        if who=='Yae':
            on |= (t>=a)&(t<b)
    assert np.all(fx[~on]==0) and np.all(fx<=.32)
    # Yae's turn is under four seconds, so she never reaches the first stack.
    assert np.all(fx==0)


def test_sacrificial_jade_lapses_and_needs_five_seconds_off_field():
    tl = SimpleNamespace(on_field=[(0.,1.,'Yae'),(1.,20.,'x'),(20.,21.,'Yae'),(21.,23.,'x'),(23.,24.,'Yae'),(24.,60.,'x'),(60.,75.,'Yae'),(75.,120.,'x')])
    t = np.array([.5,3.,6.5,20.5,22.,23.5,26.,29.5,61.,69.,71.,76.,81.])
    assert sacrificial_jade_mask(tl,'Yae',t).tolist()==[False,False,True,True,False,False,False,True,True,True,False,False,True]


def test_finale_flat_needs_own_skill_active_heal_and_uses_bond_size():
    casts = [('Odette','skill',10.),('Vody','heal',5.),('Vody','heal',11.),('Vody','heal',12.5)]
    tl = SimpleNamespace(casts=casts,on_field=[(10.,12.,'Odette'),(12.,30.,'Vesna')])
    t = np.array([9.,10.5,11.,20.,26.,26.5])
    hp = np.full(6,20000.)
    assert finale_flat_atk(tl,'Odette',t,hp).tolist()==[0.,0.,240.,240.,240.,0.]
    # No heal while she is on field, so the Bond of Life is not cleared.
    tl.on_field = [(10.,10.8,'Odette'),(10.8,30.,'Vesna')]
    assert not finale_flat_atk(tl,'Odette',t,hp).any()
    # The flat ATK caps at 300.
    tl.on_field = [(10.,12.,'Odette')]
    assert finale_flat_atk(tl,'Odette',np.array([11.]),np.array([40000.]))[0]==300.


def test_finale_atk_percent_needs_skill_use_not_burst():
    arrays = dict(t=np.array([2.,31.]),owner=np.zeros(2),element=np.zeros(2),kind=np.zeros(2),group=np.zeros(2))
    tl = SimpleNamespace(casts=[('Odette','burst',1.),('Odette','coda',30.)],names=['Odette'],on_field=[],triggers={},arrays=arrays,labels=np.array(['a','b']))
    assert weapon_effects(tl,0,'Odette','Finale of the Deep',True)['atk'].tolist()==[0.,.24]


def test_dds_crit_rate_is_not_granted_by_stellar_swirl():
    ctx,gear,ev,tl = fight(V)
    i = tl.names.index('Odette')
    a = tl.arrays
    dds = copy.deepcopy(gear)
    dds[i].artifact_set = 'DDS'
    plain = copy.deepcopy(gear)
    plain[i].artifact_set = 'ATK2'
    x = TeamEval(tl,BASELINE).stat_arrays(dds)[0]['Odette']['cr']
    y = TeamEval(tl,BASELINE).stat_arrays(plain)[0]['Odette']['cr']
    swirl = a['reaction']==1
    assert swirl.any() and np.allclose(x[swirl],y[swirl])


def test_c1_six_beam_charged_attack_is_simulated_in_full():
    ctx,gear,ev,tl = fight(S,replace(default_plan(S),ca_beams=[6,6]))
    a = tl.arrays
    charged = sorted(t for n,x,t in tl.casts if n=='Sandrone' and x=='charged')
    assert charged[1]-charged[0]>=8.+.5-1e-9
    window = (a['t']>=charged[0])&(a['t']<charged[0]+8.)
    assert ((tl.labels=='Sandrone: Sweeping fire')&window).sum()==18
    assert np.isin(tl.labels[window],['Sandrone: Condensed beam','Sandrone: Condensed beam (no Radiance)']).sum()==6


def test_c1_decoding_threshold_requires_more_than_fifty():
    def prisms(beams,scenario=BASELINE):
        ctx,gear,ev,tl = fight(S,replace(default_plan(S),ca_beams=beams),scenario)
        return tl.arrays['mult'][(tl.labels=='Sandrone: Prism shot 2')&(tl.arrays['kind']==STELLAR)]
    assert np.all(prisms([3,3,3])==1.)
    assert np.all(prisms([3.1,3.1,3.1])==4.)
    assert np.all(prisms([3,3,3],replace(BASELINE,sandrone_prism_threshold='inclusive'))==4.)


def test_c1_buff_only_runs_during_decoding_mode():
    ctx,gear,ev,tl = fight(S,replace(default_plan(S),ca_beams=[4,4]))
    tl2 = simulate(ctx.members,ctx.plan,replace(BASELINE,sandrone_c1=False),dict(ctx.profile_key(gear)))
    i = tl.names.index('Sandrone')
    diff = tl.arrays['p_stellar'][i]-tl2.arrays['p_stellar'][i]
    assert np.any(np.isclose(diff,.3)) and np.all(np.isclose(diff,0.)|np.isclose(diff,.3))
    charged = [t for n,x,t in tl.casts if n=='Sandrone' and x=='charged']
    bursts = [t for n,x,t in tl.casts if n=='Sandrone' and x=='burst']
    for x in tl.arrays['t'][np.isclose(diff,.3)]:
        assert any(c-1e-6<=x<=c+4*4/3+1e-6 for c in charged) or any(q-1e-6<=x<=q+1. for q in bursts)


@pytest.mark.slow
def test_c1_search_offers_six_beams_and_the_screen_tries_more_than_one_plan():
    plans = [p.ca_beams for p in rotation_trials(S,default_plan(S),openings=False)]
    for beams in C1_BEAM_PLANS:
        assert list(beams) in plans
    best,_ = screen(Allocation(tuple((m.name,m.cons,m.signature) for m in S)))
    assert best.dps>0


@pytest.mark.slow
def test_single_copy_weapon_is_not_duplicated_by_search():
    members = [Member('CMC',6),Member('Faruzan',6),Member('Odette',2),Member('Vesna',2,True)]
    ctx = FightContext(members,default_plan(members))
    gear = initial_gear(ctx)
    gear[ctx.names.index('CMC')].weapon = 'Exaiphanes Blade'
    search_gear(ctx,gear,sweeps=1)
    assert sum(g.weapon=='Exaiphanes Blade' for g in gear)<=1


@pytest.mark.parametrize('team',[S,V])
def test_every_burst_is_paid_chronologically_from_zero(team):
    ctx,gear,ev,tl = fight(team)
    state = {n:0. for n in tl.names}
    last = -1.
    cost = {n:character(n)['energy_cost'] for n in tl.names}
    spends = {n:[] for n in tl.names}
    for e in tl.energy_events:
        assert e['t']>=last-1e-8
        last = e['t']
        n = e['character']
        assert e['before']==pytest.approx(state[n]) and e['after']<=cost[n]+1e-8
        if e['event']=='burst':
            assert e['before']>=cost[n]-1e-8
            spends[n].append(e['t'])
        state[n] = e['after']
    for n in tl.names:
        assert sorted(t for x,a,t in tl.casts if x==n and a=='burst')==pytest.approx(sorted(spends[n]))


def test_skipped_burst_grants_no_burst_rows_and_keeps_skill_buffs():
    plan = default_plan(V)
    plan = replace(plan,q_every={**plan.q_every,'Odette':0})
    ctx,gear,ev,tl = fight(V,plan)
    i = tl.names.index('Odette')
    a = tl.arrays
    assert not np.any((a['owner']==i)&(a['group']==2))
    assert (tl.labels=='Odette: Coda finale').sum()>3
    assert a['p_stellar'][tl.names.index('Vesna')].max()>=.6


def test_odette_snow_swan_needs_a_paid_burst():
    plan = replace(default_plan(S),q_every={'Sandrone':0,'Tsaritsa':0,'Yae':0,'Odette':1},ca_beams=[3,3,3])
    sim = Simulator(S,plan,BASELINE,{m.name:(1.,None,.5,'') for m in S})
    tl = sim.run()
    casts = sorted(t for n,x,t in tl.casts if n=='Odette' and x=='burst')
    a = tl.arrays
    i = tl.names.index('Odette')
    assert casts
    before = (a['owner']==i)&(a['t']<casts[0])&(a['kind']==STELLAR)
    after = (a['owner']==i)&(a['t']>casts[0]+1.)&(a['t']<casts[0]+15.)&(a['kind']==STELLAR)
    assert before.any() and after.any()
    # Her own bonus while holding Splendor is the same either way, apart from the 50% Snow Swan.
    assert a['p_stellar'][i][after].max()>=a['p_stellar'][i][before].max()+.49


def test_vody_c6_keeps_shared_bonus_on_burst():
    team = sorted([Member('CMC',6),Member('Odette',0),Member('Vesna',0),Member('Vody',6)],key=lambda m:m.name)
    plan = replace(default_plan(team),q_every={'CMC':0,'Odette':0,'Vesna':0,'Vody':1})
    sim = Simulator(team,plan,BASELINE,{m.name:(10.,None,.5,'') for m in team})
    tl = sim.run()
    m = tl.labels=='Vody: Burst'
    i = tl.names.index('Vody')
    # C6's shared +60% stays in the DMG Bonus sum. With C5, the Song's level-13 +102% is its own multiplier.
    assert m.any() and np.isclose(tl.arrays['p_common'][i][m],.60).all()
    assert np.isclose(tl.arrays['mult'][m], 2.02).any()


def test_lament_scales_the_reaction_multiplier_not_additive_quill_damage():
    team = sorted([Member('CMC',6),Member('Tsaritsa',0),Member('Vesna',2,True),Member('Vody',0)],key=lambda m:m.name)
    ctx,gear,ev,tl = fight(team)
    a = tl.arrays
    stats,_ = ev.stat_arrays(gear)
    total = ev.character_damage(gear).sum(axis=0)
    jubilee = ev.jubilee(stats,True)
    hp = np.minimum(25000,np.maximum(0,stats['Vody']['hp']-40000))/1000
    rows = np.flatnonzero(np.isin(a['kind'],[SWIRL_REACTION,VORTEX])&(a['p_quill'].sum(axis=0)>0))
    assert len(rows)>0
    # Re-derives the wiki's indirect formula by hand: the Lament factor (1.10 in the V3 beta, 1.15 before) joins the coefficient, the quill term does not get it.
    for k in rows[:20]:
        values = []
        for i,n in enumerate(tl.names):
            if n not in tl.contributors[k]:
                continue
            x = stats[n]
            core = 1446.85*a['mult'][k]*x['special'][k]*1.10*(1+jubilee[k])*(1+stellar_em(x['em'][k])+x['stellar'][k])
            res = BASELINE.enemy_res-a['p_res'][i][k]
            crit = 1+min(max(x['cr'][k],0),1)*(x['cd'][k]+x['stellar_cd'][k])
            values.append((core+a['p_quill'][i][k]*hp[k]*260)*crit*res_multiplier(res)*(1+a['p_elevation'][i][k]))
        weights = (.6,.3,.05,.05)
        expected = sum(v*w for v,w in zip(sorted(values,reverse=True),weights))
        assert total[k]==pytest.approx(expected)


def test_additive_is_the_default_and_highest_only_stays_available():
    from gdu.unified_analysis import SCENARIOS
    assert BASELINE.base_bonus=='stack' and HIGHEST_ONLY.base_bonus=='highest'
    assert SCENARIOS['baseline'].base_bonus=='stack' and SCENARIOS['jubilee_highest'].base_bonus=='highest'
    assert 'jubilee_additive' not in SCENARIOS


@pytest.mark.slow
def test_screen_returns_the_default_reading_first():
    alloc = Allocation(tuple((m.name,m.cons,m.signature) for m in S))
    primary,alternate = screen(alloc)
    assert primary.dps>alternate.dps
    ctx = FightContext(alloc.as_members(),alternate.plan,HIGHEST_ONLY)
    assert alternate.dps==pytest.approx(ctx.dps(alternate.gear))


def test_saved_highest_only_rankings_are_refused_as_primary(tmp_path):
    from gdu.unified_pipeline import load_primary
    (tmp_path/'ranked.json').write_text('[{"scenario":{"base_bonus":"highest"}}]')
    with pytest.raises(ValueError):
        load_primary(tmp_path)
    (tmp_path/'ranked.json').write_text('[{"scenario":{"base_bonus":"stack"}}]')
    assert load_primary(tmp_path)[0]['scenario']['base_bonus']=='stack'


def test_a_build_can_be_rescored_under_the_other_reading():
    from dataclasses import asdict
    from gdu.unified_pipeline import record,share_job
    from gdu.optimizer import _result
    alloc = Allocation(tuple((m.name,m.cons,m.signature) for m in S))
    ctx = FightContext(alloc.as_members(),default_plan(alloc.as_members()),HIGHEST_ONLY)
    highest = record(_result(alloc,ctx,initial_gear(ctx),'A'),HIGHEST_ONLY)
    additive = share_job((highest,asdict(BASELINE)))
    assert additive['id']==highest['id'] and additive['gear']==highest['gear']
    assert additive['scenario']['base_bonus']=='stack' and additive['dps']>highest['dps']


def test_audited_seeds_are_added_to_legacy_seeds():
    from gdu.unified_pipeline import _merge_seeds
    assert _merge_seeds({'a':1},{'a':[2,3],'b':[4]})=={'a':[1,2,3],'b':[4]}


def _run(plan_changes,members=None,**scenario):
    team = members or S
    plan = replace(default_plan(team),q_every={m.name:0 for m in team},**plan_changes)
    plan = replace(plan,q_every={**plan.q_every,'Sandrone':1})
    sim = Simulator(team,plan,replace(BASELINE,**scenario),{m.name:(10.,None,.5,'') for m in team})
    return sim.run()


def _seq(tl):
    return [(x,t) for n,x,t in sorted(tl.casts,key=lambda c:c[2]) if n=='Sandrone' and x in ('charged','skill','burst')]


def test_ca_mode_bursts_before_the_skill_with_earlier_stacks():
    seq = _seq(_run(dict(ca_beams=[3,3,3],sandrone_q_mode='ca',sandrone_q_after=2)))
    i = next(k for k,(x,t) in enumerate(seq) if x=='burst')
    assert seq[i-1][0]=='charged' and seq[i+1][0]=='skill'


def test_skill_mode_bursts_after_the_skill_and_uses_its_stacks():
    c0 = sorted([Member('Odette',2),Member('Sandrone',0),Member('Tsaritsa',2),Member('Yae',1)],key=lambda m:m.name)
    tl = _run(dict(ca_beams=[3,3,3],sandrone_q_mode='skill',sandrone_q_after=0),c0)
    seq = _seq(tl)
    i = next(k for k,(x,t) in enumerate(seq) if x=='burst')
    assert seq[i-1][0]=='skill' and seq[i][1]-seq[i-1][1]==pytest.approx(.3)
    # A full C0 Charged Attack clears 100 Decoding Power, so its Skill gives 10 stacks: 100% + 10 x 10%.
    ray = (tl.labels=='Sandrone: Convective Inhibition Ray')
    first = np.argmax(ray)
    assert tl.arrays['mult'][first]==pytest.approx(2.)


def test_burst_after_skill_misses_c1_but_burst_before_it_gets_c1():
    def ray_stellar(mode):
        tl = _run(dict(ca_beams=[4,4],sandrone_q_mode=mode,sandrone_q_after=0))
        off = _run(dict(ca_beams=[4,4],sandrone_q_mode=mode,sandrone_q_after=0),sandrone_c1=False)
        i = tl.names.index('Sandrone')
        m = tl.labels=='Sandrone: Convective Inhibition Ray'
        return tl.arrays['p_stellar'][i][m][0]-off.arrays['p_stellar'][i][off.labels=='Sandrone: Convective Inhibition Ray'][0]
    assert ray_stellar('ca')==pytest.approx(.3) and ray_stellar('skill')==pytest.approx(0.)


def test_c2_stacks_reset_between_charged_attacks():
    team = sorted([Member('Mitya',0),Member('Odette',2),Member('Sandrone',2),Member('Yae',1)],key=lambda m:m.name)
    tl = _run(dict(ca_beams=[6,6]),team)
    a = tl.arrays
    i = tl.names.index('Sandrone')
    m = tl.labels=='Sandrone: Condensed beam'
    charged = sorted(t for n,x,t in tl.casts if n=='Sandrone' and x=='charged')
    start = next(c for c in charged if ((a['t']>=c)&(a['t']<c+8)&m).sum()==6)
    bonus = a['p_stellar_cd'][i][(a['t']>=start)&(a['t']<start+8)&m]
    assert np.allclose(bonus[:6],[.6,.8,1.,1.,1.,1.])
    later = [c for c in charged if c>start and ((a['t']>=c)&(a['t']<c+8)&m).sum()==6]
    if later:
        assert a['p_stellar_cd'][i][(a['t']>=later[0])&(a['t']<later[0]+8)&m][0]==pytest.approx(.6)


def test_c2_stack_sensitivity_moves_each_beam_down_one_step():
    team = sorted([Member('Mitya',0),Member('Odette',2),Member('Sandrone',2),Member('Yae',1)],key=lambda m:m.name)
    tl = _run(dict(ca_beams=[6,6]),team,sandrone_c2_stack='after')
    a = tl.arrays
    i = tl.names.index('Sandrone')
    m = tl.labels=='Sandrone: Condensed beam'
    assert np.isclose(a['p_stellar_cd'][i][m],.4).any() and a['p_stellar_cd'][i][m].max()==pytest.approx(1.)


def test_three_beam_hold_adds_time_and_no_beam():
    def seq(b):
        return _seq(_run(dict(ca_beams=[b,b,b],sandrone_q_mode='skill',sandrone_q_after=2)))
    t3 = [t for x,t in seq(3) if x=='skill']
    t31 = [t for x,t in seq(3.1) if x=='skill']
    assert t31[0]-t3[0]==pytest.approx(.1*4/3)
    tl = _run(dict(ca_beams=[3.1,3.1,3.1]))
    charged = min(t for n,x,t in tl.casts if n=='Sandrone' and x=='charged')
    window = (tl.arrays['t']>=charged)&(tl.arrays['t']<charged+3.1*4/3)
    assert np.isin(tl.labels[window],['Sandrone: Condensed beam','Sandrone: Condensed beam (no Radiance)']).sum()==3


def test_default_plan_keeps_the_original_burst_timing():
    plan = default_plan(S)
    assert plan.sandrone_q_mode=='ca' and BASELINE.sandrone_e_before_q==.3


def test_new_rotation_options_are_searched():
    trials = list(rotation_trials(S,default_plan(S),openings=False))
    assert {t.sandrone_q_mode for t in trials}=={'ca','skill','start'}
    assert {tuple(t.ca_beams) for t in trials}=={(6,6)}
    for beams in ([6],[6,3],[3,6],[5,3],[5,5],[6,6]):
        assert beams in C1_FREE_BEAM_PLANS


@pytest.mark.slow
def test_c1_plus_is_locked_to_six_six_and_c0_is_not():
    assert default_plan(S).ca_beams==[6,6]
    best,alternate = screen(Allocation(tuple((m.name,m.cons,m.signature) for m in S)))
    assert best.plan.ca_beams==[6,6] and alternate.plan.ca_beams==[6,6]
    assert default_plan(sorted([Member('Odette',2),Member('Sandrone',0),Member('Tsaritsa',2),Member('Yae',1)],key=lambda m:m.name)).ca_beams==[3,3,3]


@pytest.mark.slow
def test_refine_replaces_a_seed_beam_plan_with_the_lock():
    from gdu.optimizer import _result,refine
    alloc = Allocation(tuple((m.name,m.cons,m.signature) for m in S))
    plan = replace(default_plan(S),ca_beams=[4,4])
    ctx = FightContext(S,plan)
    seed = _result(alloc,ctx,initial_gear(ctx),'A')
    assert refine(alloc,seed).plan.ca_beams==[6,6]
