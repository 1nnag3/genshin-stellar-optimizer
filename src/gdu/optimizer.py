"""Shared bounded search: live 120-second scoring, legal gear, ER and openings."""
from collections import OrderedDict
import copy
from dataclasses import dataclass, replace, asdict
from functools import lru_cache
from itertools import permutations
from types import SimpleNamespace
import numpy as np
from .rotation import Member, Plan, Scenario, BASELINE, LOCKED_C1_BEAMS, default_plan, default_order, simulate, ENERGY_WEAPONS, WHEN_AVAILABLE
from .characters import Allocation
from .constants import *
from .data import character
from .evaluate import Gear, TeamEval, base_stats, optimize_rolls
from .artifacts import budget
from .weapons import weapons_for, account_weapons, signature_of
from .energy import burst_summary


@dataclass
class Result:
    allocation: Allocation
    dps: float
    gear: list
    plan: Plan
    tl: object
    bursts: dict
    er_built: dict
    stage: str = 'A'


# === Plan Key & Timeline Cache ================================================

# Plan fields added after the original 18, stored in the key only when they differ from the default.
PLAN_EXTRAS = (
    'carry_mode', 'carry_field_s', 'cyno_wait_endseer',
    'cmc_q_end', 'cmc_combo', 'cmc_support_ca_s', 'cmc_freezing_ice',
)
PLAN_DEFAULTS = {f: Plan.__dataclass_fields__[f].default for f in PLAN_EXTRAS}


# Burst cadences the rotation search tries: never, every rotation, every other, whenever the Energy is there.
CADENCES = (0, 1, 2, WHEN_AVAILABLE)


def burst_class(name):
    """The kit's Burst class (character data 'burst_cadence'): 'strict' (the Burst is the core of the kit, so it is always
    paid for; 'whenever available' isn't tried), 'never' (the Burst is skipped), or 'test' (default: the team decides, so
    cadence_fit compares strict with 'whenever available' after each refine)."""
    from .data import character
    return character(name).get('burst_cadence', 'test')


def cadences_for(name):
    """Burst cadences worth trying for this character, from the kit's Burst class."""
    cls = burst_class(name)
    if cls == 'never':
        return (0,)
    if cls == 'strict':
        return (0, 1, 2)
    return CADENCES


def plan_key(p):
    return (
        tuple(p.order), tuple(p.ca_beams), tuple(sorted(p.q_every.items())),
        p.sandrone_q_after, p.vesna_q_early, p.vesna_extra_normals,
        tuple(p.opening_order), p.opening_prime, p.sandrone_q_mode,
        p.tsaritsa_mode, p.honor_pre, p.honor_tail,
        p.mitya_mode, p.mitya_field_s, p.mitya_min_beacons,
        p.danica_mode, p.danica_field_s, p.danica_q_after_e2,
    ) + tuple((f, getattr(p, f)) for f in PLAN_EXTRAS if getattr(p, f) != PLAN_DEFAULTS[f])


def plan_from_key(key):
    (
        order, beams, q, after, early, extra, opening, prime, qmode,
        mode, pre, tail, mmode, mfield, mmin, dmode, dfield, dafter,
    ) = key[:18]
    carry = dict(key[18:])
    return Plan(
        list(order), list(beams), dict(q), after, early, extra, list(opening), prime, qmode,
        mode, pre, tail, mmode, mfield, mmin, dmode, dfield, dafter, **carry,
    )


# A search revisits the same fights many times: a profiled refine ran 213 simulations of only 65 distinct fights, and a
# 10- or 48-entry LRU kept evicting them. Fights are cached per team instead, for the two most recent teams (a paired
# move alternates between two), up to TEAM_CACHE fights each. Results are identical; only repeated simulations are skipped.
TEAM_CACHE = 256
_TEAMS = OrderedDict()


def _timeline(cons, pkey, scenario, profile):
    # The simulation never reads a member's signature flag (a signature only changes the weapon, which reaches the
    # fight through the energy profile), so a team with and without signatures shares its fights.
    tkey = tuple((n, c) for n, c, _ in cons)
    team = _TEAMS.get(tkey)
    if team is None:
        team = _TEAMS[tkey] = OrderedDict()
        while len(_TEAMS) > 2:
            _TEAMS.popitem(last=False)
    else:
        _TEAMS.move_to_end(tkey)
    key = (pkey, scenario, profile)
    if key in team:
        team.move_to_end(key)
        return team[key]
    tl = team[key] = simulate([Member(n, c, s) for n, c, s in cons], plan_from_key(pkey), scenario, dict(profile))
    if len(team) > TEAM_CACHE:
        team.popitem(last=False)
    return tl


def _timeline_clear():
    _TEAMS.clear()
_timeline.cache_clear = _timeline_clear


# === FightContext =============================================================


class FightContext:
    def __init__(self, members, plan, scenario=BASELINE, roll_budget='high'):
        self.members = sorted(members, key=lambda m: m.name)
        self.names = [m.name for m in self.members]
        self.plan = plan
        self.scenario = scenario
        self.roll_budget = roll_budget
        self.holder = SimpleNamespace(names=self.names, scenario=self.scenario)
        self.cons_key = tuple((m.name, m.cons, m.signature) for m in self.members)
        self.plan_key = plan_key(plan)
        self._ev_cache = {}
        self._er_cap_cache = {}

    def uses_burst(self, name):
        return bool(self.plan.q_every.get(name, 0))

    def profile_key(self, gear):
        ans = []
        for name, g in zip(self.names, gear):
            b = base_stats(name, g, self.holder, self.roll_budget)
            weapon = g.weapon if g.weapon in ENERGY_WEAPONS else None
            cr = round(b['cr'], 6) if weapon and weapon.startswith('Favonius') else 0.
            aset = g.artifact_set if (cr or g.artifact_set == 'Scroll') else ''
            ans.append((name, (round(b['er'], 6), weapon, cr, aset)))
        return tuple(ans)

    def er_cap(self, gear):
        """The most ER each character can reach on this weapon and set: an ER sands and every ER roll."""
        out = {}
        b = budget(self.roll_budget)
        for name, g in zip(self.names, gear):
            if g.artifact_stats is not None:
                out[name] = base_stats(name, g, self.holder, self.roll_budget)['er']
                continue
            key = (name, g.weapon, g.artifact_set)
            if key not in self._er_cap_cache:
                top = replace(g, sands='er', rolls={'er': b['max_per_type']})
                self._er_cap_cache[key] = base_stats(name, top, self.holder, self.roll_budget)['er']
            out[name] = self._er_cap_cache[key]
        return out

    def ev(self, gear):
        profile = self.profile_key(gear)
        if profile not in self._ev_cache:
            geometry = replace(self.scenario, base_bonus='highest', name='geometry')
            tl = _timeline(self.cons_key, self.plan_key, geometry, profile)
            self._ev_cache[profile] = TeamEval(tl, self.scenario, self.roll_budget)
            if len(self._ev_cache) > 8:
                self._ev_cache.pop(next(iter(self._ev_cache)))
        if self.scenario.require_bursts:
            self._ev_cache[profile].er_cap = self.er_cap(gear)
        return self._ev_cache[profile]

    def fitted_eval(self, gear):
        """Return the scored gear and its evaluator, fitting ER without changing the caller's gear."""
        if self.scenario.require_bursts:
            gear = [replace(g, rolls=g.rolls.copy()) if g.artifact_stats is None else g for g in gear]
            return gear, _fit_er(self, gear, self.roll_budget)
        return gear, self.ev(gear)

    def dps(self, gear):
        gear, ev = self.fitted_eval(gear)
        return ev.dps(gear)


# === Initial Gear & Roll Helpers ==============================================

# 3.1 beams is three beams plus a short hold, which takes Decoding Power just past the 50 point Prism threshold.
C1_FREE_BEAM_PLANS = (
    [4, 4], [5, 4], [4, 5], [5, 3], [3, 5], [5, 5], [6, 6], [6],
    [6, 3], [3, 6], [6, 4], [4, 6], [6, 5], [5, 6],
    [3, 3, 3], [3.1, 3.1, 3.1], [3.1, 3.1], [4, 3.1], [3.1, 4],
    [5, 3.1], [3.1, 5], [6, 3.1], [3.1, 6], [4, 4, 3.1], [3.1, 4, 4],
)
C1_BEAM_PLANS = (list(LOCKED_C1_BEAMS),) if LOCKED_C1_BEAMS else C1_FREE_BEAM_PLANS
SINGLE_COPY_WEAPONS = {'Exaiphanes Blade'}


def weapon_room(weapon, gear, i, scenario):
    """Whether character i may switch to this weapon given what the rest of the team holds.

    Account mode: as many holders as copies owned (gdu.account). Generic mode (unchanged): any weapon may repeat except the
    single-copy ones."""
    others = sum(1 for j, o in enumerate(gear) if j != i and o.weapon == weapon)
    if not others:
        return True
    if scenario.account:
        from .account import weapon_copies_available
        return others < weapon_copies_available(weapon)
    return weapon not in SINGLE_COPY_WEAPONS


def lock_beams(plan, members, scenario=None):
    """Holds Sandrone C1+ to the locked beam plan. Seed plans may have been found under another plan."""
    san = next((m for m in members if m.name == 'Sandrone'), None)
    if scenario is not None and scenario.free_beams:
        return plan
    if LOCKED_C1_BEAMS and san is not None and san.cons >= 1:
        return replace(plan, ca_beams=list(LOCKED_C1_BEAMS))
    return plan


DEFAULT_WEAPONS = {
    'Sandrone': 'Forged by the Golden Melody',
    'Vesna': 'Emberwell',
    'Odette': 'Emberwell',
    'Tsaritsa': 'Favonius Warbow',
    'Danica': 'Favonius Greatsword',
    'Yae': 'The Widsith',
    'Mitya': 'Echoes of the Heart',
    'Alyosha': 'Favonius Lance',
    'CMC': 'Exaiphanes Blade',
    'Faruzan': 'Favonius Warbow',
    'Vody': 'Thrilling Tales of Dragon Slayers',
    'Qiqi': 'Favonius Sword',
    'Diona': 'Favonius Warbow',
    'Valeriy': 'Favonius Sword',
    'Beidou': 'Favonius Greatsword',
    'Wriothesley': 'The Widsith',
    'Cyno': 'Primordial Jade Winged-Spear',
    'Sucrose': 'Thrilling Tales of Dragon Slayers',
    # Craftable R5 catalyst with reaction EM and a Stellar bonus; Game Rant's F2P pick for Stellar Swirl Mizuki (2026-08).
    'Mizuki': 'Echoes of the Heart',
    'Escoffier': 'Favonius Lance',  # assumed default: an Energy-friendly polearm; the search tries the others
    'Pingmo': 'Favonius Lance',
    'Shenhe': 'Favonius Lance',
    'Qingping': 'Favonius Codex',
    'Hu Tao': 'Primordial Jade Winged-Spear',
    'Xiao': 'Primordial Jade Winged-Spear',
    'Keqing': "Lion's Roar",
    'Yanfei': 'The Widsith',
    'Ganyu': 'Hamayumi',
    'Chongyun': 'Sacrificial Greatsword',
    'Yelan': 'Favonius Warbow',
    'Xianyun': 'Favonius Codex',
    'Zhongli': 'Favonius Lance',
    'Bennett': 'Sapwood Blade',
    'Xiangling': '"The Catch"',
    'Furina': 'Fleuve Cendre Ferryman',
    'Mavuika': 'Tidal Shadow',
    'Ayaka': 'Finale of the Deep',
}
SETS_BY_ELEMENT = {
    CRYO: ['DDS', 'HotF', 'Starspark', 'ES', 'BS', 'WT', 'GT', 'Scroll', 'ATK2', 'NO', 'ToM', 'GD', 'MH', 'INS', 'EoSF'],
    ELECTRO: ['DDS', 'HotF', 'ES', 'WT', 'GT', 'ATK2', 'NO', 'ToM', 'TF', 'GD', 'INS', 'EoSF'],
    ANEMO: ['SP', 'HotF', 'VV', 'ES', 'WT', 'GT', 'ATK2', 'NO', 'ToM', 'GD', 'MH', 'INS', 'EoSF'],
    HYDRO: ['HotF', 'ES', 'GT', 'WT', 'MH', 'Scroll', 'ToM', 'NO', 'ATK2', 'GD', 'INS', 'EoSF'],
    PYRO: ['HotF', 'ES', 'WT', 'GT', 'Scroll', 'OC', 'ATK2', 'NO', 'ToM', 'GD', 'MH', 'INS', 'EoSF'],
    GEO: ['ES', 'GT', 'Scroll', 'ToM', 'NO', 'HotF', 'ATK2', 'GD', 'INS', 'EoSF'],
}
# Starting points for these kits. The search can change the set and all three main stats.
GEAR_STARTS = {
    'Pingmo': ('ES', 'atk_pct', 'atk_pct', 'cr'),
    'Shenhe': ('NO', 'atk_pct', 'atk_pct', 'atk_pct'),
    'Qingping': ('GD', 'atk_pct', 'elemental', 'cr'),
    'Hu Tao': ('ATK2', 'hp_pct', 'elemental', 'cr'),
    'Xiao': ('ATK2', 'atk_pct', 'elemental', 'cr'),
    'Keqing': ('TF', 'atk_pct', 'elemental', 'cr'),
    'Yanfei': ('ATK2', 'atk_pct', 'elemental', 'cr'),
    'Ganyu': ('WT', 'atk_pct', 'elemental', 'cr'),
    'Chongyun': ('NO', 'atk_pct', 'elemental', 'cr'),
    'Yelan': ('EoSF', 'hp_pct', 'elemental', 'cr'),
    'Xianyun': ('NO', 'atk_pct', 'atk_pct', 'atk_pct'),
    'Zhongli': ('ES', 'hp_pct', 'hp_pct', 'cr'),
    'Bennett': ('NO', 'er', 'hp_pct', 'cr'),
    'Xiangling': ('EoSF', 'er', 'elemental', 'cr'),
    'Furina': ('GT', 'er', 'hp_pct', 'cr'),
    'Mavuika': ('Scroll', 'atk_pct', 'elemental', 'cr'),
    'Ayaka': ('BS', 'atk_pct', 'elemental', 'cd'),
}
HP_DAMAGE_KITS = {'Hu Tao', 'Yelan', 'Zhongli', 'Furina'}
ATK_SUPPORT_KITS = {'Shenhe', 'Xianyun'}


def normalize_gear(g, quality='high', name=None):
    g = copy.deepcopy(g)
    b = budget(quality)
    values = {k: min(b['max_per_type'], max(0, int(v))) for k, v in g.rolls.items()}
    if sum(values.values()) > b['liquid']:
        factor = b['liquid'] / sum(values.values())
        values = {k: int(v * factor) for k, v in values.items()}
    uses_hp = name == 'Vody' or name in HP_DAMAGE_KITS or 'hp_pct' in (g.sands, g.goblet, g.circlet)
    uses_atk = name in ATK_SUPPORT_KITS or (g.sands == g.goblet == g.circlet == 'atk_pct')
    fill_order = (
        ('hp_pct', 'cd', 'cr', 'em') if uses_hp
        else ('atk_pct', 'cd', 'cr', 'em') if uses_atk
        else ('em', 'cd', 'cr', 'atk_pct') if g.circlet == 'em'
        else ('cd', 'cr', 'atk_pct', 'em')
    )
    while sum(values.values()) < b['liquid']:
        for k in fill_order:
            if values.get(k, 0) < b['max_per_type']:
                values[k] = values.get(k, 0) + 1
                break
    g.rolls = {k: v for k, v in values.items() if v}
    return g


def quick_rolls(g, quality='high', name=None):
    b = budget(quality)
    er = min(g.rolls.get('er', 0), b['max_per_type'])
    left = b['liquid'] - er
    g.rolls = {'er': er}
    uses_hp = name == 'Vody' or name in HP_DAMAGE_KITS or 'hp_pct' in (g.sands, g.goblet, g.circlet)
    uses_atk = name in ATK_SUPPORT_KITS or (g.sands == g.goblet == g.circlet == 'atk_pct')
    order = (
        ('hp_pct', 'cd', 'cr', 'em') if uses_hp
        else ('atk_pct', 'cd', 'cr', 'em') if uses_atk
        else ('em', 'cd', 'cr', 'atk_pct') if g.circlet == 'em'
        else ('cd', 'cr', 'atk_pct', 'em')
    )
    for k in order:
        value = min(b['max_per_type'], (left + 1) // 2 if k == 'cd' and g.circlet != 'em' and not uses_hp and not uses_atk else left)
        g.rolls[k] = value
        left -= value
        if left <= 0:
            break
    g.rolls = {k: v for k, v in g.rolls.items() if v}


def initial_gear(ctx):
    furnace = next((n for n in ('CMC', 'Danica', 'Alyosha', 'Odette', 'Tsaritsa', 'Diona', 'Valeriy', 'Mitya') if n in ctx.names), None)
    ans = []
    for m in ctx.members:
        options = (
            account_weapons(m.name, m.signature, ctx.scenario)
            if ctx.scenario.account
            else weapons_for(m.name, m.signature, ctx.scenario.allow_battle_pass)
        )
        if not options:
            options = weapons_for(m.name, m.signature, ctx.scenario.allow_battle_pass)
        preferred = DEFAULT_WEAPONS[m.name]
        if m.name in GEAR_STARTS and m.signature:
            preferred = signature_of(m.name)
        # Respect copy counts across already-picked teammates; fall back to the first option only if none has room.
        name = next(
            (w for w in ([preferred] + [x for x in options if x != preferred])
             if w in options and weapon_room(w, ans, len(ans), ctx.scenario)),
            options[0],
        )
        aset = (
            'VV' if m.name == 'Sucrose' else
            'SP' if m.name in ('Vesna', 'Mizuki') else
            'DDS' if m.name == 'Sandrone' else
            'HotF' if m.name == furnace else
            # Escoffier: her Frosty Parfaits (Skill DMG) keep ToM's team ATK up almost all the time; with Starspark her teams
            # screened below Qiqi's although they tie once refined (2026-11-26 check).
            'ToM' if m.name in ('Faruzan', 'Vody', 'Escoffier') else
            'Starspark' if ELEMENT[m.name] == CRYO else
            'NO'
        )
        stat = 'hp_pct' if m.name == 'Vody' else 'em' if m.name in ('Mitya', 'Sucrose', 'Mizuki') else 'atk_pct'
        circ = 'hp_pct' if m.name == 'Vody' else 'em' if m.name == 'Sucrose' else 'cr'
        sands = 'er' if m.name in ('Faruzan', 'Diona') else stat
        aset, sands, goblet, circ = GEAR_STARTS.get(m.name, (aset, sands, stat, circ))
        if m.name == 'Mavuika' and ctx.plan.carry_mode == 'Mavuika':
            aset = 'OC'
        needs_er = ctx.uses_burst(m.name) and character(m.name)['energy_cost'] > 0
        g = Gear(name, aset, sands, goblet, circ, {'er': 6 if needs_er else 0})
        if m.name == 'Vody':
            g.rolls = {'hp_pct': min(10, budget(ctx.roll_budget)['max_per_type'])}
        elif m.name in HP_DAMAGE_KITS:
            limits = budget(ctx.roll_budget)
            g.rolls['hp_pct'] = min(6, limits['max_per_type'], limits['liquid'] - g.rolls['er'])
        elif m.name in ATK_SUPPORT_KITS:
            limits = budget(ctx.roll_budget)
            g.rolls['atk_pct'] = min(10, limits['max_per_type'], limits['liquid'] - g.rolls['er'])
        elif m.name == 'Sucrose':
            g.rolls = {'em': min(10, budget(ctx.roll_budget)['max_per_type']), 'er': 6 if ctx.uses_burst(m.name) else 0}
        ans.append(normalize_gear(g, ctx.roll_budget, name=m.name))
    return ans


def alt_gear_seeds(ctx):
    """Alternative ER/Favonius-support seed for deep search to escape damage-weapon local optima."""
    base = initial_gear(ctx)
    alt = copy.deepcopy(base)
    liyue_carry = ctx.plan.carry_mode if ctx.plan.carry_mode in GEAR_STARTS else ''
    non_mitya_carry = (any(x in ctx.names for x in ('Sandrone', 'Vesna', 'Mizuki'))
                       or ctx.plan.tsaritsa_mode == 'honor' or bool(liyue_carry))
    changed = False
    for i, m in enumerate(ctx.members):
        n = m.name
        is_carry = (n in ('Sandrone', 'Vesna', 'Mizuki') or n == liyue_carry
                    or (n == 'Tsaritsa' and ctx.plan.tsaritsa_mode == 'honor')
                    or (n == 'Mitya' and not non_mitya_carry))
        if is_carry or not ctx.uses_burst(n):
            continue
        pool = account_weapons(n, m.signature, ctx.scenario) if ctx.scenario.account else weapons_for(n, m.signature, ctx.scenario.allow_battle_pass)
        fav = next((w for w in pool if w.startswith('Favonius') and weapon_room(w, alt, i, ctx.scenario)), None)
        if fav and alt[i].weapon != fav:
            alt[i].weapon = fav
            changed = True
        if n != 'Vody' and alt[i].sands != 'er':
            alt[i].sands = 'er'
            quick_rolls(alt[i], ctx.roll_budget, name=n)
            changed = True
    return [alt] if changed else []


def _result(alloc, ctx, gear, stage):
    gear, ev = ctx.fitted_eval(gear)
    er = {n: base_stats(n, g, ctx.holder, ctx.roll_budget)['er'] for n, g in zip(ctx.names, gear)}
    return Result(alloc, ev.dps(gear), copy.deepcopy(gear), copy.deepcopy(ctx.plan), ev.tl, burst_summary(ev.tl), er, stage)


# === Screening ================================================================


def _screen_pair(alloc, members, plan, gear, scenario, quality):
    """Score the same starting build under both Jubilee interpretations."""
    alt = replace(scenario, base_bonus='highest' if scenario.base_bonus == 'stack' else 'stack', name='jubilee_alternate')
    primary = _result(alloc, FightContext(members, plan, scenario, quality), gear, 'A')
    alternate = _result(alloc, FightContext(members, plan, alt, quality), gear, 'A')
    return primary, alternate


def screen(alloc, seeds=(), scenario=BASELINE, quality='high'):
    members = alloc.as_members()
    plan = default_plan(members)
    ctx = FightContext(members, plan, scenario, quality)
    candidates = [(plan, initial_gear(ctx))]
    candidates.extend((p, [normalize_gear(g, quality) for g in gear]) for p, gear in seeds)
    san = next((m for m in members if m.name == 'Sandrone'), None)
    if san is not None and san.cons == 0 and plan.ca_beams and len(candidates) == 1 and not scenario.boss:
        # Screen fresh C0 teams with three CA3 + Skill pairs, trying Q after each CA
        # until it succeeds. Refinement still searches other beam counts and Q timings.
        available = replace(plan, q_every={**plan.q_every, 'Sandrone': WHEN_AVAILABLE})
        pair = _screen_pair(alloc, members, available, candidates[0][1], scenario, quality)
        if all(result.dps > 0 for result in pair):
            return pair
        # A support can miss its Burst. Keep the usual starting points for recovery.
    candidates = [(lock_beams(p, members, scenario), g) for p, g in candidates]
    if san is not None and san.cons >= 1 and (not LOCKED_C1_BEAMS or scenario.free_beams):
        # The screen must not rank every C1 allocation on one arbitrary beam plan.
        for p, g in list(candidates):
            candidates.extend((replace(p, ca_beams=b), copy.deepcopy(g)) for b in ([5, 5], [3.1, 3.1, 3.1], [6, 6]))
    best = None
    alternate_best = None
    # The wider screen also tries the carry with no Burst and redistributes its ER.
    names = sorted(alloc.names)
    for p, g in list(candidates):
        carry = (p.carry_mode if p.carry_mode in names else
                 'Mitya' if p.mitya_mode == 'overload' and 'Mitya' in names else
                 'Tsaritsa' if p.tsaritsa_mode == 'honor' and 'Tsaritsa' in names else
                 'Vesna' if 'Vesna' in names else
                 'Sandrone' if 'Sandrone' in names else None)
        if carry is None:
            continue
        q = dict(p.q_every)
        q[carry] = 0
        trial = copy.deepcopy(g)
        i = names.index(carry)
        trial[i] = strip_er(trial[i], quality, name=carry)
        candidates.append((replace(p, q_every=q), trial))
    for p, gear in candidates:
        r, r2 = _screen_pair(alloc, members, p, gear, scenario, quality)
        if best is None or r.dps > best.dps:
            best = r
        if alternate_best is None or r2.dps > alternate_best.dps:
            alternate_best = r2
    return best, alternate_best


# === Rotation Search ==========================================================

HONOR_STEPS = (0, 1, 2, 3, 4, 5, 7, 10, 12, 15, 20)
HONOR_START = (2, 10)  # Primary starting point matching live 7.3 Honor Seal (2/4/4/6/6 s -> ~20 s rotation).
HONOR_STARTS = (HONOR_START, (2, 1))  # Check both the live high-tail basin and the short-tail basin.
MITYA_FIELD_S = (6., 8., 10., 12., 14., 16., 18., 20.)
MITYA_MIN_BEACONS = (1, 2, 3, 4, 5)


CARRY_FIELD_S = (6., 8., 10., 12., 14., 16., 18.)


def rotation_trials(members, plan, openings=True, free_beams=False, *, honor_grid=True):
    """Try each distinct rotation once. Fast refinement searches Honor timing separately."""
    seen = set()
    for trial in _rotation_trials(members, plan, openings, free_beams, honor_grid):
        key = plan_key(trial)
        if key not in seen:
            seen.add(key)
            yield trial


def _rotation_trials(members, plan, openings, free_beams, honor_grid):
    if plan.carry_mode:
        support = [n for n in plan.order if n != plan.carry_mode]
        for order in permutations(support):
            yield replace(plan, order=list(order) + [plan.carry_mode])
        for n in plan.q_every:
            if n == 'Yae':
                continue
            for cadence in cadences_for(n):
                if cadence != plan.q_every[n]:
                    yield replace(plan, q_every={**plan.q_every, n: cadence})
        # Mizuki and Pingmo use fixed Dreamdrifter and C6 attack strings.
        if plan.carry_mode not in ('Mizuki', 'Pingmo'):
            for field_s in CARRY_FIELD_S:
                yield replace(plan, carry_field_s=field_s)
        if plan.carry_mode == 'Xiao':
            yield replace(plan, carry_field_s=15.)
        if plan.carry_mode == 'Cyno':
            yield replace(plan, cyno_wait_endseer=not plan.cyno_wait_endseer)
        if plan.carry_mode == 'CMC':
            yield replace(plan, cmc_q_end=not plan.cmc_q_end)
            for combo in ('n5', 'n1ca'):
                if combo != plan.cmc_combo:
                    for field_s in CARRY_FIELD_S:
                        yield replace(plan, cmc_combo=combo, carry_field_s=field_s)
        if openings:
            for order in permutations(support):
                yield replace(plan, opening_order=list(order) + [plan.carry_mode])
        return
    honor = plan.tsaritsa_mode == 'honor'
    overload = plan.mitya_mode == 'overload'
    target = 'Mitya' if overload else 'Tsaritsa' if honor else 'Vesna' if any(m.name == 'Vesna' for m in members) else 'Sandrone'
    support = [n for n in plan.order if n != target]
    for order in permutations(support):
        yield replace(plan, order=list(order) + [target])
    for n in plan.q_every:
        if n == 'Yae':
            continue
        for cadence in cadences_for(n):
            if cadence != plan.q_every[n]:
                yield replace(plan, q_every={**plan.q_every, n: cadence})
    if 'CMC' in plan.order:
        # Freezing Ice adds a Charged Attack to the support Traveler's turn, so trying without it is a rotation choice.
        yield replace(plan, cmc_freezing_ice=not plan.cmc_freezing_ice)
        # Odette and Vody Bursts are usually skipped together.
        if 'Odette' in plan.q_every and 'Vody' in plan.q_every:
            yield replace(plan, q_every={**plan.q_every, 'Odette': 0, 'Vody': 0})
    if overload:
        for field_s in MITYA_FIELD_S:
            for least in MITYA_MIN_BEACONS:
                yield replace(plan, mitya_field_s=field_s, mitya_min_beacons=least)
    elif honor:
        if honor_grid:
            for pre in HONOR_STEPS:
                for tail in HONOR_STEPS:
                    yield replace(plan, honor_pre=pre, honor_tail=tail)
    elif target == 'Sandrone':
        cons = next(m.cons for m in members if m.name == target)
        for beams in (C1_FREE_BEAM_PLANS if free_beams else C1_BEAM_PLANS) if cons else ([3, 3], [3, 3, 3], [3, 3, 3, 3]):
            yield replace(plan, ca_beams=beams)
        for after in (0, 1, 2):
            yield replace(plan, sandrone_q_mode='ca', sandrone_q_after=after)
        if free_beams and cons:
            # Beam plan and Burst timing depend on each other, so free plans try them together.
            for beams in C1_FREE_BEAM_PLANS:
                for mode, after in (('ca', 0), ('ca', 1), ('skill', 0), ('skill', 1), ('start', 0)):
                    yield replace(plan, ca_beams=list(beams), sandrone_q_mode=mode, sandrone_q_after=after)
        yield replace(plan, sandrone_q_mode='start', sandrone_q_after=0)
        for after in (0, 1, 2):
            yield replace(plan, sandrone_q_mode='skill', sandrone_q_after=after)
    elif target == 'Vesna':
        yield replace(plan, vesna_q_early=not plan.vesna_q_early)
        for extra in (0, 1, 2):
            yield replace(plan, vesna_extra_normals=extra)
    if openings:
        for order in permutations(support):
            yield replace(plan, opening_order=list(order) + [target])
        if target == 'Vesna':
            for prime in ('CMC', 'Faruzan'):
                if prime in support:
                    yield replace(plan, opening_prime=prime)


# === Gear Search & Refinement Pipeline ========================================


def search_gear(ctx, gear, sweeps=1, rolled=False):
    best_score = ctx.dps(gear)
    for _ in range(sweeps):
        changed = False
        for i, m in enumerate(ctx.members):
            b = budget(ctx.roll_budget)
            n = m.name
            weapon_pool = (
                account_weapons(n, m.signature, ctx.scenario)
                if ctx.scenario.account
                else weapons_for(n, m.signature, ctx.scenario.allow_battle_pass)
            )
            set_pool = list(SETS_BY_ELEMENT[ELEMENT[n]]) + (['RW'] if ctx.scenario.account else [])
            wtype = character(n)['weapon_type']
            if wtype not in ('bow', 'catalyst') and 'WT' in set_pool:
                set_pool.remove('WT')
            if n != 'Mavuika':
                if 'OC' in set_pool:
                    set_pool.remove('OC')
                if 'Scroll' in set_pool:
                    set_pool.remove('Scroll')
            zero_energy = character(n)['energy_cost'] == 0
            sands = ['hp_pct', 'er', 'em'] if n == 'Vody' else (['atk_pct', 'em'] if zero_energy else ['atk_pct', 'em', 'er'])
            goblets = ['hp_pct', 'em', 'elemental'] if n == 'Vody' else ['atk_pct', 'em', 'elemental']
            circlets = ['hp_pct', 'cr', 'cd'] if n == 'Vody' else ['atk_pct', 'cr', 'cd', 'em']
            if n in HP_DAMAGE_KITS:
                sands.append('hp_pct')
                goblets.append('hp_pct')
                circlets.append('hp_pct')
            fields = [
                ('weapon', weapon_pool),
                ('artifact_set', set_pool),
                ('sands', sands),
                ('goblet', goblets),
                ('circlet', circlets),
            ]
            if not zero_energy:
                fields.append(('er_rolls', [x for x in (0, 4, 8, 10) if x <= b['max_per_type']]))
            for field, options in fields:
                original = copy.deepcopy(gear[i])
                best = copy.deepcopy(original)
                field_best = best_score
                if field == 'weapon' and (original.weapon not in weapon_pool or not weapon_room(original.weapon, gear, i, ctx.scenario)):
                    # Evict an illegal starting weapon (unowned or over copy limit) in favour of the best legal option.
                    field_best = -1.
                for option in options:
                    if field != 'er_rolls' and getattr(original, field) == option:
                        continue
                    if field == 'weapon' and not weapon_room(option, gear, i, ctx.scenario):
                        continue
                    candidates = [option]
                    for cand in candidates:
                        trial = copy.deepcopy(original)
                        if field == 'er_rolls':
                            trial.rolls['er'] = cand
                            quick_rolls(trial, ctx.roll_budget, name=n)
                        else:
                            setattr(trial, field, cand)
                        variants = [trial]
                        if field == 'artifact_set' and cand in ('BS', 'OC', 'MH') and trial.circlet == 'cr':
                            alt = copy.deepcopy(trial)
                            alt.circlet = 'cd'
                            variants.append(alt)
                        if field == 'weapon' and cand.startswith('Favonius') and trial.circlet != 'cr':
                            alt = copy.deepcopy(trial)
                            alt.circlet = 'cr'
                            variants.append(alt)
                        for variant in variants:
                            gear[i] = variant
                            value = ctx.dps(gear)
                            if value > field_best + 1e-5:
                                field_best = value
                                best_score = value
                                best = copy.deepcopy(variant)
                                changed = True
                gear[i] = best
        if not changed:
            break
    return gear


def policy_refit(alloc, best, scenario=BASELINE, quality='high'):
    """Tries each support and carry Burst cadence with that character's ER rolls re-chosen."""
    members = alloc.as_members()
    b = budget(quality)
    for n in sorted(best.plan.q_every):
        if n == 'Yae':
            continue
        i = sorted(alloc.names).index(n)
        for cadence in cadences_for(n):
            plan = replace(best.plan, q_every={**best.plan.q_every, n: cadence})
            ctx = FightContext(members, plan, scenario, quality)
            for er in ((0,) if cadence == 0 else tuple(x for x in (0, 4, 8, 10) if x <= b['max_per_type'])):
                gear = copy.deepcopy(best.gear)
                gear[i].rolls['er'] = er
                quick_rolls(gear[i], quality, name=n)
                r = _result(alloc, ctx, gear, best.stage)
                if r.dps > best.dps:
                    best = r
            if cadence in (1, WHEN_AVAILABLE) and best.gear[i].sands != 'er':
                gear = copy.deepcopy(best.gear)
                gear[i].sands = 'er'
                gear[i].rolls['er'] = min(10, b['max_per_type'])
                quick_rolls(gear[i], quality, name=n)
                r = _result(alloc, ctx, gear, best.stage)
                if r.dps > best.dps:
                    best = r
    return best


def rotation_er(tl, name, er_now, counted=None):
    """The ER a character needs for every Burst the rotation asked for in this fight: for each failed request, the Energy
    cost less flat refunds since the last Burst, over the particle Energy (before ER) received in that time. Largest over
    the failed requests; None when there is none, or when no particles arrive (ER can't help)."""
    counted = set(counted or ())
    cost = None
    flat = 0.
    raw = 0.
    need = None
    for e in getattr(tl, 'energy_events', []):
        if e['character'] != name or e['t'] >= tl.fight:
            continue
        if e['event'] == 'particle':
            bonus = e.get('er_bonus_energy', 0.)
            raw += (e['amount'] - bonus) / max(er_now, 1e-9)
            flat += bonus
        elif e['event'] == 'refund':
            flat += e['amount']
        elif e['event'] == 'burst':
            cost = -e['amount']
            flat = 0.
            raw = 0.
        elif e['event'] == 'missed_burst' and (e['t'], name) in counted:
            from .data import character
            c = cost or character(name)['energy_cost']
            if raw <= 0:
                continue
            need = max(need or 0., (c - flat) / raw)
    return need


def add_er_roll(g, quality='high'):
    """One more ER substat roll, taken from the most-stacked other substat, so the rest of the build's rolls are kept."""
    others = {k: v for k, v in g.rolls.items() if k != 'er' and v > 0}
    if others and sum(g.rolls.values()) >= budget(quality)['liquid']:
        k = max(others, key=others.get)
        g.rolls[k] -= 1
        if not g.rolls[k]:
            del g.rolls[k]
    g.rolls['er'] = g.rolls.get('er', 0) + 1


def fit_er(ctx, gear, quality='high'):
    """Scenario.require_bursts: the rotation sets the ER floor. Simulate, find each character whose planned Bursts fail,
    raise their ER to what the fight's Energy record says the rotation needs (ER rolls first, then an ER sands), and repeat
    (a Burst moved in time changes the fight) until none fail or nothing more can be done. ER is only ever raised, so the
    search can still add ER where it pays. Changes gear in place and returns it."""
    if not ctx.scenario.require_bursts:
        return gear
    _fit_er(ctx, gear, quality)
    return gear


def _fit_er(ctx, gear, quality):
    b = budget(quality)
    for _ in range(5):
        ev = ctx.ev(gear)
        tl = ev.tl
        counted = ev.counted_misses()
        short = sorted({n for _, n in counted})
        changed = False
        for n in short:
            i = ctx.names.index(n)
            g = gear[i]
            if g.artifact_stats is not None:
                continue
            er_now = base_stats(n, g, ctx.holder, quality)['er']
            need = rotation_er(tl, n, er_now, counted)
            if need is None:
                continue
            need = max(need * 1.005, er_now + 1e-6)   # just over the requirement; at least one step up
            while base_stats(n, g, ctx.holder, quality)['er'] < need:
                if g.rolls.get('er', 0) < b['max_per_type']:
                    add_er_roll(g, quality)
                elif g.sands != 'er':
                    g.sands = 'er'
                    g.rolls['er'] = 0
                    quick_rolls(g, quality, name=n)
                else:
                    break
                changed = True
        if not changed:
            return ev
    return ctx.ev(gear)


def _on_field_honor(plan):
    return plan.tsaritsa_mode == 'honor' and not plan.carry_mode and plan.mitya_mode != 'overload'


def honor_descent(alloc, members, seed, scenario=BASELINE, quality='high'):
    """Improve Honor timing around the saved timing and an independent second start."""
    plan = seed.plan
    if not _on_field_honor(plan):
        return seed

    def nearest(value):
        return min(range(len(HONOR_STEPS)), key=lambda i: abs(HONOR_STEPS[i] - value))

    def timed_plan(i, j):
        return replace(plan, honor_pre=HONOR_STEPS[i], honor_tail=HONOR_STEPS[j])

    scores = {}

    def score(point):
        if point not in scores:
            trial = timed_plan(*point)
            scores[point] = FightContext(members, trial, scenario, quality).dps(seed.gear)
        return scores[point]

    n = len(HONOR_STEPS)
    starts = (
        (nearest(plan.honor_pre), nearest(plan.honor_tail)),
        *((nearest(pre), nearest(tail)) for pre, tail in HONOR_STARTS),
    )
    for current in starts:
        while True:
            i, j = current
            neighbors = ((a, b) for a in range(max(0, i - 2), min(n, i + 3))
                         for b in range(max(0, j - 2), min(n, j + 3)))
            best = max(neighbors, key=score)
            if score(best) <= score(current):
                break
            current = best

    best = max(scores, key=scores.get)
    if scores[best] <= seed.dps:
        return seed
    ctx = FightContext(members, timed_plan(*best), scenario, quality)
    return _result(alloc, ctx, seed.gear, seed.stage)


def _refine_honor_timing(alloc, members, seed, best, scenario, quality):
    # Better support order or Burst cadence at the starting timing may lose once timing improves.
    # Search the seed's rotation as well, so the initial support arrangement still gets a timing pass.
    timed_seed = honor_descent(alloc, members, seed, scenario, quality)
    if best is seed:
        return timed_seed
    timed_best = honor_descent(alloc, members, best, scenario, quality)
    return max((timed_seed, timed_best), key=lambda r: r.dps)


def refine(alloc, seed, scenario=BASELINE, quality='high', deep=False):
    members = alloc.as_members()
    plan = lock_beams(copy.deepcopy(seed.plan), members, scenario)
    local_honor = not deep and _on_field_honor(plan)
    gear = [normalize_gear(g, quality) for g in seed.gear]
    ctx = FightContext(members, plan, scenario, quality)
    start = best = _result(alloc, ctx, gear, 'B')
    for p in rotation_trials(members, plan, openings=deep, free_beams=scenario.free_beams, honor_grid=not local_honor):
        ctx = FightContext(members, p, scenario, quality)
        r = _result(alloc, ctx, gear, 'B')
        if r.dps > best.dps:
            best = r
    if local_honor:
        best = _refine_honor_timing(alloc, members, start, best, scenario, quality)
    ctx = FightContext(members, best.plan, scenario, quality)
    gear = copy.deepcopy(best.gear)
    search_gear(ctx, gear, sweeps=2 if deep else 1)
    # Fit ER before optimizing remaining substats so require_bursts doesn't zero out every roll choice.
    fit_er(ctx, gear, quality)
    # Marginal stat rolls use one timeline; then the real CR/ER profile is replayed.
    previous = copy.deepcopy(gear)
    before = ctx.dps(gear)
    optimize_rolls(ctx.ev(gear), gear, passes=1)
    if ctx.dps(gear) < before:
        gear = previous
    result = _result(alloc, ctx, gear, 'B+' if deep else 'B')
    if result.dps > best.dps:
        best = result
    if deep:
        for alt in alt_gear_seeds(ctx):
            search_gear(ctx, alt, sweeps=1)
            fit_er(ctx, alt, quality)
            prev_alt = copy.deepcopy(alt)
            before_alt = ctx.dps(alt)
            optimize_rolls(ctx.ev(alt), alt, passes=1)
            if ctx.dps(alt) < before_alt:
                alt = prev_alt
            cand = _result(alloc, ctx, alt, 'B+')
            if cand.dps > best.dps:
                best = cand
    start = best
    for p in rotation_trials(members, start.plan, openings=deep, free_beams=scenario.free_beams,
                             honor_grid=not local_honor):
        ctx = FightContext(members, p, scenario, quality)
        r = _result(alloc, ctx, best.gear, best.stage)
        if r.dps > best.dps:
            best = r
    if local_honor:
        best = _refine_honor_timing(alloc, members, start, best, scenario, quality)
    best = policy_refit(alloc, best, scenario, quality)
    best = cadence_fit(alloc, best, scenario, quality)
    return best


def strip_er(g, quality='high', name=None):
    """The same build with no ER substat rolls and no ER sands (the freed rolls redistributed by quick_rolls)."""
    g = copy.deepcopy(g)
    g.rolls.pop('er', None)
    if g.sands == 'er':
        if name == 'Vody' or name in HP_DAMAGE_KITS or 'hp_pct' in (g.goblet, g.circlet):
            g.sands = 'hp_pct'
        elif name in ('Mitya', 'Sucrose', 'Mizuki') or g.circlet == 'em':
            g.sands = 'em'
        else:
            g.sands = 'atk_pct'
    quick_rolls(g, quality, name=name)
    return g


def er_sweep(ctx, base, i, quality='high'):
    """'Whenever available' ER for character i, coarse to fine: ER substat rolls at 0, 3, 6, 9 and the maximum, then one
    and two rolls either side of the two best; an ER sands is tried the same way only when the best was at the maximum rolls
    (more ER was still paying). Each roll count is the same build an every-roll sweep would score. Returns the two best."""
    top = budget(quality)['max_per_type']
    memo = {}

    def at(sands, k):
        if (sands, k) not in memo:
            g = copy.deepcopy(base)
            if sands != g[i].sands:
                g[i].sands = sands
                quick_rolls(g[i], quality, name=ctx.names[i])
            for _ in range(k):
                add_er_roll(g[i], quality)
            memo[(sands, k)] = (ctx.dps(g), g)
        return memo[(sands, k)]

    def sweep(sands):
        coarse = sorted({0, 3, 6, 9, top} & set(range(top + 1)))
        for k in sorted(coarse, key=lambda x: -at(sands, x)[0])[:2]:   # around the two best coarse points
            for x in (k - 2, k - 1, k + 1, k + 2):
                if 0 <= x <= top:
                    at(sands, x)
        return max((x for (s, x) in memo if s == sands), key=lambda x: at(sands, x)[0])

    if sweep(base[i].sands) == top and base[i].sands != 'er':
        sweep('er')
    return [g for _, g in sorted(memo.values(), key=lambda x: -x[0])[:2]]


def cadence_fit(alloc, best, scenario=BASELINE, quality='high'):
    """Scenario.require_bursts: for each Bursting character whose kit leaves the cadence to the team (burst_class 'test'),
    compare strict Bursts (ER raised to the rotation's threshold) with 'whenever available' (that character's ER swept one
    roll at a time, with and without an ER sands). Both keep everything else, and both get their other substats re-optimised
    (optimize_rolls, ER held), so the comparison is fair. Keeps whichever scores best; never returns a worse result."""
    if not scenario.require_bursts:
        return best
    members = alloc.as_members()
    b = budget(quality)
    names = sorted(alloc.names)
    for n in names:
        q = best.plan.q_every.get(n, 0)
        if q == 0 or burst_class(n) != 'test':
            continue
        i = names.index(n)
        options = []
        for cadence in ((q if q in (1, 2) else 1), WHEN_AVAILABLE):
            plan = replace(best.plan, q_every={**best.plan.q_every, n: cadence})
            ctx = FightContext(members, plan, scenario, quality)
            base = copy.deepcopy(best.gear)
            base[i] = strip_er(base[i], quality, name=n)
            if cadence != WHEN_AVAILABLE:
                trials = [fit_er(ctx, copy.deepcopy(base), quality)]
            else:
                trials = er_sweep(ctx, base, i, quality)
            for g in trials:
                g = fit_er(ctx, copy.deepcopy(g), quality)
                optimize_rolls(ctx.ev(g), g, passes=1)
                options.append(_result(alloc, ctx, g, best.stage))
        top = max(options, key=lambda r: r.dps)
        if top.dps > best.dps:
            best = top
    return best


def stage_a(alloc, scenario=BASELINE, roll_budget='high'):
    return screen(alloc, scenario=scenario, quality=roll_budget)[0]


def stage_b(alloc, scenario=BASELINE, roll_budget='high', shortlist=1, search_orders=True):
    return refine(alloc, stage_a(alloc, scenario, roll_budget), scenario, roll_budget, search_orders)


def finish_rolls(ctx, gear, passes=1):
    return optimize_rolls(ctx.ev(gear), gear, passes)


def gear_from_payload(names, payload):
    return [Gear(**payload[n]) for n in names]
