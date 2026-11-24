import pytest
from dataclasses import replace
from gdu.hydro import Team,Assume,B,D,all_teams,WARD_PER_UNIT
from gdu.damage import res_multiplier


def test_twenty_support_trios():
    assert len(all_teams())==20 and all(len(t)==3 for t in all_teams())


def test_rotation_has_four_charged_attacks_and_respects_furina_cd():
    t = Team(('Furina','Kazuha','Xilonen'))
    j = [h.t for h in t.hits if h.tag=='judgment']
    es = sorted(h.t for h in t.hits if h.tag=='furina_e')
    assert all(b-a>=D['Furina']['skill_cd']-.31 for a,b in zip(es,es[1:]))
    es = es[:-1] if es[-1]>100 else es
    full = [(a,b) for a,b in zip(es,es[1:])]
    per = [sum(1 for x in j if a<=x<b)/6 for a,b in full]
    assert all(x==4 for x in per)
    assert all(20.<=b-a<=27. for a,b in full[1:])


def test_first_rotation_has_no_bursts_from_zero_energy():
    t = Team(('Furina','Escoffier','Citlali'))
    first = min(h.t for h in t.hits if h.tag=='furina_e')
    second = sorted(h.t for h in t.hits if h.tag=='furina_e')[1]
    assert not any(h.group=='burst' and h.t<second-1 for h in t.hits)


def test_horn_break_follows_ward_arithmetic():
    """With no crabs, the first break is when 2 x applied Hydro units (plus 0.5 x Cryo/Geo) reach 64."""
    t = Team(('Furina','Kazuha','Xilonen'),Assume(crab_hit_share=0.))
    r = t.fight()
    first = r['breaks'][0]
    w = 0.
    for h in t.hits:
        if h.t>first:
            break
        w += h.gauge*WARD_PER_UNIT.get(h.element,0.)
    assert w>=B['horn_ward_units']-1e-9
    w_before = w-max(h.gauge*WARD_PER_UNIT.get(h.element,0.) for h in t.hits if h.t==first)
    assert w_before<B['horn_ward_units']


def test_crab_slams_are_capped_and_break_horns_sooner():
    no = Team(('Furina','Kazuha','Xilonen'),Assume(crab_hit_share=0.)).fight()
    yes = Team(('Furina','Kazuha','Xilonen'),Assume(crab_hit_share=1.)).fight()
    assert yes['breaks'][0]<no['breaks'][0] and no['slams']==0
    tm = Team(('Furina','Kazuha','Xilonen'))
    tm.fight()
    assert max(d for _,d,o,tag,_ in tm.events if tag=='slam')<=B['crabs']['slam_cap_max_hp']*B['hp']+1e-6


def test_horn_res_and_vaporize_only_while_horns_stand():
    tm = Team(('Furina','Kazuha','Vody'))
    tm.fight()  # no Scroll holder, whose Hydro bonus depends on the horns
    sup = {n:tm.support_stat(n) for n in tm.sup}
    h = next(x for x in tm.hits if x.tag=='judgment' and x.gauge>0 and x.t>30)
    on,_,_ = tm._hit_damage(h,h.t,True,tm.has_healer(),sup)
    off,_,_ = tm._hit_damage(h,h.t,False,tm.has_healer(),sup)
    sh = tm.shred('hydro',h.t,True,True)
    assert on/off==pytest.approx(res_multiplier(.10+1.50-sh)/res_multiplier(.10-sh))


def test_escoffier_shred_needs_four_hydro_or_cryo():
    four = Team(('Furina','Escoffier','Citlali'))
    three = Team(('Furina','Escoffier','Kazuha'))
    assert four.hydro_cryo_count()==4 and three.hydro_cryo_count()==3
    t = 40.
    assert four.shred('hydro',t,True,True)-.40 >= .55-1e-9 or four.shred('hydro',t,True,True)>=.55
