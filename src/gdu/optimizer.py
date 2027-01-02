"""Shared bounded search: live 120-second scoring, legal gear, ER and openings."""
from collections import OrderedDict
import copy
from dataclasses import asdict, dataclass, fields, replace
from functools import lru_cache
from itertools import combinations, permutations
from math import floor, inf, isfinite
from types import SimpleNamespace
import numpy as np
from .rotation import Member, Plan, Scenario, BASELINE, LOCKED_C1_BEAMS, default_plan, default_order, simulate, standard_plan, ENERGY_WEAPONS, PASSIVE_SETS, WHEN_AVAILABLE
from .characters import Allocation
from .constants import *
from .data import artifacts, character, has_nightsoul, scripted_names
from .evaluate import Gear, TeamEval, base_stats, optimize_char_rolls, optimize_rolls
from .artifacts import CRIT_SETS, budget, four_star_scales, roll_value
from .weapons import weapons_for, account_weapons, signature_of
from .energy import burst_income, burst_summary, short_burst_er
from .owned import search_cache
from .replay import FightMemory, with_er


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

_PLAN_FIELDS = tuple(fields(Plan))
_PLAN_SEQ_FIELDS = frozenset(('order', 'ca_beams', 'opening_order', 'catch_wait', 'revisit', 'vesna_combo', 'sandrone_combo'))
_PLAN_LIST_FIELDS = frozenset(('order', 'ca_beams', 'opening_order'))
_PLAN_DICT_FIELDS = frozenset(('q_every', 'opening_actions'))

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


def _freeze_plan_value(name, value):
    if name in _PLAN_DICT_FIELDS:
        return tuple(sorted(value.items()))
    if name in _PLAN_SEQ_FIELDS:
        return tuple(value)
    return value


def _thaw_plan_value(name, value):
    if name in _PLAN_DICT_FIELDS:
        return dict(value)
    if name in _PLAN_LIST_FIELDS:
        return list(value)
    return value


def plan_key(p):
    """Canonical hashable key covering every dataclass field of Plan."""
    return tuple((f.name, _freeze_plan_value(f.name, getattr(p, f.name))) for f in _PLAN_FIELDS)


def plan_from_key(key):
    """Reconstruct a Plan from plan_key()."""
    return Plan(**{name: _thaw_plan_value(name, value) for name, value in key})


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
    # Two concurrent searches can have different snapshots of the same account.
    # Refinements change energy grants, proc chance and cooldowns.
    account_key = ()
    if scenario.account:
        from .owned import talents, weapons
        refinements = weapons()
        levels = talents() if scenario.owned_talents else {}
        account_key = tuple((refinements.get(values[1]), tuple(sorted(levels.get(name, {}).items())))
                            for name, values in profile)
    key = (pkey, scenario, profile, account_key)
    if key in team:
        team.move_to_end(key)
        return team[key]
    tl = _same_fight(team, key)
    if tl is None:
        talents_key = tuple(levels for _, levels in account_key)
        memory = _memory((tkey, pkey, scenario, talents_key))
        tl = simulate([Member(n, c, s) for n, c, s in cons], plan_from_key(pkey), scenario, dict(profile), memory)
    team[key] = tl
    if len(team) > TEAM_CACHE:
        team.popitem(last=False)
    return tl


# Fights that may differ only in ER are redone from their Energy record (gdu.replay). The newest few are tried.
ER_REPLAYS = 6
_MEMORIES = OrderedDict()


def _same_fight(team, key):
    """A cached fight redone with this ER, when nothing but ER changed and every Burst keeps its outcome."""
    pkey, scenario, profile, account_key = key
    er = {name: values[0] for name, values in profile}
    rest = tuple(values[1:] for _, values in profile)
    tried = 0
    for (pkey2, scenario2, profile2, account2), tl in reversed(team.items()):
        if pkey2 != pkey or account2 != account_key or scenario2 != scenario:
            continue
        if tuple(values[1:] for _, values in profile2) != rest:
            continue
        replayed = with_er(tl, er)
        if replayed is not None:
            return replayed
        tried += 1
        if tried == ER_REPLAYS:
            break
    return None


def _memory(key):
    """The hit memory for one team, plan and scenario. Two are kept, for paired moves."""
    memory = _MEMORIES.get(key)
    if memory is None:
        memory = _MEMORIES[key] = FightMemory()
        while len(_MEMORIES) > 2:
            _MEMORIES.popitem(last=False)
    else:
        _MEMORIES.move_to_end(key)
    return memory


def _timeline_clear():
    _TEAMS.clear()
    _MEMORIES.clear()
_timeline.cache_clear = _timeline_clear


# === FightContext =============================================================


def _copy_theory_gear(gear):
    """Detach mutable theory rolls while retaining exact artifacts as supplied."""
    return [replace(g, rolls=g.rolls.copy()) if g.artifact_stats is None else g for g in gear]


class FightContext:
    def __init__(self, members, plan, scenario=BASELINE, roll_budget='high', *, opening_caps=None):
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
        self._opening_caps = None if opening_caps is None else dict(opening_caps)
        self._account_snapshot = None

    def _refresh_account(self):
        """Retire cached evaluators and ER caps when a long-lived context sees a new account."""
        if not self.scenario.account:
            return
        from .owned import talents, weapons

        levels = talents() if self.scenario.owned_talents else {}
        # Include non-Energy weapons too. Their passives can change while the timeline stays identical.
        refs = weapons()
        talents_key = tuple(tuple(sorted(levels.get(n, {}).items())) for n in self.names)
        if (refs, talents_key) != self._account_snapshot:
            self._ev_cache.clear()
            self._er_cap_cache.clear()
            self._account_snapshot = (refs.copy(), talents_key)

    def uses_burst(self, name):
        return bool(self.plan.q_every.get(name, 0))

    def profile_key(self, gear):
        ans = []
        for member, g in zip(self.members, gear):
            name = member.name
            b = base_stats(name, g, self.holder, self.roll_budget)
            weapon = g.weapon if g.weapon in ENERGY_WEAPONS else None
            cr = round(b['cr'], 6) if weapon and weapon.startswith('Favonius') else 0.
            matters = (cr and g.artifact_set in CRIT_SETS) or g.artifact_set == 'Scroll' or g.artifact_set in PASSIVE_SETS
            aset = g.artifact_set if matters else ''
            if 'Scroll' in g.mixed_pairs:
                aset = 'Scroll'  # Only the 2pc refund affects the event queue.
            values = (round(b['er'], 6), weapon, cr, aset)
            if name == 'Mizuki' and cr and member.cons >= 6:
                values += (b['em'],)
            ans.append((name, values))
        return tuple(ans)

    def er_cap(self, gear):
        """Return the supplied opening policy or maximum ER for these weapons and artifact sets."""
        self._refresh_account()
        if self._opening_caps is not None:
            return self._opening_caps.copy()
        out = {}
        b = budget(self.roll_budget)
        for name, g in zip(self.names, gear):
            # The selected pieces cannot set their own opening exemption.
            # Use the same weapon and theory budget for exact and theory gear.
            key = (name, g.weapon, g.artifact_set)
            if key not in self._er_cap_cache:
                top = Gear(g.weapon, g.artifact_set or 'ATK2', sands='er', rolls={'er': b['max_per_type']})
                self._er_cap_cache[key] = base_stats(name, top, self.holder, self.roll_budget)['er']
                if len(self._er_cap_cache) > TEAM_CACHE:
                    self._er_cap_cache.pop(next(iter(self._er_cap_cache)))
            out[name] = self._er_cap_cache[key]
            if not g.artifact_set:
                out[name] += g.mixed_set_er
        return out

    def ev(self, gear):
        if self.scenario.require_bursts or self._opening_caps is not None:
            caps = self.er_cap(gear)  # Also refreshes the account.
        else:
            self._refresh_account()
            caps = None
        profile = self.profile_key(gear)
        if profile not in self._ev_cache:
            geometry = replace(self.scenario, base_bonus='highest', name='geometry')
            tl = _timeline(self.cons_key, self.plan_key, geometry, profile)
            self._ev_cache[profile] = TeamEval(tl, self.scenario, self.roll_budget)
            if len(self._ev_cache) > 8:
                self._ev_cache.pop(next(iter(self._ev_cache)))
        if caps is not None:
            self._ev_cache[profile].er_cap = caps
        return self._ev_cache[profile]

    def fitted_eval(self, gear):
        """Return the scored gear and its evaluator, fitting ER without changing the caller's gear."""
        if self.scenario.require_bursts:
            gear = _copy_theory_gear(gear)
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
# Weapons per member and sweep that get a full artifact rebuild, besides the held one and Favonius.
WEAPON_REBUILDS = 3
# Weapons and sets per member that survive a quick look without refitted rolls. Measured 2026-12-22 on 32 characters in eight
# teams: the best refitted weapon was always in the quick top three, and the refitted top three were always in the quick top eight.
QUICK_KEEP = 8
# How far behind the best build an alternative start may be after one sweep and still be searched further.
ALT_START_MARGIN = .03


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
    DENDRO: ['DM', 'ES', 'GT', 'Scroll', 'ToM', 'NO', 'HotF', 'ATK2', 'GD', 'INS', 'EoSF'],
}
# Sets that suit only some kits: attackers, plungers, shielded or HP-losing characters. None means any element. The search ranks
# all of them once per character and keeps the best few (_set_shortlist). Left out: four-star sets, whose lower stats cost more
# than their bonuses bring, and sets whose bonus does nothing in this engine.
EXTRA_SETS = {
    'Glad': None, 'SR': None, 'EoO': None, 'RB': None, 'TS': None, 'LW': None, 'Verm': None, 'VG': None, 'LNO': None, 'AP': None,
    'DM': None, 'SMS': None, 'NotSU': None, 'AMM': None, 'FoPL': None, 'UR': None, 'FHW': None, 'PF': None, 'CG': None,
    'HoD': HYDRO, 'ND': HYDRO, 'CW': PYRO, 'DPC': ANEMO, 'FDG': CRYO, 'NW': GEO, 'HOD': GEO,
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
DEF_DAMAGE_KITS = set()
ATK_SUPPORT_KITS = {'Shenhe', 'Xianyun'}
# Characters described by data (gdu.kits.scripted) bring their own starting gear.
for _name in scripted_names():
    _start = character(_name)['gear']
    DEFAULT_WEAPONS[_name] = _start['weapon']
    GEAR_STARTS[_name] = _start['set'], _start['sands'], _start['goblet'], _start['circlet']
    if _start['scales'] == 'hp':
        HP_DAMAGE_KITS.add(_name)
    elif _start['scales'] == 'def':
        DEF_DAMAGE_KITS.add(_name)


def main_scaling(name, g):
    """'hp_pct', 'def_pct' or 'atk_pct' when a build is built around that stat, otherwise None."""
    if name == 'Vody' or name in HP_DAMAGE_KITS or 'hp_pct' in (g.sands, g.goblet, g.circlet):
        return 'hp_pct'
    if name in DEF_DAMAGE_KITS or 'def_pct' in (g.sands, g.goblet, g.circlet):
        return 'def_pct'
    if name in ATK_SUPPORT_KITS or g.sands == g.goblet == g.circlet == 'atk_pct':
        return 'atk_pct'
    return None


def normalize_gear(g, quality='high', name=None):
    g = copy.deepcopy(g)
    b = budget(quality)
    values = {k: min(b['max_per_type'], max(0, int(v))) for k, v in g.rolls.items()}
    if sum(values.values()) > b['liquid']:
        factor = b['liquid'] / sum(values.values())
        values = {k: int(v * factor) for k, v in values.items()}
    built_on = main_scaling(name, g)
    fill_order = (
        (built_on, 'cd', 'cr', 'em') if built_on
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
    built_on = main_scaling(name, g)
    order = (
        (built_on, 'cd', 'cr', 'em') if built_on
        else ('em', 'cd', 'cr', 'atk_pct') if g.circlet == 'em'
        else ('cd', 'cr', 'atk_pct', 'em')
    )
    for k in order:
        value = min(b['max_per_type'], (left + 1) // 2 if k == 'cd' and g.circlet != 'em' and not built_on else left)
        g.rolls[k] = value
        left -= value
        if left <= 0:
            break
    g.rolls = {k: v for k, v in g.rolls.items() if v}


def initial_gear(ctx):
    furnace = next((n for n in ('CMC', 'Danica', 'Alyosha', 'Odette', 'Tsaritsa', 'Diona', 'Valeriy', 'Mitya') if n in ctx.names), None)
    options = [_weapon_pool(ctx.scenario, m) for m in ctx.members]
    preferred = [signature_of(m.name) if m.name in GEAR_STARTS and m.signature else DEFAULT_WEAPONS[m.name]
                 for m in ctx.members]
    _, weapons = weapon_choices(ctx.members, ctx.scenario, options, preferred)
    ans = []
    for m, name in zip(ctx.members, weapons):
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
        elif m.name in DEF_DAMAGE_KITS:
            limits = budget(ctx.roll_budget)
            g.rolls['def_pct'] = min(6, limits['max_per_type'], limits['liquid'] - g.rolls['er'])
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
        pool = _weapon_pool(ctx.scenario, m)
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
    for p, gear in seeds:
        trial = [normalize_gear(g, quality) for g in gear]
        _legal_start(ctx, trial, None)
        candidates.append((p, trial))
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


VALID_OPENING_ACTIONS = frozenset((
    'setup_then_burst', 'defer_burst', 'short_tail_0', 'short_tail_3', 'short_tail_5', 'short_field',
))


def validate_opening(members, plan) -> None:
    """Validate opening_order and opening_actions, rejecting dropped required cycle-0 Bursts and illegal swaps."""
    names = {m.name for m in members}
    cycle0 = list(plan.opening_order) if plan.opening_order else list(plan.order)
    if plan.opening_prime:
        if plan.opening_prime not in names:
            raise ValueError(f'Unknown opening_prime character: {plan.opening_prime}')
        cycle0 = [plan.opening_prime] + cycle0
    for name in cycle0:
        if name not in names:
            raise ValueError(f'Unknown character in opening_order: {name}')
    for a, b in zip(cycle0, cycle0[1:]):
        if a == b:
            raise ValueError(f'Adjacent duplicate visit in opening_order: {a}')
    for name, action in plan.opening_actions.items():
        if name not in names:
            raise ValueError(f'Unknown character in opening_actions: {name}')
        if action not in VALID_OPENING_ACTIONS:
            raise ValueError(f'Unknown opening action for {name}: {action}')
        if action in ('setup_then_burst', 'defer_burst') and cycle0.count(name) < 2:
            raise ValueError(f'Opening action {action} for {name} requires two visits in cycle 0')
    if plan.opening_order or plan.opening_actions:
        visited = set(cycle0)
        for name in sorted(names):
            every = plan.q_every.get(name, 1)
            if every > 0 and name not in visited:
                raise ValueError(f'Opener silently drops required cycle-0 Burst for {name}')


def opening_trials(members, plan):
    """Generate distinct legal opener-only variants (#12) holding the repeating plan fixed."""
    names = [m.name for m in members]
    order = list(plan.order)
    target = (
        plan.carry_mode if plan.carry_mode else
        'Mitya' if plan.mitya_mode == 'overload' else
        'Tsaritsa' if plan.tsaritsa_mode == 'honor' else
        'Vesna' if 'Vesna' in names else
        'Sandrone' if 'Sandrone' in names else
        order[-1]
    )
    supports = [n for n in order if n != target]
    raw = [replace(plan, opening_order=[], opening_actions={})]
    # Split Danica opener: Danica sets anchor, another support acts, Danica returns for Entry+Burst.
    if 'Danica' in supports:
        other_sups = [n for n in supports if n != 'Danica']
        for mid in other_sups:
            rest = [n for n in other_sups if n != mid]
            split_order = ['Danica', mid, 'Danica', *rest, target]
            raw.append(replace(plan, opening_order=split_order, opening_actions={'Danica': 'setup_then_burst'}))
            if plan.tsaritsa_mode == 'honor' and plan.honor_tail > 0:
                for tail_tag in ('short_tail_0', 'short_tail_3'):
                    raw.append(replace(
                        plan, opening_order=split_order,
                        opening_actions={'Danica': 'setup_then_burst', 'Tsaritsa': tail_tag},
                    ))
            if len(rest) >= 1:
                split_late = ['Danica', *other_sups, 'Danica', target]
                raw.append(replace(plan, opening_order=split_late, opening_actions={'Danica': 'setup_then_burst'}))
    # Shorter opener: cap opening carry tail/field or omit a zero-Burst support from cycle 0.
    if plan.tsaritsa_mode == 'honor' and plan.honor_tail > 0:
        for tail_tag, cap in (('short_tail_0', 0), ('short_tail_3', 3), ('short_tail_5', 5)):
            if cap < plan.honor_tail:
                raw.append(replace(plan, opening_order=list(order), opening_actions={'Tsaritsa': tail_tag}))
    if plan.mitya_mode == 'overload' and plan.mitya_field_s > 6.0:
        raw.append(replace(plan, opening_order=list(order), opening_actions={'Mitya': 'short_field'}))
    for sup in supports:
        if plan.q_every.get(sup, 1) == 0:
            shorter = [n for n in order if n != sup]
            raw.append(replace(plan, opening_order=shorter, opening_actions={}))

    seen = set()
    for cand in raw:
        try:
            validate_opening(members, cand)
        except ValueError:
            continue
        key = plan_key(cand)
        if key not in seen:
            seen.add(key)
            yield cand


def standard_rotation(members, scenario, gear=None):
    """rotation.standard_plan, with Danica swapping back early in the first rotation when that deals more damage.

    Her Skill only sets up the anchor. Swapping back to her after a teammate's hits sets off Will to Protect, so players do it
    right away instead of a rotation later. Each such opener is compared with the plain order on gear, or on starting gear with
    its Energy Recharge fitted when gear is None. Teams without Danica as a support get standard_plan unchanged.
    """
    plan = standard_plan(members)
    early = [p for p in opening_trials(members, plan) if p.opening_actions == {'Danica': 'setup_then_burst'}]
    if not early:
        return plan
    scenario = replace(scenario, require_bursts=False)

    def score(trial):
        ctx = FightContext(members, trial, scenario)
        return ctx.dps(gear if gear is not None else _rebalance(ctx, initial_gear(ctx)))

    return max([plan, *early], key=score)


def revisit_trials(members, plan):
    """Generate bounded mid-rotation support revisit plans (#13), keeping the uninterrupted turn."""
    names = {m.name for m in members}
    raw = [replace(plan, revisit=())]
    if plan.mitya_mode == 'overload' and 'Mitya' in names:
        supports = [n for n in plan.order if n != 'Mitya']
        for sup in supports:
            actions = ('skill_or_n1', 'skill_if_ready', 'n1', 'skill') if sup == 'Sucrose' else ('skill_if_ready',)
            boundaries = (1, 2) if sup == 'Sucrose' else (1,)
            for action in actions:
                for boundary in boundaries:
                    raw.append(replace(plan, revisit=('Mitya', sup, action, boundary)))
    seen = set()
    for cand in raw:
        key = plan_key(cand)
        if key not in seen:
            seen.add(key)
            yield cand


def carry_combo_trials(members, plan, *, free_beams=False):
    """Generate legal carry combo variants (#14) for Vesna and Sandrone, keeping the default combo."""
    from .kits.sandrone import sandrone_combo_variants
    from .kits.vesna import vesna_combo_variants

    names = {m.name for m in members}
    raw = []
    if 'Vesna' in names and not plan.carry_mode:
        cons = next(m.cons for m in members if m.name == 'Vesna')
        use_q = bool(plan.q_every.get('Vesna', 1))
        raw.append(replace(plan, vesna_combo=()))
        for combo in vesna_combo_variants(cons, use_q=use_q):
            raw.append(replace(plan, vesna_combo=combo))
    elif 'Sandrone' in names and not plan.carry_mode:
        use_q = bool(plan.q_every.get('Sandrone', 1))
        raw.append(replace(plan, sandrone_combo=()))
        for combo in sandrone_combo_variants(plan.ca_beams, use_q=use_q):
            raw.append(replace(plan, sandrone_combo=combo))
    seen = set()
    for cand in raw:
        if 'Sandrone' in cand.order and cand.q_every.get('Sandrone', 1) and not cand.has_sandrone_burst_slot():
            continue
        key = plan_key(cand)
        if key not in seen:
            seen.add(key)
            yield cand


def rotation_trials(members, plan, openings=True, free_beams=False, *, honor_grid=True,
                    valeriy_orders=True, opener_search=False, revisit_search=False, combo_search=False):
    """Try each distinct rotation once. Fast refinement searches Honor timing separately."""
    seen = set()
    for trial in _rotation_trials(members, plan, openings, free_beams, honor_grid,
                                  valeriy_orders=valeriy_orders, opener_search=opener_search,
                                  revisit_search=revisit_search, combo_search=combo_search):
        if 'Sandrone' in trial.order and trial.q_every.get('Sandrone', 1) and not trial.has_sandrone_burst_slot():
            continue
        key = plan_key(trial)
        if key not in seen:
            seen.add(key)
            yield trial


def _rotation_trials(members, plan, openings, free_beams, honor_grid, *,
                     valeriy_orders=True, opener_search=False, revisit_search=False, combo_search=False):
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
        if valeriy_orders and 'Valeriy' in plan.order:
            yield replace(plan, valeriy_burst_last=not plan.valeriy_burst_last)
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
        if opener_search:
            yield from opening_trials(members, plan)
        return
    honor = plan.tsaritsa_mode == 'honor'
    overload = plan.mitya_mode == 'overload'
    member_names = {m.name for m in members}
    target = (
        'Mitya' if overload else
        'Tsaritsa' if honor else
        'Vesna' if 'Vesna' in member_names else
        'Sandrone' if 'Sandrone' in member_names else
        plan.order[-1]
    )
    support = [n for n in plan.order if n != target]
    for order in permutations(support):
        yield replace(plan, order=list(order) + [target])
    for n in plan.q_every:
        if n == 'Yae':
            continue
        for cadence in cadences_for(n):
            if cadence != plan.q_every[n]:
                yield replace(plan, q_every={**plan.q_every, n: cadence})
    if valeriy_orders and 'Valeriy' in plan.order:
        yield replace(plan, valeriy_burst_last=not plan.valeriy_burst_last)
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
    elif target == 'Sandrone' and 'Sandrone' in member_names:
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
    if opener_search:
        yield from opening_trials(members, plan)
    if revisit_search:
        yield from revisit_trials(members, plan)
    if combo_search:
        yield from carry_combo_trials(members, plan, free_beams=free_beams)


# === Gear Search & Refinement Pipeline ========================================


def _weapon_pool(sc, member):
    if sc.account:
        return account_weapons(member.name, member.signature, sc)
    return [w for w in weapons_for(member.name, member.signature, sc.allow_battle_pass)
            if w not in sc.banned_weapons]


# Shared team buffs and Viridescent Venerer's resistance reduction.
HANDOFF_SETS = frozenset(('HotF', 'ToM', 'NO', 'INS', 'ES', 'VV', 'DM', 'SMS', 'CG'))


def allowed_sets(name, scenario):
    """Artifact sets considered by both the theory and inventory searches."""
    sets = list(SETS_BY_ELEMENT[ELEMENT[name]]) + (['RW'] if scenario.account or name in HEXEREI else [])
    wtype = character(name)['weapon_type']
    for key, element in EXTRA_SETS.items():
        if key == 'CG' and name not in HEXEREI:
            continue
        rules = artifacts()['sets'][key].get('rules', ())
        if element in (None, ELEMENT[name]) and all(wtype in rule.get('weapons', (wtype,)) for rule in rules):
            if key not in sets:
                sets.append(key)
    # The set a scripted character is known for, and the Natlan sets, are tried whatever the character's element is.
    known = [character(name)['gear']['set']] if name in scripted_names() else []
    if has_nightsoul(name):
        known += ['OC', 'Scroll']
    sets += [s for s in known if s not in sets]
    if character(name)['weapon_type'] not in ('bow', 'catalyst'):
        sets = [s for s in sets if s != 'WT']
    if not has_nightsoul(name):
        sets = [s for s in sets if s not in ('OC', 'Scroll')]
    return sets


def _artifact_fields(ctx, n, set_options=None):
    sets = set_options[n] if set_options and n in set_options else allowed_sets(n, ctx.scenario)
    zero_energy = character(n)['energy_cost'] == 0
    sands = ['hp_pct' if n == 'Vody' else 'atk_pct', 'em']
    if not zero_energy:
        sands.append('er')
    goblets = ['hp_pct' if n == 'Vody' else 'atk_pct', 'em', 'elemental']
    if character(n).get('gear', {}).get('goblet') == 'phys':
        goblets.append('phys')
    circlets = ['hp_pct', 'cr', 'cd'] if n == 'Vody' else ['atk_pct', 'cr', 'cd', 'em']
    extra = 'hp_pct' if n in HP_DAMAGE_KITS else 'def_pct' if n in DEF_DAMAGE_KITS else None
    if extra:
        for field in (sands, goblets, circlets):
            field.append(extra)
    yield 'artifact_set', sets
    yield 'sands', sands
    yield 'goblet', goblets
    yield 'circlet', circlets
    # Flexible Bursts can benefit from more ER than the strict floor.
    if not zero_energy and (not ctx.scenario.require_bursts or ctx.plan.q_every.get(n) == WHEN_AVAILABLE):
        yield 'er_rolls', [x for x in (0, 4, 8, 10) if x <= budget(ctx.roll_budget)['max_per_type']]


def _score_build(ctx, gear):
    """Rank actual builds. On a tied boss kill frame, prefer higher sustained damage."""
    ev = ctx.ev(gear)
    score = ev.dps(gear)
    if not score and ctx.scenario.require_bursts:
        # If several characters cannot pay yet, let a partial repair lead to a feasible team.
        return (0., -ev.missed_bursts() - len(ev.unreliable_favonius()))
    return (score, float(ev.damage(gear).sum()) if score and ctx.scenario.boss else 0.)


def _rebalance(ctx, gear):
    """Repair deficits, then try returning excess ER rolls to damage across the team.

    A changed cast, Favonius proc or funnel can change the ledger again. Compare the
    replayed result with the original paid build so a local floor never invalidates it.
    """
    fitted, ev = ctx.fitted_eval(gear)
    if not ctx.scenario.require_bursts or ev.counted_misses() or ev.unreliable_favonius():
        return fitted
    floors = energy_requirements(ctx, fitted)
    trial = list(fitted)
    for i, (n, g) in enumerate(zip(ctx.names, fitted)):
        rolls = g.rolls.get('er', 0)
        if not rolls or g.artifact_stats is not None or ctx.plan.q_every.get(n) == WHEN_AVAILABLE:
            continue
        step = roll_value('er') * four_star_scales(g.artifact_set)[2]
        excess = ev.tl.er_profile[n] - floors.get(n, 1.)
        if excess <= 0:
            continue
        refund = min(rolls, int((excess + 1e-7) / step))
        if refund > 0:
            piece = replace(g, rolls={**g.rolls, 'er': rolls - refund})
            trial[i] = normalize_gear(piece, ctx.roll_budget, n)
    if trial != fitted:
        trial, _ = ctx.fitted_eval(trial)
        if _score_build(ctx, trial) >= _score_build(ctx, fitted):
            return trial
    return fitted


def _weapon_trial(ctx, gear, i, weapon, fields, *, deep=False):
    """Optimize a complete artifact build for one weapon before comparing weapons."""
    name = ctx.names[i]

    def evaluate(team, piece):
        trial = list(team)
        trial[i] = piece
        if ctx.scenario.require_bursts and ctx.profile_key(trial) != ctx.profile_key(team):
            trial = _rebalance(ctx, trial)
        return _score_build(ctx, trial), trial

    def fit_rolls(team):
        # Boss kills land on discrete frames. Propose rolls with continuous damage,
        # then replay the actual objective with the new Favonius CR and ER profile.
        proposal = list(team)
        proposal[i] = replace(team[i], rolls=team[i].rolls.copy())
        ev = ctx.ev(team)
        if ctx.scenario.boss:
            ev = copy.copy(ev)
            ev.scenario = replace(ctx.scenario, boss='')
        optimize_char_rolls(ev, proposal, i)
        return evaluate(team, proposal[i])

    start = replace(gear[i], weapon=weapon)
    score, best = evaluate(gear, start)
    if weapon.startswith('Favonius') and start.circlet != 'cr':
        value, trial = evaluate(gear, replace(start, circlet='cr'))
        if value > score:
            score, best = value, trial
    for sweep in range(2 if deep else 1):
        previous = score
        for field, options in fields:
            base = best
            original = base[i]
            runner_up = None
            for option in options:
                if field == 'er_rolls':
                    piece = replace(original, rolls={'er': option})
                    quick_rolls(piece, ctx.roll_budget, name=name)
                elif getattr(original, field) == option:
                    continue
                else:
                    piece = replace(original, **{field: option})
                variants = [piece]
                if field == 'artifact_set' and option in ('BS', 'OC', 'MH', 'Starspark') and piece.circlet == 'cr':
                    variants.append(replace(piece, circlet='cd'))
                for variant in variants:
                    value, trial = evaluate(base, variant)
                    if value > score:
                        runner_up = score, best
                        score, best = value, trial
                    elif runner_up is None or value > runner_up[0]:
                        runner_up = value, trial
            # A different main stat may need its own roll distribution to win.
            # Bound the extra work to one alternative per slot on the first sweep.
            if deep and sweep == 0 and field in ('sands', 'goblet', 'circlet') and runner_up and runner_up[0][0] > 0:
                value, trial = fit_rolls(runner_up[1])
                if value > score:
                    score, best = value, trial

        if score[0] > 0:
            value, trial = fit_rolls(best)
            if value > score:
                score, best = value, trial
        if score <= previous:
            break
    return score, best


def _quick_scores(ctx, gear, i, field, options):
    """Score each option on the current artifacts and rolls, with either CRIT circlet."""
    out = {}
    for option in options:
        out[option] = (-1., 0.)
        for circlet in dict.fromkeys((gear[i].circlet, 'cr', 'cd')):
            trial = list(gear)
            trial[i] = replace(gear[i], **{field: option, 'circlet': circlet})
            if ctx.scenario.require_bursts and ctx.profile_key(trial) != ctx.profile_key(gear):
                trial = _rebalance(ctx, trial)
            out[option] = max(out[option], _score_build(ctx, trial))
    return out


def _set_shortlist(ctx, gear, i, fields, ranking):
    """The slot options with only the sets worth trying: the best quick scores, team-buff sets and the current one."""
    sets = dict(fields).get('artifact_set', ())
    if len(sets) <= QUICK_KEEP:
        return fields
    if ('sets', i) not in ranking:
        scores = _quick_scores(ctx, gear, i, 'artifact_set', sets)
        ranking['sets', i] = set(sorted(sets, key=scores.get, reverse=True)[:QUICK_KEEP])
    keep = ranking['sets', i] | HANDOFF_SETS | {gear[i].artifact_set}
    return [(field, [x for x in options if x in keep] if field == 'artifact_set' else options) for field, options in fields]


def _weapon_shortlist(ctx, gear, i, legal, fields, ranking):
    """Weapons worth a full artifact rebuild for this member, best estimate first.

    Take a quick look at every weapon, then screen the best of them on the current
    artifacts with refitted rolls and either CRIT circlet, since a weapon's own
    CRIT stat often flips that choice. The
    held weapon and Favonius always stay: Favonius pays for teammates, whose
    artifacts the screen leaves alone. ranking keeps the screen's order for the
    rest of this gear search, until a teammate takes or frees a weapon.
    """
    if len(legal) <= WEAPON_REBUILDS + 1:
        return legal
    key = i, tuple(legal)
    if key not in ranking:
        circlets = [x for x in dict(fields)['circlet'] if x in ('cr', 'cd')]
        quick = _quick_scores(ctx, gear, i, 'weapon', legal)
        order = sorted(legal, key=quick.get, reverse=True)
        screened = {w: _weapon_trial(ctx, gear, i, w, [('circlet', circlets)])[0] for w in order[:QUICK_KEEP]}
        ranking[key] = sorted(screened, key=screened.get, reverse=True) + order[QUICK_KEEP:]
    ranked = ranking[key]
    keep = ranked[:WEAPON_REBUILDS]
    return [w for w in ranked if w in keep or w == gear[i].weapon or w.startswith('Favonius')]


def weapon_choices(members, scenario, options, seed=None, fixed_weapons=None):
    """Return legal pools and a complete assignment, preferring the current weapons."""
    if fixed_weapons is True:
        if seed is None:
            raise ValueError('Fixed weapons require a weapon for each character.')
        fixed_weapons = {m.name: w for m, w in zip(members, seed)}
    fixed_weapons = fixed_weapons or {}
    unknown = set(fixed_weapons) - {m.name for m in members}
    if unknown:
        raise ValueError(f'Unknown fixed weapon holders: {sorted(unknown)}')
    pools = []
    for i, (m, pool) in enumerate(zip(members, options)):
        if m.name in fixed_weapons:
            w = fixed_weapons[m.name]
            if w not in pool:
                raise ValueError(f'No legal weapon assignment. {w} is not available for {m.name}')
            pool = [w]
        if seed:
            pool = sorted(pool, key=lambda w: w != seed[i])
        pools.append(pool)

    picked = []

    def assign(i):
        if i == len(members):
            return True
        for w in pools[i]:
            if weapon_room(w, picked, i, scenario):
                picked.append(Gear(w, ''))
                if assign(i + 1):
                    return True
                picked.pop()
        return False

    if not assign(0):
        raise ValueError('No legal weapon assignment for this team. Check owned weapons and copy counts.')
    return pools, [g.weapon for g in picked]


def can_equip_weapons(members, scenario):
    """Check stock before submitting an allocation to a batch search."""
    options = [_weapon_pool(scenario, m) for m in members]
    try:
        weapon_choices(members, scenario, options)
    except ValueError:
        return False
    return True


def _legal_start(ctx, gear, fixed_weapons, set_options=None):
    """Start inside the permitted pools, including when a saved seed uses an excluded set."""
    for name, choices in (set_options or {}).items():
        if name not in ctx.names:
            raise ValueError(f'Unknown artifact set holder: {name}')
        legal = allowed_sets(name, ctx.scenario)
        if isinstance(choices, str) or not choices or any(key not in legal for key in choices):
            raise ValueError(f'Invalid artifact set options for {name}: {choices}')
        i = ctx.names.index(name)
        if gear[i].artifact_set not in choices:
            if gear[i].artifact_stats is not None:
                raise ValueError(f'Cannot replace a set on fixed artifacts for {name}')
            gear[i] = replace(gear[i], artifact_set=choices[0])
    options = [_weapon_pool(ctx.scenario, m) for m in ctx.members]
    pools, picked = weapon_choices(ctx.members, ctx.scenario, options, [g.weapon for g in gear], fixed_weapons)
    gear[:] = [replace(g, weapon=w) for g, w in zip(gear, picked)]
    return pools


@search_cache()
def search_gear(ctx, gear, sweeps=6, rolled=False, *, fixed_weapons=None, set_options=None, deep=False):
    """Fixed rotation coordinate ascent. Mutate gear only with a whole paid team."""
    pools = _legal_start(ctx, gear, fixed_weapons, set_options)
    fields = [list(_artifact_fields(ctx, n, set_options)) for n in ctx.names]
    gear[:] = _rebalance(ctx, gear)
    score = _score_build(ctx, gear)
    settled = set()  # Members whose last visit found nothing on this exact team.
    ranking = {}
    for _ in range(sweeps):
        changed = False
        for i, pool in enumerate(pools):
            if i in settled:
                continue
            legal = [w for w in pool if weapon_room(w, gear, i, ctx.scenario)]
            if not legal:
                raise ValueError(f'No legal weapon available for {ctx.names[i]}')
            winner = gear
            top = score if gear[i].weapon in legal else (-1., 0.)
            slots = _set_shortlist(ctx, gear, i, fields[i], ranking)
            for weapon in _weapon_shortlist(ctx, gear, i, legal, slots, ranking):
                value, trial = _weapon_trial(ctx, gear, i, weapon, slots)
                if value > top:
                    top, winner = value, trial
            if deep:
                # The extra roll fits rarely reorder weapons, so only the leader gets them.
                value, trial = _weapon_trial(ctx, winner, i, winner[i].weapon, slots, deep=True)
                if value > top:
                    top, winner = value, trial
            if winner is not gear:
                gear[:] = winner
                score = top
                changed = True
                settled.clear()
            else:
                settled.add(i)
        if not changed:
            break
    return gear


def keeps_opening(ctx, incumbent, proposal):
    """A set transfer cannot waive a payable opening by lowering the wearer's ER ceiling."""
    if not ctx.scenario.require_bursts:
        return True
    return not ctx.ev(proposal)._counted_misses(ctx.er_cap(incumbent))


def theory_handoff(ctx, gear, set_options=None):
    """Try moving a team buff and rebuilding both wearers on their new sets.

    Screen all legal exchanges, then refit the best two (a search budget).
    Weapons and the other members' sets stay fixed. Energy is paid team-wide.
    """
    if any(g.artifact_stats is not None for g in gear):
        return gear
    fields = [dict(_artifact_fields(ctx, n, set_options)) for n in ctx.names]
    best = gear
    top = _score_build(ctx, gear)
    starts = []
    for i, j in combinations(range(len(gear)), 2):
        a, b = gear[i].artifact_set, gear[j].artifact_set
        if a == b or not HANDOFF_SETS.intersection((a, b)):
            continue
        if b not in fields[i]['artifact_set'] or a not in fields[j]['artifact_set']:
            continue
        trial = list(gear)
        trial[i] = replace(gear[i], artifact_set=b)
        trial[j] = replace(gear[j], artifact_set=a)
        trial = _rebalance(ctx, trial)
        starts.append((_score_build(ctx, trial), i, j, trial))

    for score, i, j, trial in sorted(starts, key=lambda item: item[0], reverse=True)[:2]:
        for k in (i, j):
            options = [(f, v) for f, v in fields[k].items() if f != 'artifact_set']
            score, trial = _weapon_trial(ctx, trial, k, trial[k].weapon, options)
        if score > top and keeps_opening(ctx, gear, trial):
            top, best = score, trial
    return best


def energy_trials(plan, tl):
    """Suggest short catches and funnels from observed off-field particle income.

    Use the action end for wait length, including any overlap with the swap
    cooldown. Target only packets arriving just after a handoff. The 45 frame
    cap and six proposals are search limits, not assumed game mechanics.
    """
    if plan.catch_wait:
        yield replace(plan, catch_wait=())
    order = list(plan.order)
    if len(order) != len(set(order)) or len(order) < 2:
        return
    wanted = {n for n in order if plan.q_every.get(n, 1)}
    if not wanted:
        return
    weights = {}
    index = 0
    for event in tl.energy_events:
        name = event['character']
        if event['event'] != 'particle' or name not in wanted or event['wasted'] > 0:
            continue
        t = event['t']
        while index + 1 < len(tl.on_field) and tl.on_field[index + 1][0] <= t:
            index += 1
        if not index or name == tl.on_field[index][2]:
            continue
        outgoing = tl.on_field[index - 1][2]
        if outgoing not in order or t - tl.on_field[index][0] > .75:
            continue
        if name == outgoing:
            end = tl.actions[index - 1]['end']
            previous = plan.catch_wait[1] if plan.catch_wait and plan.catch_wait[0] == name else 0
            # The replay adds the input delay after the catch wait. Do not pay it twice.
            frames = previous + floor((t - end) * 60 + 1e-7) + 1 - tl.scenario.swap_delay_frames
            if not 0 < frames <= 45:
                continue
            key = (tuple(order), (name, frames))
        else:
            # Keep the carry last and put the particle source just before
            # the intended catcher. Only move actual battery packets.
            if outgoing == order[-1] or event['source'] not in (outgoing, f'Favonius ({outgoing})'):
                continue
            moved = order.copy()
            moved.remove(outgoing)
            moved.insert(moved.index(name), outgoing)
            if moved == order:
                continue
            key = (tuple(moved), plan.catch_wait)
        weights[key] = weights.get(key, 0.) + event['amount']

    for new_order, wait in sorted(weights, key=weights.get, reverse=True)[:6]:
        yield replace(plan, order=list(new_order), catch_wait=wait)


def _energy_pass(alloc, start, scenario, quality):
    """Refit ER for each proposed catch and keep only a strict score improvement."""
    best = start
    members = alloc.as_members()
    for plan in energy_trials(start.plan, start.tl):
        ctx = FightContext(members, plan, scenario, quality)
        trial = _result(alloc, ctx, _rebalance(ctx, start.gear), start.stage)
        if trial.dps > best.dps:
            best = trial
    return best


def _set_pass(alloc, start, scenario, quality, set_options):
    """Compare coordinated sets under the same Burst policy as the main search."""
    ctx = FightContext(alloc.as_members(), start.plan, scenario, quality)
    gear = theory_handoff(ctx, start.gear, set_options)
    if gear is start.gear:
        return start
    candidate = _result(alloc, ctx, gear, start.stage)
    return candidate if candidate.dps > start.dps else start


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


def energy_requirements(ctx, gear, caps=None):
    """Total ER factors for strict Bursts on this exact timeline, including successful casts.

    Inventory searches can supply achievable caps across candidate pieces. A new profile
    (including a Favonius holder's CR) needs a new timeline before reusing these floors.
    """
    ev = ctx.ev(gear)
    limits = ctx.er_cap(gear) if caps is None else caps
    key = tuple(limits.get(n) for n in ctx.names)
    if getattr(ev, '_floor_key', None) != key:
        counted = ev._counted_misses(limits)
        ev._floors = {
            n: max(1., rotation_er(ev.tl, n, ev.tl.er_profile[n], counted, include_casts=True) or 1.)
            for n in ctx.names if ctx.plan.q_every.get(n, 1) > 0
        }
        ev._floor_key = key
    return ev._floors.copy()


def rotation_er(tl, name, er_now, counted=None, *, include_casts=False):
    """Largest static ER requirement between casts, excluding flat and temporary ER gains.

    By default only failed requests drive the upward repair. Including successful casts
    also tells us how much ER can be exchanged for other stats on a proposed build.
    Each interval ends at the Energy check before any cooldown wait and
    resets at the spend. Unreachable cast times also require infinite ER.
    """
    full = getattr(getattr(tl, 'scenario', None), 'start_full_energy', False)
    counted = set(counted or ())
    if include_casts and any(n == name and (t, n) in counted
                             for t, n in getattr(tl, 'burst_timing_misses', ())):
        # No amount of ER can make the fixed schedule meet this deadline.
        return inf
    events = getattr(tl, 'energy_events', ())
    if any(e['character'] == name and 'cost' in e for e in events):
        misses = counted & {(t, n) for t, n in tl.burst_missed}
        if not misses and not include_casts:
            return None
        return short_burst_er(events, name, character(name)['energy_cost'], full, misses)
    start = 0
    cost = None
    need = None
    unfunded_opening = False
    for index, e in enumerate(events):
        if e['character'] != name or e['t'] >= tl.fight:
            continue
        if e['event'] == 'burst':
            if include_casts and (cost is not None or not full):
                stop = e.get('check_index', index)
                raw, flat = burst_income(events, name, start, stop, er_now)
                if raw > 0:
                    need = max(need or 0., (-e['amount'] - flat) / raw)
            cost = -e['amount']
            start = index + 1
        elif e['event'] == 'missed_burst' and (e['t'], name) in counted:
            raw, flat = burst_income(events, name, start, index, er_now)
            c = cost or character(name)['energy_cost']
            if raw <= 0:
                if c > flat:
                    if cost is not None:
                        return inf
                    # Before the first cast, a later request can be the first payable one.
                    unfunded_opening = True
                continue
            need = max(need or 0., (c - flat) / raw)
    if unfunded_opening and need is None and cost is None:
        return inf
    return need


def _add_roll(g, stat, quality):
    """Spend a free roll or trade a damage roll. Keep existing ER when adding Favonius CR."""
    others = {k: v for k, v in g.rolls.items() if k not in ('er', stat) and v > 0}
    if sum(g.rolls.values()) >= budget(quality)['liquid']:
        if not others:
            return False
        k = max(others, key=others.get)
        g.rolls[k] -= 1
        if not g.rolls[k]:
            del g.rolls[k]
    g.rolls[stat] = g.rolls.get(stat, 0) + 1
    return True


def add_er_roll(g, quality='high'):
    """One more ER substat roll, taken from the most-stacked other substat."""
    return _add_roll(g, 'er', quality)


def fit_er(ctx, gear, quality='high'):
    """Pay scheduled Bursts and repair unreliable Favonius windows in place on theory gear."""
    if not ctx.scenario.require_bursts:
        return gear
    _fit_er(ctx, gear, quality)
    return gear


def _raise_er(ctx, name, g, quality, need):
    """Raise ER with rolls first, then an ER sands. Leave exact artifacts untouched."""
    if g.artifact_stats is not None or not isfinite(need):
        return False
    changed = False
    limit = budget(quality)['max_per_type']
    while base_stats(name, g, ctx.holder, quality)['er'] < need:
        if g.rolls.get('er', 0) < limit:
            if not add_er_roll(g, quality):
                break
        elif g.sands != 'er':
            g.sands = 'er'
            g.rolls['er'] = 0
            quick_rolls(g, quality, name=name)
        else:
            break
        changed = True
    return changed


def _fit_misses(ctx, gear, quality):
    """Each repaired Burst can change the next interval, so replay after each pass."""
    for _ in range(5):
        ev = ctx.ev(gear)
        counted = ev.counted_misses()
        changed = False
        for n in sorted({n for _, n in counted}):
            g = gear[ctx.names.index(n)]
            er_now = base_stats(n, g, ctx.holder, quality)['er']
            need = rotation_er(ev.tl, n, er_now, counted)
            if need is not None:
                need = max(need - 1e-8, er_now + 1e-6)
                changed |= _raise_er(ctx, n, g, quality, need)
        if not changed:
            return ev
    return ctx.ev(gear)


def _fit_favonius_cr(ctx, gear, quality, failed):
    """Try one CR roll, then bisect toward a cheaper passing build if maximum CR works."""
    holders = {n for w in failed for n in w.holders}
    b = budget(quality)
    room = {}
    for i, (name, g) in enumerate(zip(ctx.names, gear)):
        if name in holders and g.artifact_stats is None:
            limit = min(b['max_per_type'], b['liquid'] - g.rolls.get('er', 0))
            room[i] = limit - g.rolls.get('cr', 0)

    def attempt(steps):
        trial = _copy_theory_gear(gear)
        for i, rolls in room.items():
            g = trial[i]
            for _ in range(min(rolls, steps)):
                _add_roll(g, 'cr', quality)
            if steps > rolls:
                g.circlet = 'cr'
        return trial, _fit_misses(ctx, trial, quality)

    # The final step, if available, switches to a CR circlet. Keep each holder's ER.
    high = max((rolls + int(gear[i].circlet != 'cr') for i, rolls in room.items()), default=0)
    if not high:
        return None
    low = 1
    candidate = attempt(low)
    if candidate[1].burst_factor() or low == high:
        return candidate
    candidate = attempt(high)
    if not candidate[1].burst_factor():
        return candidate  # Can still combine higher CR with targeted ER below.
    # Proc timings can change. Only accept replays, even if the true optimum
    # lies outside this bounded search's sampled CR values.
    while high - low > 1:
        mid = (low + high) // 2
        trial, replay = attempt(mid)
        if replay.burst_factor():
            high = mid
            candidate = trial, replay
        else:
            low = mid
    return candidate


def _fit_er(ctx, gear, quality):
    """Try holder CR and recipient ER on separate, fully replayed theory builds."""
    ev = _fit_misses(ctx, gear, quality)
    if not ctx.scenario.min_fav_probability or ev.counted_misses():
        return ev
    failed = ev.unreliable_favonius()
    if not failed:
        return ev

    viable = []

    def try_er(team, windows):
        proposal = _copy_theory_gear(team)
        floors = {}
        for w in windows:
            floors[w.character] = max(floors.get(w.character, 0.), w.er_without_fav)
        for n, need in floors.items():
            _raise_er(ctx, n, proposal[ctx.names.index(n)], quality, need - 1e-8)
        if proposal != team:
            replay = _fit_misses(ctx, proposal, quality)
            if replay.burst_factor():
                viable.append((proposal, replay))

    # A refunded ER roll can expose a new dependency. Refit CR first, then
    # compare with paying for those intervals without Favonius at all.
    cr_trial = _fit_favonius_cr(ctx, gear, quality, failed)
    if cr_trial:
        trial, replay = cr_trial
        if replay.burst_factor():
            viable.append(cr_trial)
        elif not replay.counted_misses():
            try_er(trial, replay.unreliable_favonius())
    try_er(gear, failed)
    if viable:
        best, ev = max(viable, key=lambda pair: _score_build(ctx, pair[0])) if len(viable) > 1 else viable[0]
        gear[:] = best
    return ev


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
            ctx = FightContext(members, trial, scenario, quality)
            gear = _rebalance(ctx, seed.gear) if scenario.require_bursts else seed.gear
            scores[point] = ctx.dps(gear)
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
    gear = _rebalance(ctx, seed.gear) if scenario.require_bursts else seed.gear
    return _result(alloc, ctx, gear, seed.stage)


def _refine_honor_timing(alloc, members, seed, best, scenario, quality):
    # Better support order or Burst cadence at the starting timing may lose once timing improves.
    # Search the seed's rotation as well, so the initial support arrangement still gets a timing pass.
    timed_seed = honor_descent(alloc, members, seed, scenario, quality)
    if best is seed:
        return timed_seed
    timed_best = honor_descent(alloc, members, best, scenario, quality)
    return max((timed_seed, timed_best), key=lambda r: r.dps)


def _evaluate_rotation_candidates(alloc, start, plans, scenario, quality, *,
                                  rotation_screen='full', shortlist=8, probe_misses=False):
    """Evaluate candidate plans from start.gear using full refit, raw shortlist, or ER-priced shortlist.

    Always retains the incumbent and lets the existing ER/Favonius refit and full replay decide the winner.
    """
    from .rotation_search import estimate_er_prices, shortlist_rotations

    members = alloc.as_members()
    best = start
    plans = list(plans)
    if not plans:
        return best
    if rotation_screen == 'full' or not scenario.require_bursts or start.dps <= 0. or len(plans) <= shortlist:
        finalists = plans
    elif rotation_screen in ('raw', 'er'):
        prices = None
        if rotation_screen == 'er':
            base_ctx = FightContext(members, start.plan, scenario, quality)
            prices = estimate_er_prices(base_ctx, start.gear)
        screened = shortlist_rotations(
            members, plans, start.gear, scenario, quality,
            mode=rotation_screen, shortlist=shortlist, prices=prices,
            probe_misses=probe_misses,
        )
        finalists = [entry.plan for entry in screened]
    else:
        raise ValueError(f'Unknown rotation_screen policy: {rotation_screen}')
    for plan in finalists:
        ctx = FightContext(members, plan, scenario, quality)
        gear = _rebalance(ctx, start.gear)
        trial = _result(alloc, ctx, gear, start.stage)
        if trial.dps > best.dps:
            best = trial
    return best


def _rotation_pass(alloc, start, scenario, quality, deep, *, screen_only=False,
                   rotation_screen='full', shortlist=8, probe_misses=False,
                   beam_mode='greedy', beam_width=4, beam_rounds=6, beam_patience=2):
    """Compare rotations from one immutable gear snapshot, paying for the new ER requirements."""
    members = alloc.as_members()
    local_honor = not deep and _on_field_honor(start.plan)
    if beam_mode in ('score', 'diverse'):
        from .beam_search import beam_search_rotations

        outcome = beam_search_rotations(
            alloc, start, scenario, quality,
            mode=beam_mode, beam_width=beam_width, max_rounds=beam_rounds,
            patience=beam_patience, deep=deep, include_energy=True,
            rotation_screen=rotation_screen, shortlist=shortlist, probe_misses=probe_misses,
        )
        best = outcome.best
    elif beam_mode == 'greedy':
        plans = list(rotation_trials(members, start.plan, openings=deep, free_beams=scenario.free_beams,
                                     honor_grid=not local_honor))
        best = _evaluate_rotation_candidates(
            alloc, start, plans, scenario, quality,
            rotation_screen=rotation_screen, shortlist=shortlist, probe_misses=probe_misses,
        )
    else:
        raise ValueError(f'Unknown beam_mode: {beam_mode}')
    if local_honor:
        best = _refine_honor_timing(alloc, members, start, best, scenario, quality)
    if screen_only:
        return best
    best = policy_refit(alloc, best, scenario, quality)
    return cadence_fit(alloc, best, scenario, quality)


@search_cache()
def refine(alloc, seed, scenario=replace(BASELINE, require_bursts=True), quality='high', deep=False, *,
           fixed_weapons=None, set_options=None, max_rounds=6, sweeps=6,
           energy_search=None, set_handoffs=None, rotation_screen='full', shortlist=8,
           beam_mode='greedy', beam_width=4, beam_rounds=6, beam_patience=2):
    """Alternate fixed-rotation gear sweeps and fixed-weapon rotation passes.

    Each block starts from the last accepted build. Bounds limit search time even
    for very small gains. fixed_weapons optionally pins selected character names.
    set_options maps selected names to nonempty sequences of permitted artifact set keys.
    energy_search and set_handoffs add bounded final passes (default on deep searches).
    rotation_screen ('full', 'raw', or 'er') selects candidate refit shortlisting (#8).
    beam_mode ('greedy', 'score', or 'diverse') selects bounded rotation beam exploration (#9).
    """
    members = alloc.as_members()
    plan = lock_beams(copy.deepcopy(seed.plan), members, scenario)
    ctx = FightContext(members, plan, scenario, quality)
    gear = [normalize_gear(g, quality, n) for n, g in zip(ctx.names, seed.gear)]
    if fixed_weapons is True:
        fixed_weapons = {n: g.weapon for n, g in zip(ctx.names, gear)}
    _legal_start(ctx, gear, fixed_weapons, set_options)
    best = _result(alloc, ctx, _rebalance(ctx, gear), 'B+' if deep else 'B')
    # A paid rotation is already a usable starting point. Otherwise first establish
    # a rotation, so a poor opening order doesn't lock in the first gear choices.
    rot_kwargs = {}
    if rotation_screen != 'full':
        rot_kwargs['rotation_screen'] = rotation_screen
        rot_kwargs['shortlist'] = shortlist
    if beam_mode != 'greedy':
        rot_kwargs['beam_mode'] = beam_mode
        rot_kwargs['beam_width'] = beam_width
        rot_kwargs['beam_rounds'] = beam_rounds
        rot_kwargs['beam_patience'] = beam_patience
    if not scenario.require_bursts or best.dps == 0.:
        init_kwargs = {'screen_only': True}
        if rotation_screen != 'full':
            init_kwargs['rotation_screen'] = rotation_screen
            init_kwargs['shortlist'] = shortlist
        best = _rotation_pass(alloc, best, scenario, quality, deep, **init_kwargs)
    for round_no in range(max_rounds):
        ctx = FightContext(members, best.plan, scenario, quality)
        starts = [list(best.gear)]
        if deep and round_no == 0:
            starts.extend(alt_gear_seeds(ctx))
        for start_no, trial in enumerate(starts):
            if start_no and sweeps > 1:
                # An alternative start that is still far behind after one sweep rarely catches up.
                search_gear(ctx, trial, sweeps=1, fixed_weapons=fixed_weapons, set_options=set_options, deep=deep)
                if ctx.dps(trial) < best.dps * (1. - ALT_START_MARGIN):
                    continue
            search_gear(ctx, trial, sweeps=sweeps, fixed_weapons=fixed_weapons, set_options=set_options, deep=deep)
            candidate = _result(alloc, ctx, trial, best.stage)
            if candidate.dps > best.dps or (candidate.dps == best.dps and trial != best.gear
                    and _score_build(ctx, trial) > _score_build(ctx, best.gear)):
                best = candidate
        rotated = _rotation_pass(alloc, best, scenario, quality, deep, **rot_kwargs)
        if rotated.dps <= best.dps + 1e-6:
            break
        best = rotated
    if max_rounds and (deep if energy_search is None else energy_search):
        best = _energy_pass(alloc, best, scenario, quality)
    if max_rounds and sweeps and (deep if set_handoffs is None else set_handoffs):
        best = _set_pass(alloc, best, scenario, quality, set_options)
    return best


def strip_er(g, quality='high', name=None):
    """The same build with no ER substat rolls and no ER sands (the freed rolls redistributed by quick_rolls)."""
    g = copy.deepcopy(g)
    g.rolls.pop('er', None)
    if g.sands == 'er':
        if name == 'Vody' or name in HP_DAMAGE_KITS or 'hp_pct' in (g.goblet, g.circlet):
            g.sands = 'hp_pct'
        elif name in DEF_DAMAGE_KITS:
            g.sands = 'def_pct'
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
