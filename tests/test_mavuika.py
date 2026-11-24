import numpy as np
from gdu.mavuika import Fight,Plan,M


def test_burst_every_18s_and_crucible_bonus_only_inside():
    f = Fight()
    q = f.win['mav_q']
    gaps = [b-a for a,b in zip(q,q[1:])]
    assert all(g>=M['q_cd']-1e-6 for g in gaps) and all(abs(g-M['q_cd'])<1e-6 for g in gaps[1:])
    na = [h for h in f.hits if h.tag=='mav_na']
    base = set(round(x,4) for x in M['bike_na'])
    boosted = [h for h in na if round(h.mv,4) not in base]
    plain = [h for h in na if round(h.mv,4) in base]
    near = lambda h:any(s<=h.t<=s+M['crucible_s']+.5 for s in q)
    assert boosted and plain and all(near(h) for h in boosted)
    assert not any(s+.5<=h.t<=s+M['crucible_s'] for h in plain for s in q)


def test_cocoon_lowers_then_freed_raises_mavuika_damage():
    f = Fight()
    t = f.times()
    base = f.damage()[0]
    coc = f.damage({'Mavuika':(40.,45.,45.,60.)})[0]
    a = (t>=40)&(t<45)
    b = (t>=45)&(t<60)
    assert coc[a].sum()<.5*base[a].sum() and coc[b].sum()>base[b].sum()


def test_melt_share_scales_mavuika_only():
    lo = Fight(Plan(melt_share=0.)).damage()
    hi = Fight(Plan(melt_share=.3)).damage()
    assert hi[0].sum()>lo[0].sum() and np.allclose(hi[1:],lo[1:])
