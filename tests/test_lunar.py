import numpy as np
import pytest
from gdu.constants import ELECTRO,HYDRO
from gdu.damage import res_multiplier
from gdu.lunar import Fight,Plan,default_builds,D,F,I,C,S,DIRECT,REACTION,TALENT,LEVEL_MULT,NAMES


@pytest.fixture(scope='module')
def fight():
    return Fight()


def test_flins_field_time_matches_kqm_and_three_short_bursts(fight):
    lengths = [b-a for a,b in fight.w['flins_field'] if b<120]
    assert all(10. <= x <= 11.5 for x in lengths)
    starts = [a for a,_ in fight.w['flins_field']]
    per = [sum(1 for q in fight.w['flins_q'] if s<=q<s+12) for s in starts]
    assert per[0]==2 and all(x==3 for x in per[1:-1])


def test_bursts_alternate_and_respect_cooldowns(fight):
    cq,iq = fight.w['col_q'],fight.w['ineffa_q']
    assert cq and iq and cq[0]<iq[0]
    assert all(b-a>=D['Columbina']['burst_cd'] for a,b in zip(cq,cq[1:]))
    starts = sorted(fight.w['ineffa_e'])
    assert all(b-a>=D['Ineffa']['skill_cd']-1e-9 for a,b in zip(starts,starts[1:]))


def test_direct_lc_matches_hand_calculation(fight):
    b = default_builds()
    st = fight.stats(b)
    base,party,own,elev = fight.lunar_terms(st)
    i = int(np.nonzero(fight.tag=='sq')[0][3])
    x = st['Flins']
    em = x['em'][i]
    emb = 6*em/(em+2000)
    res = fight.res((.10,.10,.10))[i]
    hand = 3*x['atk'][i]*fight.mv[i]*(1+base[i])*(1+emb+party[i]+own['Flins'][i])*(1+min(1,x['cr'][i])*x['cd'][i])*res_multiplier(res)*(1+elev)
    assert fight.damage(b)[i]==pytest.approx(hand)


def test_cloud_strike_weights_highest_half_and_twelfth(fight):
    b = default_builds()
    st = fight.stats(b)
    base,party,own,elev = fight.lunar_terms(st)
    d = fight.damage(b)
    i = int(np.nonzero((fight.kind==REACTION)&fight.contrib[F]&fight.contrib[I]&fight.contrib[C])[0][5])
    res = res_multiplier(fight.res((.10,.10,.10))[i])
    vals = []
    for k,n in enumerate(NAMES[:3]):
        x = st[n]
        em = x['em'][i]
        vals.append(1.8*LEVEL_MULT*(1+base[i])*(1+6*em/(em+2000)+party[i]+np.broadcast_to(own[n],d.shape)[i])*(1+min(1,x['cr'][i])*x['cd'][i])*res*(1+elev))
    v = sorted(vals,reverse=True)
    hand = (v[0]+v[1]/2+v[2]/12)*fight.extra[i]
    assert d[i]==pytest.approx(hand)
    assert not fight.contrib[S].any()


def test_shreds_apply_to_electro_and_hydro_only(fight):
    r = fight.res((-.10,.70,.10))
    el = fight.element
    full = (fight.m['vv'])&(fight.m['flins_shred'])&(el==ELECTRO)
    assert np.allclose(r[full],-.10-.40-.25)
    hv = fight.m['vv']&(el==HYDRO)
    assert np.allclose(r[hv],.30)
    other = ~np.isin(el,[ELECTRO,HYDRO])
    assert np.allclose(r[other],.10)


def test_no_direct_ineffa_a1_before_thunderclouds(fight):
    a1 = fight.t[fight.tag=='ineffa_a1']
    assert a1.min()>=fight.lc_start


def test_damage_is_mostly_lunar():
    f = Fight()
    d = f.damage(default_builds())
    lunar = d[np.isin(f.kind,[DIRECT,REACTION])].sum()
    assert lunar/d.sum()>.85


def test_sacrificial_jade_needs_5s_off_field_and_raises_hp():
    f = Fight()
    j = f.m['jade']
    first_out = min(a for a,o in sorted(f.w['active']) if o!=C and a>min(x for x,oo in f.w['active'] if oo==C))
    assert f.t[j].min()>first_out+5.-1e-9 and j[f.t>10].all()
    amber = Fight(columbina_weapon='Prototype Amber')
    b = default_builds()
    hj = f.stats(b)['Columbina']['hp']
    ha = amber.stats(b)['Columbina']['hp']
    k = np.argmax(f.t>10)
    assert hj[k]-ha[k]==pytest.approx(D['Columbina']['base']['hp']*(.64-.413))


def test_set_overrides_track_the_wearers_and_their_triggers():
    builds = default_builds()
    no_intent = Fight(sets={'Flins': 'SMS', 'Ineffa': '', 'Columbina': 'NO'})
    switched = Fight(sets={'Flins': 'SMS', 'Ineffa': 'NotSU', 'Columbina': 'NO'})
    assert switched.intent['Ineffa'].any()
    assert not switched.m['devotion'][switched.t < switched.t[switched.owner == F][0]].any()
    assert switched.m['noblesse'].any()
    delta = switched.stats(builds)['Ineffa']['cr'] - no_intent.stats(builds)['Ineffa']['cr']
    assert delta == pytest.approx(D['artifacts']['NotSU']['cr4_ascendant'] * switched.intent['Ineffa'])
