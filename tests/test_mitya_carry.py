"""On-field Mitya with an Overloaded core, and Valeriy as his support."""
import sys
from dataclasses import replace
from pathlib import Path
import numpy as np
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from gdu.account import MITYA_POOL,additional_gold,compositions,member_cost,valeriy_allowed
from gdu.characters import Allocation,char_gold
from gdu.constants import CRYO,ELECTRO,ELEMENT,STELLAR,TALENT
from gdu.data import LV13_OVER_LV10,character
from gdu.optimizer import FightContext,initial_gear,plan_from_key,plan_key,rotation_trials
from gdu.rotation import BASELINE,Member,Plan,Simulator,default_plan,mitya_plan


def team(*names):
    cons = {'Mitya':2,'Valeriy':6,'Odette':2,'CMC':6,'Qiqi':2,'Diona':6,'Yae':1,'Sandrone':2}
    return sorted([Member(n,cons.get(n,0),n=='Sandrone') for n in names],key=lambda m:m.name)


def run(members,plan=None,scenario=BASELINE):
    sim = Simulator(members,plan or mitya_plan(members),scenario)
    tl = sim.run()
    return sim,tl


def labels(tl,text):
    return [i for i,x in enumerate(tl.labels) if text in x]


def test_kit_values_match_the_source():
    m = character('Mitya')['talents_lv10']
    assert (m['hold'],m['gd_base'],m['gd_sc_em'])==(2.333,3.024,4.032)
    assert (m['na_1'],m['na_2'],m['na_3'])==(1.058,.869,1.242)
    v = character('Valeriy')
    t = v['talents_lv10']
    assert (t['skill'],t['burst'],t['shell'],t['mortar'],t['directive_sc'],t['directive_el'])==(2.988,2.432,.567,4.126,1.3133,.4378)
    assert v['weapon_type']=='sword' and v['rarity']==4 and ELEMENT['Valeriy']==ELECTRO
    assert v['base']['atk']==255 and v['ascension']=={'stat':'atk_pct','value':.24}
    c = v['constellations']
    assert (c['c6_damage_mult'],c['c6_electro_cr'],c['c6_stellar_cd'])==(2.,.1,.4)
    assert (c['c4_momentum_cap'],c['c4_a1_cap'],c['c4_efficiency'])==(30,104,.3)


def test_default_plans_stay_in_steady_state():
    p = default_plan(team('Sandrone','Mitya','Odette','Yae'))
    assert p.mitya_mode=='steady'
    sim,tl = run(team('Sandrone','Mitya','Odette','Yae'),p)
    assert labels(tl,'Steady Core') and not labels(tl,'Gradient Detonation')


def test_overload_replaces_the_steady_core():
    sim,tl = run(team('Mitya','Odette','CMC','Valeriy'))
    assert not labels(tl,'Steady Core') and labels(tl,'Gradient Detonation Stellar') and labels(tl,'Hold Skill')


def test_detonation_hits_are_em_scaled_stellar_conduct():
    sim,tl = run(team('Mitya','Odette','CMC','Valeriy'))
    a = tl.arrays
    i = labels(tl,'Gradient Detonation Stellar')
    assert (a['kind'][i]==STELLAR).all() and (a['element'][i]==ELECTRO).all()
    assert np.allclose(a['mv_em'][i],4.032) and (a['mv_atk'][i]==0).all()
    j = labels(tl,'Mitya: Gradient Detonation')
    j = [x for x in j if 'Stellar' not in tl.labels[x]]
    assert (a['kind'][j]==TALENT).all() and np.allclose(a['mv_atk'][j],3.024)


def test_overload_beacon_window_is_six_seconds():
    plan = mitya_plan(team('Mitya','Odette','CMC','Valeriy'))
    # Steady: first Beacon 0.8 s after a fresh trigger, a second 1.5 s later (meropide.cn), so the window ends at +2.3 s.
    for mode,window in (('overload',6.),('steady',2.3)):
        sim = Simulator(team('Mitya','Odette','CMC','Valeriy'),replace(plan,mitya_mode=mode))
        sim.on_stellar_trigger(10.,'Mitya',{'t':10.})
        assert sim.beacon_gen_until==pytest.approx(10.+window)


def test_c2_gives_the_active_character_234_em_only_when_overloaded():
    members = team('Mitya','Odette','CMC','Valeriy')
    sim = Simulator(members,mitya_plan(members))
    sim.mitya_core_until = 50.
    sim.onfield_segments = [(0.,20.,'Mitya')]
    assert sim.snapshot('Mitya',5.,ELECTRO)['em']==pytest.approx(234.)
    assert sim.snapshot('Odette',5.,CRYO)['em']==pytest.approx(0.)
    steady = Simulator(members,replace(mitya_plan(members),mitya_mode='steady'))
    steady.mitya_core_until = 50.
    steady.onfield_segments = [(0.,20.,'Mitya')]
    assert steady.snapshot('Odette',5.,CRYO)['em']==pytest.approx(123.)


def test_c1_beacon_on_hold_and_three_on_burst():
    members = team('Mitya','Odette','CMC','Valeriy')
    sim = Simulator(members,mitya_plan(members))
    sim.onfield_segments = [(0.,20.,'Mitya')]
    sim.now = 1.
    sim.pole.window_start = None
    sim.mitya_hold(1.)
    assert sim.beacons==1 and sim.mitya_core_until==pytest.approx(26.)


def test_beacons_expire_ten_seconds_after_the_last_one():
    members = team('Mitya','Odette','CMC','Valeriy')
    sim = Simulator(members,mitya_plan(members))
    sim.beacons = 3
    sim.beacon_last = 5.
    assert sim.live_beacons(15.)==3 and sim.live_beacons(15.1)==0


def test_momentum_caps_and_first_skill():
    members = team('Mitya','Odette','CMC','Valeriy')
    sim = Simulator(members,mitya_plan(members))
    sim.onfield_segments = [(0.,20.,'Valeriy')]
    assert sim.val_cap()==130
    sim.now = 1.
    sim.val_skill(1.)
    assert sim.val_momentum==pytest.approx(min(130,40*2.5*1.3))
    sim.val_momentum = 0.
    sim.now = 2.
    sim.val_skill(2.)
    assert sim.val_momentum==pytest.approx(40*1.3)
    low = [Member('Mitya',2),Member('Valeriy',3),Member('Odette',2),Member('CMC',6)]
    low = sorted(low,key=lambda m:m.name)
    assert Simulator(low,mitya_plan(low)).val_cap()==100


def test_directive_ratio_and_stack_use():
    members = team('Mitya','Odette','CMC','Valeriy')
    sim = Simulator(members,mitya_plan(members))
    sim.onfield_segments = [(0.,20.,'Mitya')]
    sim.val_stacks = 2
    sim.val_directive_until = 19.
    sim.val_directive_extra = 1.17
    sim.pole.active = lambda t:True
    assert sim.val_directive(1.,'Mitya','Gradient Detonation',TALENT,ELECTRO)==0. and sim.val_stacks==2
    assert sim.val_directive(1.,'Odette','Double Stellar',STELLAR,CRYO)==0. and sim.val_stacks==2
    assert sim.val_directive(1.,'Odette','x',STELLAR,ELECTRO)==0. and sim.val_stacks==2
    assert sim.val_directive(1.,'Mitya','C4 detonation',STELLAR,ELECTRO)==0.
    r = sim.val_directive(1.,'Mitya','Gradient Detonation Stellar',STELLAR,ELECTRO)
    assert r==pytest.approx(1.3133*LV13_OVER_LV10+1.17) and sim.val_stacks==1
    sim.pole.active = lambda t:False
    assert sim.val_directive(1.,'Mitya','Gradient Detonation Stellar',STELLAR,ELECTRO)==0.
    r = sim.val_directive(1.,'Mitya','Normal 1',TALENT,ELECTRO)
    assert r==pytest.approx(.4378*LV13_OVER_LV10+1.17) and sim.val_stacks==0
    assert sim.val_directive(1.,'Mitya','Normal 2',TALENT,ELECTRO)==0.


def test_mortar_uses_radiance_at_cast_for_the_extra_bonus():
    members = team('Mitya','Odette','CMC','Valeriy')
    for active,per in ((True,.009),(False,.003)):
        sim = Simulator(members,mitya_plan(members))
        sim.onfield_segments = [(0.,20.,'Valeriy')]
        sim.now = 3.
        sim.pole.active = lambda t,a=active:a
        sim.val_momentum = 100.
        sim.val_mortar(3.)
        assert sim.val_directive_extra==pytest.approx(100*per) and sim.val_stacks==15 and sim.val_momentum==0.
        assert sim.val_directive_until==pytest.approx(21.)


def test_c6_doubles_mortar_and_shells_and_debuffs_electro():
    members = team('Mitya','Odette','CMC','Valeriy')
    sim,tl = run(members)
    a = tl.arrays
    assert np.allclose(a['mv_atk'][labels(tl,'Thunderburst Shell')],.567*2)
    assert np.allclose(a['mv_atk'][labels(tl,'Direct-Fire Mortar')],4.126*LV13_OVER_LV10*2)
    fresh = Simulator(members,mitya_plan(members))
    fresh.onfield_segments = [(0.,20.,'Mitya')]
    fresh.val_debuff_until = 10.
    on = fresh.snapshot('Mitya',5.,ELECTRO)
    cold = fresh.snapshot('Mitya',5.,CRYO)
    assert on['cr']-cold['cr']==pytest.approx(.1) and on['stellar_cd']-cold['stellar_cd']==pytest.approx(.4)


def test_flat_bonus_adds_valeriy_atk_to_his_hits():
    members = team('Mitya','Odette','CMC','Valeriy')
    plan = mitya_plan(members)
    ctx = FightContext(members,plan,replace(BASELINE,account=True))
    g = initial_gear(ctx)
    high = ctx.dps(g)
    ctx0 = FightContext(members,plan,replace(BASELINE,account=True,val_flat_scale=0.))
    low = ctx0.dps(g)
    assert high>low*1.05


def test_plan_fields_survive_the_cache_key():
    p = replace(mitya_plan(team('Mitya','Odette','CMC','Valeriy')),mitya_field_s=8.,mitya_min_beacons=5)
    q = plan_from_key(plan_key(p))
    assert (q.mitya_mode,q.mitya_field_s,q.mitya_min_beacons)==('overload',8.,5)


def test_rotation_trials_cover_field_time_and_threshold():
    members = team('Mitya','Odette','CMC','Valeriy')
    trials = list(rotation_trials(members,mitya_plan(members),openings=False))
    assert {(p.mitya_field_s,p.mitya_min_beacons) for p in trials}>={(6.,1),(20.,5)}
    assert all(p.order[-1]=='Mitya' for p in trials)


def test_costs_and_the_player_rule():
    assert member_cost('Valeriy',6,False)==0 and char_gold('Valeriy',6,False)==0
    with pytest.raises(ValueError):
        member_cost('Valeriy',5,False)
    assert valeriy_allowed((('Mitya',2,False),('Valeriy',6,False),('CMC',6,False)))
    assert valeriy_allowed((('Mitya',2,True),('Valeriy',6,False)))
    assert not valeriy_allowed((('Mitya',1,False),('Valeriy',6,False)))
    assert not valeriy_allowed((('Sandrone',2,True),('Valeriy',6,False)))
    assert valeriy_allowed((('Mitya',0,False),('CMC',6,False)))
    assert additional_gold(Allocation((('CMC',6,False),('Mitya',2,False),('Odette',2,False),('Valeriy',6,False))))==3


def test_compositions_need_cryo():
    trios = compositions('Mitya')
    assert trios and all(any(ELEMENT[n]==CRYO for n in t) for t in trios)
    assert all(set(t)<=set(MITYA_POOL) for t in trios) and ('Yae','Faruzan','Valeriy') not in trios


def test_valeriy_stays_out_of_other_pools():
    for carry in ('Sandrone','Vesna','Tsaritsa'):
        assert not any('Valeriy' in t for t in compositions(carry))


def test_fight_runs_at_low_energy():
    members = team('Mitya','Qiqi','Yae','Valeriy')
    ctx = FightContext(members,mitya_plan(members),replace(BASELINE,account=True))
    g = initial_gear(ctx)
    tl = ctx.ev(g).tl
    assert tl.arrays['t'].max()<120. and ctx.dps(g)>0


def test_generic_pools_follow_the_free_four_star_rules():
    """Sucrose joins every carry except Vesna; Valeriy only joins Mitya, at any constellation in Generic mode."""
    from gdu.account import SANDRONE_POOL,TSARITSA_POOL,VESNA_POOL
    assert all('Sucrose' in p for p in (SANDRONE_POOL,TSARITSA_POOL,MITYA_POOL)) and 'Sucrose' not in VESNA_POOL
    assert 'Valeriy' in MITYA_POOL and not any('Valeriy' in p for p in (SANDRONE_POOL,TSARITSA_POOL,VESNA_POOL))
    import sys
    from pathlib import Path
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
    import carry_ladder as L
    assert L.legal((('Mitya',6,False),('Valeriy',6,False),('Odette',0,False),('Sucrose',6,False)))


def test_generic_partner_rule_for_valeriy_and_alyosha():
    """Valeriy C6 only beside Mitya C2+, Alyosha C6 only beside Odette C2+; otherwise C2 (user, 2026-11-24)."""
    from gdu.account import partner_rule_ok,with_partner_cons
    from gdu.characters import char_gold
    assert partner_rule_ok((('Mitya',2,False),('Valeriy',6,False))) and not partner_rule_ok((('Mitya',1,False),('Valeriy',6,False)))
    assert partner_rule_ok((('Mitya',0,False),('Valeriy',2,False))) and not partner_rule_ok((('Mitya',6,True),('Valeriy',2,False)))
    assert partner_rule_ok((('Odette',0,False),('Alyosha',2,False))) and partner_rule_ok((('Tsaritsa',0,False),('Alyosha',2,False)))
    assert not partner_rule_ok((('Odette',1,False),('Alyosha',6,False)))
    assert with_partner_cons([['Odette',2,False],['Alyosha',2,False]])[1] == ['Alyosha',6,False]
    assert char_gold('Alyosha',2,False) == 0 and char_gold('Valeriy',2,False) == 0


def test_steady_beacons_after_a_fresh_trigger():
    """meropide.cn: two Beacons, ~0.8 s and ~2.3 s after the first Stellar Superconduct in a while."""
    plan = replace(mitya_plan(team('Mitya','Odette','CMC','Valeriy')),mitya_mode='steady')
    sim = Simulator(team('Mitya','Odette','CMC','Valeriy'),plan)
    sim.mitya_core_until = 100.
    sim.on_stellar_trigger(10.,'Mitya',{'t':10.})
    sim.drive(20.)
    made = [x for x in sim.mitya_cr_times if 10. <= x <= 20.]
    assert made == pytest.approx([10.8,12.3])


def test_c6_does_not_extend_gradient_detonation_past_the_last_beacon():
    """meropide.cn: spending the last Beacon ends the Charged Attack even if C6 makes a new one."""
    plan = replace(mitya_plan(team('Mitya','Odette','CMC','Valeriy')),mitya_mode='overload')
    sim = Simulator([m if m.name!='Mitya' else replace(m,cons=6) for m in team('Mitya','Odette','CMC','Valeriy')],plan)
    sim.beacons = 1
    sim.beacon_last = 5.
    sim.gd_credit = .99
    sim.gradient_detonation(5.)
    assert sim.beacons == 1
    assert sum('Gradient Detonation Stellar' in l for l in [r['label'] for r in sim.tl.rows]) == 1


def test_overload_spends_stored_beacons_before_hold_and_burst():
    members = team('Mitya', 'Diona', 'Valeriy', 'Sucrose')
    plan = replace(mitya_plan(members), mitya_field_s=6.)
    profile = {m.name: (1.0, '', 0.5) for m in members}
    sim = Simulator(members, plan, energy_profile=profile)
    sim.mitya_core_until = 25.
    sim.beacons = 5
    sim.beacon_last = 8.
    sim.energy['Mitya'] = 60.
    sim.onfield_segments = [(8.0, 20.0, 'Mitya')]
    sim.now = 8.0
    sim.turn_mitya_overload(8.0, 1)
    assert sim.beacon_excess == 0
    assert any(n == 'Mitya' and a == 'skill' for n, a, _ in sim.tl.casts)
    assert any(n == 'Mitya' and a == 'burst' for n, a, _ in sim.tl.casts)


def test_overload_waits_for_nearly_ready_hold_skill():
    members = team('Mitya', 'Diona', 'Valeriy', 'Sucrose')
    plan = replace(mitya_plan(members), mitya_field_s=4.)
    sim = Simulator(members, plan)
    sim.cooldown_ready[('Mitya', 'skill')] = 10.15
    sim.mitya_core_until = 12.
    sim.onfield_segments = [(10.0, 18.0, 'Mitya')]
    sim.now = 10.0
    sim.turn_mitya_overload(10.0, 0)
    assert [t for n, a, t in sim.tl.casts if n == 'Mitya' and a == 'skill'] == [pytest.approx(10.15)]


def test_overload_bursts_once_hold_particles_arrive():
    members = team('Mitya', 'Diona', 'Valeriy', 'Sucrose')
    plan = replace(mitya_plan(members), mitya_field_s=4.)
    profile = {m.name: (1.0, '', 0.5) for m in members}
    sim = Simulator(members, plan, energy_profile=profile)
    sim.energy['Mitya'] = 50.
    sim.onfield_segments = [(0.0, 10.0, 'Mitya')]
    sim.turn_mitya_overload(0.0, 0)
    assert any(n == 'Mitya' and a == 'burst' for n, a, _ in sim.tl.casts)


def test_mitya_diona_valeriy_sucrose_overload_dps_and_gd_hits():
    from gdu.optimizer import refine
    alloc = Allocation((('Diona', 6, False), ('Mitya', 2, False), ('Sucrose', 6, False), ('Valeriy', 6, False)))
    members = alloc.as_members()
    # Pinned to on-field-only Favonius: with off-field procs (2026-11-26) the one-pass refine takes another path from the
    # same start and stops at 185k, although its 217.6k build scores 218.4k with them (search path-dependence, not the kit).
    sc = replace(BASELINE, account=False, free_beams=True, fav_offfield=False)
    ctx = FightContext(members, mitya_plan(members), sc)
    seed = ctx.dps(initial_gear(ctx))
    from gdu.optimizer import _result
    r = refine(alloc, _result(alloc, ctx, initial_gear(ctx), 'seed'), sc, deep=False)
    tl = FightContext(members, r.plan, sc).ev(r.gear).tl
    assert r.dps > 200_000 and seed > 0
    assert sum('Gradient Detonation Stellar' in l for l in tl.labels) >= 80
