"""Compare model upgrade values with independently published figures.

Published team uplift figures describe long-run play, so these checks use a 300 s fight, where
the cold start barely matters, rather than the 120 s Stygian window used for rankings. Agreement
builds confidence in the structure of the model. It does not prove the absolute DPS figures.
"""
from __future__ import annotations

import copy
import csv
import os
import sys
from multiprocessing import Pool
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from gdo.characters import Allocation
from gdo.data import RESULTS
from gdo.energy import burst_summary
from gdo.evaluate import TeamEval, optimize_char_rolls
from gdo.optimizer import FightContext, stage_a, stage_b
from gdo.rotation import Member, Scenario, simulate

LONG = Scenario(name="long_fight", fight_seconds=300.0)
LIGHT = dict(shortlist=1, search_orders=False)
S = "Sandrone"
Y = ("Yae", 1, False)
AL = ("Alyosha", 6, False)


def team(s_c=0, s_r=False, odette=2, flex=AL):
    return [(S, s_c, s_r), ("Odette", odette, False), Y, flex]


CASES = [
    ("Sandrone C1 vs C0, team, Alyosha flex", team(), team(s_c=1), 8, 10, "Mobalytics Sandrone", "b"),
    ("Sandrone C1 vs C0, team, Mitya flex, Odette C1", team(odette=1, flex=("Mitya", 0, False)), team(s_c=1, odette=1, flex=("Mitya", 0, False)), 8, 10, "Mobalytics Sandrone", "b"),
    ("Sandrone C2 vs C1, team", team(s_c=1), team(s_c=2), 10, 12, "Mobalytics Sandrone", "b"),
    ("Sandrone C4 vs C3, team", team(s_c=3), team(s_c=4), 8, 12, "Mobalytics Sandrone", "b"),
    ("Sandrone C6 vs C5, team", team(s_c=5), team(s_c=6), 25, 35, "Mobalytics Sandrone", "b"),
    ("Odette C2 vs C1, team", [(S, 0, False), ("Odette", 1, False), Y, ("Mitya", 0, False)], [(S, 0, False), ("Odette", 2, False), Y, ("Mitya", 0, False)], 20, 27, "Mobalytics Odette", "b"),
    ("Mitya C1 vs C0, off-field team", team(flex=("Mitya", 0, False)), team(flex=("Mitya", 1, False)), 8, 12, "Mobalytics Mitya", "b"),
    ("Mitya C2 vs C1, off-field team", team(flex=("Mitya", 1, False)), team(flex=("Mitya", 2, False)), 18, 22, "Mobalytics Mitya", "b"),
    ("Mitya C6 vs C5, off-field team", team(flex=("Mitya", 5, False)), team(flex=("Mitya", 6, False)), 17, 23, "Mobalytics Mitya", "b"),
    ("Yae C1 vs C0, team", [(S, 0, False), ("Odette", 2, False), ("Yae", 0, False), AL], team(), 13, 17, "Mobalytics Yae", "b"),
]


def status_of(value, lo, hi, margin=5):
    return "in range" if lo <= value <= hi else ("near" if lo - margin <= value <= hi + margin else "outside")


def run_pair(case):
    label, base, up, lo, hi, source, _ = case
    a = stage_b(Allocation(tuple(base)), LONG, **LIGHT).dps
    b = stage_b(Allocation(tuple(up)), LONG, **LIGHT).dps
    return label, (b / a - 1) * 100, lo, hi, source


def personal(result, gear, name):
    ev = TeamEval(result.tl, LONG)
    d = ev.damage(gear)
    own = result.tl.arrays["owner"].astype(int)
    return d[own == result.tl.names.index(name)].sum() / result.tl.duration


def swap_weapon(alloc, result, name, weapon):
    """Same team and plan, different weapon, re-placed rolls."""
    ctx = FightContext(alloc.as_members(), result.plan, LONG, "high")
    gear = copy.deepcopy(result.gear)
    i = ctx.names.index(name)
    gear[i].weapon = weapon
    ev = ctx.ev(gear)
    optimize_char_rolls(ev, gear, i)
    d = ev.damage(gear)
    own = ev.tl.arrays["owner"].astype(int)
    return ev.dps(gear), d[own == i].sum() / ev.tl.duration


def sandrone_er_needed(alloc, result, favonius):
    """Lowest ER at which she casts her Burst in nearly every rotation, with teammates' weapons set."""
    ctx = FightContext(alloc.as_members(), result.plan, LONG, "high")
    gear = copy.deepcopy(result.gear)
    for name, weapon in favonius.items():
        gear[ctx.names.index(name)].weapon = weapon
    base_profile = dict(ctx.profile_key(gear))
    for er in [1.0 + 0.05 * i for i in range(45)]:
        profile = dict(base_profile)
        profile[S] = (er, profile[S][1])
        tl = simulate(ctx.members, ctx.plan, LONG, profile)
        rotations = sum(1 for s in tl.cycle_starts if s < tl.fight)
        if burst_summary(tl)[S]["cast"] >= rotations - 2:
            return er
    return float("inf")


def main():
    with Pool(max(1, (os.cpu_count() or 4) // 2)) as pool:
        results = pool.map(run_pair, CASES)
    rows = []
    for label, gain, lo, hi, source in results:
        rows.append(dict(check=label, model=round(gain, 1), published_low=lo, published_high=hi, status=status_of(gain, lo, hi), source=source))
        print(f"{label:48s} model {gain:6.1f}%   published {lo}-{hi}%   {rows[-1]['status']}")

    sig_alloc = Allocation(tuple(team(s_r=True)))
    sig = stage_b(sig_alloc, LONG, **LIGHT)
    sig_personal = personal(sig, sig.gear, S)
    best_team, best_personal = max(swap_weapon(sig_alloc, sig, S, w) for w in ("Forged by the Golden Melody", "Tidal Shadow", "Blade of Atonement"))
    t_gain, p_gain = (sig.dps / best_team - 1) * 100, (sig_personal / best_personal - 1) * 100
    rows.append(dict(check="Sandrone R1 vs best 4-star, team", model=round(t_gain, 1), published_low=15, published_high=20, status=status_of(t_gain, 15, 20), source="Mobalytics Sandrone"))
    rows.append(dict(check="Sandrone R1 vs best 4-star, personal", model=round(p_gain, 1), published_low=27, published_high=29, status=status_of(p_gain, 27, 29), source="Mobalytics Sandrone"))
    print(f"Sandrone R1 vs 4-star: team {t_gain:.1f}% (15-20), personal {p_gain:.1f}% (27-29)")

    y_alloc = Allocation(((S, 0, False), ("Odette", 2, False), ("Yae", 1, True), AL))
    y_sig = stage_b(y_alloc, LONG, **LIGHT)
    kag = personal(y_sig, y_sig.gear, "Yae")
    _, wid = swap_weapon(y_alloc, y_sig, "Yae", "The Widsith")
    gain = (kag / wid - 1) * 100
    rows.append(dict(check="Yae Kagura vs Widsith R5, personal", model=round(gain, 1), published_low=25, published_high=25, status=status_of(gain, 25, 25), source="Mobalytics Yae"))
    print(f"Kagura vs Widsith R5, personal: {gain:.1f}% (25)")

    base_alloc = Allocation(tuple(team()))
    r = stage_b(base_alloc, LONG, **LIGHT)
    er = sandrone_er_needed(base_alloc, r, {"Odette": "Favonius Sword", "Alyosha": "Favonius Lance"}) * 100
    rows.append(dict(check="Sandrone ER to Burst nearly every rotation, Favonius teammates", model=round(er, 1), published_low=120, published_high=140, status=status_of(er, 120, 140), source="KQM Sandrone"))
    print(f"Sandrone ER with Favonius teammates: {er:.0f}% (120-140)")

    ev = TeamEval(r.tl, LONG)
    d = ev.damage(r.gear)
    labs = r.tl.labels
    rays = labs == "Sandrone: Convective Inhibition Ray"
    beams = labs == "Sandrone: Condensed beam"
    # Compare late in the fight, once Refined Tactics stacks are full.
    late = r.tl.arrays["t"] > 60
    ratio = (d[rays & late].sum() / max((rays & late).sum(), 1)) / (d[beams & late].sum() / max((beams & late).sum(), 1))
    rows.append(dict(check="Fully stacked Ray vs one beam, ratio", model=round(ratio, 2), published_low=4.5, published_high=5.5, status=status_of(ratio, 4.5, 5.5, 1), source="Mobalytics Sandrone"))
    print(f"Ray vs beam: {ratio:.2f} (about 5)")

    # Field time in a rotation where she casts her Burst.
    casts = [t for t, n in r.tl.energy_requests if n == S and t > 60]
    field = 12.0 + 3 * 0.5 + 0.75
    if casts:
        seg = next(b - a for a, b, n in r.tl.on_field if n == S and a <= casts[0] < b)
        field = seg
    rows.append(dict(check="C0 Sandrone field time, s", model=round(field, 2), published_low=14.0, published_high=14.5, status=status_of(field, 14.0, 14.5, 0.5), source="Mobalytics Sandrone"))
    print(f"Sandrone field time: {field:.2f} s (14-14.5)")

    RESULTS.mkdir(exist_ok=True)
    with (RESULTS / "validation.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    n_in = sum(x["status"] == "in range" for x in rows)
    n_near = sum(x["status"] == "near" for x in rows)
    print(f"Summary: {n_in} in range, {n_near} near, {len(rows) - n_in - n_near} outside, of {len(rows)} checks")


if __name__ == "__main__":
    main()
