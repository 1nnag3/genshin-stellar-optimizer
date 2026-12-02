"""Picklable worker functions for the parallel pipeline."""
from __future__ import annotations

import copy
from dataclasses import replace
from typing import Dict, List

from .characters import Allocation
from .energy import burst_summary
from .evaluate import Gear, base_stats, optimize_char_rolls
from .optimizer import FightContext, Result, gear_from_payload, quick_rolls, refine, stage_a, stage_b
from .rotation import BASELINE, Plan
from .scenarios import SCENARIOS


def _gear_payload(gear):
    return [dict(weapon=g.weapon, artifact_set=g.artifact_set, sands=g.sands, goblet=g.goblet, circlet=g.circlet, rolls=dict(g.rolls)) for g in gear]


def _summary(result: Result, alloc: Allocation) -> dict:
    return dict(
        members=alloc.members,
        gold=alloc.gold,
        dps=result.dps,
        fight_s=result.tl.duration,
        rotation_s=result.tl.avg_rotation,
        names=list(result.tl.names),
        gear=_gear_payload(result.gear),
        order=list(result.plan.order),
        ca_beams=list(result.plan.ca_beams),
        q_every=dict(result.plan.q_every),
        sandrone_q_after=result.plan.sandrone_q_after,
        er_built={n: round(v, 4) for n, v in result.er_built.items()},
        bursts=result.bursts,
        stage=result.stage,
    )


def run_stage_a(members) -> dict:
    alloc = Allocation(tuple(members))
    return _summary(stage_a(alloc), alloc)


def run_stage_b(members) -> dict:
    alloc = Allocation(tuple(members))
    return _summary(stage_b(alloc), alloc)


def run_stage_b_light(members) -> dict:
    """For comparing one upgrade at a time: keeps the default order and refines one plan."""
    alloc = Allocation(tuple(members))
    return _summary(stage_b(alloc, shortlist=1, search_orders=False), alloc)


def run_scenario(args) -> dict:
    members, scenario_name, seed = args
    alloc = Allocation(tuple(members))
    scenario, budget_name, _ = SCENARIOS[scenario_name]
    result = refine(alloc, seed or stage_a(alloc, scenario, budget_name), scenario, budget_name)
    out = _summary(result, alloc)
    out["scenario"] = scenario_name
    return out


def _context_from_row(row):
    alloc = Allocation(tuple(tuple(m) for m in row["members"]))
    plan = Plan(order=list(row["order"]), ca_beams=list(row["ca_beams"]), q_every=dict(row["q_every"]), sandrone_q_after=row.get("sandrone_q_after", 0))
    ctx = FightContext(alloc.as_members(), plan, BASELINE, "high")
    gear = gear_from_payload(ctx.names, dict(zip(row["names"], row["gear"])))
    return alloc, ctx, gear


def run_er_tradeoff(row) -> List[dict]:
    """Team DPS as one team's Sandrone spends more or less on ER, including never casting her Burst.

    Teammates keep their builds. Her other rolls are re-placed at each ER level, so every extra
    ER roll costs a real CRIT or ATK roll, and an ER sands costs its ATK main stat.
    """
    alloc, ctx, base_gear = _context_from_row(row)
    i = ctx.names.index("Sandrone")
    out = []

    def measure(context, gear, label, rolls, sands):
        ev = context.ev(gear)
        optimize_char_rolls(ev, gear, i)
        ev = context.ev(gear)
        info = burst_summary(ev.tl)["Sandrone"]
        d = ev.damage(gear)
        ray = d[[("Inhibition Ray" in l or "Ray (no" in l or "Bombardment" in l) for l in ev.tl.labels]].sum()
        out.append(dict(lineup=alloc.label(), case=label, er_rolls=rolls, sands=sands,
                        sandrone_er=round(base_stats("Sandrone", gear[i], context.holder, "high")["er"], 3),
                        bursts_cast=info["cast"], first_burst_s=info["first_cast"], burst_share_of_team=round(100 * ray / d.sum(), 1), team_dps=round(ev.dps(gear))))

    for sands in ("atk_pct", "er"):
        for rolls in (0, 2, 4, 6, 8, 10, 12):
            gear = copy.deepcopy(base_gear)
            gear[i] = replace(gear[i], sands=sands, rolls={"er": rolls} if rolls else {})
            quick_rolls(gear[i], "high")
            measure(ctx, gear, f"{'ER sands' if sands == 'er' else 'ATK sands'}, {rolls} ER rolls", rolls, sands)
    no_q = dict(row["q_every"])
    no_q["Sandrone"] = 0
    plan = Plan(order=list(row["order"]), ca_beams=list(row["ca_beams"]), q_every=no_q, sandrone_q_after=row.get("sandrone_q_after", 0))
    ctx2 = FightContext(alloc.as_members(), plan, BASELINE, "high")
    gear = copy.deepcopy(base_gear)
    gear[i] = replace(gear[i], sands="atk_pct", rolls={})
    quick_rolls(gear[i], "high")
    measure(ctx2, gear, "Never Bursts, ATK sands, 0 ER rolls", 0, "atk_pct")
    return out
