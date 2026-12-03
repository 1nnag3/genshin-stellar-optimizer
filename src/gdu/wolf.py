"""Battle-Hardened Glacial Wolf: Glacial Soul (7.3 Stygian, N6), applied to per-hit damage from any team simulator.

From the Alioth.wiki 7.3 Stygian card (user's screenshot, 2026-11-10):
- N6 HP 20,201,855. RES: Anemo 50%; the card shows no other value, so the rest are assumed 10%.
- Wrath of the Wolves: an Anemo Barrier blocks all damage (Favonius and Sacrificial still proc). Breaking the Ancestral
  Wolf Spirit's 24U Cryo shield ends it. Only Pyro Swirl and Electro Swirl damage that shield.
- On the break: all RES -70% for 13 s (Anemo 50% -> -20%, others -> -60%), and the boss loses HP equal to 60% of the
  Pyro and Anemo damage plus 10% of the other damage the barrier blocked, at most 40% Max HP.

Assumed (not published): each Swirl takes swirl_u units off the shield, times 2 for Pyro on a Cryo shield and 1 for
Electro; Wrath happens once, at the start of the fight; the card's "300% HP" alternative way to remove the shield is
ignored. The break time is the main uncertainty, so callers sweep swirl_u.
"""
from __future__ import annotations
from dataclasses import dataclass
import numpy as np

HP = 20_201_855.


@dataclass(frozen=True)
class Wolf:
    hp: float = HP
    shield_u: float = 24.
    swirl_u: float = 1.0  # assumed gauge one Swirl applies to the shield
    pyro_mult: float = 2.0
    electro_mult: float = 1.0
    break_res_s: float = 13.
    conv_pyro_anemo: float = .60
    conv_other: float = .10
    conv_cap: float = .40
    res_normal: dict = None  # element -> RES; default Anemo 50%, others 10%
    res_broken: dict = None


def res_tables(b=Wolf()):
    return (b.res_normal or {'anemo': .50, 'other': .10}), (b.res_broken or {'anemo': -.20, 'other': -.60})


def break_time(swirls, b=Wolf()):
    """swirls: list of (time, 'pyro' | 'electro'). Only Pyro and Electro Swirls damage the shield."""
    left = b.shield_u
    for x, el in sorted(swirls):
        if el == 'pyro':
            left -= b.swirl_u * b.pyro_mult
        elif el == 'electro':
            left -= b.swirl_u * b.electro_mult
        else:
            continue
        if left <= 1e-9:
            return x
    return None


def evaluate(t, d_normal, d_broken, pyro_anemo, swirls, b=Wolf(), limit=120.):
    """t, per-hit damage at the normal and broken RES, a mask of Pyro/Anemo hits, and the Swirl list."""
    t = np.asarray(t)
    br = break_time(swirls, b)
    if br is None or br >= limit:
        return dict(kill=None, share=0., break_s=br, converted=0.)
    pre = t < br
    conv = min(b.conv_cap * b.hp, b.conv_pyro_anemo * d_normal[pre & pyro_anemo].sum() + b.conv_other * d_normal[pre & ~pyro_anemo].sum())
    post = (~pre) & (t < limit)
    dmg = np.where(t < br + b.break_res_s, d_broken, d_normal)
    tt = np.concatenate([[br], t[post]])
    dd = np.concatenate([[conv], dmg[post]])
    o = np.argsort(tt, kind='stable')
    cum = np.cumsum(dd[o])
    hit = np.nonzero(cum >= b.hp)[0]
    return dict(kill=float(tt[o][hit[0]]) if len(hit) else None, share=float(min(1., cum[-1] / b.hp)), break_s=br, converted=float(conv))
