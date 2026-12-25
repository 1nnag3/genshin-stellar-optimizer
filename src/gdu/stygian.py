"""Stellar-era Stygian Onslaught Dire bosses, applied on top of a simulated team timeline.

Each boss turns a team's per-hit damage into a kill time (or the damage done by 120 s). Damage is recomputed under each
resistance state the boss can be in, then a small state machine decides which state each hit lands in.

Sources (retrieved 2026-11-09): stygian.moe boss pages (RES tables, shields, stuns, backlash), the Fandom 7.0 cycle page
(Chimeric Winged Lion text), the user's Dire HP list, and meropide.cn boss research (2026-11-24: Domovoy stacks, Lion
ward RES, Guardian shield cycle). Wavebinder uses gdu/bosses.py. Numbers no source gives are
fields named in each dataclass and marked "assumed". The other bosses from 5.7 to 7.2 come from stygian_older.py.
"""
from __future__ import annotations
from dataclasses import dataclass, replace
from functools import partial
import numpy as np
from .bosses import WAVEBINDER_N6_72
from .constants import ANEMO, ATTACK_TYPE, CRYO, ELECTRO, ELEMENT_NAMES, GEO, HYDRO, ORDINARY_SWIRL, PYRO, STELLAR, SWIRL_REACTION, VORTEX
from .data import character
from .stygian_74 import (
    AncientTree, Chizhang, Devourer, UndyingDerivative,
    ancient_tree_outcome, chizhang_outcome, derivative_outcome, devourer_outcome, glacial_wolf_outcome,
)
from .stygian_older import older_bosses, score_older
from .wolf import Wolf


def damage_under(ev, gear, res):
    """Per-hit damage with RES set per element. res maps an element constant (or 'other') to a RES value."""
    el = ev.tl.arrays['element']
    arr = np.full(len(el), res.get('other', .1), dtype=float)
    for e, v in res.items():
        if e != 'other':
            arr[el == e] = v
    s0 = ev.scenario
    try:
        ev.scenario = replace(s0, enemy_res=arr)
        return ev.damage(gear)
    finally:
        ev.scenario = s0


def _stellar(a):
    return np.isin(a['kind'], [STELLAR, SWIRL_REACTION, VORTEX])


def _kill(times, damage, hp):
    order = np.argsort(times, kind='stable')
    cum = np.cumsum(np.asarray(damage)[order])
    hit = np.nonzero(cum >= hp)[0]
    return (float(np.asarray(times)[order][hit[0]]) if len(hit) else None), float(cum[-1]) if len(cum) else 0.


# ---- Pioneer Secret Source Control Array: Will of the Hive (6.7) ------------------------------------------------------
@dataclass(frozen=True)
class Pioneer:
    name: str = 'Pioneer Secret Source Control Array'
    hp: float = 16_743_001.
    shield_frac: float = 1.0  # Force Shield = 100% Max HP
    charge_s: float = 45.  # it charges for 45 s while shielded
    drones: int = 4
    drone_frac: float = .125
    proc_frac: float = .04  # each Superconduct / Stellar-Conduct proc removes 4% of the shield
    conduct_shield_mult: float = 2.5  # Superconduct / Stellar-Conduct DMG deals 150% more to the shield
    backlash_cap: float = .40  # break backlash = damage taken while shielded, up to 40% Max HP
    stun_s: float = 13.
    rearm_s: float = 30.  # shield returns 25-35 s after the break; midpoint (assumed)
    drones_need_conduct: bool = True  # assumed: each of the first 4 Stellar-Conduct procs also destroys a drone


def pioneer(ev, gear, b=Pioneer(), limit=120.):
    a = ev.tl.arrays
    t = a['t']
    d_sh = damage_under(ev, gear, {CRYO: .10, ELECTRO: .10, 'other': 1.35})
    d_st = damage_under(ev, gear, {'other': -.40})
    d_no = damage_under(ev, gear, {'other': .10})
    conduct = (a['kind'] == STELLAR) & np.isin(a['element'], [CRYO, ELECTRO]) & (a['in_field'] == 1) & (a['reaction'] == 0)
    # Only Superconduct / Stellar-Conduct procs crack the shield, so Stellar Swirl triggers don't count.
    procs = np.sort(np.asarray(getattr(ev.tl, 'conduct_triggers', []), dtype=float))
    events = sorted([(x, 'hit', i) for i, x in enumerate(t)] + [(x, 'proc', -1) for x in procs])
    hp = b.hp
    phase = 'shield'
    start = 0.
    shield = b.shield_frac * b.hp
    taken = 0.
    drones = b.drones
    phase_end = b.charge_s
    kill = None
    dealt = 0.
    stun_end = -1
    rearm = -1
    for x, kind, i in events:
        if x >= limit:
            break
        if phase == 'down' and x >= rearm:
            phase = 'shield'
            start = rearm
            shield = b.shield_frac * b.hp
            taken = 0.
            drones = b.drones
            phase_end = rearm + b.charge_s
        if phase == 'shield':
            if x >= phase_end:  # charge finished without a break: damage taken is wasted and a new charge starts (assumed)
                start = phase_end
                shield = b.shield_frac * b.hp
                taken = 0.
                drones = b.drones
                phase_end = start + b.charge_s
            if kind == 'proc':
                shield -= b.proc_frac * b.hp
                if drones > 0 and b.drones_need_conduct:
                    drones -= 1
                    shield -= b.drone_frac * b.hp
            else:
                v = d_sh[i] * (b.conduct_shield_mult if conduct[i] else 1.)
                shield -= v
                taken += d_sh[i]
            if shield <= 0:
                back = min(b.backlash_cap * b.hp, taken)
                hp -= back
                dealt += back
                phase = 'down'
                stun_end = x + b.stun_s
                rearm = x + b.rearm_s
                if hp <= 0:
                    kill = x
                    break
            continue
        if kind == 'hit':
            v = d_st[i] if x < stun_end else d_no[i]
            hp -= v
            dealt += v
            if hp <= 0:
                kill = x
                break
    return dict(kill=kill, damage=dealt)


# ---- Chimeric Winged Lion: Power Overwhelming (7.0) -----------------------------------------------------------------
@dataclass(frozen=True)
class Lion:
    name: str = 'Chimeric Winged Lion'
    hp: float = 23_349_702.
    ward_u: float = 40.
    shock_u: float = 16.
    shock_first: float = 10.
    shock_every: float = 16.  # shockwave timing isn't published (assumed, Wavebinder-like clock)
    true_stellar: float = 1.0
    true_other: float = .30  # True DMG on break: 100% of Stellar DMG + 30% of other DMG taken
    stun_s: float = 13.
    fast_break: bool = False  # True: one guide's reading that a Stellar reaction strips the ward at once (sensitivity)


def lion(ev, gear, b=Lion(), limit=120.):
    a = ev.tl.arrays
    t = a['t']
    st = _stellar(a)
    ward_res = {ELECTRO: .5, ANEMO: .5, 'other': .1}
    d_w = damage_under(ev, gear, ward_res)
    d_st = damage_under(ev, gear, {CRYO: -1.2, ANEMO: -1.2, 'other': -.6})
    # meropide.cn: in the shielded state Electro RES is immune and Anemo 50% (that RES also sets the break backlash), and after
    # the stun the boss is in its normal state (10% RES), not the shielded one.
    d_w = np.where(a['element'] == ELECTRO, 0., d_w)
    d_n = damage_under(ev, gear, {'other': .1})
    # The ward breaks at the shockwave that takes its last 16U; each needs Radiance, which these teams always have.
    if b.fast_break:
        first = t[st & (a['in_field'] == 1)]
        br = float(first[0]) if len(first) else None
    else:
        n = int(np.ceil(b.ward_u / b.shock_u))
        rad = a['in_field']
        k = 0
        x = b.shock_first
        br = None
        while x < limit:
            j = np.searchsorted(t, x, side='right') - 1
            if j >= 0 and rad[j] == 1:
                k += 1
            if k >= n:
                br = x
                break
            x += b.shock_every
    if br is None or br >= limit:
        return dict(kill=None, damage=0., ward_break=None)
    pre = t < br
    burst = b.true_stellar * d_w[pre & st].sum() + b.true_other * d_w[pre & ~st].sum()
    after = (t >= br) & (t < limit)
    dmg = np.where(t < br + b.stun_s, d_st, d_n)
    kill, total = _kill(np.concatenate([[br], t[after]]), np.concatenate([[burst], dmg[after]]), b.hp)
    return dict(kill=kill, damage=total, ward_break=br)


# ---- Battle-Hardened Domovoy Sculptor: Gale Hewing (7.1) -------------------------------------------------------------
@dataclass(frozen=True)
class Domovoy:
    name: str = 'Domovoy Sculptor'
    hp: float = 32_436_188.
    res0: float = .90
    cut: float = .20
    cut_anemo: float = .25
    max_stacks: int = 3
    sculpt_first: float = 8.
    sculpt_every: float = 16.
    window_s: float = 3.  # how long a sculpture can be exploded (assumed)
    explosion: float = 999_998.  # two statues x 499,999 fixed damage (meropide.cn)
    stacks_per_wave: int = 2  # each statue's explosion is one RES stack, two statues per wave (meropide.cn)
    stack_s: float = 30.  # stacks last ~30 s; a new stack refreshes them (meropide.cn)


def domovoy(ev, gear, b=Domovoy(), limit=120.):
    a = ev.tl.arrays
    t = a['t']
    st = _stellar(a)
    levels = [damage_under(ev, gear, {ANEMO: b.res0 - k * b.cut_anemo, 'other': b.res0 - k * b.cut}) for k in range(b.max_stacks + 1)]
    times = []
    boom = []
    x = b.sculpt_first
    while x < limit:
        hits = t[st & (t >= x) & (t < x + b.window_s)]
        if len(hits):
            times.append(float(hits[0]))
        x += b.sculpt_every
    stacks = np.zeros(len(t), dtype=int)
    level = 0
    last = -1e9
    for k, x in enumerate(times):
        if x - last > b.stack_s:
            level = 0
        level = min(b.max_stacks, level + b.stacks_per_wave)
        last = x
        upto = times[k + 1] if k + 1 < len(times) else np.inf
        live = (t >= x) & (t < upto) & (t <= x + b.stack_s)
        stacks[live] = level
    d = np.choose(stacks, levels)
    in_limit = t < limit
    kill, total = _kill(np.concatenate([t[in_limit], times]), np.concatenate([d[in_limit], [b.explosion] * len(times)]), b.hp)
    return dict(kill=kill, damage=total, explosions=len(times))


# ---- Guardian Blade of Drifting Snow: Endless Reverberation (7.1, again in 7.3) --------------------------------------
@dataclass(frozen=True)
class Guardian:
    """7.3 numbers from the Alioth.wiki Stygian card (user's screenshot, 2026-11-10): N6 HP 21,871,490, RES 10%.
    HP can't drop below 80% (once). At 81% it gains a 42U Ice Shield, at most twice. A Stellar reaction turns the shield
    into a Cryo Barrier of 15% Max HP (3,280,723). Breaking it costs the boss 10% HP plus up to 9%, and all RES -40% for
    10 s. Unbroken after 20 s, the boss heals 10% HP. Assumed: the timed-out shield goes away, so a second one appears
    when HP falls to 81% again; the extra 9% is paid in full because the barrier forms at the first Stellar hit."""
    name: str = 'Guardian Blade of Drifting Snow'
    hp: float = 21_871_490.
    floor: float = .80
    shield_at: float = .81
    max_shields: int = 2
    hp_shield: float = .15
    break_loss: float = .10
    extra_loss: float = .09
    break_res_s: float = 10.
    timeout_s: float = 20.
    heal: float = .10
    normal_after_s: float = 5.  # meropide.cn: paralysis, then a normal phase, then the next shield; this phase's length is assumed


def guardian(ev, gear, b=Guardian(), limit=120.):
    a = ev.tl.arrays
    t = a['t']
    d_n = damage_under(ev, gear, {'other': .10})
    d_lo = damage_under(ev, gear, {'other': -.40})
    hp = b.hp
    shields = 0
    floor_used = False
    shield = None
    opened = 0.
    low_until = -1.
    kill = None
    dealt = 0.
    for i, x in enumerate(t):
        if x >= limit:
            break
        v = d_lo[i] if x < low_until else d_n[i]
        if shield is not None:
            if x - opened >= b.timeout_s:
                hp = min(b.hp, hp + b.heal * b.hp)
                dealt -= b.heal * b.hp
                shield = None
            else:
                shield -= v
                if shield <= 0:
                    loss = (b.break_loss + b.extra_loss) * b.hp
                    hp -= loss
                    dealt += loss
                    shield = None
                    low_until = x + b.break_res_s
                    if hp <= 0:
                        kill = x
                        break
                continue
        floor = b.floor * b.hp if not floor_used else 0.
        take = min(v, hp - floor)
        hp -= take
        dealt += take
        if shields < b.max_shields and hp <= b.shield_at * b.hp and x >= low_until + (b.normal_after_s if low_until > 0 else 0.):
            shields += 1
            shield = b.hp_shield * b.hp
            opened = x
            if not floor_used and hp <= floor + 1e-6:
                floor_used = True
        if not floor_used and shields >= 1:
            floor_used = True
        if hp <= 0:
            kill = x
            break
    return dict(kill=kill, damage=dealt)


# ---- Chimeric Shellspinner: Immutable Chitin (7.3, pre-release) ------------------------------------------------------
@dataclass(frozen=True)
class Shellspinner:
    """Dire HP, Rage, RES and backlash from https://alioth.wiki/en/gi/stygian (2026-12-20).

    Spin timing and the pause at 80 Rage from https://stygian.moe/boss/starfish (2026-12-24).

    The December card specifies Cryo Stellar Glimmer DMG. We interpret this as including
    Stellar Swirl's Cryo hits and Vortex. Use rage_reading='superconduct' to reproduce the
    narrower November reading. Still unverified in the Dec 23 season.
    """
    name: str = 'Chimeric Shellspinner'
    hp: float = 37_738_913.
    rage_mid: int = 80
    rage_spin: int = 320
    rage_cryo_stellar: int = 10
    rage_cryo: int = 3
    rage_other: int = 1
    res_shell: float = 1.30
    res_mid: float = .80
    res_vuln_cryo: float = -.30
    res_vuln_other: float = .10
    vuln_s: float = 30.
    interrupt_loss: float = .05  # Stellar Glimmer during the spin: -5% Max HP and Extreme Rage at once
    spin_start_s: float = 6.  # stygian.moe: the spin begins 6 s after 320 Rage
    spin_s: float = 6.  # stygian.moe: unassisted spin length
    interrupt_s: float = 2.1  # stygian.moe: how long the spin lasts under Radiance
    rage_pause_s: float = .5  # stygian.moe: no Rage for this long after reaching rage_mid
    reset_after: bool = True  # assumed: Rage resets to 0 when it returns to its shell
    rage_reading: str = 'all_cryo_stellar'


def _spin_interrupt(ev, start, end):
    """First Radiance overlap with the assumed spin interval [start, end), even between hits."""
    tl = ev.tl
    conduct = getattr(tl, 'conduct_triggers', ())
    swirl = getattr(tl, 'swirl_events', ())
    use_samples = len(conduct) == 0 and not swirl
    first = end
    # Mirror Polestar.active, including Mitya's refreshes and inclusive grace period.
    for starts in (conduct, getattr(tl, 'conduct_refreshes', ())):
        for t in starts:
            if t + ev.scenario.field_duration + ev.scenario.field_grace >= start:
                first = min(first, max(start, t))
                break
    # Each Stellar Swirl replaces the previous expiry, even when Vody's extension ends.
    for event in reversed(swirl):
        if event['event'] != 'trigger':
            continue
        if event['t'] <= start:
            if 'radiance_until' not in event:
                use_samples = True
            elif start < event['radiance_until']:
                first = start
            break
        first = min(first, event['t'])
    if use_samples:
        # Older and hit-only traces may lack exact expiries.
        a = tl.arrays
        hits = a['t'][(a['t'] >= start) & (a['in_field'] == 1)]
        if len(hits):
            first = min(first, hits[0])
    return first if first < end else None


def shellspinner(ev, gear, b=Shellspinner(), limit=120.):
    limit = min(limit, getattr(ev.tl, 'fight', limit))
    a = ev.tl.arrays
    t = a['t']
    el = a['element']
    d_shell = damage_under(ev, gear, {'other': b.res_shell})
    d_mid = damage_under(ev, gear, {'other': b.res_mid})
    d_vul = damage_under(ev, gear, {CRYO: b.res_vuln_cryo, 'other': b.res_vuln_other})
    big = ((a['kind'] == STELLAR) & (a['reaction'] == 0)) if b.rage_reading == 'superconduct' else _stellar(a)
    gain = np.where(el == CRYO, np.where(big, b.rage_cryo_stellar, b.rage_cryo), b.rage_other)
    hp = b.hp
    rage = 0
    interrupt = None
    exposed = 0.
    recover = 0.
    paused = 0.
    kill = None
    dealt = 0.
    cycles = 0
    # Assume an interrupt resolves before damage at the same timestamp. Flush a pending
    # backlash even when the rotation has no further hits before the cutoff.
    for i in range(len(t) + 1):
        x = t[i] if i < len(t) else limit
        if interrupt is not None and interrupt <= x and interrupt < limit:
            loss = b.interrupt_loss * b.hp
            hp -= loss
            dealt += loss
            cycles += 1
            if hp <= 0:
                kill = interrupt
                break
            interrupt = None
        if x >= limit:
            break
        if x < exposed:
            v = d_mid[i]
        elif x < recover:
            v = d_vul[i]
        else:
            v = d_mid[i] if rage >= b.rage_mid else d_shell[i]
            if v > 0 and x >= paused:
                before = rage
                rage += int(gain[i])
                if before < b.rage_mid <= rage:
                    rage = b.rage_mid  # assumed: the hit that reaches 80 carries nothing over
                    paused = x + b.rage_pause_s
            if rage >= b.rage_spin:
                start = x + b.spin_start_s
                end = start + b.spin_s
                interrupt = _spin_interrupt(ev, start, end)
                if interrupt is not None:
                    interrupt = min(end, interrupt + b.interrupt_s)
                exposed = end if interrupt is None else interrupt
                recover = exposed + b.vuln_s
                if b.reset_after:
                    rage = 0
        hp -= v
        dealt += v
        if hp <= 0:
            kill = x
            break
    return dict(kill=kill, damage=dealt, cycles=cycles)


def wavebinder(ev, gear, limit=120.):
    from .bosses import evaluate
    from .calibration import wavebinder as calibrated_wavebinder
    r = evaluate(ev, gear, calibrated_wavebinder(), limit=limit)
    return dict(kill=r['kill'], damage=r['damage'])


# ---- 7.4 leak adapters for Stellar timelines -----------------------------------------------------------------------
_ELEMENT_KEYS = {name.lower(): code for code, name in ELEMENT_NAMES.items()}
# Area attacks from the Sandrone and Vesna Gachabase kits and Diona/Wriothesley KQM talent descriptions.
_CLEAVE_ATTACKS = frozenset({
    'Diona: Burst', 'Diona: Drunken Mist',
    'Sandrone: Sweeping fire', 'Sandrone: Condensed beam', 'Sandrone: Condensed beam (no Radiance)',
    'Sandrone: Bombardment', 'Sandrone: Convective Inhibition Ray', 'Sandrone: Ray (no Radiance)', 'Sandrone: C6 cluster',
    'Vesna: Charged', 'Vesna: Stance E', 'Vesna: Burst spirit',
    'Wriothesley: Darkgold Wolfbite',
    'Xiao: High Plunge', 'Xiao: Feathered Fight', 'Xiao: Lemniscatic Wind Cycling',
    'Xianyun: Driftcloud Wave', 'Xianyun: Stars Gather at Dusk', 'Xianyun: Starwicker', 'Xianyun: Starwicker follow-up',
    "Shenhe: Divine Maiden's Deliverance", 'Shenhe: Talisman Spirit', 'Shenhe: Spring Spirit Summoning (hold)',
    'Pingmo: Sanctifying Strains', 'Pingmo: Threefold Heart-Strings', 'Pingmo: Lake Lotus', 'Pingmo: Mountain Pavilion', 'Pingmo: Arbored Zithersong',
    'Qingping: Skill', 'Qingping: Burst', 'Qingping: Capture',
    'Hu Tao: Spirit Soother',
    'Yanfei: Signed Edict', 'Yanfei: Done Deal', 'Yanfei: Blazing Eye',
    'Ganyu: Trail of the Qilin', 'Ganyu: Ice Lotus', 'Ganyu: Frostflake Bloom', 'Ganyu: Sagefrost Codex', 'Ganyu: Ice Shard', 'Ganyu: Giant Ice Shard',
    "Chongyun: Chonghua's Layered Frost", 'Chongyun: Rimechaser Blade', 'Chongyun: Cloud-Parting Star', 'Chongyun: Accord spirit blade',
    'Keqing: Starward Sword', 'Keqing: Starward Sword slash', 'Keqing: Starward Sword final', 'Keqing: Sublime Starslash',
    'Yelan: Lingering Lifeline', 'Yelan: Depth-Clarion Dice', 'Yelan: Breakthrough Barb', 'Yelan: Exquisite Breakthrough Barb', 'Yelan: C2 Exquisite Breakthrough Barb',
    'Zhongli: Dominus Lapidis (Hold)', 'Zhongli: Dominus Lapidis (Stele)', 'Zhongli: Stone Stele Resonance',
    'Zhongli: Planet Befall', 'Zhongli: Empyrean Resonance', 'Zhongli: Splendorous Heavens',
    'Bennett: Fantastic Voyage',
    'Xiangling: Guoba Attack', 'Xiangling: Pyronado', 'Xiangling: Pyronado Swing 1', 'Xiangling: Pyronado Swing 2', 'Xiangling: Pyronado Swing 3',
    'Furina: Ousia Bubble', 'Furina: Let the People Rejoice',
    'Mavuika: The Named Moment', 'Mavuika: Searing Radiance', 'Mavuika: Searing Radiance (C6)',
    'Mavuika: Sunfell Slice', 'Mavuika: Flamestrider Charged Spin', 'Mavuika: Flamestrider Finisher',
    'Mavuika: Scorching Ring of Searing Radiance',
    'Ayaka: Kamisato Art: Hyouka', 'Ayaka: Soumetsu Cut', 'Ayaka: Soumetsu Mini Cut',
    'Ayaka: Soumetsu Bloom', 'Ayaka: Soumetsu Mini Bloom',
    'Ayaka: Charged Attack 1', 'Ayaka: Charged Attack 2', 'Ayaka: Charged Attack 3',
})
_BLUNT_ATTACKS = frozenset({
    'Beidou: Tidecaller', 'Wriothesley: Luster: Vaulting Fist', 'Wriothesley: Rebuke: Vaulting Fist',
    'Xiao: High Plunge', 'Xiao: Feathered Fight',
    'Xianyun: Driftcloud Wave',
    'Chongyun: Normal Attack 1', 'Chongyun: Normal Attack 2', 'Chongyun: Normal Attack 3', 'Chongyun: Normal Attack 4',
    "Chongyun: Chonghua's Layered Frost", 'Chongyun: Rimechaser Blade',
    'Yanfei: Charged Attack (0 seals)', 'Yanfei: Charged Attack (1 seals)', 'Yanfei: Charged Attack (2 seals)',
    'Yanfei: Charged Attack (3 seals)', 'Yanfei: Charged Attack (4 seals)',
    'Yanfei: Signed Edict', 'Yanfei: Done Deal', 'Yanfei: Blazing Eye',
    'Zhongli: Dominus Lapidis (Hold)', 'Zhongli: Planet Befall', 'Zhongli: Empyrean Resonance', 'Zhongli: Splendorous Heavens',
    'Mavuika: Sunfell Slice', 'Mavuika: Flamestrider Charged Spin', 'Mavuika: Flamestrider Finisher',
})


def _damage_at_res(ev, gear, resistances):
    return damage_under(ev, gear, {_ELEMENT_KEYS.get(element, element): value
                                  for element, value in resistances.items()})


def _attacks_in(tl, attack_names):
    labels = getattr(tl, 'labels', None)
    if labels is None:
        return np.zeros(len(tl.arrays['t']), dtype=bool)
    return np.isin(labels, tuple(attack_names))


def _diona_shields(ev):
    diona = getattr(ev.tl, 'members', {}).get('Diona')
    if diona is None:
        return ()
    skill_level = 10
    if ev.scenario.account and ev.scenario.owned_talents:
        from .owned import talents

        skill_level = talents().get('Diona', {}).get('skill', skill_level)
    if diona.cons >= 5:
        skill_level += 3
    # KQM Icy Paws, 1.8–2.4s per paw. Use five hits and the first simulated impact at cast +0.25s.
    duration = 5 * (1.7 + .1 * min(7, skill_level))
    return [(t + .25, t + .25 + duration, 'cryo')
            for name, action, t in ev.tl.casts if (name, action) == ('Diona', 'skill')]


def _zhongli_shields(ev):
    if 'Zhongli' not in getattr(ev.tl, 'members', {}):
        return ()
    duration = character('Zhongli')['skill']['shield_duration_s']
    return tuple((t, t + duration, 'geo')
                 for name, action, t in ev.tl.casts if (name, action) == ('Zhongli', 'shield'))


def chizhang(ev, gear, b=Chizhang(), limit=120.):
    """Score the twins from a Stellar timeline, with 50% overlap for identified area attacks."""
    a = ev.tl.arrays
    elements = [ELEMENT_NAMES[code].lower() for code in a['element']]
    plunges = a.get('attack_type', np.zeros(len(a['t']))) == ATTACK_TYPE['plunge']
    cleaves = np.isin(a['kind'], (SWIRL_REACTION, VORTEX, ORDINARY_SWIRL)) | _attacks_in(ev.tl, _CLEAVE_ATTACKS) | plunges
    shields = (*_diona_shields(ev), *_zhongli_shields(ev))
    return chizhang_outcome(a['t'], elements, lambda res: _damage_at_res(ev, gear, res),
                            cleave=.5 * cleaves, shield_windows=shields, boss=b, limit=limit)


def _tree_ward_units(tl):
    a = tl.arrays
    times = a['t']
    # Proxies: 1U per identified blunt or plunging attack, 2x gauge on Geo hits (Planet Befall 4U -> 8U, Hold E Geo drain 8U), 4x applied gauge in Stellar Radiance.
    # Count actual Stellar Glimmer triggers as 4U when the same hit has not already earned it.
    plunges = a.get('attack_type', np.zeros(len(times))) == ATTACK_TYPE['plunge']
    units = (_attacks_in(tl, _BLUNT_ATTACKS) | plunges).astype(float)
    geo_hits = (a['element'] == GEO) & (a.get('applied', 0.) > 0.)
    geo_units = np.where(
        np.isin(tl.labels, ('Zhongli: Planet Befall', 'Zhongli: Dominus Lapidis (Hold)')),
        8.,
        np.where(geo_hits, 2., 0.),
    )
    units = np.maximum(units, geo_units)
    radiance = a['in_field'] > 0
    matching = np.isin(a['element'], (CRYO, ELECTRO, ANEMO))
    units = np.maximum(units, 4. * a.get('applied', 0.) * (radiance & matching))
    triggers = getattr(tl, 'triggers', {})
    for t in {time for owner_times in triggers.values() for time in owner_times}:
        start, end = np.searchsorted(times, t, side='left'), np.searchsorted(times, t, side='right')
        if start < end:
            i = start + np.argmax(units[start:end])
            units[i] = max(4., units[i])
    return units


def ancient_tree(ev, gear, b=AncientTree(), limit=120., *, near=True):
    """Score the tree using actual elemental applications and Stellar Glimmer triggers."""
    return ancient_tree_outcome(ev.tl.arrays['t'], lambda res: _damage_at_res(ev, gear, res),
                               _tree_ward_units(ev.tl), near=near, boss=b, limit=limit)


def derivative(ev, gear, b=UndyingDerivative(), limit=120., *, hits_taken=0):
    """Score the 7.4 V1 beta Undying Derivative on a Stellar timeline."""
    a = ev.tl.arrays
    return derivative_outcome(a['t'], lambda res: _damage_at_res(ev, gear, res), a['in_field'] > 0,
                              hits_taken=hits_taken, boss=b, limit=limit)


def devourer(ev, gear, b=Devourer(), limit=120., *, paralyze_s=15.):
    """Score the 7.5 leaked Devourer on a Stellar timeline."""
    return devourer_outcome(ev.tl.arrays['t'], lambda res: _damage_at_res(ev, gear, res),
                            paralyze_s=paralyze_s, boss=b, limit=limit)


def glacial_wolf(ev, gear, b=Wolf(), limit=120.):
    """Score the 7.3 Glacial Wolf on a Stellar timeline using Pyro/Electro Swirl events."""
    a = ev.tl.arrays
    elements = [ELEMENT_NAMES[code].lower() for code in a['element']]
    swirls = []
    for t, kind, elem in zip(a['t'], a['kind'], a['element']):
        if kind == ORDINARY_SWIRL and elem in (PYRO, ELECTRO):
            swirls.append((float(t), 'pyro' if elem == PYRO else 'electro'))
    return glacial_wolf_outcome(a['t'], elements, lambda res: _damage_at_res(ev, gear, res),
                                swirls, boss=b, limit=limit)


DOMOVOY_75 = replace(Domovoy(), hp=32_706_489.)

BOSSES = {
    'Pioneer': pioneer,
    'Lion': lion,
    'Domovoy': domovoy,
    'Guardian': guardian,
    'Wavebinder': wavebinder,
    'Shellspinner': shellspinner,
    'Glacial Wolf': glacial_wolf,
    'Chizhang': chizhang,
    'Ancient Tree': ancient_tree,
    'Derivative': derivative,
    'Devourer': devourer,
}
CURRENT_BOSSES = tuple(BOSSES)
BOSSES.update({key: partial(score_older, key) for key in older_bosses()})
HP = {
    'Pioneer': Pioneer.hp,
    'Lion': Lion.hp,
    'Domovoy': Domovoy.hp,
    'Guardian': Guardian.hp,
    'Wavebinder': WAVEBINDER_N6_72.hp,
    'Shellspinner': Shellspinner.hp,
    'Glacial Wolf': Wolf.hp,
    'Chizhang': Chizhang().hp,
    'Ancient Tree': AncientTree.hp,
    'Derivative': UndyingDerivative.hp,
    'Devourer': Devourer.hp,
}
HP.update({key: boss['hp'] for key, boss in older_bosses().items()})


def kill_times(ev, gear, limit=120., *, older=False):
    """Kill time per boss, or None when the boss survives the limit (with the share of HP dealt).

    Scores the current Dire bosses by default; pass older=True to include gdu.stygian_older.
    """
    keys = list(BOSSES) if older else [k for k in BOSSES if k in CURRENT_BOSSES]
    out = {}
    for k in keys:
        r = BOSSES[k](ev, gear, limit=limit)
        out[k] = dict(kill=r['kill'], hp_share=min(1., r['damage'] / HP[k]))
    return out
