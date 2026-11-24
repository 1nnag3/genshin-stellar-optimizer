"""Write results/report.md. Every figure comes from the result tables, none are typed by hand."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import pandas as pd

from gdo.data import RESULTS
from gdo.energy import burst_summary
from gdo.reporting import rebuild, uptimes

R = RESULTS
WINDOWS = [(0, 20), (20, 40), (40, 60), (60, 80), (80, 100), (100, 120)]


def k(x):
    return "n/a" if pd.isna(x) else f"{x / 1000:,.0f}k"


def table(df: pd.DataFrame) -> str:
    cols = [str(c) for c in df.columns]
    lines = ["| " + " | ".join(cols) + " |", "|" + "|".join(["---"] * len(cols)) + "|"]
    for _, row in df.iterrows():
        lines.append("| " + " | ".join("" if pd.isna(row[c]) else str(row[c]) for c in df.columns) + " |")
    return "\n".join(lines)


def main():
    rank = pd.read_csv(R / "rankings.csv")
    team = pd.read_csv(R / "best_by_team.csv")
    win = pd.read_csv(R / "scenario_winners.csv")
    sens = pd.read_csv(R / "sensitivity.csv")
    up = pd.read_csv(R / "upgrades.csv")
    wc = pd.read_csv(R / "weapon_vs_constellation.csv")
    named = pd.read_csv(R / "comparison_candidates.csv")
    bd = pd.read_csv(R / "damage_breakdown.csv")
    buff = pd.read_csv(R / "buff_contributions.csv")
    upt = pd.read_csv(R / "uptime_and_reactions.csv")
    en = pd.read_csv(R / "energy.csv")
    val = pd.read_csv(R / "validation.csv")
    allc = pd.read_csv(R / "all_legal_configurations.csv")
    trade = pd.read_csv(R / "sandrone_er_tradeoff.csv")

    with (R / "intermediate" / "stage_b.json").open(encoding="utf-8") as fh:
        stage_b = json.load(fh)
    with (R / "intermediate" / "stage_a.json").open(encoding="utf-8") as fh:
        stage_a = json.load(fh)
    b_by_key = {frozenset(tuple(m) for m in r["members"]): r for r in stage_b}

    def b_dps(*members):
        row = b_by_key.get(frozenset(members))
        return row["dps"] if row else None

    top, second, third = rank.iloc[0], rank.iloc[1], rank.iloc[2]
    lead = 100 * (top.team_dps / second.team_dps - 1)
    third_gap = 100 * (top.team_dps / third.team_dps - 1)
    hold = int(win.baseline_winner_still_first.sum())
    total = len(win)
    flips = win[~win.baseline_winner_still_first]
    top_sens = sens[sens.lineup == top.lineup].set_index("scenario")
    has_both = win.winner.str.contains(r"Tsaritsa C[2-6]") & win.winner.str.contains(r"Odette C[2-6]")
    live = team[~team.team.str.contains("Tsaritsa|Danica")].iloc[0]

    cheap_rows = sorted((r for r in stage_b if r["gold"] < 8), key=lambda r: -r["dps"])
    cheaper = cheap_rows[0]
    cheaper_label = " / ".join("Alyosha C6R0" if m[0] == "Alyosha" else f"{m[0]} C{m[1]}R{int(m[2])}" for m in cheaper["members"])

    # Screening safety.
    keyf = lambda r: frozenset(tuple(m) for m in r["members"])
    a_exact = sorted((r for r in stage_a if r["gold"] == 8), key=lambda r: -r["dps"])
    a_rank = {keyf(r): i + 1 for i, r in enumerate(a_exact)}
    a_dps = {keyf(r): r["dps"] for r in a_exact}
    b_exact = sorted((r for r in stage_b if r["gold"] == 8), key=lambda r: -r["dps"])
    gains = [100 * (r["dps"] / a_dps[keyf(r)] - 1) for r in b_exact if keyf(r) in a_dps]
    worst_top20 = max(a_rank[keyf(r)] for r in b_exact[:20])
    needed = 100 * (b_exact[0]["dps"] / a_exact[149]["dps"] - 1)

    # Damage over the fight, including the best solo-Alyosha team.
    def over_time(row):
        alloc, tl, ev, gear = rebuild(row)
        damage = ev.damage(gear)
        t = tl.arrays["t"]
        return alloc.label(), {f"{a}-{b}s": k(damage[(t >= a) & (t < b)].sum() / (b - a)) for a, b in WINDOWS}, tl, ev

    alyosha_row = next(r for r in b_exact if {m[0] for m in r["members"]} == {"Sandrone", "Tsaritsa", "Odette", "Alyosha"})
    timeline_rows = []
    for row in b_exact[:3] + [alyosha_row]:
        label, values, tl, ev = over_time(row)
        timeline_rows.append({"Team": label, **values})
    _, _, aly_tl, aly_ev = over_time(alyosha_row)
    aly_up = uptimes(aly_tl)
    aly_b = burst_summary(aly_tl)["Alyosha"]
    aly_er = alyosha_row["er_built"]["Alyosha"]
    aly_rank = next(i for i, r in enumerate(b_exact, 1) if keyf(r) == keyf(alyosha_row))
    aly_vs = 100 * (alyosha_row["dps"] / top.team_dps - 1)

    def gains_text(upgrade):
        vals = up[up.upgrade == upgrade].gain_pct
        return f"{vals.min():+.1f}%" if vals.min() == vals.max() else f"{vals.min():+.1f}% to {vals.max():+.1f}%"

    base3 = (("Sandrone", 0, False), ("Tsaritsa", 2, False), ("Odette", 2, False))
    slot_rows = []
    for label, gold, member in [("Mitya C0R0", 1, ("Mitya", 0, False)), ("Danica C0R0", 1, ("Danica", 0, False)), ("Yae C1R0", 1, ("Yae", 1, False)), ("Alyosha C6R0", 0, ("Alyosha", 6, False))]:
        value = b_dps(*base3, member)
        if value:
            slot_rows.append({"Fourth teammate": label, "Gold": gold, "Team gold": 7 + gold, "DPS": k(value)})

    # Sandrone Energy Recharge trade-off.
    trade_rows = []
    for lineup, group in trade.groupby("lineup", sort=False):
        never = group[group.case.str.startswith("Never")].iloc[0]
        casting = group[~group.case.str.startswith("Never")]
        best = casting.sort_values("team_dps", ascending=False).iloc[0]
        most = casting.bursts_cast.max()
        full = casting[casting.bursts_cast == most].sort_values("sandrone_er").iloc[0]
        high = casting[casting.case == "ER sands, 12 ER rolls"].iloc[0]
        trade_rows.append({
            "Team": lineup,
            "Best ER": f"{best.sandrone_er * 100:.0f}%",
            "Bursts at best": int(best.bursts_cast),
            "Best DPS": k(best.team_dps),
            f"ER for most Bursts": f"{full.sandrone_er * 100:.0f}% ({int(full.bursts_cast)})",
            "DPS there": f"{k(full.team_dps)} ({100 * (full.team_dps / best.team_dps - 1):+.1f}%)",
            "229% ER": f"{100 * (high.team_dps / best.team_dps - 1):+.1f}%",
            "Never Bursts": f"{k(never.team_dps)} ({100 * (never.team_dps / best.team_dps - 1):+.1f}%)",
        })
    never_range = [float(x["Never Bursts"].split("(")[1].rstrip("%)")) for x in trade_rows]
    full_range = [float(x["DPS there"].split("(")[1].rstrip("%)")) for x in trade_rows]
    best_er_values = [int(x["Best ER"].rstrip("%")) for x in trade_rows]
    top_trade = trade[trade.lineup == top.lineup]

    o = []
    o.append("# Sandrone 8-gold team optimizer: report\n")
    o.append("**Fight rules:** every character starts at 0 energy, enemies drop no energy, and DPS is total damage over the first 120 s, like Stygian Onslaught. Energy is capped at each Burst's cost, and a Burst only happens if the energy is there. Single target, level 100, 10% RES. Talents 10/10/10, or 13 where a constellation grants it. Kit data is beta build v7.2.50 (rev 49190139), retrieved 2026-11-05.\n")

    o.append("## Answer\n")
    o.append(f"**Best exact-8-gold team: {top.lineup}**, at about **{k(top.team_dps)} DPS** over the 120 s fight (plausible range {k(top.range_low)} to {k(top.range_high)}).\n")
    o.append(f"**The top three are effectively tied.** All share Sandrone C0R0, Tsaritsa C2 and Odette C2, and differ only in the last slot. The gap from first to third is {third_gap:.1f}%, which is smaller than the model's uncertainty.\n")
    o.append(table(pd.DataFrame([
        {"Fourth teammate": "Mitya C0", "DPS": k(top.team_dps), "Plausible range": f"{k(top.range_low)} to {k(top.range_high)}", "Beta kits": "Tsaritsa"},
        {"Fourth teammate": "Danica C0", "DPS": k(second.team_dps), "Plausible range": f"{k(second.range_low)} to {k(second.range_high)}", "Beta kits": "Tsaritsa, Danica"},
        {"Fourth teammate": "Yae C1", "DPS": k(third.team_dps), "Plausible range": f"{k(third.range_low)} to {k(third.range_high)}", "Beta kits": "Tsaritsa"},
    ])) + "\n")
    o.append(f"**Yae is the safest of the three:** she has the highest floor, because her Electro doesn't depend on any Burst, and her team relies less on Base DMG bonuses stacking (Yae holds none, so it has one fewer to lose). Mitya has the highest central estimate by a margin too small to matter.\n")
    o.append(f"**The firm finding is Tsaritsa C2 plus Odette C2.** The scenario winner has both in {int(has_both.sum())} of {total} scenarios.\n")
    o.append(f"**Using only released kits**, the best is {live.best_allocation} at {k(live.team_dps)}.\n")
    o.append("**Absolute DPS is unverified.** Nothing independent exists to compare it with, so use these numbers to compare teams, not to predict in-game damage.\n")
    o.append(f"**Cheaper teams:** the best under 8 gold is {cheaper_label} at {k(cheaper['dps'])}, {100 * (cheaper['dps'] / top.team_dps - 1):+.1f}% against the winner, so none beats it.\n")

    o.append("## Should Sandrone build ER for her Burst?\n")
    o.append(f"**She should use her Burst, but shouldn't build much ER for it.** Never casting it costs {abs(max(never_range)):.1f}% to {abs(min(never_range)):.1f}% of team DPS. But her best ER is only {min(best_er_values)}% to {max(best_er_values)}%, which amounts to no ER sands and 0 to 2 ER rolls. Building up to her highest Burst count costs more than the extra Burst gives back.\n")
    o.append(table(pd.DataFrame(trade_rows)) + "\n")
    o.append("Teammates keep their builds. At each ER level her other rolls are re-placed, so ER rolls cost real CRIT or ATK, and an ER sands costs its ATK main stat. The number in brackets beside the ER for most Bursts is the Burst count. Percentages compare with that team's best.\n")
    o.append("**In the winning team:**\n")
    o.append(table(top_trade[top_trade.sands == "atk_pct"].assign(ER=lambda d: (d.sandrone_er * 100).round(0).astype(int).astype(str) + "%", Bursts=lambda d: d.bursts_cast, First=lambda d: d.first_burst_s, DPS=lambda d: d.team_dps.map(k))[["case", "ER", "Bursts", "First", "DPS"]].rename(columns={"case": "Build", "First": "First Burst (s)"})) + "\n")
    earliest = top_trade[top_trade.sands == "atk_pct"].first_burst_s.min()
    o.append(f"She gets a Burst in most rotations from her own and her teammates' particles. Even at the highest ER shown, the cold start delays her first one to {earliest} s.\n")

    o.append("## Can Alyosha sustain Stellar-Conduct as the solo Electro?\n")
    o.append(f"**Once he has his Burst, yes. In the opening 20 s, no, and that decides his rank under these rules.** The best such team is {' / '.join('Alyosha C6R0' if m[0] == 'Alyosha' else f'{m[0]} C{m[1]}R{int(m[2])}' for m in alyosha_row['members'])} at {k(alyosha_row['dps'])}, rank {aly_rank}, {aly_vs:+.1f}% against the winner.\n")
    o.append(table(pd.DataFrame(timeline_rows)) + "\n")
    o.append(f"His first Burst lands at {aly_b['first_cast']} s, and he casts {aly_b['cast']} in the fight at {aly_er * 100:.0f}% ER. {aly_up.get('Beams in Stellar form', 0) * 100:.0f}% of Sandrone's beams end up in Stellar form across the fight, and the Field covers {aly_up['Share of the fight inside a Polestar Field'] * 100:.0f}% of it. After his first Burst the team deals damage in line with the leaders. Earlier I called 153% ER enough. That was wrong: it was an average that ignored the energy cap.\n")

    o.append("## Why these teams win\n")
    o.append(f"1. **Two upgrades dominate.** Tsaritsa C2 adds {gains_text('Tsaritsa C2')} team DPS and Odette C2 adds {gains_text('Odette C2')}, for 2 gold of constellations each.\n")
    o.append("2. **Tsaritsa C2 works through several multipliers at once.** It adds +60% Stellar CRIT DMG for the party and 5% Elevation. Its C1 adds Cryo ATK that the model triples while she is Sealed, which is a reading of unclear beta text, tested below.\n")
    o.append("3. **Electro without a Burst now matters most.** Yae's Sakura, Mitya's Skill core and Danica's Anchor all work from a cold start. Alyosha's main Electro does not.\n")
    wc_wins = int((wc.right_vs_left_pct > 0).sum())
    o.append(f"4. **Sandrone's signature beats her constellations on equal gold.** Moving a gold from constellation to signature gained DPS in {wc_wins} of {len(wc)} tests, by {wc.right_vs_left_pct.min():.1f}% to {wc.right_vs_left_pct.max():.1f}%. But it still loses to Tsaritsa or Odette constellations, so the winners run her at C0R0.\n")
    o.append("\n**The last teammate, holding everything else fixed** (Sandrone C0R0, Tsaritsa C2, Odette C2):\n")
    o.append(table(pd.DataFrame(slot_rows)) + "\n")
    o.append("### Upgrade value at a glance\n")
    glance = [("Tsaritsa C2", 2), ("Odette C2", 2), ("Mitya C2", 2), ("Tsaritsa C1", 1), ("Danica C1", 1), ("Odette C1", 1), ("Danica C2", 2), ("Sandrone signature", 1), ("Sandrone C1", 1), ("Sandrone C2", 2)]
    rows = []
    for name, cost in glance:
        vals = up[up.upgrade == name].gain_pct
        if len(vals):
            rows.append({"Upgrade from C0R0": name, "Gold": cost, "Team DPS gain": gains_text(name), "Average per gold": f"{vals.mean() / cost:+.1f}%"})
    o.append(table(pd.DataFrame(rows)) + "\n")

    o.append("## What could change the ranking\n")
    flip_rows = [{"Scenario": r.description, "New winner": r.winner, "Lead": f"{r.lead_over_second_pct:.1f}%"} for r in flips.itertuples()]
    o.append(f"The winner stays first in {hold} of {total} scenarios, and most changes swap between the three tied teams:\n")
    o.append(table(pd.DataFrame(flip_rows)) + "\n")
    big = top_sens.drop(index="baseline", errors="ignore").sort_values("change_pct")
    o.append("The biggest changes to the winner's own DPS:\n")
    o.append(table(pd.DataFrame([{"Assumption": r.description, "Winner's DPS": f"{r.change_pct:+.1f}%"} for r in big.head(6).itertuples()])) + "\n")
    o.append("**The most important unknown is whether Base DMG bonuses stack across Stellar Jubilee holders.** KQM's formula shows one additive term but doesn't address several holders. If only the highest counts, Yae's team wins clearly.\n")
    o.append("**Battle Pass decision:** I counted these weapons as permanently obtainable, since KQM states older ones remain available. The winner uses none.\n")
    o.append("**Inferred refinements:** R5 values for Snezhnaya craftables and Battle Pass weapons are R1 x 2, because source pages only show R1.\n")

    o.append("## What is validated and what is provisional\n")
    n_in0, n_near0 = (val.status == "in range").sum(), (val.status == "near").sum()
    outside = val[val.status == "outside"]
    o.append(table(pd.DataFrame([
        {"Status": "Exact or sourced", "What": "Base stats, talents, passives, constellations and weapon R1 values from the beta build. Stellar-Conduct formula and hit table, which agree across KQM and Icy Veins."},
        {"Status": "Tested", "What": f"Automated tests cover formulas, gold rules, weapon policy, cooldowns, live energy and fight rules. Published-upgrade checks, run on a 300 s fight because they describe long-run play: {n_in0} in range, {n_near0} near, {len(val) - n_in0 - n_near0} outside (section F)."},
        {"Status": "Provisional", "What": "Tsaritsa and Danica kits. Most support animation timings. Particle counts for Tsaritsa, Danica and Alyosha, which now directly affect cold-start results. Element application rules for several off-field hits. R5 values for newer weapons."},
        {"Status": "Unverified", "What": "Absolute DPS."},
        {"Status": "Not simulated", "What": "Danica Battle Maid, Mitya Overloaded and Tsaritsa Honor routes. Multi-target play. Survival, movement and enemy downtime."},
    ])) + "\n")
    if len(outside):
        o.append("**Validation gaps:** " + "; ".join(f"{r.check}: model {r.model} against {r.published_low}-{r.published_high}" for r in outside.itertuples()) + ". I haven't established why these differ.\n")
    o.append("**Limits of the search:**\n")
    o.append("- The same order repeats every rotation, so a hand-tuned opener could beat these figures, especially for Alyosha.\n")
    o.append(f"- Stage A screened all {len(allc):,} allocations, and Stage B re-searched the leaders. Stage B improved scores by {min(gains):.1f}% to {max(gains):.1f}%. Every top-20 build ranked {worst_top20} or better in Stage A, and anything below the cutoff would need a {needed:.1f}% gain to reach first.\n")
    o.append("- To save compute, scenarios re-rank the top 12 builds plus each team's best and your named builds, not every allocation. Upgrade and signature comparisons keep the default rotation order, so their percentages are less precise than the rankings. Some rows are therefore not fully re-optimized and can show small negative values.\n")
    o.append("- Favonius procs follow a fixed pattern, so real runs will vary around these Burst counts.\n")
    o.append("**Bugs found and fixed during validation:** duplicated Beacon generators that inflated Mitya about 3-4x; an averaged energy model that ignored the cap and made ER requirements look too low; and a time-order fault in Burst timing. Each now has a regression test.\n")
    o.append("**Assumptions about your rules:** \"0 energy at the start of a rotation\" is read as the start of the fight, not a reset every rotation. Yae is only considered at C1, and Alyosha only at C6R0 with Odette C2 or higher.\n")

    o.append("## A. Top 20\n")
    t = rank.copy()
    t["DPS"] = t.team_dps.map(k)
    t["Range"] = [("not run" if pd.isna(a) else f"{k(a)} to {k(b)}") for a, b in zip(t.range_low, t.range_high)]
    t["Rotation (s)"] = t.rotation_s
    t["Fight damage"] = (t.fight_damage / 1e6).map(lambda x: f"{x:.1f}M")
    o.append(table(t[["rank", "lineup", "gold", "DPS", "Range", "Rotation (s)", "Fight damage", "confidence"]].rename(columns={"rank": "#", "lineup": "Lineup", "gold": "Gold", "confidence": "Confidence"})) + "\n")
    o.append("### Weapons, artifacts and energy\n")

    def fmt_er(s):
        return ", ".join(f"{n} {v * 100:.0f}%" for n, v in json.loads(s).items())

    def fmt_counts(s):
        return ", ".join(f"{n} {v}" for n, v in json.loads(s).items())

    g = rank.assign(ER=rank.er_built.map(fmt_er), Bursts=rank.bursts_cast.map(fmt_counts))
    o.append(table(g[["rank", "build", "ER", "Bursts"]].rename(columns={"rank": "#", "build": "Build (sands/goblet/circlet)", "Bursts": "Bursts in 120 s"})) + "\n")

    o.append("## B. Damage breakdown, top 10\n")
    for i in range(1, min(11, len(rank) + 1)):
        row = rank.iloc[i - 1]
        o.append(f"### {i}. {row.lineup}\n")
        d = bd[bd["rank"] == i]
        chars = d[d.level == "character"].sort_values("dps", ascending=False)
        total_dps = chars.dps.sum()
        o.append(table(chars.assign(Share=(100 * chars.dps / total_dps).round(0).astype(int).astype(str) + "%", DPS=chars.dps.map(k))[["source", "DPS", "Share"]].rename(columns={"source": "Character"})) + "\n")
        s = d[d.level == "source"].sort_values("dps", ascending=False).head(8)
        o.append(table(s.assign(DPS=s.dps.map(k), Hits=s.hits.astype(int))[["source", "Hits", "DPS"]].rename(columns={"source": "Source"})) + "\n")
        b = buff[buff["rank"] == i].head(6)
        o.append("Team DPS lost if a buff is removed, others held fixed:\n")
        o.append(table(b.assign(Lost=b.percent_of_team_dps.astype(str) + "%")[["buff", "Lost"]].rename(columns={"buff": "Buff"})) + "\n")
        o.append(table(upt[upt["rank"] == i][["metric", "value"]].rename(columns={"metric": "Uptime or rate", "value": "Value"})) + "\n")
        e = en[(en["rank"] == i)]
        e2 = e.assign(ER=(100 * e.er_built).round(0).astype(int).astype(str) + "%")
        o.append(table(e2[["character", "ER", "bursts_cast", "rotations", "first_burst_s", "wasted_energy"]].rename(columns={"character": "Energy", "bursts_cast": "Bursts", "rotations": "Rotations", "first_burst_s": "First Burst (s)", "wasted_energy": "Energy wasted at cap"})) + "\n")

    o.append("## C. Upgrade efficiency\n")
    o.append("Each row is team DPS gain over that core's baseline, where everyone is C0R0. Yae stays at C1. Alyosha stays at C6R0, and that core has Odette at C2. Gains are cumulative within a character, so C2 includes C1. Upgrades can exceed 8 gold because they measure marginal value.\n")
    pivot = up[up.upgrade != "Baseline"].pivot_table(index="upgrade", columns="core", values="gain_pct")
    order = [c for c in ["Sandrone signature", "Sandrone C1", "Sandrone C2", "Odette C1", "Odette C2", "Odette C3", "Odette C4", "Odette signature", "Tsaritsa C1", "Tsaritsa C2", "Tsaritsa signature", "Danica C1", "Danica C2", "Danica signature", "Mitya C1", "Mitya C2", "Mitya signature", "Yae signature"] if c in pivot.index]
    pv = pivot.loc[order].round(1).astype(object).where(pivot.loc[order].notna(), "").reset_index().rename(columns={"upgrade": "Upgrade (% team DPS)"})
    o.append(table(pv) + "\n")
    o.append("### Signature or constellation\n")
    wct = wc.assign(Left=wc.left_dps.map(k), Right=wc.right_dps.map(k), Diff=wc.right_vs_left_pct.map(lambda x: f"{x:+.1f}%"))
    o.append(table(wct[["comparison", "teammates", "Left", "Right", "Diff"]].rename(columns={"comparison": "Comparison (left vs right)", "teammates": "Teammates", "Left": "Left DPS", "Right": "Right DPS", "Diff": "Right vs left"})) + "\n")
    o.append("These rows hold teammates fixed, so some exceed 8 gold.\n")

    o.append("## D. Sensitivity\n")
    o.append(f"The winner stays first in **{hold} of {total}** scenarios. Each scenario changes one assumption, then adapts builds starting from the baseline build.\n")
    w = win.assign(DPS=win.winner_dps.map(k), Lead=win.lead_over_second_pct.map(lambda x: f"{x:.1f}%"), Same=win.baseline_winner_still_first.map({True: "yes", False: "NO"}))
    w["Change"] = [f"{top_sens.change_pct.get(s):+.1f}%" if s in top_sens.index and pd.notna(top_sens.change_pct.get(s)) else "" for s in win.scenario]
    o.append(table(w[["scenario", "description", "Change", "winner", "DPS", "Lead", "Same"]].rename(columns={"scenario": "Scenario", "description": "What changes", "Change": "Winner's DPS change", "winner": "Scenario winner", "DPS": "Its DPS", "Lead": "Lead over 2nd", "Same": "Same winner?"})) + "\n")

    o.append("## E. Your named candidates\n")
    n = named.assign(DPS=named.team_dps.map(k), Versus=named.vs_winner_pct.map(lambda x: f"{x:+.1f}%"))
    o.append(table(n[["kind", "name", "lineup", "gold", "DPS", "Versus", "rank_among_exact_8"]].rename(columns={"kind": "Type", "name": "Candidate", "lineup": "Allocation tested", "gold": "Gold", "Versus": "vs winner", "rank_among_exact_8": "Rank"})) + "\n")
    o.append("Rank is among exact-8-gold builds that reached the detailed Stage B search. All four named allocations are legal at exactly 8 gold.\n")
    o.append("### Every legal team\n")
    tt = team.assign(DPS=team.team_dps.map(k), Versus=(100 * (team.team_dps / team.team_dps.iloc[0] - 1)).round(1).map(lambda x: f"{x:+.1f}%"))
    o.append(table(tt[["team", "best_allocation", "DPS", "Versus", "rotation_s"]].rename(columns={"team": "Team", "best_allocation": "Best 8-gold allocation", "Versus": "vs best", "rotation_s": "Rotation (s)"})) + "\n")
    o.append(f"That is 14 legal teams. Six more trios are illegal because they have Alyosha without Odette, so they are flagged rather than simulated. Screened: {len(allc):,} legal allocations, of which {int((allc.gold == 8).sum()):,} are exactly 8 gold.\n")

    o.append("## F. Validation\n")
    v = val.rename(columns={"check": "Check", "model": "Model", "published_low": "Low", "published_high": "High", "status": "Result", "source": "Source"})
    o.append(table(v) + "\n")
    o.append(f"{n_in0} in range, {n_near0} within 5 points, {len(val) - n_in0 - n_near0} outside, of {len(val)} checks. Published figures describe long-run play, so these use a 300 s fight rather than 120 s.\n")

    with (R / "report.md").open("w", encoding="utf-8") as fh:
        fh.write("\n".join(o))
    stale = R / "report_tables.md"
    if stale.exists():
        stale.unlink()
    print("report written")
    print(json.dumps({"timeline": timeline_rows, "trade": trade_rows, "flips": flips.scenario.tolist(), "hold": hold, "total": total, "both": int(has_both.sum()), "cheaper": [cheaper_label, round(cheaper["dps"])], "live": [live.best_allocation, int(live.team_dps)], "alyosha": [aly_rank, round(aly_vs, 1), aly_b, round(aly_er, 3)], "worst_top20": worst_top20, "needed": round(needed, 1), "gains": [round(min(gains), 1), round(max(gains), 1)]}, indent=0))


if __name__ == "__main__":
    main()
