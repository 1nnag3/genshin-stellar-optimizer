# Scripts

General tools for the engine, run from the project folder (`python scripts/<name>.py`). Each script's docstring says what it does, what it reads, where it writes, and how to run it. Searches use 8 worker processes at below-normal priority.

Studies of one particular account or pull plan don't belong here. Keep them in `studies/` next to this folder: it's git-ignored, and scripts there can import these tools.

## Searches (Generic mode unless a script says otherwise)

| Script | What it does |
| --- | --- |
| `carry_ladder.py` | Best team per carry at each gold level from scratch (Generic mode). Also the search library the other scripts import: `grid`, `refine_job`, `ils`, `quick`, `allocations` |
| `carry_ladder_hi.py`, `carry_ladder_table.py` | Higher gold levels for the ladder, and its summary table |
| `best_team_by_gold.py` | Best protected team per carry (Sandrone, Vesna, on-field Tsaritsa) at a gold budget, from scratch. Options: `--gold 6`, `--carries Tsaritsa`, `--ban Odette`, `--tsaritsa-c6`, `--minutes`, `--patience` (early stop). Also runnable via `gdu best` |
| `generic_ladder.py` | Best team per carry (Sandrone, Vesna, on-field Tsaritsa and Mitya) at every gold level 1-12, by running `best_team_by_gold.py` per level. Writes `data/account/generic_ladder.json` (git-ignored). `--gold 9-12`, `--minutes`, `--collect` |
| `build_library.py` | Collects and re-scores saved builds under `results/unified/` into `data/account/library.json` for fast team lookups in `gdu.planner` |
| `mizuki_ssw.py` | Mizuki Stellar Swirl teams: best team per gold level in Generic (`--mode generic --gold 0-8`) or Account mode (`--mode account --gold 0-4`). Writes `results/unified/mizuki_ssw/<mode>.json` |
| `fit_artifacts.py` | Best real artifacts and owned weapons for one or more teams from a GOOD export (Account mode), on `standard_plan`: a theory build picks weapons and sets, then real pieces are fitted to all teams together, favoring the weakest. `--reserve Flins,Ineffa` keeps those characters' gear off limits, `--lock Tsaritsa="Jade Vista"` pins a weapon, `--full` runs the joint search on one team instead. Also runnable via `gdu fit` |
| `team_fixed.py`, `team_check.py` | Score and refine fixed lists of teams (e.g. a community tier list) |
| `search_pruning.py` | Shared pruning helpers: keep near-leaders, build gold levels from upgrades, `Plateau` early stop |

## Data changes and checks

| Script | What it does |
| --- | --- |
| `benchmark_shellspinner.py` | Replays three fixed Generic builds. Pass `--before path/to/old_stygian.py` to compare a trusted local copy of the earlier boss model |
| `benchmark_timing.py` | Times nominal and delayed swaps on four fixed Generic fights and reports missed Bursts and Favonius reliability |
| `benchmark_search_moves.py` | Compares eight Generic teams with fixed weapons before and after particle timing changes and artifact set exchanges. Use `--deep --rounds 6 --sweeps 6` for the larger search |
| `benchmark_er_screening.py` | Compares full refitting, raw damage shortlisting, and ER-priced shortlisting (#8) on eight Generic teams (120 s zero-Energy dummy and Guardian boss) |
| `benchmark_beam_search.py` | Compares greedy, top-score beam, diverse beam, and ER-shortlisted diverse beam search (#9) at equal evaluation and wall-clock budgets across eight Generic teams and bosses |
| `benchmark_rotation_experiments.py` | Runs repeatable benchmarks for Valeriy support action order (#11), Danica independent openers (#12), Mitya-Sucrose mid-rotation revisits (#13), Vesna/Sandrone carry combos (#14), and general action sequence search vs targeted edits (#15) |
| `benchmark_set_handoffs.py` | Tests coordinated artifact transfers on synthetic Account teams. Optionally pass `--good path/to/export.json` to use only the artifact inventory from an export |
| `rank_carry_weapons.py` | Ranks each carry's non-signature weapons, artifact sets and main stats on the Generic ladder's builds and writes `data/unified/mechanics/carry_start_gear.json`, the starting gear the team search screen gives the carry. Rerun after weapon or kit changes |
| `rescore_data_change.py` | After a kit-data change, re-scores only the saved builds it can affect (before/after on the same gear) instead of re-searching. `--retune-honor` also re-tunes on-field Honor timing; re-running `apply` starts from the pre-apply backups, so nothing is applied twice |
| `extract_unified_kits.py` | Build `data/unified/` from source kit tables |
| `verify_unified_outputs.py` | Consistency checks on the unified engine and its outputs |
| `benchmark_c0_sandrone.py` | Compare Generic C0 Sandrone starting scores and runtime across revisions. Add `--refine` to include gear and rotation refinement |
| `replicate_gs_sandrone.py` | Reproduces a community calculation sheet (The Genshin Scientist's C0 Sandrone) as a cross-check |

## The original ranking pipeline

| Script | What it does |
| --- | --- |
| `run_unified.py` | Rank every legal 8-gold Sandrone and Vesna team (stages `a`, `b`, `deep`, `energy`, `scenarios`, `report`) |
| `build_unified_workbook.mjs` | Turn unified rankings into an Excel workbook |
