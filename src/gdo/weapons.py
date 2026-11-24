"""Weapon policy and passives. Passives become per-hit arrays computed from the Timeline."""
from __future__ import annotations

from typing import Dict, List, Optional

import numpy as np

from .data import character, weapons as _weapons
from .rotation import ELEMENT, STELLAR, TALENT, ELECTRO, Timeline

EXCLUDED_CLASSES = {"limited_5star", "weapon_banner_4star", "past_event_4star"}
ELIGIBLE_CLASSES = {"standard", "craftable", "starglitter_shop", "battle_pass", "fishing", "story_reward"}


def signature_of(name: str) -> Optional[str]:
    return character(name).get("signature")


def weapon_data(name: str) -> dict:
    data = _weapons()
    if name in data["signature_weapons"]:
        out = dict(data["signature_weapons"][name])
        out["name"] = name
        out["class"] = "signature"
        return out
    for weapon in data["alternatives"]:
        if weapon["name"] == name:
            return weapon
    raise KeyError(f"Unknown weapon {name}")


def refinement(weapon: dict) -> int:
    """Project rule: 4-stars are R5 and 5-stars are R1."""
    return 5 if weapon["star"] == 4 else 1


def alternatives_for(name: str, allow_battle_pass: bool = True) -> List[str]:
    wtype = character(name)["weapon_type"]
    out = []
    for w in _weapons()["alternatives"]:
        if w["type"] != wtype or w["class"] not in ELIGIBLE_CLASSES:
            continue
        if not allow_battle_pass and w["class"] == "battle_pass":
            continue
        out.append(w["name"])
    return out


def weapons_for(name: str, signature: bool, allow_battle_pass: bool = True) -> List[str]:
    if signature:
        sig = signature_of(name)
        return [sig] if sig else []
    return alternatives_for(name, allow_battle_pass)


def window_mask(times: np.ndarray, starts: List[float], duration: float) -> np.ndarray:
    """True for each time that falls within duration after any start."""
    if not len(starts):
        return np.zeros(len(times), dtype=bool)
    arr = np.sort(np.asarray(starts))
    idx = np.searchsorted(arr, times, side="right") - 1
    ok = idx >= 0
    diff = np.where(ok, times - arr[np.clip(idx, 0, None)], np.inf)
    return diff <= duration


def casts(tl: Timeline, name: str, *abilities) -> List[float]:
    return [t for n, a, t in tl.casts if n == name and a in abilities]


def stellar_times(tl: Timeline, owner_idx: int) -> List[float]:
    a = tl.arrays
    return a["t"][(a["owner"] == owner_idx) & (a["kind"] == STELLAR)].tolist()


def zero_effects(n: int) -> Dict[str, np.ndarray]:
    return {k: np.zeros(n) for k in ("atk", "flat", "em", "cr", "cd", "stellar", "stellar_cd", "sc_only_stellar", "common", "talent")}


def weapon_static(weapon: dict, name: str, tl: Timeline) -> Dict[str, float]:
    """Unconditional stats from the weapon passive."""
    e = weapon.get("effect", {})
    out = {k: e[k] for k in ("atk_pct", "cr", "cd") if k in e and not e.get("widsith")}
    if e.get("jade_vista"):
        same = sum(1 for n in tl.names if n != name and ELEMENT[n] == ELEMENT[name])
        other = 3 - same
        out["em"] = e["same_em"] * same
        out["atk_pct"] = e["other_atk_pct"] * other
    return out


def weapon_effects(tl: Timeline, owner_idx: int, name: str, weapon_name: str) -> Dict[str, np.ndarray]:
    """Time-dependent passive effects for one wielder. These are per-hit arrays for the whole team."""
    a = tl.arrays
    n = len(a["t"])
    out = zero_effects(n)
    t = a["t"]
    own = a["owner"] == owner_idx
    weapon = weapon_data(weapon_name)
    e = weapon.get("effect", {})
    triggers = tl.triggers.get(name, [])

    if weapon_name == "A Teaspoon of Transcendence":
        ca_hits = t[own & np.isin(tl.labels, ["Sandrone: Sweeping fire", "Sandrone: Condensed beam", "Sandrone: Condensed beam (no Radiance)"])].tolist()
        mask = window_mask(t, ca_hits, e["ca_stack_duration_s"]) & own
        out["stellar"][mask] += e["ca_stellar_bonus_stack"] * e["ca_stack_max"]
    elif weapon_name == "Silverdawn":
        starts = sorted(casts(tl, name, "skill", "burst"))
        hits = stellar_times(tl, owner_idx)
        uptime = np.zeros(n, dtype=bool)
        for i, s in enumerate(starts):
            end = s + e["base_duration_s"]
            extends = 0
            for h in hits:
                if s <= h <= end and extends < e["extend_max"]:
                    end += e["extend_s"]
                    extends += 1
            uptime |= (t >= s) & (t <= end)
        mask = uptime & own
        out["atk"][mask] += e["cast_atk_pct"]
        out["stellar_cd"][mask] += e["cast_stellar_cd"]
    elif weapon_name == "Torrents of Spring":
        electro_hits = t[own & (a["element"] == ELECTRO)].tolist()
        sc_hits = stellar_times(tl, owner_idx)
        decree = window_mask(t, electro_hits, e["decree_duration_s"])
        complete = window_mask(t, sc_hits, e["decree_duration_s"])
        active = a["onfield"] == 1.0
        out["stellar"][decree & active] += e["decree_stellar_active"]
        out["stellar"][complete & active] += e["complete_stellar_active"]
        out["atk"][complete & own] += e["complete_atk_pct"]
    elif weapon_name == "Whitelake Frostfeather":
        skill_hits = t[own & (a["group"] == 1)]
        stacks = np.zeros(n)
        for hit in skill_hits:
            stacks += (t >= hit) & (t <= hit + e["stack_duration_s"])
        stacks = np.minimum(stacks, e["stack_max"])
        out["atk"][own] += (stacks * e["skill_atk_stack"])[own]
        out["stellar_cd"][own & (stacks >= e["stack_max"])] += e["stellar_cd_at_max"]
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
        skill_casts = casts(tl, name, "skill")
        mask = window_mask(t, skill_casts, e["skill_em_duration_s"]) & own
        out["em"][mask] += e["skill_em"] + e["stack_em"] * e["stack_max"]
        rad = mask & (a["in_field"] == 1.0)
        out["stellar_cd"][rad] += e["stack_sc_cd"] * e["stack_max"]
    elif weapon_name in ("Blade of Atonement", "Song of the Vigil"):
        mask = window_mask(t, triggers, e["duration_s"]) & own
        out["atk"][mask] += e["self_stellar_atk_pct"]
        if "self_reaction_em" in e:
            out["em"][mask] += e["self_reaction_em"]
    elif weapon_name == "Forged by the Golden Melody":
        out["atk"][own] += e["cycle_atk_pct"] / 3.0
        out["em"][own] += e["cycle_em"] / 3.0
        out["stellar"][own] += e["cycle_stellar"] / 3.0
        accepted = []
        for s in sorted(triggers):
            if not accepted or s - accepted[-1] >= e["contrapuntal_icd_s"]:
                accepted.append(s)
        mask = window_mask(t, accepted, e["contrapuntal_duration_s"]) & own
        out["atk"][mask] += e["cycle_atk_pct"] / 3.0
        out["em"][mask] += e["cycle_em"] / 3.0
        out["stellar"][mask] += e["cycle_stellar"] / 3.0
    elif weapon_name == "Tidal Shadow":
        heals = casts(tl, "Alyosha", "heal")
        active_sandrone = np.zeros(n, dtype=bool)
        for h in heals:
            active_sandrone |= (t >= h) & (t <= h + e["duration_s"])
        out["atk"][active_sandrone & own & (a["onfield"] == 1.0)] += e["healed_atk_pct"]
    elif weapon_name == "Emberwell":
        mask = window_mask(t, triggers, e["duration_s"]) & own
        out["atk"][mask] += e["self_reaction_atk_pct"]
        out["stellar"][mask] += e["self_stellar_bonus"]
    elif weapon_name == "Finale of the Deep":
        mask = window_mask(t, casts(tl, name, "skill", "burst"), e["duration_s"]) & own
        out["atk"][mask] += e["skill_atk_pct"]
    elif weapon_name == "Heretic's Molten Blade":
        out["atk"][own & (a["onfield"] == 1.0)] += e["onfield_atk_pct"]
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
    elif weapon_name == "Lion's Roar":
        out["talent"][own & (a["kind"] == TALENT)] += e["talent_dmg_vs_electro"] * 0.5
    elif weapon_name == "The Stringless":
        out["talent"][own & (a["kind"] == TALENT) & (a["group"] >= 1)] += e["skill_burst_dmg"]
    elif weapon_name == "Skyward Pride":
        out["talent"][own & (a["kind"] == TALENT)] += e["common_dmg"]
    elif weapon_name == '"The Catch"':
        mask = own & (a["kind"] == TALENT) & (a["group"] == 2)
        out["talent"][mask] += e["burst_dmg"]
        out["cr"][mask] += e["burst_cr"]
    if "elemental" in e and weapon_name != "The Widsith":
        out["talent"][own & (a["kind"] == TALENT)] += e["elemental"]
    return out

