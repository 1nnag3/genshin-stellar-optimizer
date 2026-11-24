"""Build stats, combine gear with a Timeline, and score every damage instance."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Dict, List, Optional, Sequence

import numpy as np

from .artifacts import ROLL_TYPES, budget, roll_value, set_effects, set_static, team_set_effects
from .damage import def_multiplier, em_bonus_stellar, res_multiplier, crit_multiplier
from .data import HOLDERS, artifacts as _artifacts, character, mechanics
from .rotation import BASELINE, CRYO, ELECTRO, STELLAR, TALENT, Scenario, Timeline
from .weapons import weapon_data, weapon_effects, weapon_static, zero_effects

GENERAL = mechanics()["general"]
DEF_MULT = def_multiplier(90, GENERAL["enemy_default"]["level"])


@dataclass
class Gear:
    weapon: str
    artifact_set: str
    sands: str = "atk_pct"
    goblet: str = "atk_pct"
    circlet: str = "cr"
    rolls: Dict[str, int] = field(default_factory=dict)


def fixed_rolls(name_budget="high"):
    return budget(name_budget)["fixed_per_type"]


def base_stats(name: str, gear: Gear, tl: Timeline, roll_budget: str = "high") -> Dict[str, float]:
    """Stats before time-based buffs."""
    main = _artifacts()["main_stats"]
    char = character(name)
    weapon = weapon_data(gear.weapon)
    s = dict(base=char["base"]["atk"] + weapon["base"], atk_pct=0.0, flat=main["feather_atk"], em=char["base"].get("em", 0.0),
             cr=GENERAL["base_cr"], cd=GENERAL["base_cd"], er=1.0, elemental=0.0, burst_dmg=0.0)
    asc = char["ascension"]
    s[asc["stat"]] = s.get(asc["stat"], 0.0) + asc["value"]
    sub_stat, sub_val = weapon["sub"]
    if sub_stat in s:
        s[sub_stat] += sub_val
    for stat, value in weapon_static(weapon, name, tl).items():
        s[stat] = s.get(stat, 0.0) + value
    for stat, value in set_static(gear.artifact_set).items():
        if stat == "electro":
            if char["element"] == "electro":
                s["elemental"] += value
        elif stat in ("atk_pct", "em"):
            s[stat] += value
        elif stat == "burst_dmg":
            s["burst_dmg"] += value
    for slot in (gear.sands, gear.goblet, gear.circlet):
        s[slot if slot != "elemental" else "elemental"] += main[slot]
    fixed = fixed_rolls(roll_budget)
    for stat in ROLL_TYPES:
        s[stat] += fixed * roll_value(stat)
    s["flat"] += fixed * roll_value("atk_flat")
    for stat, count in gear.rolls.items():
        s[stat] += count * roll_value(stat)
    return s


class TeamEval:
    """Scores a Timeline for a set of builds. Gear arrays are cached for speed."""

    def __init__(self, tl: Timeline, scenario: Scenario = BASELINE, roll_budget: str = "high"):
        self.tl = tl
        self.scenario = scenario
        self.roll_budget = roll_budget
        self._char_cache: Dict = {}
        a = tl.arrays
        self.owner = a["owner"].astype(int)
        self.steady = a["steady"].astype(bool)
        self.is_stellar = a["kind"] == STELLAR
        self.is_talent = ~self.is_stellar
        self.is_cryo = a["element"] == CRYO
        # Restrict evaluation to the steady window for speed.
        self.mask = self.steady

    def effects_for(self, gear: Sequence[Gear]):
        tl = self.tl
        n = len(tl.arrays["t"])
        out = zero_effects(n)
        for i, name in enumerate(tl.names):
            key = (i, gear[i].weapon, gear[i].artifact_set)
            cached = self._char_cache.get(key)
            if cached is None:
                we = weapon_effects(tl, i, name, gear[i].weapon)
                se = set_effects(tl, i, name, gear[i].artifact_set)
                cached = {k: we[k] + se[k] for k in out}
                self._char_cache[key] = cached
            for k in out:
                out[k] = out[k] + cached[k]
        team_key = ("team",) + tuple(g.artifact_set for g in gear)
        cached = self._char_cache.get(team_key)
        if cached is None:
            cached = team_set_effects(tl, gear)
            self._char_cache[team_key] = cached
        for k in out:
            out[k] = out[k] + cached[k]
        return out

    def jubilee(self, stats: Dict[str, Dict[str, float]]) -> float:
        values = []
        for name in self.tl.names:
            if name not in HOLDERS:
                continue
            p = character(name)["passives"]
            s = stats[name]
            if name == "Mitya":
                values.append(min(p["jubilee_per_em"] * s["em"], p["jubilee_cap"]))
            else:
                atk = s["base"] * (1 + s["atk_pct"]) + s["flat"]
                values.append(min(p["jubilee_per_100_atk"] * atk / 100.0, p["jubilee_cap"]))
        if not values:
            return 0.0
        return sum(values) if self.scenario.base_bonus == "stack" else max(values)

    def damage(self, gear: Sequence[Gear]) -> np.ndarray:
        """Damage per instance across the whole timeline. Zero outside the steady window."""
        tl = self.tl
        a = tl.arrays
        names = tl.names
        stats = {n: base_stats(n, gear[i], tl, self.roll_budget) for i, n in enumerate(names)}
        fx = self.effects_for(gear)
        m = self.mask
        owner = self.owner[m]
        base = np.array([stats[n]["base"] for n in names])[owner]
        atk_pct = np.array([stats[n]["atk_pct"] for n in names])[owner] + a["atk"][m] + fx["atk"][m]
        flat = np.array([stats[n]["flat"] for n in names])[owner] + fx["flat"][m]
        if "Danica" in names:
            d = stats["Danica"]
            a4 = character("Danica")["passives"]["a4_entry_atk"] * self.scenario.danica_a4_stacks
            dan_atk = d["base"] * (1 + d["atk_pct"] + a4) + d["flat"]
            dan_flat = np.minimum(a["dan_ratio"][m] * dan_atk, a["dan_cap"][m])
            flat = flat + dan_flat
            own_d = owner == names.index("Danica")
            atk_pct = atk_pct + own_d * a4
            toast_stat = dan_atk
        else:
            toast_stat = 0.0
        atk = base * (1 + atk_pct) + flat
        em = np.array([stats[n]["em"] for n in names])[owner] + a["em"][m] + fx["em"][m]
        if "Sandrone" in names:
            p = character("Sandrone")["passives"]
            own_s = owner == names.index("Sandrone")
            em = em + own_s * np.minimum(p["a4_em_per_atk"] * atk, p["a4_em_cap"])
        cr = np.array([stats[n]["cr"] for n in names])[owner] + a["cr"][m] + fx["cr"][m]
        cd = np.array([stats[n]["cd"] for n in names])[owner] + a["cd"][m] + fx["cd"][m]
        er = np.array([stats[n]["er"] for n in names])[owner]

        stellar = self.is_stellar[m]
        cryo = self.is_cryo[m]
        base_mv = a["mv_atk"][m] * atk + a["mv_em"][m] * em
        raw = base_mv * a["mult"][m]
        additive = a["toast"][m] * toast_stat

        res = self.scenario.enemy_res - a["res"][m]
        res_m = res_multiplier(res)
        crit = crit_multiplier(cr, cd + stellar * (a["stellar_cd"][m] + fx["stellar_cd"][m]))

        # Stellar branch. Regular DMG% and DEF do not apply here.
        base_bonus = self.jubilee(stats)
        react = a["react"][m]
        odette_a4 = np.ones(len(raw))
        if "Odette" in names:
            p = character("Odette")["passives"]
            own_o = owner == names.index("Odette")
            odette_a4 = np.where(own_o, 1 + np.minimum(p["a4_cap"], np.maximum(0.0, (atk - p["a4_threshold"]) / 100.0 * p["a4_per_100"])), 1.0)
        reaction_bonus = a["stellar"][m] + fx["stellar"][m] + fx["sc_only_stellar"][m]
        s_core = react * raw * odette_a4 * (1 + base_bonus) * (1 + em_bonus_stellar(em) + reaction_bonus) + additive
        s_dmg = s_core * crit * res_m * (1 + a["elevation"][m])

        # Talent branch.
        sakura_bonus = a["sakura"][m] * character("Yae")["passives"]["a4_sakura_per_em"] * em
        elemental = np.array([stats[n]["elemental"] for n in names])[owner]
        burst_bonus = np.array([stats[n]["burst_dmg"] for n in names])[owner] * (a["group"][m] == 2)
        aly_bonus = 0.0
        if "Alyosha" in names:
            p = character("Alyosha")["passives"]
            own_a = owner == names.index("Alyosha")
            aly_bonus = own_a * np.minimum(p["a4_cap"], p["a4_per_er"] * er * 100.0) * (a["group"][m] >= 1)
        dmg_bonus = a["polestar"][m] + a["common"][m] + fx["common"][m] + fx["talent"][m] + elemental + burst_bonus + sakura_bonus + aly_bonus
        t_dmg = (raw + additive) * (1 + dmg_bonus) * crit * res_m * DEF_MULT

        out = np.zeros(len(a["t"]))
        out[m] = np.where(stellar, s_dmg, t_dmg)
        return out

    def dps(self, gear: Sequence[Gear]) -> float:
        return float(self.damage(gear).sum() / self.tl.duration)

    def total_er(self, name: str, gear_one: Gear) -> float:
        return base_stats(name, gear_one, self.tl, self.roll_budget)["er"]


def optimize_rolls(ev: TeamEval, gear: List[Gear], passes: int = 1) -> List[Gear]:
    """Greedy liquid rolls for each character, using marginal team DPS.

    ER rolls are chosen by the build search and kept here, because they decide which Bursts
    happen. The other rolls go to whichever stat adds the most to total team DPS, so a
    character can build for team buffs rather than for personal damage.
    """
    for _ in range(passes):
        for i in range(len(ev.tl.names)):
            optimize_char_rolls(ev, gear, i)
    return gear


def optimize_char_rolls(ev: TeamEval, gear: List[Gear], i: int):
    """Greedy liquid rolls for one character, keeping ER rolls that were already allocated."""
    b = budget(ev.roll_budget)
    liquid, max_per = b["liquid"], b["max_per_type"]
    used = gear[i].rolls.get("er", 0)
    gear[i].rolls = {"er": used} if used else {}
    for _roll in range(liquid - used):
        best_stat, best_val = None, -1.0
        for stat in ("atk_pct", "cr", "cd", "em"):
            if gear[i].rolls.get(stat, 0) >= max_per:
                continue
            gear[i].rolls[stat] = gear[i].rolls.get(stat, 0) + 1
            val = ev.dps(gear)
            gear[i].rolls[stat] -= 1
            if val > best_val:
                best_val, best_stat = val, stat
        if best_stat is None:
            break
        gear[i].rolls[best_stat] = gear[i].rolls.get(best_stat, 0) + 1
