"""Rebuild results from saved builds, then produce breakdowns and exports."""
from __future__ import annotations

import copy
import csv
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Sequence

import numpy as np

from .characters import Allocation
from .data import artifacts
from .energy import burst_summary, energy_sources
from .evaluate import base_stats
from .optimizer import FightContext, gear_from_payload
from .rotation import BASELINE, Plan
from .weapons import refinement, weapon_data

BUFF_COLUMNS = {
    "Odette Splendor / C2 ATK / Snow Swan": dict(stellar="s_odette", atk="a_odette"),
    "Tsaritsa Accolades / To the New World": dict(stellar="s_tsaritsa", atk="a_tsaritsa"),
    "Danica C6 / party Stellar": dict(stellar="s_danica", atk="a_danica"),
    "Yae C1 Stellar bonus": dict(stellar="s_yae", atk="a_yae"),
    "Alyosha Hunter's Precision": dict(stellar="s_alyosha", atk="a_alyosha"),
    "Sandrone C1 party bonus": dict(stellar="s_sandrone", atk="a_sandrone"),
}


def allocation_of(row) -> Allocation:
    return Allocation(tuple(tuple(m) for m in row["members"]))


def rebuild(row, scenario=BASELINE, roll_budget="high"):
    alloc = allocation_of(row)
    plan = Plan(order=list(row["order"]), ca_beams=list(row["ca_beams"]), q_every=dict(row["q_every"]), sandrone_q_after=row.get("sandrone_q_after", 0))
    ctx = FightContext(alloc.as_members(), plan, scenario, roll_budget)
    gear = gear_from_payload(ctx.names, dict(zip(row["names"], row["gear"])))
    ev = ctx.ev(gear)
    return alloc, ev.tl, ev, gear


def build_string(row) -> str:
    parts = []
    for name, g in zip(row["names"], row["gear"]):
        w = weapon_data(g["weapon"])
        parts.append(f"{name}: {g['weapon']} R{refinement(w)}, {artifacts()['sets'][g['artifact_set']]['name']}, {g['sands']}/{g['goblet']}/{g['circlet']}")
    return " | ".join(parts)


def owner_damage(tl, damage) -> Dict[str, float]:
    own = tl.arrays["owner"].astype(int)
    return {n: float(damage[own == i].sum()) for i, n in enumerate(tl.names)}


def source_damage(tl, damage) -> List[tuple]:
    totals = defaultdict(float)
    counts = defaultdict(int)
    in_fight = tl.arrays["steady"] == 1
    for lab, d, st in zip(tl.labels, damage, in_fight):
        if st:
            totals[lab] += d
            counts[lab] += 1
    return sorted(((lab, totals[lab], counts[lab]) for lab in totals), key=lambda x: -x[1])


def _without(ev, gear, changes: Dict[str, np.ndarray]) -> float:
    arrays = ev.tl.arrays
    saved = {k: arrays[k] for k in changes}
    try:
        arrays.update(changes)
        return ev.dps(gear)
    finally:
        arrays.update(saved)


def buff_contributions(ev, gear) -> List[tuple]:
    """Team DPS lost if a buff were removed, holding everything else fixed."""
    a = ev.tl.arrays
    base = ev.dps(gear)
    rows = []
    for label, cols in BUFF_COLUMNS.items():
        changes = {}
        if cols["stellar"] in a and np.any(a[cols["stellar"]]):
            changes["stellar"] = a["stellar"] - a[cols["stellar"]]
        if cols["atk"] in a and np.any(a[cols["atk"]]):
            changes["atk"] = a["atk"] - a[cols["atk"]]
        if changes:
            rows.append((label, base - _without(ev, gear, changes)))
    generic = {
        "Polestar reaction multiplier": {"react": np.ones_like(a["react"])},
        "Polestar Cryo/Electro DMG bonus": {"polestar": np.zeros_like(a["polestar"])},
        "RES shred (all sources)": {"res": np.zeros_like(a["res"])},
        "Danica flat ATK": {"dan_ratio": np.zeros_like(a["dan_ratio"])},
        "Elevation (all sources)": {"elevation": np.zeros_like(a["elevation"])},
        "Timed EM (all sources)": {"em": np.zeros_like(a["em"])},
        "Timed CRIT DMG (all sources)": {"cd": np.zeros_like(a["cd"])},
        "Stellar-only CRIT DMG (all sources)": {"stellar_cd": np.zeros_like(a["stellar_cd"])},
    }
    for label, changes in generic.items():
        key = next(iter(changes))
        if key == "react" or np.any(a[key]):
            rows.append((label, base - _without(ev, gear, changes)))
    # Heart of the Furnace value: swap the wearer to a neutral ATK set.
    for i, g in enumerate(gear):
        if g.artifact_set == "HotF":
            changed = copy.deepcopy(gear)
            changed[i].artifact_set = "ATK2"
            rows.append(("Heart of the Furnace party bonus (set swap)", base - ev.dps(changed)))
    return sorted(rows, key=lambda x: -x[1])


def uptimes(tl) -> Dict[str, float]:
    a = tl.arrays
    in_fight = a["steady"] == 1
    fight = tl.fight
    out = {}
    trigger_times = sorted(t for v in tl.triggers.values() for t in v if t < fight)
    rotations = sum(1 for s in tl.cycle_starts if s < fight)
    out["Rotations started in the fight"] = rotations
    out["First Stellar-Conduct trigger (s)"] = trigger_times[0] if trigger_times else -1.0
    out["Stellar-Conduct triggers per rotation"] = len(trigger_times) / max(rotations, 1)
    # Time covered by a Polestar Field, from trigger times and Field duration.
    covered, cursor = 0.0, 0.0
    dur = tl.field_duration
    for t in trigger_times:
        start, end = max(t, cursor), min(t + dur, fight)
        if end > start:
            covered += end - start
            cursor = end
    out["Share of the fight inside a Polestar Field"] = covered / fight
    stell = in_fight & (a["kind"] == 1)
    out["Average reaction multiplier on Stellar hits"] = float(a["react"][stell].mean()) if stell.any() else 0.0
    beam_all = np.array([("Condensed beam" in l) for l in tl.labels])
    beams = in_fight & beam_all
    if beams.any():
        out["Beams in Stellar form"] = float((a["kind"][beams] == 1).mean())
    if "Yae" in tl.names:
        out["Yae enhanced strikes per rotation"] = float(((a["yae_enhanced"] == 1) & in_fight).sum()) / max(rotations, 1)
    sand = tl.names.index("Sandrone")
    on_beams = in_fight & (a["owner"] == sand) & beam_all
    if on_beams.any():
        if "Danica" in tl.names:
            out["Danica flat ATK uptime on beams"] = float((a["dan_ratio"][on_beams] > 0).mean())
        if "Tsaritsa" in tl.names:
            out["Average Tsaritsa Stellar bonus on beams"] = float(a["s_tsaritsa"][on_beams].mean())
        if "Odette" in tl.names:
            out["Average Odette Stellar bonus on beams"] = float(a["s_odette"][on_beams].mean())
        if "Alyosha" in tl.names:
            out["Average Alyosha ATK bonus on beams"] = float(a["a_alyosha"][on_beams].mean())
        if "Yae" in tl.names:
            out["Yae C1 uptime on beams"] = float((a["s_yae"][on_beams] > 0).mean())
    return out


def energy_rows(ev, gear) -> List[dict]:
    tl = ev.tl
    info = burst_summary(tl)
    rotations = sum(1 for s in tl.cycle_starts if s < tl.fight)
    out = []
    for i, name in enumerate(tl.names):
        er = base_stats(name, gear[i], tl, ev.roll_budget)["er"]
        d = info[name]
        planned = tl.plan.q_every.get(name, 0) != 0
        sources = energy_sources(tl, name)
        out.append(dict(character=name, er_built=round(er, 3), plans_to_burst=planned, bursts_cast=d["cast"], rotations=rotations,
                        first_burst_s=d["first_cast"], average_gap_s=d["average_gap"], wasted_energy=d["wasted_energy"],
                        top_energy_source=sources[0][0] if sources else None))
    return out


def write_csv(path: Path, rows: Sequence[dict]):
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        return
    keys = []
    for r in rows:
        for k in r:
            if k not in keys:
                keys.append(k)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=keys)
        writer.writeheader()
        writer.writerows(rows)
