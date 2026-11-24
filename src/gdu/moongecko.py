"""The third 7.2 Dire boss, Radiant Moongecko (N6), applied to a Stellar-engine team timeline.

Verified (Fandom Radiant Moongecko page; 7.2 leyline text from the player's screenshot):
- 20,950,087 HP. RES 10% except Geo (70% while the party is cocooned). Failing the anchor raises all RES to 70%.
- At battle start it raises a 9-segment ward on its Moonstone Anchor. Only Geo Crystallize or poise damage breaks it:
  2,571 poise from Blunt attacks, or 18,000 from other melee. On Dire it must break within 35s.
- Breaking segments 3 and 6 costs the boss 6% Max HP each; the full break costs 18%, stuns it for ~7s, and deals
  70% of the Geo and 10% of the other damage the anchor recorded (capped at 40% Max HP).
- 4s after the stun, every party member is cocooned: -15% HP, -50% DMG dealt, -40% healing received, -100% CRIT Rate.
  A member healed to full is freed and gains +50% DMG and +15% CRIT Rate for 15s.
- The ward returns 55s after it breaks, which also clears any cocoons.

Assumed: how long the team takes to break the ward (swept), healing timing (see heal_plan), and whether the
cocoon's DMG change acts like an ordinary DMG% bonus (which Stellar damage ignores) or scales every hit.
"""
from __future__ import annotations
from dataclasses import dataclass
import numpy as np

HP = 20_950_087.
STUN_S = 7.
COCOON_AFTER_STUN_S = 4.
WARD_RETURNS_S = 55.
FREED_S = 15.


@dataclass(frozen=True)
class Case:
    ward_s: float = 15.  # seconds of Sandrone's Normal Attacks to break the anchor (poise is unpublished)
    dmg_reading: str = 'dmg_pct'  # 'dmg_pct': +/-50% acts like a DMG% bonus (talent hits only); 'all': scales every hit
    heal: dict = None  # name -> seconds after the cocoon until that member is at full HP (None = never)
    off_field: dict = None  # name -> (start, end) offsets after the cocoon when that member deals no damage (swap-ins)
    limit: float = 120.


def windows(case, t_cocoon):
    """Cocoon and freed windows per member, as absolute time ranges."""
    out = {}
    for n, h in (case .heal or {}).items():
        if h is None:
            out[n] = dict(cocoon=(t_cocoon, t_cocoon + WARD_RETURNS_S), freed=None)
        else:
            out[n] = dict(cocoon=(t_cocoon, t_cocoon + h), freed=(t_cocoon + h, t_cocoon + h + FREED_S))
    return out


def evaluate(ev, gear, case):
    """Kill time and HP share for a TeamEval on the Moongecko. The team's normal rotation is used from t=0;
    during ward phases its damage only counts 10% (Sandrone is breaking the anchor, so hers counts 0)."""
    a = ev.tl.arrays
    t = a['t']
    names = list(ev.tl.names)
    s_idx = names.index('Sandrone') if 'Sandrone' in names else None
    breaks = [case .ward_s]
    t_coc = case .ward_s + STUN_S + COCOON_AFTER_STUN_S
    second = case .ward_s + WARD_RETURNS_S
    win = windows(case, t_coc)
    orig = ev.stat_arrays
    def patched(g):
        stats, base = orig(g)
        for n, w in win.items():
            if n not in stats:
                continue
            x = stats[n]
            c0, c1 = w['cocoon']
            cm = (t >= c0) & (t < min(c1, second))
            x['cr'] = x['cr'] - 1.0 * cm
            if case .dmg_reading == 'dmg_pct':
                x['common'] = x['common'] - .5 * cm
            if w['freed']:
                f0, f1 = w['freed']
                fm = (t >= f0) & (t < min(f1, second))
                x['cr'] = x['cr'] + .15 * fm
                if case .dmg_reading == 'dmg_pct':
                    x['common'] = x['common'] + .5 * fm
        return stats, base
    try:
        ev.stat_arrays = patched
        per = ev.character_damage(gear)
    finally:
        ev.stat_arrays = orig
    if case .dmg_reading == 'all':
        for k, n in enumerate(names):
            w = win.get(n)
            if not w:
                continue
            c0, c1 = w['cocoon']
            per[k, (t >= c0) & (t < min(c1, second))] *= .5
            if w['freed']:
                f0, f1 = w['freed']
                per[k, (t >= f0) & (t < min(f1, second))] *= 1.5
    for n, (o0, o1) in (case .off_field or {}).items():
        if n in names:
            per[names.index(n), (t >= t_coc + o0) & (t < t_coc + o1)] = 0.
    return account(t, per, names, case, zero=('Sandrone',))


def account(t, per, names, case, geo=None, zero=()):
    """Boss HP over time from per-owner, per-hit damage. During ward phases damage goes to the anchor: 70% of Geo
    and 10% of the rest is dealt at the break (capped at 40% Max HP). Members in `zero` count nothing then
    (they are busy breaking the anchor with Normal Attacks)."""
    per = per.copy()
    second = case .ward_s + WARD_RETURNS_S
    geo = np.zeros(len(t), bool) if geo is None else geo
    phases = [(0., case .ward_s), (second, second + case .ward_s)]
    events = []
    for p0, p1 in phases:
        m = (t >= p0) & (t < p1)
        rec = per[:, m].copy()
        for z in zero:
            if z in names:
                rec[names.index(z)] = 0.
        g = geo[m]
        conv = min(.40 * HP, .70 * rec[:, g].sum() + .10 * rec[:, ~g].sum())
        per[:, m] = 0.
        if p1 <= case .limit:
            events += [(p0 + (p1 - p0) / 3, .06 * HP), (p0 + 2 * (p1 - p0) / 3, .06 * HP), (p1, .18 * HP + conv)]
    flat = per.sum(axis=0)
    tt = np.concatenate([t, [e[0] for e in events]])
    dd = np.concatenate([flat, [e[1] for e in events]])
    o = np.argsort(tt, kind='stable')
    cum = np.cumsum(dd[o])
    hit = np.nonzero(cum >= HP)[0]
    kill = float(tt[o][hit[0]]) if len(hit) else None
    return dict(kill=kill, share=float(cum[-1] / HP), mechanics=float(sum(e[1] for e in events)),
                by={n: float(per[k].sum()) for k, n in enumerate(names)})
