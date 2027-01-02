# Guide for coding agents (Claude Code, Codex, Gemini CLI and others)

This repository is a hit-by-hit Genshin Impact combat simulator, team/artifact optimizer, and pull planner, designed to be driven directly through Python, the `gdu` CLI, `scripts/`, and local `studies/` by coding agents.

- **Stellar carries:** Sandrone, Vesna, Tsaritsa (on-field Honor or off-field), Mitya (on-field Overload or off-field), and Mizuki (on-field Stellar Swirl driver, `kits/mizuki.py`). Danica is support-only.
- **General roster (`src/gdu/kits/`):** Stellar supports (Odette, Yae, Vodyanitsa/"Vody", Cryo Traveler/"CMC", Alyosha, Valeriy, Qiqi, Diona, Faruzan, Beidou, Sucrose), classic staples (Bennett, Xiangling, Furina, Mavuika, Ayaka, Escoffier, Cyno, Wriothesley), and 7.4 beta Liyue Enlightenment kits (Pingmo, Zhongli, Hu Tao, Xiao, Ganyu, Keqing, Yanfei, Chongyun, Yelan, Shenhe, Xianyun, Qingping) with Empyrean Sojourn (`ES`) and beta polearms (`pingmo_sig`, `zhongli_sig`).
- **Everyone else:** 96 more characters are data, not code: a `"script"` block in `data/unified/characters/<name>.json`, played by `kits/scripted.py`. They work in every tool that takes a team.
- **Specialized non-Stellar teams (`src/gdu/teams/`):** Flins Lunar-Charged, Nefer Lunar-Bloom, Zibai Lunar-Crystallize, Mavuika Melt, Skirk Freeze, and Neuvillette (`gdu.teams.TEAMS`, `simulate`, `optimize`, `build_from_good`, `stygian.dire_estimates`).

Read `README.md` for user-facing overview and model details. This file is the operational guide for working in the repo.

## First steps in a new checkout

```bash
pip install -r requirements.txt
pip install -e . --no-deps
python -m pytest -n 8 -m "not slow" -q   # fast unit tests (~10–15 s)
python -m pytest -n 8 -q                 # full suite including slow optimization tests
```

- **Tests:** should all pass. A few are skipped when locally generated `results/` or `data/account/library.json` are absent. Run `python tools/split_statements.py --check src/gdu tests` before committing.
- **CLI (`src/gdu/cli.py`):**
  - `gdu import <export.json> [--keep-existing] [--no-equipped] [--json]`
  - `gdu check <Char1,Char2,Char3,Char4> [--mode account|generic|equipped] [--fight stygian|full120|full60] [--standard] [--timing] [--bench] [--boss KEY] [--all-bosses] [--json]`
  - `gdu fit <export.json> <Team1> [Team2 ...] [--reserve ...] [--lock Char=Weapon] [--full] [--out FILE]`
  - `gdu upgrades <Team1> [Team2 ...] [--export PATH] [--elixirs N] [--talents] [--top K] [--json]`
  - `gdu split <Team1=Boss1> [Team2=Boss2 ...] [--export PATH] [--fit] [--lock Char=Weapon] [--json]`
  - `gdu audit [--team Char1,Char2,...] [--beta] [--assumed] [--level LEVEL] [--all] [--json]`
  - `gdu bench [--target dummy|clears] [--smoke] [--clean] [--slice ...] [--carry ...] [--archetype ...] [--boss ...] [--diff BASELINE.json] [--out DIR] [--workers N] [--json]`
  - `gdu best ...` (`scripts/best_team_by_gold.py`), `gdu team ...` (`scripts/team_check.py`), `gdu test [--all]`

**The user's account.** Ask for their Genshin Optimizer export (GOOD format, `.json`) and import it with `gdu import export.json` or in Python via `gdu.owned.import_good('export.json')`.

- **Where it's stored:** `data/account/account.json`, `data/account/owned_weapons.json`, and `data/account/equipped_good.json` (plus optional `calibration.json`, `library.json`, `my_builds.json`, `generic_ladder.json`). `gdu.owned`, `gdu.calibration`, and `gdu.equipped` also fall back to legacy `app/data/` copies if present on disk.
- **Never commit personal account files:** `data/account/*` is git-ignored except `data/account/*.sample.json`.
- **What-if account runs:**
  - In-process: `with gdu.owned.override(characters={'Tsaritsa': (2, True)}, weapons={'Whitelake Frostfeather': 1}): ...` (merges by default, auto-populates weapon copies, and restores/invalidates caches cleanly on exit).
  - Across worker processes: point `GDU_ACCOUNT_FILE` and `GDU_WEAPONS_FILE` to alternate JSON files instead of editing `data/account/account.json`; worker processes inherit those env vars.

## Layout

| Path | What |
| --- | --- |
| `src/gdu/__init__.py` | Top-level package re-exporting core modules (`owned`, `rotation`, `optimizer`, `planner`, `diagnostics`, `equipped_score`, `translation`, `inventory`, `artifact_gap`, `upgrades`, `splits`, `robustness`, `stygian`, `teams`, `calibration`, `benchmarks`) |
| `src/gdu/rotation.py` | 120 s event-queue simulator (`Simulator`, `Timeline`, `Scenario`, `Plan`, `Member`, `BASELINE`, `WHEN_AVAILABLE`, `default_plan`, `standard_plan`, `burst_when_ready`, `simulate`). Kits are attached via `gdu.kits.bind_kits` (no manual 31-class inheritance list) |
| `src/gdu/evaluate.py`, `damage.py`, `reactions.py`, `energy.py`, `favonius.py` | Stat evaluation (`Gear`, `TeamEval`, `base_stats`), damage math, Stellar reactions, Energy ledger, and Favonius CRIT-rate proc reliability |
| `src/gdu/optimizer.py` | Bounded theorycrafted gear & rotation search (`FightContext`, `screen`, `refine`, `search_gear`, `fit_er`, `energy_requirements`), particle-catch timing (`catch_wait`, `energy_search`), and coordinated set transfers (`set_handoffs`) |
| `src/gdu/planner.py`, `diagnostics.py`, `equipped_score.py` | High-level facade: saved build lookup/rescoring, gold costs, team rules, boss clear tables, rotation/buff/energy diagnostics (`rotation_diagnostics`), and GOOD equipped-loadout scoring (`score`, `score_engine_build`, `artifact_gap_rows`) |
| `src/gdu/weapons.py`, `artifacts.py`, `constants.py`, `data.py` | Weapon/artifact passives, refinement scaling, data loaders, and `write_json_atomic` |
| `src/gdu/kits/` | One module per character's actions plus `registry.py` (`register_kit`, `KIT_BY_NAME`, `bind_kits`, `init_kits`, `turn_method`, `base_ranks`) |
| `src/gdu/owned.py`, `account.py`, `equipped.py` | Account roster/weapons/refinement-aware copy counts (`import_good`, `override`, `search_cache`, `copies_from_good`), gold costs & team rules, GOOD loadout parsing |
| `src/gdu/passives.py`, `five_star_passives.py` | Weapon and set passives written as data `rules` (the `passives.py` docstring lists every key), and the few five-star passives no rule can describe. Add new passives as data, not code |
| `src/gdu/kits/scripted.py`, `kit_buffs.py` | Plays and buffs of data-driven characters. Their docstrings list every key. A repeating effect that can be recast before it ends needs `"renew": true`, or copies overlap |
| `src/gdu/mixed_reactions.py` | Several elements on one enemy, Dendro and Lunar reactions, Moonsign. Used only for teams that need it (`needs_mixed_aura`); Stellar teams keep the simple aura, without Electro-Charged damage |
| `src/gdu/replay.py` | Exact shortcuts that keep gear searches fast: `with_er` redoes only the Energy when ER changes, `FightMemory` reuses hit buffs. `tests/test_replay.py` compares both with full simulations |
| `src/gdu/translation.py`, `artifact_dp.py` | **Preferred real-artifact fitter:** freeze paid theory targets (`freeze_theory`), check stock (`ArtifactInventory`), and allocate distinct GOOD pieces across one or more simultaneous teams (`translate_artifacts`, `replay_artifacts`, `optimise_from_theory(..., fixed_weapons=...)`) |
| `src/gdu/inventory.py`, `artifact_gap.py`, `upgrades.py` | Single-team joint real-artifact search (`optimise_joint` / `optimise`, `rotation_only`), real vs. theory-optimal artifact gap (`artifact_gap.compare`), and upgrade advisor (`project_piece`, `rank_leveling_candidates`, `rank_talent_upgrades`, `rank_elixir_crafts`, `optimal_level_policy`) |
| `src/gdu/splits.py` | Disjoint multi-team Stygian Dire split evaluator & fitter (`TeamSpec`, `parse_team_spec`, `evaluate_split`) combining Stellar (`gdu.rotation`) and specialized (`gdu.teams`) teams with zero shared characters, pieces, or over-allocated weapons |
| `src/gdu/robustness.py` | Swap-latency verification (`verify_timing(ctx, gear, delays=(0, 2, 4))`), flagging missed Bursts and unreliable Favonius windows |
| `src/gdu/stygian.py`, `stygian_74.py`, `bosses.py`, `moongecko.py`, `wolf.py` | Stygian Dire boss models (`stygian.BOSSES`: Devourer, Derivative, Chizhang, Ancient Tree, Shellspinner, Guardian, Glacial Wolf, Wavebinder, Pioneer, Lion, Domovoy, plus Moongecko and `DOMOVOY_75`). Engine-agnostic adapters in `stygian_74.py` are shared with `gdu.teams` |
| `src/gdu/stygian_older.py` | The 22 other Stygian bosses from 5.7 to 7.2 as phases in `data/unified/mechanics/stygian_bosses.json` (the docstring lists every key). Add new bosses there when phases can describe them |
| `src/gdu/teams/` | Unified specialized simulators for Flins, Nefer, Zibai, Mavuika, Skirk, and Neuvillette (`simulate`, `optimize`, `optimize_good`, `build_from_good`, `stygian.dire_estimates`) |
| `src/gdu/lunar.py`, `mavuika.py`, `hydro.py` | Legacy standalone simulators kept for older research scripts and 7.2 calibration |
| `src/gdu/audit.py` | Data provenance auditor & normalizer (`CONFIDENCE_LEVELS`, `audit_data`, `normalize_provenance_data`) backing `gdu audit` and `test_data_integrity.py` |
| `src/gdu/calibration.py` | Community benchmarks and personal real-play overhead (`data/account/calibration.json`, 1.0× default) |
| `src/gdu/benchmarks.py` | Offline-first `stygian.moe` DPS Dummy & Dire Clears benchmark runner, regression differ (`diff_results`, `diff_clears`), and display-only reference lookup (`lookup_team`), backed by `data/benchmarks/` |
| `data/benchmarks/` | Pinned public DPS benchmark snapshots (`stygian_moe_dummy.jsonl`, `stygian_moe_clears.jsonl`, plus `.meta.json`) used by `gdu bench` and `gdu check --bench` (never fed into optimizer math) |
| `data/unified/` | Kit, weapon (`weapons.json`, `five_stars.json`, `four_stars.json`, `low_stars.json`), artifact, and mechanics JSONs, each carrying `source`, `combo_source` (on-field characters: the guide their combo was checked against), canonical `confidence` (`verified_live`, `beta_datamine`, `community`, `inferred`, `assumed`, `reference`), and optional `confidence_note` |
| `data/account/` | Personal git-ignored account files (`*.sample.json` are tracked) |
| `scripts/` | Reusable CLI tools (`fit_artifacts.py`, `best_team_by_gold.py`, `build_library.py`, `carry_ladder.py`, `generic_ladder.py`, `rescore_data_change.py`, `rank_carry_weapons.py`, benchmarks). See `scripts/README.md` |
| `tests/` | Unit and integration suite. `conftest.py` pins a synthetic account so tests never depend on local imports |
| `studies/` & `results/` | Local git-ignored account studies and their outputs (`results/unified/<study>/`) |

## Core workflows & engine rules

- **Standard rotation vs. tuned rotation:** Use `rotation.standard_plan(members)` (default turn order and combos, Bursts cast when ready via `burst_when_ready`) when comparing gear, teams, or pulls on a fair playable rotation. `optimizer.standard_rotation(members, scenario, gear)` is the same plan, plus Danica swapping back early in the first rotation when that scores higher. Use `optimizer.refine` when searching optimal rotations.
- **Fitting real GOOD artifacts (one or more teams):** Prefer `gdu fit` (`scripts/fit_artifacts.py`) or `gdu.translation.optimise_from_theory`: theory gear picks legal weapons and stocked sets on a fixed rotation, then `translate_artifacts` assigns distinct GOOD pieces across all teams together (favoring the weakest team), competing against currently worn weapons/sets. Use `--reserve Char1,Char2` to keep another team's gear off limits, `--lock Char=Weapon` (`fixed_weapons={...}`) to pin specific weapons, or `--full` (`inventory.optimise_joint`) for a slower single-team joint search.
  - GOOD exports sometimes omit artifact `id`; synthesize unique string IDs (`artifact_{i}`) before passing an export to `ArtifactInventory` if absent.
- **Burst funding & Favonius reliability:**
  - `refine` enforces planned Bursts by default (`require_bursts=True`); explicit dummy scenarios follow `Scenario.require_bursts`. Boss searches, `inventory`, and `translation` always enforce planned Bursts and `Scenario.min_fav_probability` (default `0.90` per Favonius-dependent Burst window).
  - Verify finalists with `ev.counted_misses()`, `ev.favonius_windows()`, and `gdu.robustness.verify_timing(ctx, gear)` (or `gdu check ... --timing`).
- **Account mode & caching:** Use `replace(BASELINE, account=True, free_beams=True)` (plus `boss='<key>'` for boss optimization). Account searches use the highest imported refinement of each weapon and only allow copies at that refinement to be equipped simultaneously.

## Two modes: Generic and Account

Every result is in one of two modes. Reports and scripts say which.

| | **Generic** (a hypothetical account) | **Account** (your GOOD import) |
| --- | --- | --- |
| Used for | 8-gold targets, rankings, "how good is this team in general" | your pull plan, your teams, real artifacts |
| Characters | nothing owned; free four-stars at fixed constellations (Valeriy C6 beside Mitya C2+, Alyosha C6 beside Odette C2+, otherwise C2) | your characters and constellations; new pulls cost gold |
| Talents | level 10 | your talent levels; newly pulled characters at 10 (`owned_talents=True`) |
| Weapons | every four-star at R5, weapon-banner-only four-stars at R1, standard five-stars at R1 | only weapons you own, at your refinement and copy count |
| Signatures | bought with the character (1 gold) | owned, or bought as part of the plan (1 gold) |
| Code | `Scenario.account = False` | `Scenario.account = True` (`gdu.owned`, `gdu.weapons.account_weapons`) |

Without an import, Account mode falls back to Generic weapons so a fresh checkout still runs.

## Conventions

- **Data, not code, for anything account-specific.** Owned characters and weapons come only from `gdu.owned`. Never hard-code one player's account in `src/`.
- **Label every assumption.** Any number no source publishes (timings, boss behaviour, scaling guesses) gets a comment or a `confidence` label saying it is assumed. Never invent data. When a kit changes, edit `data/unified/`, run the tests, then re-score saved builds (`scripts/rescore_data_change.py`).
- **Don't overwrite earlier results.** Write a new results folder, keep backups of files you change (`*.bak*`, git-ignored), and state in the report what changed.
- **Gold:** a new limited five-star costs 1 gold, and each constellation or signature weapon costs 1 more (`C2R1` = C2 + signature).
- **Default plan rules (`gdu.account`):** every team has a healer or shielder; limited characters are capped at C2; simultaneous teams share no characters and no single-copy weapons (`weapon_copies_available`).
- **Weapons:** refinement scaling uses `SCALING_KEYS` and `REFINEMENT_R1` in `weapons.py`.
- **Calibration:** real clear time ≈ model kill time × `calibration.overhead(team_type)`, from `data/account/calibration.json` (1.0× without one). Public calibration data stays in `calibration.py`.
- **Search speed:** a gear search first takes a quick look at every weapon and set, then fits only the best `optimizer.QUICK_KEEP`, so longer lists stay cheap. Kits must ask `self.can_afford(name)` instead of reading `self.energy`, or replayed fights can be wrong.
- **Searches** use 8 worker processes at below-normal priority (`gdu.unified_pipeline.lower_priority`). Don't kill other Python processes on the machine.

## Code style

- **Readable over compact.** One statement per line, spaces around top-level `=`, and a docstring on every module and script saying what it does, what it reads, and where it writes.
- **Layout-only fixes:** `python tools/split_statements.py <paths>` splits `a; b` and `if x: y` lines without altering AST. Run `python tools/split_statements.py --check src/gdu tests` before committing.
- **Proving a refactor changed nothing:** compare `ast.dump` and score a sample of saved builds before and after.

## Two kinds of gear

- **Theorycrafted Gear** (default): KQM-style substat budget (`gdu.artifacts.budget('high')`) and searched weapons, sets, and main stats. Use for comparing teams and pulls.
- **Real / Equipped Gear:** exact stats from a GOOD snapshot (`Gear.artifact_stats`, via `gdu.equipped`, `gdu.translation`, or `gdu.inventory`). Use for "what does my actual account do".

## Practical notes

- **Windows consoles** can fail to print `→` and other non-ASCII characters (cp1252). Use ASCII in `print`, or set `PYTHONIOENCODING=utf-8`.
- **Process pools** cannot be started from code piped into `python -` on Windows. Put multiprocessing code in a `.py` file with an `if __name__ == '__main__':` guard.
- **Tests:** run via `python -m pytest -n 8` (fast loop: `-m "not slow"`) so `pythonpath` from `pyproject.toml` applies. Tests must not share written files: use `tmp_path`.
- **Comparing teams:** use the same scenario (`BASELINE` vs `replace(BASELINE, account=True, free_beams=True)`) and the same 120 s fight. Community calcs usually loop one rotation with no opening, which reads 5–10% higher.
