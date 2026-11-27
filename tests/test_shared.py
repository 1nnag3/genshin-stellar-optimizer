import math,sys
from pathlib import Path
from dataclasses import replace
import numpy as np
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from gdu.damage import talent_hit,stellar_hit,res_multiplier,def_multiplier
from gdu.energy import EnergyLedger
from gdu.characters import enumerate_allocations,char_gold,violations,Allocation
from gdu.rotation import Simulator,simulate,Member,BASELINE,HIGHEST_ONLY,Scenario,default_plan
from gdu.optimizer import FightContext,initial_gear,normalize_gear
from gdu.evaluate import Gear,base_stats,TeamEval
from gdu.reactions import StellarVortex,Aura,ICD
from gdu.weapons import weapons_for,weapon_data,refinement
from gdu.artifacts import budget

S = [Member('Sandrone',0),Member('Tsaritsa',2),Member('Odette',2),Member('Mitya',0)]
V = [Member('Vesna',3,True),Member('CMC',6),Member('Faruzan',6),Member('Odette',2)]

@pytest.mark.parametrize('res,expected',[(-.2,1.1),(0.,1.),(.1,.9),(.75,.25),(1.,.2)])
def test_resistance_independent_values(res,expected):
    assert res_multiplier(res)==pytest.approx(expected)

def test_common_damage_matches_both_original_engines():
    from gdo.damage import stellar_hit as old_s
    pytest.importorskip('vesna', reason='the original Vesna engine is a separate folder, not part of this repository')
    from vesna.src.stellar_swirl import stellar_damage,KQM_ADDITIVE
    # Independent worked equation; the old Sandrone scalar gives the same result.
    expected = (1.5*3000*2*1.14*(1+6*200/2200+1)+500)*(1+.8*2)*1.05*1.2
    actual = stellar_hit(3000,2,1.5,.14,200,1,.8,2,-.1,.2,500)
    assert actual==pytest.approx(expected)
    assert actual==pytest.approx(old_s(3000,2,1.5,.14,200,1,.8,2,-.1,.2,500))
    assert actual==pytest.approx(stellar_damage(scaling_base=3000*2*1.5,em=200,crit_rate=.8,crit_damage=2,
        scenario=KQM_ADDITIVE,stellar_bonus=1,base_bonus=.14,stellar_additive=500,elevations=(.2,),resistance=-.1))

def test_ordinary_independent_hand_value():
    assert talent_hit(2000,1.5,.466,.6,1.2,.1,def_multiplier())==pytest.approx(2000*1.5*1.466*1.72*.9*190/390)

def test_energy_zero_cap_refund_and_no_reset():
    e = EnergyLedger({'a':60},{'a':2.})
    assert not e.spend(0,'a')
    e.gain(1,'a',20,'skill',True)
    assert e.state['a']==40
    e.gain(10,'a',5,'flat')
    assert e.state['a']==45
    e.gain(25,'a',20,'next rotation',True)
    assert e.state['a']==60
    assert e.spend(26,'a') and e.state['a']==0
    e.gain(120,'a',100,'outside',True)
    assert e.state['a']==0

def test_energy_rejects_time_reversal():
    e = EnergyLedger({'a':60},{'a':1.})
    e.gain(10,'a',1,'test')
    with pytest.raises(ValueError):
        e.spend(9,'a')

@pytest.mark.parametrize('target,count',[('Sandrone',1526),('Vesna',876)])
def test_allocation_counts_and_constraints(target,count):
    rows = list(enumerate_allocations(exact=True,target=target))
    assert len(rows)==count
    assert all(r.gold==8 and not violations(r.members) for r in rows)

@pytest.mark.parametrize('name',['CMC','Faruzan','Alyosha'])
def test_free_support_c6_only(name):
    assert char_gold(name,6,False)==0
    with pytest.raises(ValueError):
        char_gold(name,5,False)

def test_artifact_cap_counts_fixed_rolls():
    assert budget('high')['max_per_type']==10 and budget('weak')['max_per_type']==6
    ctx = FightContext(V,default_plan(V))
    g = initial_gear(ctx)
    for n,b in zip(ctx.names,g):
        b.rolls = {'cr':12,'cd':8}
        with pytest.raises(ValueError):
            base_stats(n,b,ctx.holder)
        fixed = normalize_gear(b)
        assert sum(fixed.rolls.values())==20 and max(fixed.rolls.values())<=10

@pytest.mark.parametrize('name',['Sandrone','Vesna','Odette','Tsaritsa','Danica','Yae','Mitya','Vody','Faruzan','CMC','Alyosha'])
def test_single_weapon_policy(name):
    for weapon in weapons_for(name,False):
        d = weapon_data(weapon)
        # Generic mode (user, 2026-11-23): four-stars at R5, weapon-banner-only four-stars at R1, no limited five-stars.
        assert d['class'] not in ('limited_5star','signature')
        # Exaiphanes Blade is a free story reward at R5; every other five-star is R1.
        expected = 5 if d['name']=='Exaiphanes Blade' else 1 if d['star']==5 or d['class']=='weapon_banner_4star' else 5
        assert refinement(d)==expected

@pytest.mark.parametrize('team',[S,V])
def test_actual_120s_no_free_burst_and_deterministic(team):
    ctx = FightContext(team,default_plan(team))
    gear = initial_gear(ctx)
    ev = ctx.ev(gear)
    tl = ev.tl
    assert tl.window==(0.,120.) and len(tl.labels)>100
    assert np.all(tl.arrays['t']>=0) and np.all(tl.arrays['t']<120)
    caps = {m.name:__import__('gdu.data',fromlist=['character']).character(m.name)['energy_cost'] for m in team}
    for e in tl.energy_events:
        assert e['after']>=-1e-8 and e['after']<=caps[e['character']]+1e-8
        if e['event']=='burst':
            assert e['before']>=caps[e['character']]-1e-8 and e['t']>0
    assert ev.dps(gear)==pytest.approx(ev.character_damage(gear).sum()/120)
    assert ev.dps(gear)>0
    tl2 = simulate(ctx.members,ctx.plan,BASELINE,dict(ctx.profile_key(gear)))
    assert tl.energy_events==tl2.energy_events
    assert TeamEval(tl2,BASELINE).dps(gear)==pytest.approx(ev.dps(gear))
    assert all(v>0 for v in ev.character_damage(gear).sum(axis=1))

def test_favonius_is_neutral_onfield_r5():
    # With Scenario.fav_offfield=False (the rule before 2026-11-26), Favonius procs only from on-field hits.
    ctx = FightContext(V,default_plan(V),replace(BASELINE,fav_offfield=False))
    g = initial_gear(ctx)
    tl = ctx.ev(g).tl
    for arrival,source,count,element in tl.particles:
        if source.startswith('Favonius'):
            assert element==4 and count==3
            name = source.removeprefix('Favonius (').removesuffix(')')
            assert any(a<=arrival-1.<b and who==name for a,b,who in tl.on_field)


def test_favonius_procs_off_field_by_default():
    # The game's behaviour (default): the wielder's off-field hits proc Favonius too, so there are at least as many procs,
    # some of them while the wielder is off the field, and a fixed build never loses Energy.
    procs = {}
    for off in (False,True):
        ctx = FightContext(V,default_plan(V),replace(BASELINE,fav_offfield=off))
        tl = ctx.ev(initial_gear(ctx)).tl
        procs[off] = [(arrival,source) for arrival,source,count,element in tl.particles if source.startswith('Favonius')]
    assert len(procs[True]) >= len(procs[False])

def test_vortex_six_triggers_and_stale_timer():
    v = StellarVortex()
    assert v.trigger(0,'a',['a','b'])==(3.,1)
    for t in (.1,.2,.3,.4):
        assert v.trigger(t,'a',['a','b']) is None
    assert v.trigger(.5,'a',['a','b'])==(.5,1)
    assert v.explode(1)['multiplier']==3 and v.explode(1) is None

def test_stellar_conduct_trigger_has_no_free_damage():
    a = Aura()
    assert a.application('cryo',1,0,'Odette')[0] is None
    assert a.application('electro',1,.2,'Yae')[0]=='stellar_conduct'

def test_jubilee_is_shared_named_scenario():
    ctx = FightContext(V,default_plan(V))
    g = initial_gear(ctx)
    ev = ctx.ev(g)
    assert ev.scenario.base_bonus=='stack'
    assert TeamEval(ev.tl,HIGHEST_ONLY).dps(g)<ev.dps(g)

def test_cmc_first_burst_uses_earned_frostglow():
    ctx = FightContext(V,default_plan(V))
    tl = ctx.ev(initial_gear(ctx)).tl
    spent = [e for e in tl.resource_events if e['resource']=='Frostglow consumed']
    assert spent and all(0<=e['value']<=8 for e in spent)
    assert all(e['t']>0 for e in spent)

def test_faruzan_from_zero_cannot_open_with_q():
    ctx = FightContext(V,default_plan(V))
    tl = ctx.ev(initial_gear(ctx)).tl
    far = [t for t,n in tl.energy_requests if n=='Faruzan']
    assert far and min(far)>10

def test_no_direct_stellar_application():
    ctx = FightContext(S,default_plan(S))
    tl = ctx.ev(initial_gear(ctx)).tl
    # Ordinary cryo/electro applications create fields; there are no synthetic SSC reaction damage rows.
    assert not np.any(tl.arrays['kind']==2)

def test_sandrone_c2_beam_buff_reaches_shared_stat_arrays():
    team = [replace(m,cons=2) if m.name=='Sandrone' else m for m in S]
    ctx = FightContext(team,default_plan(team))
    tl = ctx.ev(initial_gear(ctx)).tl
    own = (tl.arrays['owner']==tl.names.index('Sandrone'))&(tl.labels=='Sandrone: Condensed beam')
    assert own.any()
    assert np.all(tl.arrays['p_stellar_cd'][tl.names.index('Sandrone'),own]>=.60)

def test_vody_quill_duration_is_separate_from_song():
    team = [Member('Vesna'),Member('Vody'),Member('CMC',6),Member('Faruzan',6)]
    sim = Simulator(team,default_plan(team),energy_profile={m.name:(1.,None,.5) for m in team})
    sim.vody_until = 16.
    sim.vody_quill_until = 30.
    sim.lead = 25
    sim.chorus = 10
    sim.onfield_segments = [(0.,120.,'Vesna')]
    assert sim.consume_quill('CMC',20.,0,0)==1
    assert sim.consume_quill('CMC',31.,0,0)==0

def test_odette_double_can_gain_radiance_after_coda_cast():
    ctx = FightContext(V,default_plan(V))
    tl = ctx.ev(initial_gear(ctx)).tl
    hits = tl.arrays['t'][(tl.labels=='Odette: Double Stellar')]
    assert len(hits)>0 and min(hits)<18.

def test_vortex_applies_one_unit_not_one_per_contributor():
    team = [Member('Vesna'),Member('CMC',6),Member('Vody'),Member('Odette')]
    sim = Simulator(team,default_plan(team))
    sim.aura.application('hydro',1.,0.,'Vody')
    sim.vortex.trigger(0.,'Vesna',('CMC','Odette','Vesna'))
    sim.now = .5
    sim.explode_vortex(1)
    assert sim.aura.element is None and sim.aura.gauge==0.

def test_blazing_lionfang_offfield_atk_and_cancel():
    from gdu.evaluate import sacrificial_jade_mask
    team = [Member('Sandrone',0),Member('Tsaritsa',0),Member('Odette',2),Member('Danica',2)]
    ctx = FightContext(team,default_plan(team))
    gear_fav = initial_gear(ctx)
    di = ctx.names.index('Danica')
    gear_fav[di] = replace(gear_fav[di],weapon='Favonius Greatsword')
    gear_lion = list(gear_fav)
    gear_lion[di] = replace(gear_fav[di],weapon='Blazing Lionfang')
    ev = ctx.ev(gear_lion)
    out_fav, _ = ev.stat_arrays(gear_fav)
    out_lion, _ = ev.stat_arrays(gear_lion)
    mask = sacrificial_jade_mask(ev.tl,'Danica',ev.tl.arrays['t'])
    assert np.any(mask==1.) and np.any(mask==0.)
    diff = out_lion['Danica']['atk_pct'] - out_fav['Danica']['atk_pct']
    assert diff[mask==1.] == pytest.approx(0.40)
    assert diff[mask==0.] == pytest.approx(0.0)
    dummy = type('TL',(),{'on_field':[(0.,2.,'Other'),(2.,8.,'Other'),(8.,22.,'Danica')]})()
    assert sacrificial_jade_mask(dummy,'Danica',np.array([7.5,10.0,17.9,18.1])) == pytest.approx([1.,1.,1.,0.])
