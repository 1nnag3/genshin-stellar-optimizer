"""Stygian Onslaught boss mechanics, applied on top of a simulated team timeline.

RELEASED 7.2 RULES (WAVEBINDER_N6_72, rules='released'), from Alioth.wiki's Stygian page (datamined, retrieved
2026-11-11), with timings matching Insider Gaming's guide (first shield ~10 s, ~30 s for Stellar teams):
- First drink 10 s into combat. A full gulp fills Courage to 100%, or to 90% if the boss is under a Stellar
  reaction (here: inside a Polestar Field or Stellar Swirl radiance when it drinks); then it drinks again 24 s later.
  Drinks alternate full gulps and small sips; a sip adds 31.5%. It drinks again 10 s after Valiant ends.
- Electro hits lower Courage: 0.1% per hit without element application, 0.25% per unit applied, 1% per Electro
  Stellar-Conduct DMG hit.
- Valiant lasts 40 s and blocks all damage. Electro RES 10%, every other RES +60%. Each Electro hit cuts the
  remaining time: 0.32 s without application, 0.8 s per unit applied, 3.2 s per Electro Stellar-Conduct DMG hit.
- On exit: backlash of 150% of the blocked Stellar reaction DMG + 60% of the rest, capped at 15% of Max HP.
Not modelled: Electro stagger (750 points outside Valiant, 375 inside), which interrupts and resets the drink CD.

The rest of this docstring describes the ORIGINAL ASSUMED model (WAVEBINDER_N6, rules='assumed'), kept for the earlier
studies.

Only the first 7.2 Dire boss is modelled: Wavebinder: Raging Devour (浪涛锚定者·狂飙突噬), 33,517,377 HP at N6.

Verified from the 7.2 leyline text and the Gachabase Wavebinder tutorial:
- Normal RES: Electro -10%, Hydro 70%, everything else 10%.
- It drinks at 9s and then every 16s, for 2s. A drink adds 95% Courage if the boss is in a Stellar Glimmer
  field and has no Cryo aura, and 100% otherwise.
- Outside a drink, Electro Stellar reaction damage lowers Courage.
- At full Courage it enters Valiant: Raid. Courage drains continuously, it gains a barrier, and RES becomes
  Electro 10%, Hydro 130%, everything else 70%. Electro Stellar reaction damage drains Courage faster.
- When Valiant ends, it takes backlash equal to 150% of the Stellar reaction damage and 60% of the other damage
  the barrier took, and RES returns to normal. Then it resumes drinking.

Not published anywhere I could reach, so these are assumptions with named fields:
- valiant_s: how long Valiant lasts with no Electro (the drain rate).
- courage_per_electro_stellar / valiant_s_per_electro_stellar: how much one Electro Stellar hit removes.
- after_exit: when the next drink comes after Valiant ends.
- The barrier absorbs all damage while Valiant lasts, with no cap, and the backlash is not reduced by RES again.
"""
from dataclasses import dataclass, replace
import numpy as np
from .constants import ELECTRO, HYDRO, STELLAR, SWIRL_REACTION, VORTEX


@dataclass(frozen=True)
class Boss:
    name: str
    hp: float
    res_normal: tuple  # (electro, hydro, other)
    res_valiant: tuple
    first_drink: float = 9.
    drink_every: float = 16.
    drink_s: float = 2.
    gain_radiance: float = .95
    gain_other: float = 1.
    stellar_backlash: float = 1.5
    other_backlash: float = .6
    # Assumptions, see the module docstring.
    valiant_s: float = 10.
    courage_per_electro_stellar: float = .05
    valiant_s_per_electro_stellar: float = .5
    after_exit: str = 'schedule'  # 'schedule': next slot on the 9+16k clock. 'immediate': drinks at once. 'reset': 16s later.
    time_limit: float = 120.
    # Released 7.2 rules (rules='released'); see the module docstring.
    rules: str = 'assumed'
    backlash_cap: float = 0.  # share of Max HP; 0 = uncapped
    gulp_stellar: float = .90
    sip: float = .315
    redrink_s: float = 24.
    after_valiant_s: float = 10.
    courage_plain: float = .001
    courage_unit: float = .0025
    courage_sc: float = .01
    cut_plain: float = .32
    cut_unit: float = .8
    cut_sc: float = 3.2
    drink_anim_s: float = 0.  # Valiant starts this long after a filling drink begins (0 = at once)


WAVEBINDER_N6 = Boss('Wavebinder: Raging Devour (N6)', 33_517_377., (-.10, .70, .10), (.10, 1.30, .70))
WAVEBINDER_N6_72 = Boss('Wavebinder: Stormfang (N6, released 7.2)', 33_517_380., (-.10, .70, .10), (.10, 1.30, .70),
                      first_drink=10., valiant_s=40., rules='released', backlash_cap=.15)
BOSSES = {'wavebinder_n6': WAVEBINDER_N6, 'wavebinder_n6_72': WAVEBINDER_N6_72}


def register(key, boss):
    BOSSES[key] = boss
    return key


def res_array(element, res):
    e, h, o = res
    return np.where(element == ELECTRO, e, np.where(element == HYDRO, h, o))


def valiant_windows(t, electro_stellar, radiance, cryo, boss, fight_end=120.):
    """Returns the Valiant windows [(start,end)], with end=None if Valiant is still running at fight_end.

    t, electro_stellar, radiance and cryo are per-hit arrays sorted by time. Radiance and Cryo aura at a drink are
    read from the last hit at or before the drink ends.
    """
    es = t[electro_stellar.astype(bool)]
    windows = []
    courage = 0.
    now = 0.
    drink = boss.first_drink
    def state_at(x):
        i = np.searchsorted(t, x, side='right') - 1
        return (bool(radiance[i]), bool(cryo[i])) if i >= 0 else (False, False)
    while drink < fight_end:
        end = drink + boss.drink_s
        # Electro Stellar hits between drinks lower Courage.
        hits = np.count_nonzero((es >= now) & (es < drink))
        courage = max(0., courage - hits * boss.courage_per_electro_stellar)
        if end >= fight_end:
            break
        rad, cry = state_at(end)
        courage = min(1., courage + (boss.gain_radiance if rad and not cry else boss.gain_other))
        now = end
        if courage >= 1. - 1e-9:
            # Valiant: base drain plus a cut per Electro Stellar hit, stepped through those hits.
            start = end
            left = boss.valiant_s
            cur = start
            stop = None
            for h in es[(es >= start) & (es < fight_end)]:
                if cur + left <= h:
                    break
                left -= (h - cur) + boss.valiant_s_per_electro_stellar
                cur = h
                if left <= 0:
                    stop = h
                    break
            if stop is None:
                stop = cur + max(0., left)
            if stop >= fight_end:
                windows.append((start, None))
                return windows
            windows.append((start, stop))
            courage = 0.
            now = stop
            if boss.after_exit == 'immediate':
                drink = stop
            elif boss.after_exit == 'reset':
                drink = stop + boss.drink_every
            else:
                while drink < stop:
                    drink += boss.drink_every
            continue
        drink += boss.drink_every
    return windows


def electro_effects(electro, applied, electro_sc, boss):
    """Per-hit Valiant seconds cut and Courage drained by Electro hits, under the released rules."""
    electro = electro.astype(bool)
    sc = electro_sc.astype(bool) & electro
    app = np.where(electro & ~sc, applied, 0.)
    plain = electro & ~sc & (app <= 0)
    cut = sc * boss.cut_sc + app * boss.cut_unit + plain * boss.cut_plain
    drain = sc * boss.courage_sc + app * boss.courage_unit + plain * boss.courage_plain
    return cut, drain


def valiant_windows_released(t, cut, drain, radiance, boss, fight_end=120.):
    """Valiant windows [(start,end)] under the released 7.2 rules; end=None if still running at fight_end."""
    windows = []
    courage = 0.
    last = 0.
    d = boss.first_drink
    gulp = True
    def rad_at(x):
        i = np.searchsorted(t, x, side='right') - 1
        return bool(radiance[i]) if i >= 0 else False
    while d < fight_end:
        m = (t >= last) & (t < d)
        courage = max(0., courage - float(drain[m].sum()))
        if gulp:
            courage = max(courage, boss.gulp_stellar if rad_at(d) else 1.)
        else:
            courage = min(1., courage + boss.sip)
        if courage >= 1. - 1e-9:
            v0 = d + boss.drink_anim_s
            if v0 >= fight_end:
                return windows
            left = boss.valiant_s
            cur = v0
            stop = None
            idx = np.nonzero((t >= v0) & (t < fight_end) & (cut > 0))[0]
            for i in idx:
                if cur + left <= t[i]:
                    break
                left -= (t[i] - cur) + cut[i]
                cur = t[i]
                if left <= 0:
                    stop = t[i]
                    break
            if stop is None:
                stop = cur + max(0., left)
            if stop >= fight_end:
                windows.append((v0, None))
                return windows
            windows.append((v0, stop))
            courage = 0.
            last = stop
            d = stop + boss.after_valiant_s
            gulp = True
            continue
        last = d
        d += boss.redrink_s
        gulp = not gulp
    return windows


def outcome(t, d_normal, d_valiant, stellar, electro_stellar, radiance, cryo, boss, fight_end=120., cut=None, drain=None,
            *, windows=None):
    """Applies the boss to per-hit damage. Returns damage to HP, kill time and the windows.
    Under the released rules, cut and drain (from electro_effects) are required."""
    if windows is None:
        if boss.rules == 'released':
            windows = valiant_windows_released(t, cut, drain, radiance, boss, fight_end)
        else:
            windows = valiant_windows(t, electro_stellar, radiance, cryo, boss, fight_end)
    inside = np.zeros(len(t), dtype=bool)
    events_t = []
    events_d = []
    for s, e in windows:
        m = (t >= s) & (t < (e if e is not None else fight_end + 1))
        inside |= m
        if e is not None:
            back = boss.stellar_backlash * d_valiant[m & stellar].sum() + boss.other_backlash * d_valiant[m & ~stellar].sum()
            if boss.backlash_cap > 0:
                back = min(back, boss.backlash_cap * boss.hp)
            events_t.append(e)
            events_d.append(back)
    tt = np.concatenate([t[~inside], np.array(events_t)])
    dd = np.concatenate([d_normal[~inside], np.array(events_d)])
    order = np.argsort(tt, kind='stable')
    tt = tt[order]
    cum = np.cumsum(dd[order])
    hit = np.nonzero(cum >= boss.hp)[0]
    kill = float(tt[hit[0]]) if len(hit) else None
    return dict(damage=float(cum[-1]) if len(cum) else 0., kill=kill, windows=list(windows),
                valiant_s=sum((e if e is not None else fight_end) - s for s, e in windows),
                backlash=float(sum(events_d)), normal_only=float(d_normal.sum()))


def evaluate(ev, gear, boss=None, *, limit=None):
    """Scores a TeamEval against a boss, optionally stopping before the scenario ends."""
    boss = boss or BOSSES[ev.scenario.boss]
    a = ev.tl.arrays
    el = a['element']
    s0 = ev.scenario
    normal_res, valiant_res = res_array(el, boss.res_normal), res_array(el, boss.res_valiant)
    if hasattr(ev, 'damage_at_resistances'):
        dn, dv = ev.damage_at_resistances(gear, normal_res, valiant_res)
    else:
        try:
            ev.scenario = replace(s0, enemy_res=normal_res)
            dn = ev.damage(gear)
            ev.scenario = replace(s0, enemy_res=valiant_res)
            dv = ev.damage(gear)
        finally:
            ev.scenario = s0
    fight_end = s0.fight_seconds if limit is None else min(s0.fight_seconds, limit)
    t = a['t']
    hits = slice(None) if limit is None else slice(np.searchsorted(t, fight_end))
    el = el[hits]
    kind = a['kind'][hits]
    stellar = np.isin(kind, [STELLAR, SWIRL_REACTION, VORTEX])
    rad = a['in_field'][hits]
    electro_stellar = stellar & (el == ELECTRO)
    cryo = a['cryo_aura'][hits]
    # Valiant timing depends on the hit list, not on the damage scored for that list.
    cache = getattr(ev.tl, 'boss_windows', None)
    key = (boss, fight_end, hits.stop)
    windows = cache.get(key) if cache is not None else None
    if windows is None:
        if boss.rules == 'released':
            applied = a['applied'][hits] if 'applied' in a else np.zeros(len(el))
            cut, drain = electro_effects(el == ELECTRO, applied, kind == STELLAR, boss)
            radiance = (rad > 0) | (a['swirl_radiance'][hits] > 0)
            windows = valiant_windows_released(t[hits], cut, drain, radiance, boss, fight_end)
        else:
            windows = valiant_windows(t[hits], electro_stellar, rad, cryo, boss, fight_end)
        if cache is not None:
            if len(cache) >= 8:
                cache.pop(next(iter(cache)))
            cache[key] = tuple(windows)
    return outcome(t[hits], dn[hits], dv[hits], stellar, electro_stellar, rad, cryo, boss, fight_end, windows=windows)


def score(result, boss, limit=120.):
    """Search objective, as DPS. A kill scores HP over its time, so faster is better. No kill scores damage over the limit."""
    return boss.hp / result['kill'] if result['kill'] is not None else result['damage'] / limit
