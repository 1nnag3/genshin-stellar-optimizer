"""Turn saved stage results into the CSV tables and the Excel workbook."""
from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import numpy as np
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from gdo.characters import Allocation
from gdo.data import RESULTS, artifacts, character, frames, mechanics, sources, weapons
from gdo.reporting import (allocation_of, buff_contributions, build_string, energy_rows, owner_damage, rebuild, source_damage, uptimes, write_csv)
from gdo.scenarios import RANGE_SCENARIOS, SCENARIOS
from gdo.weapons import refinement, weapon_data

INT = RESULTS / "intermediate"
BETA = {"Tsaritsa", "Danica"}

HEAD_FILL = PatternFill("solid", fgColor="1F3864")
INPUT_FILL = PatternFill("solid", fgColor="FFF2CC")
HEAD_FONT = Font(bold=True, color="FFFFFF")


def load(name):
    path = INT / f"{name}.json"
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


def key(row):
    rank = {"Sandrone": 0, "Tsaritsa": 1, "Danica": 2, "Yae": 3, "Odette": 4, "Mitya": 5, "Alyosha": 6}
    return tuple(sorted((tuple(m) for m in row["members"]), key=lambda m: rank[m[0]]))


def confidence(row) -> str:
    names = {m[0] for m in row["members"]}
    if names & BETA:
        return "Low: includes beta kit" if len(names & BETA) == 1 else "Low: two beta kits"
    return "Medium: live kits, unverified absolute DPS"


def sheet(wb, title, rows, widths=None, note=None, input_sheet=False):
    ws = wb.create_sheet(title)
    r0 = 1
    if note:
        ws.cell(1, 1, note).font = Font(italic=True)
        r0 = 3
    if not rows:
        return ws, r0
    headers = list(rows[0].keys())
    for j, h in enumerate(headers, 1):
        c = ws.cell(r0, j, h)
        c.font = HEAD_FONT
        c.fill = HEAD_FILL
        c.alignment = Alignment(wrap_text=True, vertical="top")
    for i, row in enumerate(rows, r0 + 1):
        for j, h in enumerate(headers, 1):
            value = row.get(h)
            if isinstance(value, (list, dict, tuple)):
                value = json.dumps(value)
            cell = ws.cell(i, j, value)
            if input_sheet:
                cell.fill = INPUT_FILL
    for j, h in enumerate(headers, 1):
        longest = max([len(str(h))] + [len(str(r.get(h, ""))) for r in rows[:200]])
        ws.column_dimensions[get_column_letter(j)].width = min(max(10, longest + 2), 60)
    ws.freeze_panes = ws.cell(r0 + 1, 1)
    return ws, r0


def main():
    a_rows = load("stage_a")
    b_rows = load("stage_b")
    s_rows = load("scenarios")
    u_rows = load("upgrades")
    wc_rows = load("weapon_vs_constellation")
    a_rows.sort(key=lambda r: -r["dps"])
    b_rows.sort(key=lambda r: -r["dps"])
    exact = [r for r in b_rows if r["gold"] == 8]
    cheap = [r for r in b_rows if r["gold"] < 8]

    # Scenario statistics
    by_config = defaultdict(dict)
    for r in s_rows:
        by_config[key(r)][r["scenario"]] = r["dps"]

    def rng(row):
        values = by_config.get(key(row), {})
        vals = [values[s] for s in RANGE_SCENARIOS if s in values and values[s] > 0]
        if not vals:
            return (None, None)
        return (min(vals), max(vals))

    # Rankings
    rank_rows = []
    for i, r in enumerate(exact[:20], 1):
        low, high = rng(r)
        alloc = allocation_of(r)
        cast = {n: b["cast"] for n, b in r["bursts"].items() if r["q_every"].get(n)}
        first = {n: b["first_cast"] for n, b in r["bursts"].items() if r["q_every"].get(n)}
        rank_rows.append(dict(rank=i, lineup=alloc.label(), gold=r["gold"], build=build_string(r), er_built=json.dumps({k: round(v, 3) for k, v in r["er_built"].items()}),
                              bursts_cast=json.dumps(cast), first_burst_s=json.dumps(first), rotation_s=round(r["rotation_s"], 2), fight_s=r["fight_s"], fight_damage=round(r["dps"] * r["fight_s"]),
                              team_dps=round(r["dps"]), range_low=round(low) if low else None, range_high=round(high) if high else None, confidence=confidence(r),
                              ca_beams=r["ca_beams"], burst_plan=r["q_every"], order=r["order"]))
    write_csv(RESULTS / "rankings.csv", rank_rows)

    # All legal configurations
    all_rows = []
    for r in a_rows:
        all_rows.append(dict(lineup=allocation_of(r).label(), gold=r["gold"], stage_a_dps=round(r["dps"]), rotation_s=round(r["rotation_s"], 2), ca_beams=r["ca_beams"], bursts_cast=json.dumps({n: b["cast"] for n, b in r["bursts"].items()}), build=build_string(r)))
    write_csv(RESULTS / "all_legal_configurations.csv", all_rows)

    # Top 10 breakdown
    breakdown_rows, buff_rows, up_rows, energy_out = [], [], [], []
    for i, r in enumerate(exact[:10], 1):
        alloc, tl, ev, gear = rebuild(r)
        dmg = ev.damage(gear)
        lineup = alloc.label()
        total = dmg.sum()
        for name, value in owner_damage(tl, dmg).items():
            breakdown_rows.append(dict(rank=i, lineup=lineup, level="character", source=name, fight_damage=round(value), dps=round(value / tl.duration), hits=None))
        for lab, value, count in source_damage(tl, dmg):
            breakdown_rows.append(dict(rank=i, lineup=lineup, level="source", source=lab, fight_damage=round(value), dps=round(value / tl.duration), hits=count))
        for lab, value in buff_contributions(ev, gear):
            buff_rows.append(dict(rank=i, lineup=lineup, buff=lab, team_dps_lost_if_removed=round(value), percent_of_team_dps=round(100 * value / ev.dps(gear), 1)))
        for lab, value in uptimes(tl).items():
            up_rows.append(dict(rank=i, lineup=lineup, metric=lab, value=round(value, 3)))
        for e in energy_rows(ev, gear):
            energy_out.append(dict(rank=i, lineup=lineup, **e))
    write_csv(RESULTS / "damage_breakdown.csv", breakdown_rows)
    write_csv(RESULTS / "buff_contributions.csv", buff_rows)
    write_csv(RESULTS / "uptime_and_reactions.csv", up_rows)
    write_csv(RESULTS / "energy.csv", energy_out)

    # Sensitivity
    sens = []
    for k, sc in by_config.items():
        alloc = Allocation(k)
        base = sc.get("baseline")
        for s, value in sc.items():
            sens.append(dict(lineup=alloc.label(), gold=alloc.gold, scenario=s, description=SCENARIOS[s][2], dps=round(value), baseline_dps=round(base) if base else None, change_pct=round(100 * (value / base - 1), 1) if base and value else None))
    write_csv(RESULTS / "sensitivity.csv", sens)

    # Winner under each scenario
    winners = []
    exact_keys = {k for k in by_config if Allocation(k).gold == 8}
    for s in SCENARIOS:
        ranking = sorted(((by_config[k].get(s, 0), k) for k in exact_keys), key=lambda x: -x[0])
        if not ranking:
            continue
        top, top_key = ranking[0]
        base_rank = sorted(((by_config[k].get("baseline", 0), k) for k in exact_keys), key=lambda x: -x[0])
        base_top = base_rank[0][1]
        second = ranking[1][0] if len(ranking) > 1 else 0
        winners.append(dict(scenario=s, description=SCENARIOS[s][2], winner=Allocation(top_key).label(), winner_dps=round(top), lead_over_second_pct=round(100 * (top / second - 1), 1) if second else None, baseline_winner_still_first=top_key == base_top,
                            baseline_winner_dps=round(by_config[base_top].get(s, 0))))
    write_csv(RESULTS / "scenario_winners.csv", winners)

    # Named candidates
    named_rows = []
    NAMED = {
        "Sandrone C2R1 / Odette C2 / Yae C1 / Alyosha C6": [("Sandrone", 2, True), ("Odette", 2, False), ("Yae", 1, False), ("Alyosha", 6, False)],
        "Sandrone C0R1 / Odette C2 / Danica C1 / Tsaritsa C0": [("Sandrone", 0, True), ("Odette", 2, False), ("Danica", 1, False), ("Tsaritsa", 0, False)],
        "Sandrone C0R0 / Odette C2 / Tsaritsa C2 / Yae C1": [("Sandrone", 0, False), ("Odette", 2, False), ("Tsaritsa", 2, False), ("Yae", 1, False)],
        "Sandrone C1R0 / Tsaritsa C2 / Danica C1 / Yae C1": [("Sandrone", 1, False), ("Tsaritsa", 2, False), ("Danica", 1, False), ("Yae", 1, False)],
    }
    by_key_b = {key(r): r for r in b_rows}
    leader = exact[0]["dps"] if exact else 0
    for label, members in NAMED.items():
        r = by_key_b.get(key({"members": members}))
        if r:
            rank_all = next((i for i, x in enumerate(exact, 1) if key(x) == key(r)), None)
            named_rows.append(dict(kind="allocation", name=label, lineup=allocation_of(r).label(), gold=r["gold"], team_dps=round(r["dps"]), vs_winner_pct=round(100 * (r["dps"] / leader - 1), 1), rank_among_exact_8=rank_all, rotation_s=round(r["rotation_s"], 2), ca_beams=r["ca_beams"], burst_plan=r["q_every"], build=build_string(r)))
    cores = {
        "Sandrone / Tsaritsa / Danica / Yae": {"Sandrone", "Tsaritsa", "Danica", "Yae"},
        "Sandrone / Tsaritsa / Danica / Odette": {"Sandrone", "Tsaritsa", "Danica", "Odette"},
        "Sandrone / Tsaritsa / Odette / Yae": {"Sandrone", "Tsaritsa", "Odette", "Yae"},
        "Sandrone / Danica / Odette / Yae": {"Sandrone", "Danica", "Odette", "Yae"},
        "Sandrone / Odette / Yae / Alyosha": {"Sandrone", "Odette", "Yae", "Alyosha"},
        "Sandrone / Odette / Danica / Mitya": {"Sandrone", "Odette", "Danica", "Mitya"},
        "Sandrone / Tsaritsa / Odette / Mitya": {"Sandrone", "Tsaritsa", "Odette", "Mitya"},
        "Sandrone / Odette / Yae / Mitya": {"Sandrone", "Odette", "Yae", "Mitya"},
    }
    for label, names in cores.items():
        best = next((r for r in exact if {m[0] for m in r["members"]} == names), None)
        if best:
            rank_all = next((i for i, x in enumerate(exact, 1) if key(x) == key(best)), None)
            named_rows.append(dict(kind="core best exact 8 gold", name=label, lineup=allocation_of(best).label(), gold=best["gold"], team_dps=round(best["dps"]), vs_winner_pct=round(100 * (best["dps"] / leader - 1), 1), rank_among_exact_8=rank_all, rotation_s=round(best["rotation_s"], 2), ca_beams=best["ca_beams"], burst_plan=best["q_every"], build=build_string(best)))
    team_table = {}
    for r in exact:
        team = " / ".join(sorted(m[0] for m in r["members"]))
        if team not in team_table:
            team_table[team] = r
    team_rows = [dict(team=t, best_allocation=allocation_of(r).label(), team_dps=round(r["dps"]), rotation_s=round(r["rotation_s"], 2)) for t, r in sorted(team_table.items(), key=lambda kv: -kv[1]["dps"])]
    write_csv(RESULTS / "comparison_candidates.csv", named_rows)
    write_csv(RESULTS / "best_by_team.csv", team_rows)

    # Upgrades
    up_table = []
    for r in u_rows:
        up_table.append(dict(core=r["core"], upgrade=r["upgrade"], team_dps=round(r["dps"]), base_dps=round(r["base_dps"]), gain_pct=round(100 * (r["dps"] / r["base_dps"] - 1), 1), rotation_s=round(r["rotation_s"], 2)))
    write_csv(RESULTS / "upgrades.csv", up_table)

    wc_table = []
    for c in wc_rows:
        left_label = "/".join(f"{n} C{cc}R{int(s)}" for n, cc, s in c["team"])
        wc_table.append(dict(comparison=c["label"], teammates=left_label, left_dps=round(c["left_dps"]), right_dps=round(c["right_dps"]), right_vs_left_pct=round(100 * (c["right_dps"] / c["left_dps"] - 1), 1) if c["left_dps"] else None, left_rotation_s=round(c["left_rotation"], 2), right_rotation_s=round(c["right_rotation"], 2)))
    write_csv(RESULTS / "weapon_vs_constellation.csv", wc_table)

    tradeoff = load("sandrone_er_tradeoff")
    write_csv(RESULTS / "sandrone_er_tradeoff.csv", tradeoff)

    # Excel
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    ws["A1"] = "Sandrone Stellar-Conduct team optimizer: summary"
    ws["A1"].font = Font(bold=True, size=14)
    ws["A2"] = "120 s fight from 0 energy, with no enemy particles. Inputs are shaded yellow. Rank-level DPS is a live formula from fight damage and fight length."
    ws["A4"] = "Best exact-8-gold lineup"
    ws["B4"] = rank_rows[0]["lineup"] if rank_rows else ""
    top_headers = list(rank_rows[0].keys()) if rank_rows else []

    def top_cell(column):
        # First data row of Top Teams: note, blank row, header, then data.
        return f"='Top Teams'!{get_column_letter(top_headers.index(column) + 1)}4"

    ws["A5"] = "Team DPS"
    ws["B5"] = top_cell("team_dps")
    ws["A6"] = "Plausible low"
    ws["B6"] = top_cell("range_low")
    ws["A7"] = "Plausible high"
    ws["B7"] = top_cell("range_high")
    ws["A8"] = "Confidence"
    ws["B8"] = rank_rows[0]["confidence"] if rank_rows else ""
    ws["A9"] = "Configurations screened"
    # The column holds a note and a header above the data.
    ws["B9"] = "=COUNTA('All Legal Configs'!A:A)-2"
    ws["A10"] = "Best cheaper lineup"
    ws["B10"] = allocation_of(cheap[0]).label() if cheap else ""
    ws["A11"] = "Best cheaper lineup DPS"
    ws["B11"] = round(cheap[0]["dps"]) if cheap else None
    ws["A12"] = "Beats the best 8-gold lineup?"
    ws["B12"] = "=IF(B11>B5,\"Yes\",\"No\")"
    ws.column_dimensions["A"].width = 32
    ws.column_dimensions["B"].width = 70
    for row in ws["A4:A12"]:
        row[0].font = Font(bold=True)

    ws, r0 = sheet(wb, "Top Teams", rank_rows, note="Team DPS is fight damage / fight length. range_low and range_high are the extremes across the mechanics scenarios.")
    if rank_rows:
        headers = list(rank_rows[0].keys())
        c_d = get_column_letter(headers.index("fight_damage") + 1)
        c_p = get_column_letter(headers.index("fight_s") + 1)
        c_t = headers.index("team_dps") + 1
        for i in range(len(rank_rows)):
            ws.cell(r0 + 1 + i, c_t, f"={c_d}{r0 + 1 + i}/{c_p}{r0 + 1 + i}")
    sheet(wb, "All Legal Configs", all_rows, note="Stage A: full fight simulation with fast build search, on every legal allocation.")
    sheet(wb, "Sandrone ER Tradeoff", tradeoff, note="Her ER against team DPS. Teammates keep their builds. Each extra ER roll or sands costs real damage stats.")
    ws, r0 = sheet(wb, "Damage Breakdown", breakdown_rows)
    sheet(wb, "Buff Contributions", buff_rows)
    sheet(wb, "Uptime", up_rows)
    sheet(wb, "Energy", energy_out)
    ws, r0 = sheet(wb, "Sensitivity", sens)
    if sens:
        headers = list(sens[0].keys())
        c_d = get_column_letter(headers.index("dps") + 1)
        c_b = get_column_letter(headers.index("baseline_dps") + 1)
        c_x = headers.index("change_pct") + 1
        for i in range(len(sens)):
            ws.cell(r0 + 1 + i, c_x, f"=IF({c_b}{r0 + 1 + i}>0,ROUND(100*({c_d}{r0 + 1 + i}/{c_b}{r0 + 1 + i}-1),1),\"\")")
    sheet(wb, "Scenario Winners", winners)
    ws, r0 = sheet(wb, "Upgrades", up_table)
    if up_table:
        headers = list(up_table[0].keys())
        c_d = get_column_letter(headers.index("team_dps") + 1)
        c_b = get_column_letter(headers.index("base_dps") + 1)
        c_x = headers.index("gain_pct") + 1
        for i in range(len(up_table)):
            ws.cell(r0 + 1 + i, c_x, f"=ROUND(100*({c_d}{r0 + 1 + i}/{c_b}{r0 + 1 + i}-1),1)")
    sheet(wb, "Weapon vs Constellation", wc_table)
    sheet(wb, "Named Candidates", named_rows)
    sheet(wb, "Best By Team", team_rows)

    validation = []
    vpath = RESULTS / "validation.csv"
    if vpath.exists():
        import csv as _csv
        with vpath.open(encoding="utf-8") as fh:
            validation = list(_csv.DictReader(fh))
    sheet(wb, "Validation", validation, note="Model upgrades against published figures. Absolute DPS has no external check.")

    chars = []
    for name in ("sandrone", "tsaritsa", "danica", "odette", "yae", "mitya", "alyosha"):
        c = character(name)
        for k, v in c["talents_lv10"].items():
            chars.append(dict(character=c["name"], kind="talent lv10", key=k, value=v, source=c["source"], confidence=c["confidence"]))
        for sec in ("passives", "constellations"):
            for k, v in c.get(sec, {}).items():
                chars.append(dict(character=c["name"], kind=sec, key=k, value=v, source=c["source"], confidence=c["confidence"]))
        chars.extend([dict(character=c["name"], kind="base", key="atk", value=c["base"]["atk"], source=c["source"], confidence=c["confidence"]),
                      dict(character=c["name"], kind="base", key="hp", value=c["base"]["hp"], source=c["source"], confidence=c["confidence"]),
                      dict(character=c["name"], kind="base", key="def", value=c["base"]["def"], source=c["source"], confidence=c["confidence"]),
                      dict(character=c["name"], kind="ascension", key=c["ascension"]["stat"], value=c["ascension"]["value"], source=c["source"], confidence=c["confidence"]),
                      dict(character=c["name"], kind="energy", key="cost", value=c["energy_cost"], source=c["source"], confidence=c["confidence"])])
    sheet(wb, "Character Inputs", chars, input_sheet=True)

    wdata = weapons()
    w_rows = []
    for name, w in wdata["signature_weapons"].items():
        w_rows.append(dict(weapon=name, type=w["type"], star=w["star"], refinement=w["refinement"], base_atk=w["base"], substat=w["sub"][0], sub_value=w["sub"][1], acquisition="signature", r5_inferred=False, passive=w["effect"]))
    for w in wdata["alternatives"]:
        w_rows.append(dict(weapon=w["name"], type=w["type"], star=w["star"], refinement=refinement(w), base_atk=w["base"], substat=w["sub"][0], sub_value=w["sub"][1], acquisition=w["class"], r5_inferred=w.get("r5_inferred", False), passive=w["effect"]))
    sheet(wb, "Weapon Inputs", w_rows, input_sheet=True)
    set_rows = [dict(key=k, name=v["name"], piece2=v["piece2"], piece4=v["piece4"], confidence=v["confidence"]) for k, v in artifacts()["sets"].items()]
    sheet(wb, "Artifact Inputs", set_rows, input_sheet=True)

    rot_rows = []
    for who, block in frames().items():
        if isinstance(block, dict) and "value" not in block:
            for k, v in block.items():
                rot_rows.append(dict(character=who, assumption=k, value=v.get("value"), confidence=v.get("confidence"), source=v.get("source", ""), note=v.get("note", "")))
    rot_rows.append(dict(character="all", assumption="talent level", value="10/10/10, level 13 for constellation boosts", confidence="assumed", source="", note="Level 13 uses the 2.125/1.8 ratio, checked on Tsaritsa's skill."))
    sheet(wb, "Rotation Assumptions", rot_rows, input_sheet=True)

    src_rows = [dict(key=k, url=v.get("url"), version=v.get("version", ""), used_for=v.get("used_for"), caveat=v.get("caveat", "")) for k, v in sources()["sources"].items()]
    sheet(wb, "Sources", src_rows)

    limitations = [
        "Absolute DPS is unverified. No independent team-DPS figures exist for this archetype, so validation is relative.",
        "Tsaritsa and Danica are beta kits from Gachabase v7.2.50 (rev 49190139). Danica's text still carries test prefixes.",
        "Particle counts for Tsaritsa, Danica and Alyosha are assumptions. Particle sensitivity scenarios exercise them.",
        "Most support animation timings are assumptions, scaled by plus or minus 15% in sensitivity.",
        "R5 values for Snezhnaya craftables and Battle Pass weapons are inferred as R1 x 2. Source pages show R1 only.",
        "Sandrone holds on-field time throughout. Danica Battle Maid, Mitya Overloaded and Tsaritsa Honor routes are not simulated.",
        "Single target only. Enemy is level 100 with 10% RES.",
        "Skill and particle timing is deterministic. Favonius uses a simplified fixed proc pattern, so real runs vary around these Burst counts.",
        "The same order repeats every rotation. A hand-tuned opener or energy funnel could beat these cold-start figures, especially for teams whose Electro depends on a Burst.",
        "Fights are a fixed 120 s on one target that never moves, shields or goes untargetable.",
        "Fagio's Decoding Power follows the published beam pattern, not a measured rate.",
        "Tsaritsa's Seal reduction amount is unpublished. Default 0 is conservative.",
    ]
    sheet(wb, "Limitations", [dict(limitation=x) for x in limitations])
    wb.save(RESULTS / "rankings.xlsx")
    print("tables written; exact", len(exact), "top", rank_rows[0]["lineup"] if rank_rows else None)


if __name__ == "__main__":
    main()
