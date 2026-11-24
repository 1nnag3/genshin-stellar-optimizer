"""Stage A on every legal allocation, Stage B on the leaders, then scenarios, upgrades and trade-offs.

Each stage writes a JSON file to results/intermediate, so any ranking can be audited or a
report regenerated without rerunning the search.
"""
from __future__ import annotations

import json
import os
import sys
import time
from multiprocessing import Pool
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from gdo.characters import enumerate_allocations
from gdo.data import POOL, RESULTS
from gdo.pipeline import run_er_tradeoff, run_scenario, run_stage_a, run_stage_b, run_stage_b_light
from gdo.scenarios import SCENARIOS

OUT = RESULTS / "intermediate"
Y0 = ("Yae", 1, False)
AL = ("Alyosha", 6, False)


def save(name, payload):
    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / f"{name}.json").open("w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=0)


def load(name):
    with (OUT / f"{name}.json").open(encoding="utf-8") as fh:
        return json.load(fh)


def canonical(members):
    """One member order per allocation, so a team can never appear twice in a ranking."""
    rank = {"Sandrone": 0, **{n: i + 1 for i, n in enumerate(POOL)}}
    return tuple(sorted((tuple(m) for m in members), key=lambda m: rank[m[0]]))


def key(row):
    return canonical(row["members"])


def to_members(row):
    return list(canonical(row["members"]))


def team_of(row):
    return tuple(sorted(m[0] for m in row["members"]))


NAMED_ALLOCATIONS = {
    "Sandrone C2R1 / Odette C2 / Yae C1 / Alyosha C6": (("Sandrone", 2, True), ("Odette", 2, False), Y0, AL),
    "Sandrone C0R1 / Odette C2 / Danica C1 / Tsaritsa C0": (("Sandrone", 0, True), ("Odette", 2, False), ("Danica", 1, False), ("Tsaritsa", 0, False)),
    "Sandrone C0R0 / Odette C2 / Tsaritsa C2 / Yae C1": (("Sandrone", 0, False), ("Odette", 2, False), ("Tsaritsa", 2, False), Y0),
    "Sandrone C1R0 / Tsaritsa C2 / Danica C1 / Yae C1": (("Sandrone", 1, False), ("Tsaritsa", 2, False), ("Danica", 1, False), Y0),
}

WEAPON_VS_CONS = [
    ("Sandrone C1R0 vs C0R1", "Sandrone", (1, False), (0, True)),
    ("Sandrone C2R0 vs C1R1", "Sandrone", (2, False), (1, True)),
]


def upgrade_cases():
    """(core label, base members, row label, upgraded members), judged by team DPS."""
    cores = {
        "S / O2 / Y / Alyosha": [("Sandrone", 0, False), ("Odette", 2, False), Y0, AL],
        "S / T / O / Y": [("Sandrone", 0, False), ("Tsaritsa", 0, False), ("Odette", 0, False), Y0],
        "S / D / O / Y": [("Sandrone", 0, False), ("Danica", 0, False), ("Odette", 0, False), Y0],
        "S / T / D / Y": [("Sandrone", 0, False), ("Tsaritsa", 0, False), ("Danica", 0, False), Y0],
        "S / T / D / O": [("Sandrone", 0, False), ("Tsaritsa", 0, False), ("Danica", 0, False), ("Odette", 0, False)],
        "S / O / Y / M": [("Sandrone", 0, False), ("Odette", 0, False), Y0, ("Mitya", 0, False)],
    }
    out = []
    for label, base in cores.items():
        names = [m[0] for m in base]
        out.append((label, base, "Baseline", base))
        for target in names:
            if target == "Alyosha":
                continue
            base_c = next(m for m in base if m[0] == target)
            if target != "Yae":
                for c in range(base_c[1] + 1, min(base_c[1] + 3, 7)):
                    up = [(n, c if n == target else cc, s) for n, cc, s in base]
                    out.append((label, base, f"{target} C{c}", up))
            up = [(n, cc, True if n == target else s) for n, cc, s in base]
            out.append((label, base, f"{target} signature", up))
    return out


def be_gentle():
    """Run below normal priority on Windows, so the machine stays responsive. Workers inherit this."""
    if sys.platform == "win32":
        import ctypes
        BELOW_NORMAL_PRIORITY_CLASS = 0x4000
        ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), BELOW_NORMAL_PRIORITY_CLASS)


def main():
    be_gentle()
    # Half the logical CPUs by default. Set GDO_WORKERS to change it.
    workers = int(os.environ.get("GDO_WORKERS", max(1, (os.cpu_count() or 4) // 2)))
    print("workers", workers, flush=True)
    t0 = time.time()
    allocations = list(enumerate_allocations())
    print("legal allocations", len(allocations), "exact 8 gold", sum(a.gold == 8 for a in allocations), flush=True)
    stage = sys.argv[1] if len(sys.argv) > 1 else "all"

    with Pool(workers) as pool:
        if stage in ("all", "a"):
            rows = pool.map(run_stage_a, [a.members for a in allocations], chunksize=8)
            save("stage_a", rows)
            print(f"stage A done {time.time() - t0:.0f}s", flush=True)

        if stage in ("all", "b"):
            rows = sorted(load("stage_a"), key=lambda r: -r["dps"])
            chosen = {}
            exact = [r for r in rows if r["gold"] == 8]
            cheap = [r for r in rows if r["gold"] < 8]
            for r in exact[:150]:
                chosen[key(r)] = to_members(r)
            for r in cheap[:25]:
                chosen[key(r)] = to_members(r)
            by_team = {}
            for r in exact:
                by_team.setdefault(team_of(r), []).append(r)
            for group in by_team.values():
                for r in group[:8]:
                    chosen[key(r)] = to_members(r)
            for members in NAMED_ALLOCATIONS.values():
                chosen[canonical(members)] = list(canonical(members))
            print("stage B configs", len(chosen), flush=True)
            b_rows = pool.map(run_stage_b, list(chosen.values()), chunksize=2)
            save("stage_b", b_rows)
            print(f"stage B done {time.time() - t0:.0f}s", flush=True)

        if stage in ("all", "w"):
            # Signature versus constellation on the leading team shapes.
            b_sorted = sorted(load("stage_b"), key=lambda r: -r["dps"])
            used, pairs = set(), []
            for r in b_sorted:
                t = team_of(r)
                if t not in used:
                    used.add(t)
                    pairs.append(to_members(r))
                if len(used) >= 4:
                    break
            comparisons = []
            for members in pairs:
                others = [m for m in members if m[0] != "Sandrone"]
                for label, _, a, b in WEAPON_VS_CONS:
                    comparisons.append(dict(team=others, label=label, left=[("Sandrone", a[0], a[1])] + others, right=[("Sandrone", b[0], b[1])] + others))
            flat = []
            for c in comparisons:
                flat.extend([c["left"], c["right"]])
            res = pool.map(run_stage_b_light, flat, chunksize=2)
            for i, c in enumerate(comparisons):
                c["left_dps"], c["right_dps"] = res[2 * i]["dps"], res[2 * i + 1]["dps"]
                c["left_rotation"], c["right_rotation"] = res[2 * i]["rotation_s"], res[2 * i + 1]["rotation_s"]
            save("weapon_vs_constellation", comparisons)
            print(f"weapon vs cons done {time.time() - t0:.0f}s", flush=True)

        if stage in ("all", "s"):
            b_rows = sorted(load("stage_b"), key=lambda r: -r["dps"])
            by_key = {key(r): r for r in b_rows}
            targets = {key(r): r for r in [r for r in b_rows if r["gold"] == 8][:12]}
            best_team = {}
            for r in b_rows:
                if r["gold"] == 8:
                    best_team.setdefault(team_of(r), r)
            for r in best_team.values():
                targets[key(r)] = r
            for m in NAMED_ALLOCATIONS.values():
                k = canonical(m)
                if k in by_key:
                    targets[k] = by_key[k]
            jobs = [(list(k), sc, r) for k, r in targets.items() for sc in SCENARIOS]
            print("scenario jobs", len(jobs), flush=True)
            save("scenarios", pool.map(run_scenario, jobs, chunksize=4))
            print(f"scenarios done {time.time() - t0:.0f}s", flush=True)

        if stage in ("all", "u"):
            cases = upgrade_cases()
            seen = {}
            for c in cases:
                seen[tuple(c[3])] = c[3]
            res = dict(zip(seen.keys(), pool.map(run_stage_b_light, list(seen.values()), chunksize=2)))
            rows_u = []
            for label, base, row_label, up in cases:
                rows_u.append(dict(core=label, upgrade=row_label, dps=res[tuple(up)]["dps"], base_dps=res[tuple(base)]["dps"], rotation_s=res[tuple(up)]["rotation_s"]))
            save("upgrades", rows_u)
            print(f"upgrades done {time.time() - t0:.0f}s", flush=True)

        if stage in ("all", "t"):
            b_rows = sorted(load("stage_b"), key=lambda r: -r["dps"])
            picks, used = [], set()
            for r in b_rows:
                if r["gold"] != 8 or team_of(r) in used:
                    continue
                used.add(team_of(r))
                picks.append(r)
                if len(picks) >= 6:
                    break
            rows_t = [row for group in pool.map(run_er_tradeoff, picks) for row in group]
            save("sandrone_er_tradeoff", rows_t)
            print(f"trade-off done {time.time() - t0:.0f}s", flush=True)

    print("complete", round(time.time() - t0), "s", flush=True)


if __name__ == "__main__":
    main()
