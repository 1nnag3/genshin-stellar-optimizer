"""Weapon policy and passives. Passives become per-hit arrays computed from the Timeline."""
from __future__ import annotations

from functools import lru_cache
from typing import Dict, List, Optional

import numpy as np

from . import passives
from .data import character, is_liyue, weapons as _weapons
from .rotation import ATTACK_TYPE, CRYO, ELEMENT, GROUP, PYRO, STELLAR, TALENT, ELECTRO, NEUTRAL, PINGMO_SIGNATURE, ZHONGLI_SIGNATURE, Timeline

# ---- The two modes -----------------------------------------------------------------------------------------------
# Generic (Scenario.account False): a hypothetical account. Every four-star at R5, except weapon-banner-only four-stars at
#   R1; standard-banner five-stars at R1; a character's signature when that character is bought with it (user, 2026-11-23).
# Account (Scenario.account True): the player's GOOD import (gdu.owned). Only owned weapons, at the owned refinement and
#   copy count; nothing unowned, except a Stellar character's signature bought as part of a pull plan. Without an import
#   (no owned weapons on file) account mode falls back to the generic pool so a fresh checkout still runs.
EXCLUDED_CLASSES = {"limited_5star"}
ELIGIBLE_CLASSES = {"standard", "craftable", "starglitter_shop", "battle_pass", "fishing", "story_reward", "event", "past_event_4star"}
ACCOUNT_CLASS = "limited_5star"   # limited five-stars: only usable when owned (account) or as a signature
# Generic mode includes weapon-banner four-stars at R1 (user, 2026-11-23; earlier only the 8-gold targets did).
BANNER_4STAR_R1 = True
# Passive keys that scale with refinement (R1 x (1 + 0.25 (r - 1)), the standard rule). Durations, cooldowns, stack
# limits and shares don't scale. Effects hard-coded in the engine (e.g. Freedom-Sworn's team buff) use refinement_scale.
SCALING_KEYS = {
    'atk_pct', 'cr', 'cd', 'em', 'elemental', 'hp_pct', 'er', 'common_dmg', 'burst_cr', 'burst_dmg', 'conditional_cr',
    'other_talent', 'same_em', 'team_em', 'other_atk_pct', 'em_per_member', 'stellar_per_member', 'stellar_per_stack',
    'atk_per_stack', 'team_stellar', 'skill_atk_pct', 'skill_em', 'skill_em_stack', 'skill_burst_dmg', 'ca_em',
    'zero_energy_atk_pct', 'zero_energy_cd', 'cast_atk_pct', 'swirl_atk_pct', 'offfield_atk_pct', 'onfield_atk_pct',
    'self_reaction_atk_pct', 'self_reaction_em', 'self_reaction_energy', 'self_stellar_atk_pct', 'self_stellar_bonus',
    'cycle_atk_pct', 'cycle_em', 'cycle_stellar', 'healed_atk_pct', 'heal_atk_pct', 'team_atk_pct', 'hp_to_atk', 'em_to_atk', 'others_energy',
    'cast_stellar_cd', 'skill_atk_stack', 'stellar_cd_at_max', 'decree_stellar_active', 'complete_stellar_active',
    'complete_atk_pct', 'ca_stellar_bonus_stack', 'stack_em', 'stack_sc_cd',
    'na_ca_dmg', 'flight_dmg_per_stack', 'dmg_per_1000_hp', 'dmg_cap',
    'skill_cr', 'cast_er', 'skill_dmg_per_stack', 'hp_per_stack', 'brilliance_atk_pct', 'brilliance_cd',
    'emblem_1', 'emblem_2', 'emblem_3',
}
# Passive values known from a source at R1, used instead of scaling the data value.
# Jade Vista R1: +64 EM / +12% ATK per teammate (genshin-builds). Frostbreath R1: +20% ATK, 6 Energy to the others
# (genshin-builds). Wandering Evenstar R1: 24% of EM as ATK.
REFINEMENT_R1 = {"Wandering Evenstar": {"em_to_atk": 0.24},
                 "Jade Vista": {"same_em": 64, "other_atk_pct": 0.12},
                 "Frostbreath": {"self_reaction_atk_pct": 0.20, "others_energy": 6}}


def owned_weapons() -> Dict[str, int]:
    """{weapon: highest owned refinement} on the imported account (gdu.owned)."""
    from .owned import weapons
    return weapons()


def owned_copies() -> Dict[str, int]:
    """{weapon: number of copies owned} on the imported account (gdu.owned)."""
    from .owned import weapon_copies
    return weapon_copies()


def refinement_scale(weapon_name: str, scenario) -> float:
    """How much stronger a scaling passive is at the account's refinement than in the data (1.0 outside account mode)."""
    if scenario is None or not getattr(scenario, "account", False):
        return 1.0
    own = owned_weapons().get(weapon_name)
    if not own:
        return 1.0
    data_r = refinement(weapon_data(weapon_name))
    return (1 + 0.25 * (own - 1)) / (1 + 0.25 * (data_r - 1))


_REFINED_CACHE: Dict[tuple, Dict[str, dict]] = {}


def account_refined(own: Dict[str, int] | None = None) -> Dict[str, dict]:
    """Effect values at the owned refinement, for owned weapons whose refinement differs from the data's.

    Built once per set of owned weapons (the engine asks for it on every hit evaluation). Callers only read it."""
    if own is None:
        own = owned_weapons()
    key = tuple(sorted(own.items()))
    hit = _REFINED_CACHE.get(key)
    if hit is None:
        if len(_REFINED_CACHE) > 4:
            _REFINED_CACHE.clear()
        hit = _REFINED_CACHE[key] = _build_refined(own)
    return hit


def _build_refined(own: Dict[str, int]) -> Dict[str, dict]:
    out = {}
    for w, r in own.items():
        try:
            data = weapon_data(w)
        except KeyError:
            continue
        if w in REFINEMENT_R1:
            out[w] = {k: v * (1 + 0.25 * (r - 1)) for k, v in REFINEMENT_R1[w].items()}
            continue
        data_r = refinement(data)
        if r == data_r:
            continue
        f = (1 + 0.25 * (r - 1)) / (1 + 0.25 * (data_r - 1))
        effect_src = {**data.get("effect", {}), **data.get("traveler_effect", {})}
        scaled = {k: v * f for k, v in effect_src.items()
                  if k in SCALING_KEYS and isinstance(v, (int, float)) and not isinstance(v, bool)}
        if w == PINGMO_SIGNATURE:
            step = effect_src['cadence_elemental_refine_step']
            scaled['cadence_elemental'] = effect_src['cadence_elemental'] + (r - data_r) * step
        if w == ZHONGLI_SIGNATURE:
            for key in ('dmg_per_1000_hp', 'dmg_cap', 'liyue_shield_energy'):
                scaled[key] = effect_src[key] + (r - data_r) * effect_src[key + '_step']
        if w == "Crane's Echoing Call":
            for key in ('plunge_dmg', 'plunge_energy'):
                scaled[key] = effect_src[key] + (r - data_r) * effect_src[key + '_step']
        if w == 'Silverdawn':
            for key in ('cast_atk_pct', 'cast_stellar_cd', 'energy'):
                scaled[key] = effect_src[key] + (r - data_r) * effect_src[key + '_step']
        if scaled:
            out[w] = scaled
    return out


def owned_banner_4stars() -> Dict[str, int]:
    """Weapon-banner four-stars the account owns, with their refinement."""
    out = {}
    for w, r in owned_weapons().items():
        try:
            if weapon_data(w)["class"] == "weapon_banner_4star":
                out[w] = r
        except KeyError:
            pass
    return out


def account_effect(weapon_name: str, effect: dict, scenario) -> dict:
    """The weapon's effect at the refinement the player owns when the scenario is the account; otherwise unchanged."""
    if scenario is not None and getattr(scenario, "account", False):
        refined = account_refined().get(weapon_name)
        if refined:
            return {**effect, **refined}
    return effect


def signature_of(name: str) -> Optional[str]:
    return character(name).get("signature")


@lru_cache(maxsize=None)
def _alternatives() -> Dict[str, dict]:
    return {weapon["name"]: weapon for weapon in _weapons()["alternatives"]}


def weapon_data(name: str) -> dict:
    data = _weapons()
    if name in data["signature_weapons"]:
        out = dict(data["signature_weapons"][name])
        out["name"] = name
        out["class"] = "signature"
        return out
    if name in _alternatives():
        return _alternatives()[name]
    raise KeyError(f"Unknown weapon {name}")


def refinement(weapon: dict) -> int:
    """Refinement the data values describe: 4-stars and below R5 and 5-stars R1, unless the weapon states its own
    (weapon-banner four-stars R1, Exaiphanes Blade R5)."""
    if "refinement" in weapon and weapon.get("class") in ("story_reward", "weapon_banner_4star"):
        return weapon["refinement"]
    if weapon.get("class") == "weapon_banner_4star":
        return 1
    return 5 if weapon["star"] < 5 else 1


def refinement_in(weapon_name: str, scenario) -> int:
    """The refinement in use: the account's copy in account mode, otherwise the one the data describes."""
    if scenario is not None and getattr(scenario, "account", False):
        own = owned_weapons().get(weapon_name)
        if own:
            return own
    return refinement(weapon_data(weapon_name))


def alternatives_for(name: str, allow_battle_pass: bool = True) -> List[str]:
    """Generic-mode pool for a character (no signatures)."""
    wtype = character(name)["weapon_type"]
    out = []
    for w in _weapons()["alternatives"]:
        if w["type"] != wtype or w["class"] not in (ELIGIBLE_CLASSES | ({"weapon_banner_4star"} if BANNER_4STAR_R1 else set())):
            continue
        if not allow_battle_pass and w["class"] == "battle_pass":
            continue
        out.append(w["name"])
    return out


def weapons_for(name: str, signature: bool, allow_battle_pass: bool = True) -> List[str]:
    """Generic mode: the signature if the character has it, otherwise the generic pool."""
    if signature:
        sig = signature_of(name)
        return [sig] if sig else []
    return alternatives_for(name, allow_battle_pass)


def account_weapons(name: str, signature: bool, scenario) -> List[str]:
    """Account mode: owned weapons of the character's type, plus their signature when the plan buys or owns it.

    Without an imported account (no owned weapons on file), the generic pool is used instead."""
    wtype = character(name)["weapon_type"]
    own = owned_weapons()
    if not own:
        usual = [w for w in alternatives_for(name, scenario.allow_battle_pass) if weapon_data(w)["star"] < 5 or weapon_data(w)["class"] == "story_reward"]
        out = ([signature_of(name)] if signature and signature_of(name) else []) + usual
        return [w for w in out if w not in scenario.banned_weapons]
    out = [signature_of(name)] if signature and signature_of(name) else []
    table = _weapons()
    for w in table["alternatives"]:
        if w["name"] in own and w["type"] == wtype and w["name"] not in out:
            out.append(w["name"])
    # Another character's signature that the account owns can be used too.
    for w, data in table["signature_weapons"].items():
        if w in own and data["type"] == wtype and w not in out and w != signature_of(name):
            out.append(w)
    return [w for w in out if w not in scenario.banned_weapons]


ACCOUNT_REFINED = account_refined()       # snapshots for scripts that import these names; the engine calls the functions
ACCOUNT_OWNED_BANNER = owned_banner_4stars()


def window_mask(times: np.ndarray, starts: List[float], duration: float) -> np.ndarray:
    """True for each time that falls within duration after any start."""
    if not len(starts):
        return np.zeros(len(times), dtype=bool)
    arr = np.sort(np.asarray(starts))
    idx = np.searchsorted(arr, times, side="right") - 1
    ok = idx >= 0
    diff = np.where(ok, times - arr[np.clip(idx, 0, None)], np.inf)
    return diff <= duration


def torrents_enhanced(t: np.ndarray, electro_hits: List[float], sc_hits: List[float], duration: float) -> np.ndarray:
    """A Stellar-Conduct hit enhances the current continuous Attendant's Measure window."""
    if not len(sc_hits) or not len(electro_hits):
        return np.zeros(len(t), dtype=bool)
    electro = np.sort(electro_hits)
    enhanced = np.sort(sc_hits)
    enhanced = enhanced[window_mask(enhanced, electro, duration)]
    if not len(enhanced):
        return np.zeros(len(t), dtype=bool)
    starts = electro[np.r_[True, np.diff(electro) > duration]]
    window = np.searchsorted(starts, t, side="right") - 1
    proc = np.searchsorted(enhanced, t, side="right") - 1
    return (window_mask(t, electro, duration) & (proc >= 0)
            & (enhanced[np.maximum(proc, 0)] >= starts[np.maximum(window, 0)]))


def _conduct_hits(tl: Timeline, owner_idx: int, name: str) -> list[float]:
    a = tl.arrays
    direct = a["t"][(a["owner"] == owner_idx) & (a["kind"] == STELLAR) & (a["reaction"] == 0)]
    return direct.tolist() + getattr(tl, "conduct_triggers_by_owner", {}).get(name, [])


def _elemental_reactions(tl: Timeline, name: str) -> list[float]:
    return tl.triggers.get(name, []) + getattr(tl, "other_triggers", {}).get(name, [])


def casts(tl: Timeline, name: str, *abilities) -> List[float]:
    return [t for n, a, t in tl.casts if n == name and a in abilities]


def stellar_times(tl: Timeline, owner_idx: int) -> List[float]:
    a = tl.arrays
    return a["t"][(a["owner"] == owner_idx) & (a["kind"] == STELLAR)].tolist()


def zero_energy_mask(tl: Timeline, name: str, times: np.ndarray) -> np.ndarray:
    """True where the character's Energy is exactly 0, from the fight's energy ledger (False everywhere if it wasn't kept)."""
    events = getattr(tl, "energy_events", None)
    if not events:
        return np.zeros(len(times), dtype=bool)
    mine = sorted((e["t"], e["after"]) for e in events if e["character"] == name)
    scenario = getattr(tl, "scenario", None)
    start = character(name)["energy_cost"] if scenario is not None and getattr(scenario, "start_full_energy", False) else 0.0
    if not mine:
        return np.full(len(times), start <= 1e-9)
    at = np.array([x for x, _ in mine])
    after = np.array([y for _, y in mine])
    idx = np.searchsorted(at, times, side="right") - 1
    energy = np.where(idx >= 0, after[np.clip(idx, 0, None)], start)
    return energy <= 1e-9


# Cast names that are an Elemental Skill use (Odette's Coda is her Skill in its transformed form; windborne as before).
SKILL_ABILITIES = ("skill", "coda", "windborne")


def zero_effects(n: int) -> Dict[str, np.ndarray]:
    keys = ("atk", "flat", "em", "cr", "cd", "stellar", "stellar_cd", "sc_only_stellar", "sw_only_stellar", "common", "talent")
    return {k: np.zeros(n) for k in (*keys, *passives.RULE_STATS)}


def sub_full_energy_mask(tl: Timeline, name: str, times: np.ndarray) -> np.ndarray:
    """True where the character's Energy is strictly below 100% (used by Mistsplitter Reforged Stack 3)."""
    cost = character(name)["energy_cost"]
    if cost <= 0:
        return np.zeros(len(times), dtype=bool)
    events = getattr(tl, "energy_events", None)
    if not events:
        return np.ones(len(times), dtype=bool)
    mine = sorted((e["t"], e["after"]) for e in events if e["character"] == name)
    scenario = getattr(tl, "scenario", None)
    start = cost if scenario is not None and getattr(scenario, "start_full_energy", False) else 0.0
    if not mine:
        return np.full(len(times), start < cost - 1e-6)
    et = np.array([x for x, _ in mine])
    ev = np.array([y for _, y in mine])
    idx = np.searchsorted(et, times, side="right") - 1
    energy = np.where(idx >= 0, ev[np.clip(idx, 0, None)], start)
    return energy < cost - 1e-6


def weapon_static(weapon: dict, name: str, tl: Timeline) -> Dict[str, float]:
    """Unconditional stats from the weapon passive."""
    e = account_effect(weapon.get("name", name), weapon.get("effect", {}), getattr(tl, "scenario", None))
    out = {k: e[k] for k in ("atk_pct", "cr", "cd", "hp_pct", "em", "er") if k in e and not e.get("widsith")}
    if weapon.get('name') == "Winter's Heavy Heart":
        out["em"] = e["em_per_member"] * min(e["max_members"], sum(1 for n in tl.names if ELEMENT[n] in (CRYO, ELECTRO)))
    if weapon.get('name') == 'A Thousand Floating Dreams':
        same = sum(1 for n in tl.names if n != name and ELEMENT[n] == ELEMENT[name])
        out["em"] = e["same_em"] * same
    if weapon.get('name') == 'Beyond the Chrysalis':
        out.pop('cd', None)
    if weapon.get('name') == 'Exaiphanes Blade' and name == 'CMC':
        fx = weapon['traveler_effect']
        out['cd'] = out.get('cd', 0.) + fx['cd_per_element'] * fx['elements_resonated']
    if weapon.get('name') == 'Primordial Jade Winged-Spear':
        out.pop('atk_pct', None)
    if e.get("jade_vista"):
        same = sum(1 for n in tl.names if n != name and ELEMENT[n] == ELEMENT[name])
        other = 3 - same
        out["em"] = e["same_em"] * same
        out["atk_pct"] = e["other_atk_pct"] * other
    return out


def _ca_mask(labels: np.ndarray) -> np.ndarray:
    """True for Charged Attack hit rows (catalyst/claymore/sword/bow carries)."""
    needles = ('Vaulting Fist', 'Gradient Detonation', 'Charged Attack', 'Freezing Ice', 'Sweeping fire', 'Condensed beam', ': Charged')
    return np.array([any(k in str(x) for k in needles) for x in labels], dtype=bool)


def _is_ca(tl: Timeline) -> np.ndarray:
    """True for Charged Attack rows using attack_type metadata plus legacy label matching."""
    a = tl.arrays
    by_type = a['attack_type'] == ATTACK_TYPE['charged'] if 'attack_type' in a else np.zeros(len(a['t']), dtype=bool)
    return by_type | _ca_mask(tl.labels)


def weapon_effects(tl: Timeline, owner_idx: int, name: str, weapon_name: str, full_self=False) -> Dict[str, np.ndarray]:
    """Time-dependent passive effects for one wielder. These are per-hit arrays for the whole team."""
    a = tl.arrays
    n = len(a["t"])
    out = zero_effects(n)
    t = a["t"]
    own = a["owner"] == owner_idx
    hit_own = own.copy()
    if full_self:
        own = np.ones(n, dtype=bool)
    weapon = weapon_data(weapon_name)
    sc = getattr(tl, "scenario", None)
    e = account_effect(weapon_name, weapon.get("effect", {}), sc)
    scale = refinement_scale(weapon_name, sc)
    triggers = tl.triggers.get(name, [])

    if weapon_name == "A Teaspoon of Transcendence":
        ca_hits = t[hit_own & _is_ca(tl)]
        accepted = []
        for hit in ca_hits:
            if not accepted or hit - accepted[-1] >= e['ca_stack_icd_s'] - 1e-9:
                accepted.append(hit)
        count = np.searchsorted(accepted, t, side='right')
        expired = np.searchsorted(accepted, t - e['ca_stack_duration_s'], side='left')
        stacks = np.minimum(e['ca_stack_max'], count - expired)
        out['stellar'][own] += stacks[own] * e['ca_stellar_bonus_stack']
    elif weapon_name == "Silverdawn":
        starts = sorted(casts(tl, name, "skill", "burst"))
        hits = sorted(stellar_times(tl, owner_idx) + tl.triggers.get(name, []))
        ext_icd = e.get("extend_icd_s", 0.1)
        uptime = np.zeros(n, dtype=bool)
        for s in starts:
            end = s + e["base_duration_s"]
            extends = 0
            last_ext = -np.inf
            for h in hits:
                if s <= h <= end and extends < e["extend_max"] and h - last_ext >= ext_icd - 1e-9:
                    end += e["extend_s"]
                    extends += 1
                    last_ext = h
            uptime |= (t >= s) & (t <= end)
        mask = uptime & own
        out["atk"][mask] += e["cast_atk_pct"]
        out["stellar_cd"][mask] += e["cast_stellar_cd"]
    elif weapon_name == "Torrents of Spring":
        electro_hits = t[hit_own & (a["element"] == ELECTRO) & (a["kind"] <= STELLAR)].tolist()
        sc_hits = _conduct_hits(tl, owner_idx, name)
        decree = window_mask(t, electro_hits, e["decree_duration_s"])
        complete = torrents_enhanced(t, electro_hits, sc_hits, e["decree_duration_s"])
        active = a['active_owner'] == owner_idx
        out["sc_only_stellar"][decree & active] += e["decree_stellar_active"]
        out["sc_only_stellar"][complete & active] += e["complete_stellar_active"]
        out["atk"][complete & own] += e["complete_atk_pct"]
    elif weapon_name == "Whitelake Frostfeather":
        raw_hits = t[hit_own & (a['group'] == 1)].tolist()
        accepted = []
        for hit in raw_hits:
            if not accepted or hit - accepted[-1] >= .1 - 1e-8:
                accepted.append(hit)
        skill_hits = np.array(accepted)
        stacks = np.zeros(n)
        for hit in skill_hits:
            stacks += (t >= hit) & (t <= hit + e["stack_duration_s"])
        stacks = np.minimum(stacks, e["stack_max"])
        out["atk"][own] += (stacks * e["skill_atk_stack"])[own]
        out["stellar_cd"][own & (stacks >= e["stack_max"])] += e["stellar_cd_at_max"]
    elif weapon_name == "Azurelight":
        # 12 s after each Elemental Skill (Odette's Coda is her transformed Skill): ATK up; at 0 Energy also more ATK and CRIT DMG.
        window = window_mask(t, casts(tl, name, *SKILL_ABILITIES), e["skill_window_s"]) & own
        out["atk"][window] += e["skill_atk_pct"]
        empty = window & zero_energy_mask(tl, name, t)
        out["atk"][empty] += e["zero_energy_atk_pct"]
        out["cd"][empty] += e["zero_energy_cd"]
    elif weapon_name == "Kagura's Verity":
        skill_casts = casts(tl, name, "skill")
        stacks = np.zeros(n)
        for s in skill_casts:
            stacks += (t >= s) & (t <= s + e["stack_duration_s"])
        stacks = np.minimum(stacks, e["stack_max"])
        out["sc_only_stellar"][own] += (stacks * e["sc_bonus_stack"])[own]
        talent_skill = own & (a["kind"] == TALENT) & (a["group"] == 1)
        out["talent"][talent_skill] += (stacks * e["skill_dmg_stack"])[talent_skill]
        out["talent"][own & (a["kind"] == TALENT) & (stacks >= e["stack_max"])] += e["electro_at_max"]
    elif weapon_name == "Starsealed Edict":
        skill_casts = np.sort(casts(tl, name, "skill"))
        if len(skill_casts):
            reactions = np.sort([event for member in tl.names for event in _elemental_reactions(tl, member)])
            latest = np.searchsorted(skill_casts, t, side='right') - 1
            start = skill_casts[np.maximum(latest, 0)]
            mask = own & (latest >= 0) & (t <= start + e["skill_em_duration_s"])
            # Recasting resets the stack count. The reaction grants its stack after the triggering hit.
            recent = np.searchsorted(reactions, t[mask], side='left')
            prior = np.searchsorted(reactions, start[mask], side='left')
            stacks = np.minimum(e["stack_max"], np.maximum(0, recent - prior))
            out["em"][mask] += e["skill_em"] + e["stack_em"] * stacks
            crit_damage = out["stellar_cd"]
            crit_damage[mask] += e["stack_sc_cd"] * stacks * (a["in_field"][mask] == 1.)
    elif weapon_name in ("Blade of Atonement", "Song of the Vigil"):
        mask = window_mask(t, triggers, e["duration_s"]) & own
        out["atk"][mask] += e["self_stellar_atk_pct"]
        if "self_reaction_em" in e:
            out["em"][mask] += e["self_reaction_em"]
    elif weapon_name == "Forged by the Golden Melody":
        phase = (np.floor((t + getattr(tl, 'weapon_phase', 0.)) / 10).astype(int) % 3)
        out['atk'][own & (phase == 0)] += e['cycle_atk_pct']
        out['em'][own & (phase == 1)] += e['cycle_em']
        out['stellar'][own & (phase == 2)] += e['cycle_stellar']
        accepted = []
        for s in sorted(triggers):
            if not accepted or s - accepted[-1] >= e["contrapuntal_icd_s"]:
                accepted.append(s)
        mask = window_mask(t, accepted, e["contrapuntal_duration_s"]) & own
        out['atk'][mask & (phase == 0)] += e['cycle_atk_pct']
        out['em'][mask & (phase == 1)] += e['cycle_em']
        out['stellar'][mask & (phase == 2)] += e['cycle_stellar']
    elif weapon_name == "Tidal Shadow":
        # Triggers when the wielder is healed (Alyosha/Vody heal active; Xianyun heals whole party; Hu Tao heals self).
        active_heals = casts(tl, "Alyosha", "heal") + casts(tl, "Vody", "heal")
        on_segs = [(a0, b0) for a0, b0, who in tl.on_field if who == name]
        healed = [h for h in active_heals if any(a0 <= h < b0 for a0, b0 in on_segs)]
        healed += casts(tl, "Xianyun", "heal")
        if name == "Hu Tao":
            healed += casts(tl, "Hu Tao", "heal")
        out["atk"][own & window_mask(t, healed, e["duration_s"])] += e["healed_atk_pct"]
    elif weapon_name == "Emberwell":
        mask = window_mask(t, triggers, e["duration_s"]) & own
        out["atk"][mask] += e["self_reaction_atk_pct"]
        stellar_mask = window_mask(t, stellar_times(tl, owner_idx), e['duration_s']) & own
        out["stellar"][stellar_mask] += e["self_stellar_bonus"]
    elif weapon_name == "Finale of the Deep":
        mask = window_mask(t, casts(tl, name, "skill", "coda", "windborne"), e["duration_s"]) & own
        out["atk"][mask] += e["skill_atk_pct"]
    elif weapon_name == "Heretic's Molten Blade":
        active = a["active_owner"] == owner_idx if full_self else a["onfield"] == 1.0
        out["atk"][own & active] += e["onfield_atk_pct"]
    elif weapon_name == "Sunny Morning Sleep-In":
        # meropide: on-field only; the wielder's (Stellar) Swirl triggers, Skill hits and Burst hits each start an EM window.
        on = a["onfield"] == 1.0
        skill_hits = t[hit_own & (a["kind"] == TALENT) & (a["group"] == 1) & on].tolist()
        burst_hits = t[hit_own & (a["kind"] == TALENT) & (a["group"] == 2) & on].tolist()
        # Swirl (ordinary or Stellar) only: tl.triggers also holds the wielder's Stellar-Conduct triggers.
        out["em"][own & window_mask(t, getattr(tl, "swirl_triggers", {}).get(name, []), e["swirl_s"])] += e["swirl_em"]
        out["em"][own & window_mask(t, skill_hits, e["skill_hit_s"])] += e["skill_hit_em"]
        out["em"][own & window_mask(t, burst_hits, e["burst_hit_s"])] += e["burst_hit_em"]
    elif weapon_name == "Echoes of the Heart":
        mask = window_mask(t, triggers, e["duration_s"]) & own
        out["em"][mask] += e["self_reaction_em"]
        out["stellar"][mask] += e["self_stellar_bonus"]
    elif weapon_name == "The Widsith":
        entries = sorted(a0 for a0, b0, who in tl.on_field if who == name)
        accepted = []
        for s in entries:
            if not accepted or s - accepted[-1] >= e["cd_s"]:
                accepted.append(s)
        mask = window_mask(t, accepted, e["duration_s"]) & own
        # The theme song is random, so this uses the expected value across the three songs.
        out["atk"][mask] += e["atk_pct"] / 3.0
        out["em"][mask] += e["em"] / 3.0
        out["talent"][mask] += e["elemental"] / 3.0
    elif weapon_name == "Clash of Kings":
        accepted = []
        for s in sorted(casts(tl, name, "skill", "burst")):
            if not accepted or s - accepted[-1] >= e["icd_s"]:
                accepted.append(s)
        mask = window_mask(t, accepted, e["duration_s"]) & own
        out["atk"][mask] += e["skill_atk_pct"]
        out["em"][mask] += e["skill_em"]
    elif weapon_name == "Covenant of Frost and Snow":
        mask = window_mask(t, casts(tl, name, "skill"), e["duration_s"]) & own
        out["em"][mask] += e["skill_em"]
    elif weapon_name == "Frostbreath":
        mask = window_mask(t, triggers, e["duration_s"]) & own
        out["atk"][mask] += e["self_reaction_atk_pct"]
    elif weapon_name == "The Stringless":
        out["talent"][own & (a["kind"] == TALENT) & np.isin(a["group"], [1, 2])] += e["skill_burst_dmg"]
    elif weapon_name == 'Beyond the Chrysalis':
        entries = [x for x, y, who in tl.on_field if who == name]
        for start in entries:
            next_leave = min((y for x, y, who in tl.on_field if who == name and x == start), default=start)
            hits = t[hit_own & (a['kind'] == STELLAR) & (t >= start) & (t < next_leave)]
            if len(hits):
                out['cd'][own & (t >= start) & (t < next_leave)] += .56 * scale
            if len(hits) > 1:
                out['stellar'][own & (t >= hits[0]) & (t < next_leave)] += .36 * scale
    elif weapon_name == 'Exaiphanes Blade' and name == 'CMC':
        accepted = []
        for hit in t[hit_own]:
            if not accepted or hit - accepted[-1] >= 5.:
                accepted.append(hit)
        # Generic uses the free R5 (+40%); the ATK bonus scales with the imported refinement.
        atk = account_refined().get('Exaiphanes Blade', {}).get('atk_pct') if sc is not None and getattr(sc, 'account', False) else None
        out['atk'][own & window_mask(t, accepted, 8.)] += atk if atk is not None else weapon['traveler_effect']['atk_pct']
    elif weapon_name == "Astral Vulture's Crimson Plumage":
        swirl = getattr(tl, "swirl_triggers", {}).get(name, [])
        out['atk'][own & window_mask(t, swirl, 12.)] += e['swirl_atk_pct']
        other = sum(ELEMENT[member] != ELEMENT[name] for member in tl.names)
        if other:
            talent = own & (a['kind'] == TALENT)
            charged, burst = (.20, .10) if other == 1 else (.48, .24)
            out['talent'][talent & _is_ca(tl)] += charged * scale
            out['talent'][talent & (a['group'] == 2)] += burst * scale
    elif weapon_name == "Amos' Bow":
        # Strong-Willed: +12% NA/CA DMG + 8% per 0.1s arrow flight (KQM standard: 1 stack on Arrow/NA, 3 stacks on Bloom).
        attack_type = a['attack_type'] if 'attack_type' in a else np.zeros(n)
        na_ca = own & (a['kind'] == TALENT) & (a['group'] == GROUP['na']) & (attack_type != ATTACK_TYPE['plunge'])
        bloom = np.array(['Bloom' in str(x) or 'Codex' in str(x) for x in tl.labels], dtype=bool)
        stacks = np.where(bloom, 3.0, 1.0)
        out['talent'][na_ca] += (e['na_ca_dmg'] + stacks * e['flight_dmg_per_stack'])[na_ca]
    elif weapon_name == 'Fractured Halo':
        out['atk'][own & window_mask(t, casts(tl, name, 'skill', 'burst'), 20.)] += e['cast_atk_pct']
    elif weapon_name == 'Symphonist of Scents':
        out['atk'][own & (a['active_owner'] != owner_idx)] += e['offfield_atk_pct']
    elif weapon_name == 'Calamity Queller':
        for s in casts(tl, name, 'skill'):
            live = own & (t >= s) & (t < s + 20.)
            ramp = np.minimum(6, np.floor(np.maximum(0, t - s))) * (.032 * scale)
            out['atk'][live] = np.maximum(out['atk'][live], (ramp * np.where(a['active_owner'] == owner_idx, 1., 2.))[live])
    elif weapon_name == 'A Thousand Blazing Suns':
        accepted = []
        for s in sorted(casts(tl, name, *SKILL_ABILITIES, 'burst')):
            if not accepted or s - accepted[-1] >= e['cd_s'] - 1e-9:
                accepted.append(s)
        hits = t[hit_own & (a['group'] == 0) & (a['element'] != NEUTRAL)]
        uptime = np.zeros(n, dtype=bool)
        for i, start in enumerate(accepted):
            end = start + e['duration_s']
            next_start = accepted[i + 1] if i + 1 < len(accepted) else np.inf
            last_extension = -np.inf
            for hit in hits[np.searchsorted(hits, start):]:
                if hit > end or hit >= next_start:
                    break
                if hit - last_extension >= e['extend_icd_s'] - 1e-9:
                    end += e['extend_s']
                    last_extension = hit
                    if end >= start + e['duration_s'] + e['max_extend_s'] - 1e-9:
                        break
            uptime |= (t >= start) & (t <= end)
        ns = np.zeros(n, dtype=bool)
        for n0, n1 in getattr(tl, 'nightsoul_windows', {}).get(name, ()):
            ns |= (t >= n0) & (t < n1)
        mult = np.where(ns, e['nightsoul_mult'], 1.0)
        mask = own & uptime
        out['atk'][mask] += e['brilliance_atk_pct'] * mult[mask]
        out['cd'][mask] += e['brilliance_cd'] * mult[mask]
    elif weapon_name == 'Reliquary of Truth':
        # Secret of Lies: EM for 12 s after an Elemental Skill (meropide.cn). Moon of Truth needs Lunar-Bloom DMG, which Stellar
        # teams never deal, so neither it nor the both-active +50% applies. The +8% CRIT Rate is static (weapon_static).
        mask = own & window_mask(t, casts(tl, name, *SKILL_ABILITIES), e['skill_em_duration_s'])
        out['em'][mask] += e['skill_em']
    elif weapon_name == 'A Thousand Floating Dreams':
        other = sum(1 for x in tl.names if x != name and ELEMENT[x] != ELEMENT[name])
        out['talent'][own & (a['kind'] == TALENT)] += e['other_talent'] * other
    elif weapon_name == 'Harbinger of Dawn':
        out['cr'][own] += (.28 if any(h in tl.names for h in ('Vody', 'Alyosha', 'Xianyun')) else .14) * scale
    elif weapon_name == 'Lost Prayer to the Sacred Winds':
        for start, end, who in tl.on_field:
            if who != name:
                continue
            mask = own & (t >= start) & (t < end)
            out['talent'][mask] += (.08 * scale) * np.minimum(4, np.floor((t[mask] - start) / 4))
    elif weapon_name == 'Primordial Jade Winged-Spear':
        # Shared 6s stack timer refreshed by each on-field hit (0.3s ICD); stack applies after the triggering hit.
        accepted = []
        counts = []
        last = -1e9
        cur = 0
        for hit in t[hit_own & (a['active_owner'] == owner_idx)]:
            if not accepted or hit - accepted[-1] >= .3 - 1e-9:
                cur = 1 if hit - last > 6. else min(7, cur + 1)
                last = hit
                accepted.append(hit)
                counts.append(cur)
        if accepted:
            arr = np.asarray(accepted)
            cnt = np.asarray(counts, dtype=float)
            idx = np.searchsorted(arr, t, side='left') - 1
            active = (idx >= 0) & ((t - arr[np.maximum(idx, 0)]) <= 6.)
            stacks = np.where(active, cnt[np.maximum(idx, 0)], 0.)
        else:
            stacks = np.zeros(n)
        out['atk'][own] += stacks[own] * (.032 * scale)
        out['talent'][own & (stacks >= 7)] += .12 * scale
    elif weapon_name == "Thundering Pulse":
        # Three emblems: Normal Attack damage in the last 5s, a Skill in the last 10s, and Energy below full, taken as always.
        attack_type = a['attack_type'] if 'attack_type' in a else np.zeros(n)
        is_normal = (a["kind"] == TALENT) & (a["group"] == GROUP['na']) & ~_is_ca(tl) & (attack_type != ATTACK_TYPE['plunge'])
        normal_hits = t[hit_own & is_normal].tolist()
        stacks = 1 + window_mask(t, normal_hits, 5.0).astype(int) + window_mask(t, casts(tl, name, "skill"), 10.0).astype(int)
        values = np.array([0.0, 0.12, 0.24, 0.40]) * scale
        mask = own & is_normal
        out["talent"][mask] += values[stacks][mask]
    elif weapon_name == "Hamayumi":
        # KQM Full Draw: distinct Normal and Charged bonuses. Assumes less than full Energy.
        attacks = own & (a['kind'] == TALENT) & (a['group'] == GROUP['na'])
        attack_type = a.get('attack_type', ATTACK_TYPE['normal'])
        charged = _is_ca(tl)
        out['talent'][attacks & charged] += .24 * scale
        out['talent'][attacks & ~charged & (attack_type != ATTACK_TYPE['plunge'])] += .32 * scale
    elif weapon_name == "Skyward Pride":
        out["talent"][own & (a["kind"] == TALENT)] += e["common_dmg"]
    elif weapon_name == '"The Catch"':
        mask = own & (a["kind"] == TALENT) & (a["group"] == 2)
        out["talent"][mask] += e["burst_dmg"]
        out["cr"][mask] += e["burst_cr"]
    elif weapon_name == "Winter's Heavy Heart":
        out['stellar'][own] += e['stellar_per_member'] * min(e['max_members'], sum(1 for x in tl.names if ELEMENT[x] in (CRYO, ELECTRO)))
    elif weapon_name == 'Dawning Frost':
        skill_hits = t[hit_own & (a['group'] == 1)].tolist()
        ca_hits = t[hit_own & _is_ca(tl)].tolist()
        out['em'][own] += e['skill_em'] * window_mask(t, skill_hits, e['duration_s'])[own]
        if 'ca_em' in e and ca_hits:
            out['em'][own] += e['ca_em'] * window_mask(t, ca_hits, e['duration_s'])[own]
    elif weapon_name == 'New Bough':
        uses = sorted(casts(tl, name, 'skill', 'coda'))
        triggers = []
        last = -1e9
        for h in t[hit_own]:
            k = np.searchsorted(uses, h, side='right') - 1
            if k >= 0 and h - uses[k] <= e['after_skill_s'] and h - last >= e['icd_s'] - 1e-9:
                triggers.append(h)
                last = h
        if triggers:
            arr = np.array(triggers)
            stacks = np.minimum(e['max_stacks'], np.searchsorted(arr, t, side='right') - np.searchsorted(arr, t - e['stack_s'], side='left'))
            out['atk'][own] += e['atk_per_stack'] * stacks[own]
            out['stellar'][own] += e['stellar_per_stack'] * stacks[own]
    elif weapon_name == 'Silver Light':
        uses = np.array(sorted(casts(tl, name, 'skill', 'coda')))
        if len(uses):
            stacks = np.minimum(e['max_stacks'], np.searchsorted(uses, t, side='right') - np.searchsorted(uses, t - e['duration_s'], side='left'))
            out['em'][own] += e['skill_em_stack'] * stacks[own]
    elif weapon_name == 'Cashflow Supervision':
        stacks = hp_change_stacks(tl, name, t, e['duration_s'], e['max_stacks'], e['icd_s'])
        attack_type = a['attack_type'] if 'attack_type' in a else np.zeros(n)
        ca = _is_ca(tl)
        normal = own & (a['kind'] == TALENT) & (a['group'] == GROUP['na']) & (attack_type != ATTACK_TYPE['plunge'])
        out['talent'][normal & ~ca] += e['na_per_stack'] * stacks[normal & ~ca]
        out['talent'][normal & ca] += e['ca_per_stack'] * stacks[normal & ca]
        out['sc_only_stellar'][own] += e['stellar_per_stack'] * stacks[own]
    elif weapon_name == 'Splendor of Tranquil Waters':
        stacks = hp_change_stacks(tl, name, t, e['duration_s'], e['skill_max_stacks'], e['icd_s'])
        skill = own & (a['kind'] == TALENT) & (a['group'] == GROUP['skill'])
        out['talent'][skill] += e['skill_dmg_per_stack'] * stacks[skill]
    elif weapon_name == 'Fleuve Cendre Ferryman':
        skill = own & (a['kind'] == TALENT) & (a['group'] == GROUP['skill'])
        out['cr'][skill] += e['skill_cr']
    elif weapon_name == 'Mistsplitter Reforged':
        elem_na = t[hit_own & (a['group'] == GROUP['na']) & (a['element'] != NEUTRAL) & ~_is_ca(tl)].tolist()
        s1 = window_mask(t, elem_na, e['na_duration_s'])
        s2 = window_mask(t, casts(tl, name, 'burst'), e['burst_duration_s'])
        s3 = sub_full_energy_mask(tl, name, t)
        stacks = s1.astype(int) + s2.astype(int) + s3.astype(int)
        vals = np.array([0.0, e['emblem_1'], e['emblem_2'], e['emblem_3']])
        match_elem = own & (a['kind'] == TALENT) & (a['element'] == ELEMENT[name])
        out['talent'][match_elem] += vals[stacks][match_elem]
    if "elemental" in e and weapon_name not in ("The Widsith", 'Lost Prayer to the Sacred Winds'):
        out["talent"][own & (a["kind"] == TALENT)] += e["elemental"]
    if "rules" in weapon:
        ruled = passives.rule_effects(tl, owner_idx, weapon["rules"], refinement_in(weapon_name, sc))
        for key, bonus in ruled.items():
            out[key][own] += bonus[own]
    return out


def hp_change_stacks(tl: Timeline, name: str, t: np.ndarray, duration: float, cap: int, icd: float = 0.0) -> np.ndarray:
    """Stacks gained when the holder's current HP changes, each lasting duration, at most cap, at most one per icd."""
    kept = []
    for x in sorted(getattr(tl, 'hp_changes', {}).get(name, [])):
        if not kept or x - kept[-1] >= icd - 1e-9:
            kept.append(x)
    if not kept:
        return np.zeros(len(t))
    arr = np.array(kept)
    count = np.searchsorted(arr, t, side='right') - np.searchsorted(arr, t - duration, side='left')
    return np.minimum(cap, count).astype(float)


def _elegy_starts(tl: Timeline, owner_idx: int, e: dict) -> list[float]:
    """Elegy for the End (meropide.cn): a Sigil when the holder's Skill or Burst hits, at most one per 0.2 s, also off field.
    Four Sigils give the party its buff for 12 s; no Sigils are gained for 20 s after it triggers."""
    a = tl.arrays
    t = a["t"]
    hits = t[(a["owner"] == owner_idx) & np.isin(a["group"], [1, 2])]
    starts = []
    sigils = 0
    last = -1e9
    locked_until = -1e9
    for h in hits:
        if h < locked_until or h - last < e["sigil_icd_s"] - 1e-9:
            continue
        last = h
        sigils += 1
        if sigils >= e["sigils"]:
            starts.append(h)
            locked_until = h + e["sigil_lockout_s"]
            sigils = 0
    return starts


def elegy_mask(tl: Timeline, owner_idx: int, e: dict) -> np.ndarray:
    return window_mask(tl.arrays['t'], _elegy_starts(tl, owner_idx, e), e["duration_s"])


def breezeborne_mask(tl: Timeline, owner_idx: int, e: dict) -> np.ndarray:
    """Thus Lied the Viper: three Skill or Burst hits by the holder give the party its bonus for 12 s, with no stacking meanwhile."""
    a = tl.arrays
    t = a["t"]
    hits = t[(a["owner"] == owner_idx) & np.isin(a["group"], [1, 2])]
    starts = []
    stacks = 0
    last = -1e9
    until = -1e9
    for h in hits:
        if h < until or h - last < 0.03 - 1e-9:
            continue
        last = h
        stacks += 1
        if stacks >= e["stacks"]:
            starts.append(h)
            until = h + e["duration_s"]
            stacks = 0
    return window_mask(t, starts, e["duration_s"])


def adeptal_cadence_mask(tl: Timeline, effect: dict) -> np.ndarray:
    """The party's attack hits refresh the damage bonus after the triggering hit."""
    a = tl.arrays
    t = a['t']
    attacks = np.flatnonzero((a['group'] == GROUP['na']) & np.isin(a['kind'], (TALENT, STELLAR)))
    starts = []
    for i in attacks:
        if not starts or t[i] - t[starts[-1]] >= effect['cadence_icd_s'] - 1e-9:
            starts.append(i)
    if not starts:
        return np.zeros(len(t), dtype=bool)
    idx = np.searchsorted(starts, np.arange(len(t)), side='left') - 1
    since = t - t[np.asarray(starts)[np.maximum(0, idx)]]
    return (idx >= 0) & (since <= effect['cadence_duration_s'])


def sacrificial_jade_mask(tl, name, t, off_s=5., cancel_s=10.):
    """Active after more than off_s seconds off field; cancelled after cancel_s seconds on field (five and ten for
    Sacrificial Jade and Blazing Lionfang).

    Each off-field gap is checked on its own, so the buff lapses on re-entry once it runs out
    and only returns five seconds after the wielder leaves again.
    """
    eligible = np.zeros(len(t), dtype=bool)
    previous_end = 0.
    segments = sorted((a, b) for a, b, who in tl.on_field if who == name)
    for start, end in segments:
        if start - previous_end >= off_s:
            eligible |= (t >= previous_end + off_s) & (t < start)
            eligible |= (t >= start) & (t < min(end, start + cancel_s))
        previous_end = end
    eligible |= t >= previous_end + off_s
    return eligible


def _freedom_sworn_starts(tl, name):
    """Two reactions at least 0.5s apart activate the buff. New sigils lock out for 20s."""
    sigils = 0
    last = -1e9
    locked = -1e9
    starts = []
    for x in sorted(_elemental_reactions(tl, name)):
        if x < locked or x - last < .5:
            continue
        last = x
        sigils += 1
        if sigils == 2:
            starts.append(x)
            sigils = 0
            locked = x + 20.
    return starts


def _broken_pines_starts(tl, i):
    """Song of Broken Pines: four Sigils from Normal or Charged hits (one per 0.3 s) start the party buff, then none for 20 s."""
    hits = np.sort(np.concatenate([passives.trigger_times(tl, i, on) for on in ('normal_hit', 'charged_hit')]))
    starts = []
    sigils = 0
    last = -1e9
    locked = -1e9
    for x in hits:
        if x < locked or x - last < .3 - 1e-9:
            continue
        last = x
        sigils += 1
        if sigils == 4:
            starts.append(x)
            sigils = 0
            locked = x + 20.
    return starts


def freedom_sworn_mask(tl, name, t):
    return window_mask(t, _freedom_sworn_starts(tl, name), 12.)


def finale_flat_atk(tl, name, t, hp, scenario=None):
    """Finale of the Deep flat ATK: min(300, 4.8% of the Bond of Life cleared) at R5 for 15s (scaled by refinement in Account mode).

    A Skill grants a Bond of Life worth 25% of Max HP, once every 10s. Vody and Alyosha heal the active
    character while Xianyun heals the whole party, clearing the Bond on the first eligible heal tick.
    """
    active_heals = sorted(casts(tl, 'Vody', 'heal') + casts(tl, 'Alyosha', 'heal') + casts(tl, 'Bennett', 'heal'))
    party_heals = sorted(casts(tl, 'Xianyun', 'heal') + casts(tl, 'Escoffier', 'heal') + casts(tl, 'Furina', 'heal'))
    on_field = sorted((a, b) for a, b, who in tl.on_field if who == name)
    eligible_heals = sorted([h for h in active_heals if any(a <= h < b for a, b in on_field)] + party_heals)
    granted = []
    last = -1e9
    for cast in sorted(casts(tl, name, 'skill', 'coda', 'windborne')):
        if cast - last < 10.:
            continue
        last = cast
        clear = next((h for h in eligible_heals if h >= cast), None)
        if clear is not None:
            granted.append(clear)
    scale = refinement_scale('Finale of the Deep', scenario)
    return window_mask(t, granted, 15.) * np.minimum(300. * scale, (.048 * scale) * .25 * hp)


def apply_pre_hp_weapon_stats(tl: Timeline, name: str, weapon_name: str, x: dict, scenario, t: np.ndarray) -> None:
    """Apply off-field weapon passives whose HP%/ATK%/EM adjust stats before HP totals are computed."""
    if weapon_name == 'Sacrificial Jade':
        scale = refinement_scale('Sacrificial Jade', scenario)
        eligible = sacrificial_jade_mask(tl, name, t)
        x['hp_pct'] += eligible * (.64 * scale)
        x['em'] += eligible * (80. * scale)
    elif weapon_name == 'Blazing Lionfang':
        e = account_effect(weapon_name, weapon_data(weapon_name)['effect'], scenario)
        active = sacrificial_jade_mask(tl, name, t, e['offfield_s'], e['onfield_cancel_s'])
        x['atk_pct'] += active * e['offfield_atk_pct']
    elif weapon_name == 'Splendor of Tranquil Waters':
        e = account_effect(weapon_name, weapon_data(weapon_name)['effect'], scenario)
        ally_changes = []
        for other, times in getattr(tl, 'hp_changes', {}).items():
            if other != name:
                ally_changes.extend(times)
        kept = []
        for hx in sorted(ally_changes):
            if not kept or hx - kept[-1] >= e['icd_s'] - 1e-9:
                kept.append(hx)
        if kept:
            arr = np.asarray(kept)
            stacks = np.minimum(e['hp_max_stacks'], np.searchsorted(arr, t, side='right') - np.searchsorted(arr, t - e['duration_s'], side='left'))
            x['hp_pct'] += e['hp_per_stack'] * stacks
    elif weapon_name == 'Fleuve Cendre Ferryman':
        e = account_effect(weapon_name, weapon_data(weapon_name)['effect'], scenario)
        x['er'] = x['er'] + e['cast_er'] * window_mask(t, casts(tl, name, *SKILL_ABILITIES), e['duration_s'])


def apply_post_hp_weapon_stats(tl: Timeline, i: int, weapon_name: str, base_er: float, x: dict, scenario, t: np.ndarray) -> None:
    """Apply self stat conversions evaluated after HP totals are computed."""
    if weapon_name == 'Engulfing Lightning':
        scale = refinement_scale('Engulfing Lightning', scenario)
        own_r = owned_weapons().get('Engulfing Lightning', 1) if scenario is not None and getattr(scenario, 'account', False) else 1
        cap = .8 + .1 * (own_r - 1)
        x['atk_pct'] = x['atk_pct'] + np.minimum(cap, (.28 * scale) * np.maximum(0., base_er - 1.))
    elif weapon_name == 'Staff of Homa':
        scale = refinement_scale('Staff of Homa', scenario)
        x['flat'] = x['flat'] + (.008 * scale) * x['hp']
    elif weapon_name == 'Primordial Jade Cutter':
        # meropide.cn: ATK +1.2% of max HP at R1 (the account's refinement in Account mode); its +20% HP is static.
        x['flat'] = x['flat'] + account_effect(weapon_name, weapon_data(weapon_name)['effect'], scenario)['hp_to_atk'] * x['hp']
    elif weapon_name == 'Staff of the Scarlet Sands':
        scale = refinement_scale('Staff of the Scarlet Sands', scenario)
        own_skill = t[(tl.arrays['owner'] == i) & (tl.arrays['group'] == 1)]
        stacks = np.minimum(3, np.searchsorted(own_skill, t, side='right') - np.searchsorted(own_skill, t - 10., side='left')) if len(own_skill) else np.zeros(len(t))
        x['flat'] = x['flat'] + ((.52 + .28 * stacks) * scale) * x['em']


def apply_team_weapon_effects(tl: Timeline, gear, out: dict, scenario, t: np.ndarray) -> None:
    """Apply shared team-wide weapon buffs and transfers across party members."""
    a = tl.arrays
    # TTDS transfers to the character who actually follows the holder; no pre-fight proc.
    for n, g in zip(tl.names, gear):
        if g.weapon != 'Thrilling Tales of Dragon Slayers':
            continue
        ttds_atk = .48 * refinement_scale('Thrilling Tales of Dragon Slayers', scenario)
        last = -1e9
        segments = tl.on_field
        for j, (start, end, who) in enumerate(segments[:-1]):
            if who != n or end - last < 21.:  # meropide.cn: the real cooldown is ~21 s
                continue
            nextname = segments[j + 1][2]
            out[nextname]['atk_pct'] += window_mask(t, [end], 10.) * ttds_atk
            last = end
    breeze_mask = None
    cadence_mask = None
    pingmo_atk = {}
    pingmo_dmg = {}
    zhongli_sig_dmg = {}
    crane_bonus = None
    millennial = {'atk_pct': [], 'em': [], 'talent': []}
    for n, g in zip(tl.names, gear):
        if g.weapon == "Crane's Echoing Call":
            effect = account_effect(g.weapon, weapon_data(g.weapon)['effect'], scenario)
            plunge = (a['kind'] == TALENT) & (a['group'] == GROUP['na']) & (a['attack_type'] == ATTACK_TYPE['plunge'])
            starts = np.flatnonzero(plunge & (a['owner'] == tl.names.index(n)))
            if len(starts):
                previous = np.searchsorted(starts, np.arange(len(t)), side='left') - 1
                mask = (previous >= 0) & (t - t[starts[np.maximum(previous, 0)]] < effect['plunge_dmg_duration_s'])
                bonus = mask * plunge * effect['plunge_dmg']
                crane_bonus = bonus if crane_bonus is None else np.maximum(crane_bonus, bonus)
        if g.weapon == 'A Thousand Floating Dreams':
            for m in out:
                if m != n:
                    out[m]['em'] = out[m]['em'] + 40.
        if g.weapon == 'Breezeborne Refrain':
            # meropide.cn: several copies in a team don't stack, so only the union of the holders' windows counts.
            wi = tl.names.index(n)
            fx = account_effect(g.weapon, weapon_data(g.weapon)['effect'], scenario)
            mask = breezeborne_mask(tl, wi, fx).astype(float)
            new = np.maximum(breeze_mask, mask) if breeze_mask is not None else mask
            gain = new - (breeze_mask if breeze_mask is not None else 0.)
            breeze_mask = new
            for m in out:
                out[m]['stellar'] = out[m]['stellar'] + fx['team_stellar'] * gain
        if g.weapon == 'Elegy for the End':
            fx = account_effect(g.weapon, weapon_data(g.weapon)['effect'], scenario)
            for start in _elegy_starts(tl, tl.names.index(n), fx):
                millennial['em'].append((start, fx['team_em'], fx['duration_s']))
                millennial['atk_pct'].append((start, fx['team_atk_pct'], fx['duration_s']))
        if g.weapon == 'Freedom-Sworn':
            scale = refinement_scale(g.weapon, scenario)
            for start in _freedom_sworn_starts(tl, n):
                millennial['atk_pct'].append((start, .20 * scale, 12.))
                millennial['talent'].append((start, .16 * scale, 12.))
        if g.weapon == 'Song of Broken Pines':
            for start in _broken_pines_starts(tl, tl.names.index(n)):
                millennial['atk_pct'].append((start, .20 * refinement_scale(g.weapon, scenario), 12.))
        if g.weapon == 'Symphonist of Scents':
            fx = account_effect(g.weapon, weapon_data(g.weapon)['effect'], scenario)
            dur = fx.get('heal_duration_s', 3.0)
            heals = casts(tl, n, 'heal')
            wielder_mask = window_mask(t, heals, dur)
            out[n]['atk_pct'] = out[n]['atk_pct'] + fx['heal_atk_pct'] * wielder_mask
            if n == 'Hu Tao':
                # Hu Tao's Burst heals only herself.
                continue
            burst_heals = [x + character('Escoffier')['timings']['burst_hit_s'] for x in casts(tl, n, 'burst')] if n == 'Escoffier' else heals if n == 'Xianyun' else []
            party_mask = window_mask(t, burst_heals, dur)
            for mi, m in enumerate(tl.names):
                if m == n:
                    continue
                mask = party_mask | (wielder_mask & (a['active_owner'] == mi))
                out[m]['atk_pct'] = out[m]['atk_pct'] + fx['heal_atk_pct'] * mask
        if g.weapon == PINGMO_SIGNATURE:  # pingmo_sig: A Reed to Sing the Seasons, the beta polearm with ID 13518
            fx = account_effect(g.weapon, weapon_data(g.weapon)['effect'], scenario)
            melody = window_mask(t, casts(tl, n, *SKILL_ABILITIES, 'burst'), fx['melody_duration_s'])
            if cadence_mask is None:
                cadence_mask = adeptal_cadence_mask(tl, fx) & (a['element'] != NEUTRAL)
            atk_bonus = fx['cast_atk_pct'] * melody
            dmg_bonus = fx['cadence_elemental'] * cadence_mask
            recipients = list(out) if is_liyue(n) else [n]
            for m in recipients:
                pingmo_atk[m] = atk_bonus if m not in pingmo_atk else np.maximum(pingmo_atk[m], atk_bonus)
                pingmo_dmg[m] = dmg_bonus if m not in pingmo_dmg else np.maximum(pingmo_dmg[m], dmg_bonus)
        if g.weapon == ZHONGLI_SIGNATURE:  # zhongli_sig: Goldbound Pact, the beta polearm with ID 13519
            fx = account_effect(g.weapon, weapon_data(g.weapon)['effect'], scenario)
            active = window_mask(t, casts(tl, n, 'shield'), fx['duration_s'])
            mult = fx['liyue_multiplier'] if is_liyue(n) else 1.0
            bonus = active * mult * np.minimum(fx['dmg_cap'], fx['dmg_per_1000_hp'] * out[n]['hp'] / 1000.)
            wi = tl.names.index(n)
            for mi, m in enumerate(tl.names):
                elig = bonus if mi == wi else bonus * (a['active_owner'] == mi)
                zhongli_sig_dmg[m] = elig if m not in zhongli_sig_dmg else np.maximum(zhongli_sig_dmg[m], elig)
    for m, bonus in pingmo_atk.items():
        out[m]['atk_pct'] += bonus
    for m, bonus in pingmo_dmg.items():
        out[m]['talent'] += bonus
    for m, bonus in zhongli_sig_dmg.items():
        out[m]['talent'] += bonus
    if crane_bonus is not None:
        for stats in out.values():
            stats['talent'] += crane_bonus
    # The most recent Millennial Movement proc replaces overlapping bonuses of the same type.
    for stat, effects in millennial.items():
        if not effects:
            continue
        bonus = np.zeros(len(t))
        for start, amount, duration in sorted(effects, key=lambda effect: effect[0]):
            bonus[(t >= start) & (t <= start + duration)] = amount
        if stat == 'talent':
            bonus *= a['group'] == 0  # includes Normal, Charged and Plunging attacks
        for stats in out.values():
            stats[stat] += bonus
    for wi, (name, g) in enumerate(zip(tl.names, gear)):
        if g.weapon in ('Wandering Evenstar', 'Makhaira Aquamarine'):
            fx = account_effect(g.weapon, weapon_data(g.weapon)['effect'], scenario)
            gain = fx['em_to_atk'] * out[name]['em']
            for m in out:
                out[m]['flat'] += gain * (1. if m == name else fx['team_share'])
        if g.weapon == 'Torrents of Spring':
            fx = account_effect(g.weapon, weapon_data(g.weapon)['effect'], scenario)
            electro = t[(a['owner'] == wi) & (a['element'] == ELECTRO) & (a['kind'] <= STELLAR)].tolist()
            stellar = _conduct_hits(tl, wi, name)
            dur = fx['decree_duration_s']
            active_bonus = (fx['decree_stellar_active'] * window_mask(t, electro, dur)
                            + fx['complete_stellar_active'] * torrents_enhanced(t, electro, stellar, dur))
            for i, recipient in enumerate(tl.names):
                # The holder's active component is already included in weapon_effects.
                if i != wi:
                    out[recipient]['stellar'] += active_bonus * (a['active_owner'] == i) * (a['reaction'] == 0)
