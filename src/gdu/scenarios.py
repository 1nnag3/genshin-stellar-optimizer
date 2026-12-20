"""Named sensitivity scenarios. Each one changes a single uncertain assumption."""
from __future__ import annotations

from dataclasses import replace
from typing import Dict, Tuple

from .rotation import BASELINE, Scenario

# name -> (scenario, roll budget, what is being tested)
SCENARIOS: Dict[str, Tuple[Scenario, str, str]] = {
    "baseline": (BASELINE, "high", "Default assumptions"),
    "base_bonus_highest": (replace(BASELINE, name="base_bonus_highest", base_bonus="highest"), "high", "Jubilee Base DMG does not stack across holders"),
    "lament_off": (replace(BASELINE, name="lament_off", lament="off"), "high", "Tsaritsa A4 gives no Polestar enhancement"),
    "lament_cumulative": (replace(BASELINE, name="lament_cumulative", lament="cumulative"), "high", "Tsaritsa A4 stacks +1 per grant while the field lasts"),
    "toast_on_trigger": (replace(BASELINE, name="toast_on_trigger", toast="on_trigger"), "high", "Danica C2 consumes on reaction trigger (legacy beta reading)"),
    "accolade_share_only": (replace(BASELINE, name="accolade_share_only", accolade="share_only"), "high", "Tsaritsa C1 sealed x3 does not apply"),
    "accolade_triple_legacy": (replace(BASELINE, name="accolade_triple_legacy", accolade="triple_only"), "high", "Tsaritsa C1 legacy 3x Accolades reading"),
    "accolade_share_plus_triple": (replace(BASELINE, name="accolade_share_plus_triple", accolade="share_plus_triple"), "high", "Tsaritsa C1 x3 plus Accolade split"),
    "field_6s": (replace(BASELINE, name="field_6s", field_duration=6.0), "high", "Polestar Field lasts 6 s (pre-meropide Mobalytics reading) rather than 7 s"),
    "timing_fast": (replace(BASELINE, name="timing_fast", timing_scale=0.85), "high", "All action timings 15% faster"),
    "timing_slow": (replace(BASELINE, name="timing_slow", timing_scale=1.15), "high", "All action timings 15% slower"),
    "double_icd_every_2": (replace(BASELINE, name="double_icd_every_2", odette_double_every=2), "high", "Odette double applies Cryo on every 2nd hit"),
    "sweep_icd_fewer": (replace(BASELINE, name="sweep_icd_fewer", sweep_icd=(4, 3.0)), "high", "Fewer element applications from talent hits"),
    "sweep_icd_more": (replace(BASELINE, name="sweep_icd_more", sweep_icd=(2, 2.0)), "high", "More element applications from talent hits"),
    "crown_no_icd": (replace(BASELINE, name="crown_no_icd", crown_icd_free=True), "high", "Tsaritsa Crown ignores ICD"),
    "particles_low": (replace(BASELINE, name="particles_low", tsaritsa_particles=2, danica_particles=1, danica_entry_particles=0, alyosha_particles=2), "high", "Unknown particle counts low"),
    "particles_high": (replace(BASELINE, name="particles_high", tsaritsa_particles=6, danica_particles=6, danica_entry_particles=4, alyosha_particles=5), "high", "Unknown particle counts high"),
    "seal_reduced": (replace(BASELINE, name="seal_unreduced", seal_reduction=0.0), "high", "Stellar hits don't shorten Tsaritsa's Seal (the pre-2026-11-09 default)"),
    "danica_a4_three_stacks": (replace(BASELINE, name="danica_a4_three_stacks", danica_a4_stacks=3), "high", "Danica's Entry ATK stacks 3x (legacy beta reading)"),
    "coda_ticks_1": (replace(BASELINE, name="coda_ticks_1", coda_dot_ticks=1), "high", "Coda DoT hits once"),
    "coda_ticks_4": (replace(BASELINE, name="coda_ticks_4", coda_dot_ticks=4), "high", "Coda DoT hits four times"),
    "fight_60s": (replace(BASELINE, name="fight_60s", fight_seconds=60.0), "high", "60 s fight, so the cold start weighs more"),
    "fight_240s": (replace(BASELINE, name="fight_240s", fight_seconds=240.0), "high", "240 s fight, so the cold start weighs less"),
    "enemy_res_25": (replace(BASELINE, name="enemy_res_25", enemy_res=0.25), "high", "Enemy has 25% RES"),
    "no_battle_pass": (replace(BASELINE, name="no_battle_pass", allow_battle_pass=False), "high", "Battle Pass weapons excluded"),
    "weak_artifacts": (replace(BASELINE, name="weak_artifacts"), "weak", "Weaker artifacts, 10 liquid rolls"),
    "beta_tsaritsa_cons_x0.5": (replace(BASELINE, name="beta_tsaritsa_cons_x0.5", tsaritsa_cons_scale=0.5), "high", "Beta change: Tsaritsa C1 and C2 effects cut by half"),
    "beta_tsaritsa_love_x0.7": (replace(BASELINE, name="beta_tsaritsa_love_x0.7", tsaritsa_love_scale=0.7), "high", "Beta change: Tsaritsa party bonus cut by 30%"),
    "beta_danica_cryo_res_x0.5": (replace(BASELINE, name="beta_danica_cryo_res_x0.5", danica_cryo_res_scale=0.5), "high", "Beta change: Danica Cryo RES shred halved"),
    "beta_danica_flat_x0.7": (replace(BASELINE, name="beta_danica_flat_x0.7", danica_flat_scale=0.7), "high", "Beta change: Danica flat ATK buff cut by 30%"),
}

# Scenarios that define the plausible range. Excludes a different enemy, fight length and artifact
# quality, and the weapon policy, because those change the question rather than estimate a mechanic.
RANGE_SCENARIOS = [k for k in SCENARIOS if k not in ("baseline", "enemy_res_25", "weak_artifacts", "no_battle_pass", "fight_60s", "fight_240s")]
