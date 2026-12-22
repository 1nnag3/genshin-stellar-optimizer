"""Battle-Hardened Glacial Wolf: Glacial Soul (7.3 Stygian, N6), applied to per-hit damage from any team simulator.

From the Alioth.wiki 7.3 Stygian card (user's screenshot, 2026-11-10):
- N6 HP 20,201,855. RES: Anemo 50%; the card shows no other value, so the rest are assumed 10%.
- Wrath of the Wolves: an Anemo Barrier blocks all damage (Favonius and Sacrificial still proc). Breaking the Ancestral
  Wolf Spirit's 24U Cryo shield ends it. Only Pyro Swirl and Electro Swirl damage that shield.
- On the break: all RES -70% (Anemo 50% -> -20%, others -> -60%), and the boss loses HP equal to 60% of the Pyro and
  Anemo damage plus 10% of the other damage the barrier blocked, at most 40% Max HP.

From stygian.moe (Glacial Wolf guide, last updated 2026-06-13, and its boss page; read 2026-12-20):
- The 24U Cryo shield goes up about 5 s into the fight, so Swirls before shield_start_s do not count.
- The weakened state lasts 12 s (break_res_s; the card said 13 s). Broken RES -60%, Anemo -20%, as above.
- Pyro Swirls break the shield twice as fast as Electro Swirls (pyro_mult 2, electro_mult 1).
- Electro-Swirl teams like Flins should expect the break to take roughly 40 s in total.
- No per-Swirl number is published; a weakened Pyro or Electro aura breaks less of the shield.

Calibrated (confidence: low, one guide's rough figure): swirl_u, the shield units one Electro Swirl removes, is set so
the Flins team (gdu.lunar Fight, Sucrose's Electro Swirls) breaks the shield on its 9th Swirl after the shield goes up,
at 36.2 s, the Swirl nearest the guide's ~40 s (the next one is at 48.2 s). Every Swirl counts the same, whatever the
aura strength.

Assumed or not modelled: Wrath happens once, at the start of the fight; the card's "300% HP" alternative way to
remove the shield is ignored; stygian.moe gives the boss 110% RES (Anemo 150%) for the first ~5 s, which the model
does not apply (that damage is counted as blocked and converted like the rest of the pre-break damage).
"""
from __future__ import annotations
from dataclasses import dataclass
import numpy as np

HP = 20_201_855.


@dataclass(frozen=True)
class Wolf:
    hp: float = HP
    shield_u: float = 24.
    swirl_u: float = 8 / 3  # shield units one Electro Swirl removes; calibrated to the guide's ~40 s (see above)
    pyro_mult: float = 2.0
    electro_mult: float = 1.0
    break_res_s: float = 12.  # stygian.moe
    shield_start_s: float = 5.  # the shield goes up about 5 s in (stygian.moe)
    conv_pyro_anemo: float = .60
    conv_other: float = .10
    conv_cap: float = .40
    res_normal: dict = None  # element -> RES; default Anemo 50%, others 10%
    res_broken: dict = None


def res_tables(b=Wolf()):
    return (b.res_normal or {'anemo': .50, 'other': .10}), (b.res_broken or {'anemo': -.20, 'other': -.60})


def break_time(swirls, b=Wolf()):
    """swirls: list of (time, 'pyro' | 'electro'). Only Pyro and Electro Swirls after the shield is up damage it."""
    left = b.shield_u
    for x, el in sorted(swirls):
        if x < b.shield_start_s:
            continue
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
