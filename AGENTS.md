# Guide for coding agents (Claude Code, Codex, Gemini CLI and others)

This repository is a hit-by-hit simulator, team optimizer and pull planner for Genshin Impact Stellar-reaction teams, with a Streamlit app.
- **Carries:** Sandrone, Vesna, Tsaritsa, Mitya, and Mizuki (on-field Stellar Swirl driver, `kits/mizuki.py`). Danica is a support only (her on-field carry was removed).
- **Supports:** Odette, Yae, Vodyanitsa ("Vody"), Cryo Traveler ("CMC") and others.

Read `README.md` for the user-facing overview. This file is how to work on it.

## First steps in a new checkout

```bash
pip install -r requirements.txt
```

```bash
python -m pytest -n 8 -q
```

```bash
python -m streamlit run app/Home.py
```

- **The tests** should all pass. A few are skipped because they need locally generated `results/`.
- **The app** opens on localhost.

**The user's account.** Ask the user for their Genshin Optimizer export (GOOD format, `.json`). Import it in the app (**My Account → Import from Genshin Optimizer**), or in code:

```python
import json, sys; sys.path[:0] = ['src']
from gdu.data import write_json_atomic
from gdu.owned import ACCOUNT, WEAPONS, from_good, weapon_file
snapshot = json.load(open('export.json', encoding='utf-8-sig'))
chars, _, missing = from_good(snapshot)
write_json_atomic(ACCOUNT, chars, indent=1)
write_json_atomic(WEAPONS, weapon_file(snapshot), indent=1)
```

- **Where it's stored:** `app/data/account.json` and `app/data/owned_weapons.json`.
- **Never commit them:** they are git-ignored on purpose. Until they exist, the shipped `*.sample.json` files are used.

## Layout

| Path | What |
| --- | --- |
| `src/gdu/` | The engine. `rotation.py` runs the 120 s event-queue simulation, `evaluate.py`/`damage.py` compute stats and damage, `optimizer.py` searches gear and rotations, `reactions.py` handles the Stellar reactions, `weapons.py`/`artifacts.py` the passives, `account.py` gold costs and team rules, `owned.py` the account data, and `calibration.py` the calibration to real play and community calcs |
| `src/gdu/kits/` | One module per character's actions |
| `src/gdu/stygian.py`, `bosses.py`, `moongecko.py`, `wolf.py` | Boss models on top of the hit list |
| `src/gdu/lunar.py`, `mavuika.py`, `hydro.py` | Separate simulators for Flins, Mavuika and Neuvillette teams |
| `src/gdo/` | The original Sandrone-only engine, kept only for cross-checks |
| `data/unified/` | Kit, weapon, artifact and mechanics data. Every value carries `source` and `confidence` labels |
| `app/` | The Streamlit app. `app/engine.py` is the layer the pages call; `app/equipped_calc.py` scores real equipped gear |
| `src/gdu/owned.py`, `src/gdu/equipped.py`, `src/gdu/inventory.py`, `src/gdu/artifact_gap.py` | The account, from a GOOD export: owned characters and weapons (planning), the equipped weapons and artifacts (Equipped Gear), the team-wide optimizer over your real artifacts, and each character's real artifacts against the theorycrafted optimum |
| `tools/` | Maintenance tools, e.g. `split_statements.py` (the readability pass below) |
| `scripts/` | General tools: searches, data re-scoring and checks. Each docstring says what it reads and writes; `scripts/README.md` indexes them |
| `tests/` | Tests for the engine and app; `tests/legacy/` covers the original engine. `conftest.py` pins a made-up example account so the tests never depend on an imported one |
| `studies/` (not in the repository) | Your own studies of your account or pull plan, kept locally next to `scripts/` (git-ignored) |
| `results/` | Study outputs (git-ignored). Each study writes to `results/unified/<study>/` with a `report.md` |

## Two modes: Generic and Account

Every result is in one of two modes. Reports and scripts say which.

| | **Generic** (a hypothetical account) | **Account** (your GOOD import) |
| --- | --- | --- |
| Used for | 8-gold targets, rankings, "how good is this team in general" | your pull plan, your teams, Equipped Gear |
| Characters | nothing owned; free four-stars at fixed constellations (Valeriy C6 beside Mitya C2+, Alyosha C6 beside Odette C2+, otherwise C2) | your characters and constellations; new pulls cost gold |
| Talents | level 10 | your talent levels; characters you'd newly pull at 10 |
| Weapons | every four-star at R5, weapon-banner-only four-stars at R1, standard five-stars at R1 | only weapons you own, at your refinement and copy count |
| Signatures | bought with the character (1 gold) | owned, or bought as part of the plan (1 gold) |
| Code | `Scenario.account = False` | `Scenario.account = True` (`gdu.owned`, `gdu.weapons.account_weapons`) |

Without an import, Account mode falls back to Generic weapons so a fresh checkout still runs.

## Conventions

- **Data, not code, for anything account-specific.** Owned characters and weapons come only from `gdu.owned`. Never hard-code one player's account in `src/`.
- **Label every assumption.** Any number no source publishes (timings, boss behaviour, scaling guesses) gets a comment or a `confidence` label saying it is assumed. Never invent data. When a kit changes, edit `data/unified/`, run the tests, then re-score saved builds.
- **Don't overwrite earlier results.** Write a new results folder, keep backups of files you change (`*.bak*`, which are git-ignored), and say in the report what changed.
- **Gold:** a new limited five-star costs 1 gold, and each constellation or signature weapon costs 1 more. `C2R1` means C2 with the signature.
- **Default plan rules** (`gdu.account`), which the user can change:
  - Every team has a healer or shielder.
  - Limited characters are capped at C2.
  - Two teams used at the same time share no characters and no single-copy weapons.
- **Weapons:** see the two modes above. Refinement scaling uses `SCALING_KEYS` and `REFINEMENT_R1` in `weapons.py`; two teams at once may share a weapon only if enough copies are owned (`gdu.account.single_copy_weapons`).
- **Calibration:** real clear time ≈ model kill time × `calibration.overhead(team_type)`, from the player's own `app/data/calibration.json` (git-ignored; 1.0 without one). Public calibration data stays in `calibration.py`. Don't assume skilled play beyond what the model does.
- **Searches** use 8 worker processes at below-normal priority (`gdu.unified_pipeline.lower_priority`). Don't kill other Python processes on the machine.

## Code style

- **Readable over compact.** One statement per line, spaces around top-level `=`, and a docstring on every module and script saying what it does, what it reads and where it writes.
- **Layout-only fixes:** `python tools/split_statements.py <paths>` splits `a; b` and `if x: y` lines. It only writes a file whose parsed structure (AST) is unchanged, so it can't alter behaviour. Run it on new code before committing.
- **Proving a refactor changed nothing:** compare each file's `ast.dump` with the last commit's, and score a sample of saved builds with both versions. Gemini's 2026-11 reformat was checked this way: 300 builds in three scenarios came out identical.

## Two kinds of gear

- **Theorycrafted Gear** (default): the optimizer's standard substat budget (KQM-style) and searched weapons, sets and main stats. Use it for comparing teams and pulls.
- **Equipped Gear:** exact stats from the artifacts and weapons equipped in a saved GOOD snapshot (`Gear.artifact_stats`). Use it for "what does my actual team do".

## Practical notes

- **Windows consoles** can fail to print `→` and other non-ASCII characters (cp1252). Use ASCII in `print`, or set `PYTHONIOENCODING=utf-8`.
- **Process pools** can't be started from code piped into `python -` on Windows. Put the code in a `.py` file with an `if __name__ == '__main__':` guard.
- **Tests:** run them with `python -m pytest -n 8` so `pythonpath` from `pyproject.toml` applies and the tests run on 8 processes (pytest-xdist; CI uses `-n auto`). Tests must not share files they write: use `tmp_path`.
- **Comparing teams:** use the same scenario (`BASELINE` vs account mode `replace(BASELINE, account=True, free_beams=True)`) and the same 120 s fight. Community calcs usually loop one rotation with no opening, which reads 5–10% higher.
