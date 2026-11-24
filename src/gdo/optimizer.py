"""Two stage search over legal teams, investments, rotation plans and builds.

Stage A runs the real fight simulation on every legal allocation with a fast build search.
Stage B re-optimizes the leaders with more rotation plans and a full build search.

Energy Recharge changes which Bursts happen, so it is searched like any other build choice
and scored by the damage it produces. There is no minimum ER: a build that misses Bursts just
deals less damage over the fight.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, replace
from functools import lru_cache
from itertools import permutations
from types import SimpleNamespace
from typing import Dict, List, Optional, Sequence

from .artifacts import budget
from .characters import Allocation
from .energy import burst_summary
from .evaluate import Gear, TeamEval, base_stats, optimize_char_rolls, optimize_rolls
from .rotation import BASELINE, CRYO, ELEMENT, ENERGY_WEAPONS, Member, Plan, Scenario, default_order, default_plan, simulate
from .weapons import weapons_for

SETS_BY_ELEMENT = {
    CRYO: ["DDS", "HotF", "Starspark", "ATK2", "NO", "ToM", "GD"],
    1: ["DDS", "HotF", "ATK2", "NO", "ToM", "TF", "GD"],
}
SANDS = {"default": ["atk_pct", "er", "em"], "Mitya": ["em", "er", "atk_pct"]}
GOBLET = {"default": ["atk_pct", "em", "elemental"], "Mitya": ["em", "atk_pct", "elemental"]}
CIRCLET = ["cr", "cd", "atk_pct"]
ER_ROLL_OPTIONS = (0, 2, 4, 6, 8, 10, 12)


@dataclass
class Result:
    allocation: Allocation
    dps: float
    gear: List[Gear]
    plan: Plan
    tl: object
    bursts: dict
    er_built: Dict[str, float]
    stage: str = "A"


@lru_cache(maxsize=96)
def _cached_eval(cons_key, plan_key, scenario: Scenario, roll_budget: str, profile_key) -> TeamEval:
    members = [Member(n, c) for n, c in cons_key]
    order, beams, q_items, q_after = plan_key
    plan = Plan(order=list(order), ca_beams=list(beams), q_every=dict(q_items), sandrone_q_after=q_after)
    return TeamEval(simulate(members, plan, scenario, dict(profile_key)), scenario, roll_budget)


class FightContext:
    """One team and plan under one scenario. Gives the fight that matches a set of gear."""

    def __init__(self, members: Sequence[Member], plan: Plan, scenario: Scenario, roll_budget: str):
        self.members = sorted(members, key=lambda m: m.name)
        self.names = [m.name for m in self.members]
        self.plan = plan
        self.scenario = scenario
        self.roll_budget = roll_budget
        self.holder = SimpleNamespace(names=self.names)
        self.cons_key = tuple((m.name, m.cons) for m in self.members)
        self.plan_key = (tuple(plan.order), tuple(plan.ca_beams), tuple(sorted(plan.q_every.items())), plan.sandrone_q_after)

    def uses_burst(self, name: str) -> bool:
        return bool(self.plan.q_every.get(name, 0))

    def profile_key(self, gear: Sequence[Gear]):
        out = []
        for name, g in zip(self.names, gear):
            er = round(base_stats(name, g, self.holder, self.roll_budget)["er"], 4) if self.uses_burst(name) else 1.0
            out.append((name, (er, g.weapon if g.weapon in ENERGY_WEAPONS else None)))
        return tuple(out)

    def ev(self, gear: Sequence[Gear]) -> TeamEval:
        return _cached_eval(self.cons_key, self.plan_key, self.scenario, self.roll_budget, self.profile_key(gear))

    def dps(self, gear: Sequence[Gear]) -> float:
        return self.ev(gear).dps(gear)


def initial_gear(ctx: FightContext) -> List[Gear]:
    out = []
    for m in ctx.members:
        options = weapons_for(m.name, m.signature, ctx.scenario.allow_battle_pass) or weapons_for(m.name, False, ctx.scenario.allow_battle_pass)
        art = "DDS" if m.name in ("Sandrone", "Yae", "Tsaritsa", "Odette") else "HotF"
        stat = "em" if m.name == "Mitya" else "atk_pct"
        gear = Gear(options[0], art, sands=stat, goblet=stat, circlet="cr", rolls={"er": 6 if ctx.uses_burst(m.name) else 0})
        quick_rolls(gear, ctx.roll_budget)
        out.append(gear)
    return out


def quick_rolls(g: Gear, roll_budget: str) -> None:
    """Fast roll split used during search: keep the ER rolls, then balance CRIT."""
    b = budget(roll_budget)
    n_er = g.rolls.get("er", 0)
    left = b["liquid"] - n_er
    cd = min(b["max_per_type"], left // 2 + left % 2)
    cr = min(b["max_per_type"], left - cd)
    g.rolls = {"er": n_er, "cd": cd, "cr": cr, "atk_pct": left - cd - cr}


def _trials(ctx: FightContext, member: Member, current: Gear):
    """Single-choice changes to one character's build, grouped so each group sees the prior winner."""
    name = member.name
    weapons = weapons_for(name, member.signature, ctx.scenario.allow_battle_pass) or weapons_for(name, False, ctx.scenario.allow_battle_pass)
    yield "weapon", list(weapons)
    if ctx.uses_burst(name):
        yield "er_rolls", [x for x in ER_ROLL_OPTIONS if x <= budget(ctx.roll_budget)["max_per_type"]]
    yield "artifact_set", SETS_BY_ELEMENT[ELEMENT[name]]
    sands = SANDS.get(name, SANDS["default"])
    yield "sands", sands if ctx.uses_burst(name) else [s for s in sands if s != "er"]
    yield "goblet", GOBLET.get(name, GOBLET["default"])
    yield "circlet", CIRCLET


def _apply(g: Gear, field: str, value) -> Gear:
    trial = replace(g, rolls=dict(g.rolls))
    if field == "er_rolls":
        trial.rolls["er"] = value
    else:
        setattr(trial, field, value)
    return trial


def search_gear(ctx: FightContext, gear: List[Gear], sweeps: int = 1, rolled: bool = False) -> List[Gear]:
    """Coordinate descent over weapon, ER, set and main stats, scored by team DPS over the fight.

    With rolled=True each trial places the other rolls properly. It is slower, but the quick split
    can favour a build that is worse once rolls are real.
    """
    def score(i: int) -> float:
        if rolled:
            ev = ctx.ev(gear)
            er = gear[i].rolls.get("er", 0)
            gear[i].rolls = {"er": er} if er else {}
            optimize_char_rolls(ev, gear, i)
            return ev.dps(gear)
        quick_rolls(gear[i], ctx.roll_budget)
        return ctx.dps(gear)

    for _ in range(sweeps):
        changed = False
        for i, member in enumerate(ctx.members):
            best = copy.deepcopy(gear[i])
            best_score = score(i)
            best = copy.deepcopy(gear[i])
            for field, options in _trials(ctx, member, gear[i]):
                base = copy.deepcopy(best)
                for value in options:
                    gear[i] = _apply(base, field, value)
                    s = score(i)
                    if s > best_score + 1e-6:
                        best_score, best = s, copy.deepcopy(gear[i])
                        changed = True
            gear[i] = best
        if not changed:
            break
    return gear


def finish_rolls(ctx: FightContext, gear: List[Gear], passes: int = 1) -> List[Gear]:
    return optimize_rolls(ctx.ev(gear), gear, passes)


def plan_variants(members: Sequence[Member]) -> List[Plan]:
    """Rotation orders first, then Sandrone's Charged Attacks and which Bursts to use at all."""
    names = [m.name for m in members]
    base = default_plan(members)
    supports = [n for n in default_order(names) if n != "Sandrone"]
    return [replace(base, order=list(p) + ["Sandrone"]) for p in permutations(supports)]


def plan_refinements(members: Sequence[Member], plan: Plan) -> List[Plan]:
    san = next(m for m in members if m.name == "Sandrone")
    beams = [[4, 4], [5, 3], [5, 5], [6, 6], [6, 3], [3, 3, 3]] if san.cons >= 1 else [[3, 3, 3], [3, 3], [3, 3, 3, 3]]
    out = [replace(plan, ca_beams=b) for b in beams if b != list(plan.ca_beams)]
    for name in plan.q_every:
        if name == "Yae":
            continue
        q = dict(plan.q_every)
        q[name] = 0 if q[name] else 1
        out.append(replace(plan, q_every=q))
    return out


def _result(alloc: Allocation, ctx: FightContext, gear: List[Gear], stage: str) -> Result:
    ev = ctx.ev(gear)
    er = {n: base_stats(n, g, ctx.holder, ctx.roll_budget)["er"] for n, g in zip(ctx.names, gear)}
    return Result(alloc, ev.dps(gear), copy.deepcopy(gear), ctx.plan, ev.tl, burst_summary(ev.tl), er, stage)


def stage_a(alloc: Allocation, scenario: Scenario = BASELINE, roll_budget: str = "high") -> Result:
    """Fast screen for one allocation with the default plan."""
    members = alloc.as_members()
    ctx = FightContext(members, default_plan(members), scenario, roll_budget)
    gear = initial_gear(ctx)
    search_gear(ctx, gear, sweeps=1)
    finish_rolls(ctx, gear)
    return _result(alloc, ctx, gear, "A")


def _quick_score(members, plan, scenario, roll_budget, seed=None):
    ctx = FightContext(members, plan, scenario, roll_budget)
    gear = copy.deepcopy(seed) if seed else initial_gear(ctx)
    search_gear(ctx, gear, sweeps=1)
    finish_rolls(ctx, gear)
    return ctx.dps(gear), plan, gear


def stage_b(alloc: Allocation, scenario: Scenario = BASELINE, roll_budget: str = "high", shortlist: int = 3, search_orders: bool = True) -> Result:
    """Full search: rotation order, then Charged Attacks and Burst choices, then a rolled build search.

    Comparisons of one upgrade at a time can use shortlist=1 and skip the order search, since the
    order rarely depends on a single upgrade.
    """
    members = alloc.as_members()
    orders = plan_variants(members) if search_orders else [default_plan(members)]
    scored = [_quick_score(members, plan, scenario, roll_budget) for plan in orders]
    scored.sort(key=lambda x: -x[0])
    best_order = scored[0]
    refined = [_quick_score(members, plan, scenario, roll_budget, seed=best_order[2]) for plan in plan_refinements(members, best_order[1])]
    candidates = sorted(scored[:2] + refined, key=lambda x: -x[0])
    best: Optional[Result] = None
    for _, plan, seed in candidates[:shortlist]:
        ctx = FightContext(members, plan, scenario, roll_budget)
        gear = copy.deepcopy(seed)
        search_gear(ctx, gear, sweeps=2, rolled=True)
        finish_rolls(ctx, gear, passes=2)
        result = _result(alloc, ctx, gear, "B")
        if best is None or result.dps > best.dps:
            best = result
    return best


def gear_from_payload(names: Sequence[str], payload_by_name: dict) -> List[Gear]:
    return [Gear(payload_by_name[n]["weapon"], payload_by_name[n]["artifact_set"], payload_by_name[n]["sands"], payload_by_name[n]["goblet"], payload_by_name[n]["circlet"], dict(payload_by_name[n]["rolls"])) for n in names]


def scenario_best(alloc: Allocation, scenario: Scenario, roll_budget: str, seed: Optional[dict] = None) -> Result:
    """Best result under a scenario, seeded from the baseline build so search noise cannot lower it."""
    if not seed:
        return stage_a(alloc, scenario, roll_budget)
    members = alloc.as_members()
    plan = Plan(order=list(seed["order"]), ca_beams=list(seed["ca_beams"]), q_every=dict(seed["q_every"]), sandrone_q_after=seed.get("sandrone_q_after", 0))
    ctx = FightContext(members, plan, scenario, roll_budget)
    gear = gear_from_payload(ctx.names, dict(zip(seed["names"], seed["gear"])))
    for i, m in enumerate(ctx.members):
        allowed = weapons_for(m.name, m.signature, scenario.allow_battle_pass) or weapons_for(m.name, False, scenario.allow_battle_pass)
        if gear[i].weapon not in allowed:
            gear[i].weapon = allowed[0]
        limit = budget(roll_budget)
        er = min(gear[i].rolls.get("er", 0), limit["max_per_type"])
        gear[i].rolls = {"er": er} if er else {}
        quick_rolls(gear[i], roll_budget)
    finish_rolls(ctx, gear)
    start = ctx.dps(gear)
    best_gear = copy.deepcopy(gear)
    # Starting from a good build, one quick sweep is enough to adapt it to the scenario.
    search_gear(ctx, gear, sweeps=1)
    finish_rolls(ctx, gear)
    if ctx.dps(gear) < start:
        gear = best_gear
    return _result(alloc, ctx, gear, "S")
