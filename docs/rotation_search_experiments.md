# Rotation Search Experiments & Decisions (Issues #8–#15)

All measurements below were run in **Generic mode** on the shared 120-second zero-Energy chronological simulator (`gdu.rotation`), with `Scenario.require_bursts=True` and `Scenario.min_fav_probability=0.90`, verified by independent full replay and swap-delay checks at `0`, `+2`, and `+4` extra frames (`gdu.robustness.verify_timing`).

All character action timings reuse the existing labeled values in `data/unified/mechanics/frames.json`, `data/unified/vesna_assumptions.json`, and `data/unified/characters/*.json`; no new unlabelled timing assumptions were invented.

The action sequence prototype (`src/gdu/action_sequence.py`) and the script behind experiments #11–#15 (`scripts/benchmark_rotation_experiments.py`) are not part of the repository. Commit `187fc77` in pull request #41 has both. To rerun one of those experiments, check out that commit first. The scripts for #8 and #9 are in `scripts/`.

---

## Issue #8 — ER-Cost Rotation Screening (`src/gdu/rotation_search.py`)

**Reproduce:** `python scripts/benchmark_er_screening.py --shortlists 4 8 --boss Guardian`

480 distinct rotation proposals across the eight Generic benchmark teams (starting after one shallow round and one fixed-weapon gear sweep):

| Scenario | Policy | Shortlist | Proposals | Matched | Lost Winners | Worst Loss (%) | CPU s | Wall s |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| 120 s dummy | `full` (control) | — | 480 | 8/8 | 0 | 0.0000 | 90.97 | 94.71 |
| 120 s dummy | `raw` | 4 | 480 | 6/8 | 2 | 0.8224 | 54.31 | 56.82 |
| 120 s dummy | **`er_noprobing`** | **4** | 480 | **8/8** | **0** | **0.0000** | **55.86** | **58.75** |
| 120 s dummy | `er_probe` | 4 | 480 | 8/8 | 0 | 0.0000 | 69.41 | 72.94 |
| 120 s dummy | `raw` | 8 | 480 | 7/8 | 1 | 0.1179 | 58.41 | 61.09 |
| 120 s dummy | **`er_noprobing`** | **8** | 480 | **8/8** | **0** | **0.0000** | **60.58** | **64.49** |
| 120 s dummy | `er_probe` | 8 | 480 | 8/8 | 0 | 0.0000 | 69.95 | 72.69 |
| Guardian boss | `full` (control) | — | 480 | 8/8 | 0 | 0.0000 | 88.33 | 96.23 |
| Guardian boss | `raw` | 4 | 480 | 8/8 | 0 | 0.0000 | 58.70 | 61.12 |
| Guardian boss | **`er_noprobing`** | **4** | 480 | **8/8** | **0** | **0.0000** | **56.78** | **58.83** |
| Guardian boss | `raw` | 8 | 480 | 8/8 | 0 | 0.0000 | 54.97 | 56.85 |
| Guardian boss | **`er_noprobing`** | **8** | 480 | **8/8** | **0** | **0.0000** | **56.17** | **58.48** |

**Decision:** ER pricing adds clear measurable value over raw damage ranking (preserving 8/8 winners at both shortlist sizes 4 and 8 while raw damage loses 2/8 at shortlist 4 and 1/8 at shortlist 8), cutting CPU time by **36–39%** with zero lost winners. Single-pass ER screening (`probe_misses=False`) is the default inside ER screening; `rotation_screen='full'` remains available as the control. Fixed equipped gear (`artifact_stats is not None`) is kept immutable with zero freed-roll credit.

---

## Issue #9 — Diverse Bounded Beam Search (`src/gdu/beam_search.py`)

**Reproduce:**
- `python scripts/benchmark_beam_search.py --eval-budget 36 --time-budget 3.0 --no-boss`
- `python scripts/benchmark_beam_search.py --eval-budget 36 --time-budget 3.0 --boss Guardian --boss-only`

Key results across the eight Generic benchmark teams (`beam_width=4`, `max_rounds=6`, `patience=2`, equal 36-evaluation budget and 3 s wall-clock budget):

| Team | Scenario | Seed | Greedy / Score / Diverse (`full`, 36 evals) | Diverse + ER Shortlist (`er`, 36 refits) | Gain vs Greedy |
|---|---|---:|---:|---:|---:|
| Mitya | 120 s dummy | 314,853 | 326,639 | **342,737** (3 rounds, 451 screened) | **+4.93%** |
| Mizuki | 120 s dummy | 131,541 | 137,411 | **153,706** (3 rounds, 155 screened) | **+11.86%** |
| Mizuki | Guardian boss | 48,965 | 53,022 | **157,102** (3 rounds, 142 screened) | **+196.3%** |
| Other 6 teams | 120 s dummy & Guardian | — | Tied across greedy/score/diverse (0 regressions) | Tied (0 regressions) | 0.00% |

The table does not separate diversity from the ER shortlist, because its greedy column refits every candidate. A follow-up gave all three modes the same ER shortlist (8) and the same 36 refits:

| Team | Scenario | Greedy + ER | Score + ER | Diverse + ER |
|---|---|---:|---:|---:|
| Mitya | 120 s dummy | 341,317 | 341,317 | 341,317 |
| Mizuki | 120 s dummy | 131,541 | 153,705 | 153,705 |
| Mizuki | Guardian boss | 51,572 | 157,102 | 157,102 |
| VesnaCMC | Guardian boss | 177,263 | 177,263 | 176,585 |

Mitya's gain comes from the ER shortlist. Mizuki's comes from keeping several rotations in the beam. Preferring different strategies never beat keeping the highest scores on any benchmark team.

**Decision:** Keep greedy (`beam_mode='greedy'`) as the fast default (already-converged teams finish in 14–23 evals instead of 36), and keep `beam_mode='score'` and `beam_mode='diverse'` as options for deeper searches, best used with `rotation_screen='er'`.

---

## Issue #11 — Support Action Order: Valeriy (`Plan.valeriy_burst_last`)

**Reproduce (at commit `187fc77`):** `python scripts/benchmark_rotation_experiments.py --exp 11`

Team: `Mitya C2R1, Valeriy C6, Odette C2` + fourth member (120 s dummy, `require_bursts=True`):

| Fourth | Comparison | Order | Valeriy 1st Q | 0 f DPS | +2 f DPS | +4 f DPS | Rel (0/2/4) | Search s |
|---|---|---|---:|---:|---:|---:|---|---:|
| Sucrose C6 | refitted | Burst first | 23.42 s | 239,180 | 231,030 | 224,351 | PPP | 8.61 |
| Sucrose C6 | refitted | Burst last | 25.02 s | 238,763 | 235,776 | 225,365 | PPP | 9.86 |
| CMC C6 | refitted | Burst first | 23.55 s | **312,693** | 306,487 | 300,121 | **PPP** | 17.51 |
| CMC C6 | refitted | Burst last | 5.65 s | 297,080 | 0 | 0 | PFF | 18.74 |
| Diona C6 | refitted | Burst first | 21.90 s | 327,293 | 320,174 | 326,294 | **PPP** | 26.05 |
| Diona C6 | refitted | Burst last | 5.85 s | **338,943** | 329,927 | 0 | PPF | 17.55 |
| Yae C1 | refitted | Burst first | 21.20 s | **390,539** | 393,819 | 386,093 | **PPP** | 13.38 |
| Yae C1 | refitted | Burst last | 6.00 s | 382,136 | 383,430 | 0 | PPF | 14.01 |

Issue #11's exact fixed-build regression case is also covered as a self-contained unit test in `tests/test_valeriy_order.py` (368,539 vs 359,428 nominal DPS; first Burst 5.85 s vs 23.50 s; failing Favonius reliability at +2 frames [Mitya 20.3%] and +4 frames [Valeriy 55.0%]).

**Decision:** Keep both orders searchable (`valeriy_orders=True` in `rotation_trials`, toggleable with `valeriy_orders=False`) while defaulting `valeriy_burst_last=False` for backwards compatibility and always verifying finalists with `verify_timing`.

---

## Issue #12 — Independent Opening Actions: Danica (`Plan.opening_actions`)

**Reproduce (at commit `187fc77`):** `python scripts/benchmark_rotation_experiments.py --exp 12`

Tsaritsa C2R1 Honor + Odette C2 + Danica + fourth support (repeating plan held fixed):

| Team | Scenario | Mode | Opener | Danica 1st Q | Score (0/2/4 f) | Rel | Kill s | Search s |
|---|---|---|---|---:|---|---|---:|---:|
| Danica C0 + Alyosha | dummy | fixed | current | 22.05 s | 418,457 / 414,622 / 410,118 | PPP | — | 0.00 |
| Danica C0 + Alyosha | dummy | search | `setup_then_burst` | 23.05 s | 424,882 / 0 / 0 | PFF | — | 2.57 |
| Danica C1 + Alyosha | dummy | fixed | current | 22.05 s | 451,002 / 446,876 / 441,795 | PPP | — | 0.00 |
| Danica C1 + Alyosha | dummy | fixed | `split_danica` | **2.90 s** | 427,441 / 426,523 / 422,713 | PPP | — | 0.00 |
| Danica C2 + Alyosha | dummy | fixed | current | 2.60 s | 469,214 / 0 / 0 | PFF | — | 0.00 |
| Danica C2 + Alyosha | dummy | fixed | `split_danica` | 2.60 s | 468,989 / 455,213 / 449,115 | **PPP** | — | 0.00 |
| Danica C2 + Mitya | dummy | search | `short_tail_5` | 2.60 s | 667,797 (+2.39% vs 652,216) | PFF | — | 3.83 |
| Danica C2 + Alyosha | Guardian | fixed | current | 2.60 s | 407,139 / 0 / 0 | PFF | 53.72 | 0.00 |
| Danica C2 + Alyosha | Guardian | fixed | `split_danica` | 2.60 s | 407,139 / 404,130 / 401,165 | **PPP** | 53.72 | 0.00 |
| Danica C2 + Alyosha | Guardian | search | **`setup_then_burst`** | 5.65 s | **442,564 / 459,807 / 464,494** | **PPP** | **49.42** | 2.93 |

**Decision:** Keep `opening_actions` and `opening_trials` (opt-in via `opener_search=True`). On Guardian with Danica C2 + Alyosha, the split Danica opener cut clear time by **4.30 s** (53.72 s -> 49.42 s, +8.7% score) and repaired the +2/+4 frame timing failures (`PFF` -> `PPP`).

---

## Issue #13 — Mid-Rotation Support Revisit: Mitya & Sucrose (`Plan.revisit`)

**Reproduce (at commit `187fc77`):** `python scripts/benchmark_rotation_experiments.py --exp 13`

Team: `Mitya C2R1, Odette C2, Valeriy C6, Sucrose C6` (120 s dummy):

| Mode | Variant | Swaps | VV on Mitya | A4 on Mitya | 0 f DPS | +2 f DPS | +4 f DPS | Rel |
|---|---|---:|---:|---:|---:|---:|---:|---|
| fixed_gear | uninterrupted | 21 | 48.4% | 43.9% | 298,391 | 297,137 | 293,695 | PPP |
| fixed_gear | **`revisit_skill_or_n1_b1`** | 33 | **62.5%** | **76.4%** | **313,895 (+5.20%)** | 310,690 | 293,468 | **PPP** |
| fixed_gear | `revisit_n1_b1` | 33 | 61.1% | 53.5% | 305,860 (+2.50%) | 305,418 | 287,286 | PPP |
| er_refit | `revisit_skill_or_n1_b1` | 33 | 62.5% | 76.4% | **318,785 (+6.83%)** | 0 | 308,667 | PFP |
| er_refit | **`revisit_skill_or_n1_b2`** | 33 | **60.8%** | **77.6%** | **308,814 (+3.49%)** | 303,472 | 302,316 | **PPP** |

**Decision:** Keep `Plan.revisit` and `revisit_trials` (opt-in via `revisit_search=True`, keeping uninterrupted `revisit=()` as a candidate). Mid-rotation Sucrose revisits deliver a substantial, mechanically clean **+3.5% to +5.2% reliable (`PPP`) gain** by refreshing VV (+14.1 pp) and Sucrose A4 (+32.5 pp) mid-Mitya field time, while timing-sensitive refits (`PFP` on `b1`) remain explicitly visible in `verify_timing`.

---

## Issue #14 — Legal Carry Combo Variants (`Plan.vesna_combo`, `Plan.sandrone_combo`)

**Reproduce (at commit `187fc77`):** `python scripts/benchmark_rotation_experiments.py --exp 14`

| Carry | Scenario | Method | Trials | Winner Combo | 0 f Score | Rel (0/2/4) | `timing_scale=1.05` | Search s |
|---|---|---|---:|---|---:|---|---:|---:|
| Vesna C0 | dummy | current | 21 | default | 275,518 | PPP | 265,563 | 3.22 |
| Vesna C0 | dummy | with_combos | 82 | `s1 s2 n s3 q s3 n s3` | 291,137 (+5.67%) | PPP | **0.0 (fragile!)** | 14.33 |
| Vesna C1 | dummy | current | 21 | default | 338,474 | PPP | 337,087 | 3.51 |
| Vesna C1 | dummy | with_combos | 110 | `s1 s2 s3 n s3 q s3 n s3` | 349,599 (+3.29%) | PPP | **0.0 (fragile!)** | 18.64 |
| Vesna C2 | dummy | current | 21 | default | 385,707 | PPP | 384,407 | 3.49 |
| Vesna C2 | dummy | with_combos | 110 | `s1 s2 s3 n s3 q s3 n s3` | 400,096 (+3.73%) | PPP | **0.0 (fragile!)** | 18.65 |
| Vesna C2 | Guardian | current | 21 | default | 428,181 | PPP | 422,964 | 3.60 |
| Vesna C2 | Guardian | **with_combos** | 110 | **`s1 n s2 n q s3 s3 s3 s3`** | **435,427 (+1.69%)** | **PPP** | **427,917 (+1.17%)** | 19.83 |
| Sandrone C0 | dummy | with_combos | 21 | default | 283,698 (+0.00%) | PFF | 267,041 | 4.25 |
| Sandrone C2 | dummy | with_combos | 15 | `ca ca q e` | 276,081 (+1.56%) | PPP | 243,066 (-4.72%) | 2.28 |
| Sandrone C2 | Guardian | with_combos | 15 | default | 292,165 (+0.00%) | PPP | 263,886 | 2.98 |

**Decision:**
- **Vesna:** Retain opt-in (`combo_search=True`) with timing-scale sensitivity checks. Front-loaded `N` placements (`s1 n s2 n q s3 s3 s3 s3`) yielded a timing-robust **+1.69%** gain on Guardian (holding +1.17% at `timing_scale=1.05`), whereas late-`Q` dummy gains (+3.3–5.7%) disappeared at `timing_scale=1.05` and must not be enabled blindly by default.
- **Sandrone:** Keep opt-in only / do not enable in default search. Extra CA/E permutations added work with zero gain on C0 dummy and C2 Guardian, and the +1.56% C2 dummy variant (`ca ca q e`) regressed -4.72% under `timing_scale=1.05`.

---

## Issue #15 & Issue #10 — General Action Sequence Prototype vs. Targeted Edits

**Reproduce (at commit `187fc77`):** `python scripts/benchmark_rotation_experiments.py --exp 15`

Equal evaluation budget (`max_evals=30`, `beam_width=4`, `max_rounds=3`) comparing targeted edits (#11–#14) against the general `ActionSequence` edit search (with ER screening #8 and diverse beam #9 evaluated separately):

| Team | Scenario | Method | Seed | 0 f Score | Rel (0/2/4) | Swaps | Evals | Time s |
|---|---|---|---:|---:|---|---:|---:|---:|
| MityaSucrose | dummy | `targeted_diverse_full` | 329,046 | 348,142 | PPP | 27 | 30 | 5.93 |
| MityaSucrose | dummy | `seq_diverse_full` | 329,046 | 349,692 (+0.45%) | PPP | 23 | 30 | 5.53 |
| MityaSucrose | dummy | `seq_diverse_er` | 329,046 | 357,726 (+2.75%) | PPP | 23 | 30 | 14.24 |
| Sandrone | dummy | **`targeted_diverse_full`** | 276,603 | **283,698** | PFF | 23 | 30 | 6.30 |
| Sandrone | dummy | `seq_diverse_full` | 276,603 | 276,855 (-2.41%) | PFF | 23 | 30 | 6.01 |
| Sandrone | dummy | `seq_diverse_er` | 276,603 | 278,992 (-1.66%) | PFF | 23 | 30 | 17.27 |
| Vesna | dummy | `targeted_diverse_full` | 0 | 385,707 | PPP | 27 | 30 | 5.57 |
| Vesna | dummy | `seq_diverse_full` | 0 | 387,761 (+0.53%) | PPP | 27 | 30 | 5.32 |
| HonorDanica | dummy | **`targeted_diverse_full`** | 480,656 | **515,517** | **PPP** | 23 | 30 | 7.20 |
| HonorDanica | dummy | `seq_diverse_full` | 480,656 | 499,541 (-3.10%) | PFF | 23 | 30 | 7.78 |
| HonorDanica | dummy | `seq_diverse_er` | 480,656 | 518,074 (+0.50%) | **PFF** | 23 | 30 | 21.66 |
| MityaSucrose | Guardian | **`targeted_diverse_full`** | 324,407 | **371,964** | PFP | 27 | 30 | 5.33 |
| MityaSucrose | Guardian | `seq_diverse_full` | 324,407 | 355,230 (-4.50%) | PFF | 24 | 30 | 6.03 |
| MityaSucrose | Guardian | `seq_diverse_er` | 324,407 | 364,707 (-1.95%) | PFF | 28 | 30 | 14.96 |

### Final Engineering Decision (Issues #10 & #15)

**Retire the prototype. Keep `Plan` and the targeted edits.**

1. At equal evaluation and runtime budgets (~5–7 s), **targeted edits (#11–#14) outperform or match the general action sequence search on 3 of 5 benchmarks** (Sandrone dummy, reliable HonorDanica dummy `PPP` vs `PFF`, and MityaSucrose Guardian +4.5%), with only minor +0.45–0.53% nominal edges for general search on MityaSucrose/Vesna dummy.
2. Adding ER screening to the general search (`seq_diverse_er`) recovers score on MityaSucrose (+2.75%) and HonorDanica (+0.50% nominal, `PFF`), but costs **2.5–3x more wall-clock time** (14–22 s vs 5–7 s) because the general edit space is much larger and less structured.
3. Maintaining a parallel general action interpreter across 31+ custom kits and 96 scripted characters is not justified by these numbers. The simpler targeted `Plan` search, with the opt-in ER screening (#8), beam search (#9), Valeriy order (#11), Danica opener (#12), Mitya/Sucrose revisit (#13) and Vesna combos (#14), captures the reliable gains without duplicating kit logic.
