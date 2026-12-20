# Genshin Stellar-team optimizer and pull planner

A hit-by-hit simulator, team optimizer and pull planner for Genshin Impact's Stellar-reaction teams:
- **Carries:** Sandrone, Vesna, Tsaritsa and Mitya, plus Mizuki as an on-field Stellar Swirl driver. Danica is modelled as a support only.
- **Supports:** Odette, Yae, Vodyanitsa, Cryo Traveler and others.
- **Bosses:** Stygian Onslaught boss models.

It includes a browser app for people who don't want to touch code.

> **Everything is a model estimate.** Many kits are beta data, animation timings are partly assumed, and every search is limited by time. Treat the numbers as comparisons between teams, not as exact in-game DPS.

## Quick start

Commands below work the same in Windows PowerShell or Command Prompt and in a macOS/Linux terminal. Run them from this folder. On Windows, if `python` isn't found, use `py` instead.

1. **Install** Python 3.10 or newer (on Windows, tick "Add python.exe to PATH" in the installer), then:

   ```powershell
   pip install -r requirements.txt
   pip install -e . --no-deps
   ```

2. **Start the app** with either:
   - **Windows:** double-click `Start Genshin Planner.bat`.
   - **Any system:**

     ```powershell
     gdu app
     ```
     *(or `python -m streamlit run app/Home.py` without installing the `gdu` CLI).*

3. **Load your account.** In the app, open **My Account → Import**.
   - In [Genshin Optimizer](https://frzyc.github.io/genshin-optimizer/), download your database from Settings to get the export (GOOD format, `.json`).
   - **Import roster, weapons & equipped gear** reads your characters (constellations, talents, signatures), your weapons (refinement and copies) and a snapshot of your equipped gear for Team Calculator. **Import separately** does one part at a time.
   - Until you import, a small sample account with only free characters is used.

## Working on it with a coding agent

Open this folder in Claude Code, Codex or Gemini CLI. `AGENTS.md` explains the layout, conventions and how to load your account (`CLAUDE.md` and `GEMINI.md` point to it). For example, ask: *"Load my GOOD export from ~/Downloads/export.json and tell me the strongest Vesna team I can build for 3 gold."*

## What the app does

| Page | What it answers |
| --- | --- |
| **Home** | Where you stand: roster size, equipped-gear snapshot, saved builds and your next planned pull. |
| **Team Calculator** | Dummy DPS, build and Stygian boss estimates for any four characters. **Gear source:** *Build search* (your account; **Optimize** refines a build in 1–3 minutes), *Equipped gear* (the loadouts in your GOOD snapshot, with **Tune rotation**, **Optimize with my artifacts** and an **Artifacts vs optimal** tab: how much better or worse each character's real artifacts are than the best theorycrafted artifacts for that spot, in team DPS %, with everything else held constant) or *Generic* (a hypothetical account: set any constellations, gold counted from scratch). **Fight:** Stygian (120 s from 0 Energy, the default), 120 s from full Energy, or 60 s from full Energy. |
| **Best Teams** | *On my account:* the strongest teams you can field today, then optimise one with the standard substats or with your real artifacts. *Generic:* the ladder of the best team per carry at 1–12 gold, if you have built it locally with `scripts/generic_ladder.py`, and the best team for a carry at N gold from scratch (the same search as `scripts/best_team_by_gold.py`), optionally leaving out characters you will never pull. |
| **Cheapest Clear** | The least extra gold for a carry to clear a boss, from your roster. Options: a constellation cap (C2 by default) and whether a healer or shielder is required. |
| **Pull Plan** | Your gold projection and pull schedule, with the reserve left after each banner. |
| **My Account** | **Roster** (edit what you own), **Import** (GOOD export) and **Weapons** (what the optimizer may use). |
| **Reports** | The write-ups of any studies you have run locally (`results/`). |

**Gold** is the planning unit: a new limited five-star costs 1 gold, and each constellation or signature weapon costs 1 more. `C2R1` means constellation 2 with the signature weapon.

### Specialized teams

Open **Team Calculator → Archetype** and choose a team. Each model can score a standard build or level-90 equipped gear from a GOOD export. Standard builds let you change constellations, talent levels, weapons and their refinements, and artifacts. You can also search standard artifacts and the available combos using the selected weapons.

| Archetype | Lineup |
| --- | --- |
| Flins Lunar-Charged | Flins, Ineffa, Columbina, Sucrose |
| Nefer Lunar-Bloom | Nefer, Lauma, Columbina, Nilou |
| Zibai Lunar-Crystallize | Zibai, Linnea, Columbina, Illuga |
| Mavuika Melt | Mavuika, Bennett, Xilonen, Citlali |
| Skirk Freeze | Skirk, Furina, Escoffier, and either Vodyanitsa or Shenhe |
| Neuvillette | Neuvillette plus any three of Vodyanitsa, Escoffier, Furina, Kazuha, Xilonen, and Citlali |

These teams use a single-target simulator with per-hit reactions, Energy, and a rotation trace. Hit offsets, particle arrival and some periodic attack timings are estimates. The equipped mode uses the supported weapon pool for each character.

### 7.4 beta Liyue teams

The general Team Calculator supports Pingmo, Zhongli, Hu Tao, Xiao, Ganyu, Keqing, Yanfei, Chongyun, Yelan, Shenhe, Xianyun and Qingping from the December 13 7.4 datamine (internal build v7.3.50, revision 49994921), along with the Empyrean Sojourn artifact set and the beta signature polearms. The simulator assumes their Enlightenment quests are complete. Include an on-field carry to run a full rotation, such as Xiao with Xianyun, Pingmo and Qingping. Pingmo can lead a team at C6.

The character data files document provisional timings, particle generation and individual kit assumptions. Qingping's randomized buffs use expected stacks. The shared simulator scores a single target and assumes no incoming enemy attacks.

## Two modes: Generic and Account

Every result is in one of two modes. Reports and scripts say which.

| | **Generic** (a hypothetical account) | **Account** (your GOOD import) |
| --- | --- | --- |
| Used for | 8-gold targets, rankings, "how good is this team in general" | your pull plan, your teams, Equipped Gear |
| Characters | nothing owned; free four-stars at fixed constellations | your characters and constellations; new pulls cost gold |
| Talents | level 10 | your talent levels; characters you'd newly pull at 10 |
| Weapons | every four-star at R5, weapon-banner-only four-stars at R1, standard five-stars at R1 | only weapons you own, at your refinement and copy count |
| Signatures | bought with the character (1 gold) | owned, or bought as part of the plan (1 gold) |
| Code | `Scenario.account = False` | `Scenario.account = True` (`gdu.owned`, `gdu.weapons.account_weapons`) |

Without an import, Account mode falls back to Generic weapons so a fresh checkout still runs.

## How the model works

- **The fight.** Each team is simulated hit by hit against a level-100 dummy with 10% RES (`src/gdu/rotation.py`). The default is a Stygian fight, 120 seconds from zero Energy; `Scenario.fight_seconds` and `start_full_energy` change it, and DPS is damage over the fight's length. The simulation covers Energy and particles, cooldowns, field time, auras, the Stellar reactions (`reactions.py`), buffs and damage (`evaluate.py`, `damage.py`).
- **The search.** The optimizer (`optimizer.py`) searches weapons, artifact sets and main stats, a KQM-style substat budget, rotations and Burst timing, judged by team DPS.
- **Your real artifacts.** `inventory.py` picks actual pieces from your GOOD export for a whole team (each stat valued by its effect on team DPS, Energy simulated), plus weapons and rotation.
- **Talents.** Multipliers are level-10 values scaled by the game's standard talent table; Account mode uses your imported levels (C3/C5 add 3).
- **Your account.** Account mode uses only the characters and weapons you own (`src/gdu/owned.py`); see the two modes above.
- **Bosses and other teams.** Boss mechanics sit on top of the hit list (`stygian.py`, `bosses.py`, `moongecko.py`, `wolf.py`). The Team Calculator's specialized rotations use `src/gdu/teams/`. The Flins, Mavuika, and Neuvillette research scripts use `lunar.py`, `mavuika.py`, and `hydro.py`.
- **Calibration** against community calcs is in `src/gdu/calibration.py`. Your own real-play factor (real clear time ÷ modelled kill time, per team type) goes in `app/data/calibration.json`; copy `calibration.sample.json` and fill in one measured clear. Without it, estimated times are the modelled times.

**Default rules for account plans** (`src/gdu/account.py`):
- Every team needs a healer or shielder.
- Limited characters are capped at C2.
- Two teams fighting at once share no characters and no single-copy weapons.

## Folder map

```
├── app/                 Streamlit app; app/data holds your imported account (not tracked; *.sample.json are)
├── src/gdu/             the engine; src/gdu/kits/ has one module per character
├── src/gdo/             the original Sandrone-only engine, kept for cross-checks
├── data/unified/        kit, weapon, artifact and mechanics data, each value labelled with its source and confidence
├── scripts/             general tools: searches, data re-scoring, checks; see scripts/README.md
├── tests/               the test suite (tests/legacy/ covers the original engine)
├── tools/               maintenance tools (e.g. split_statements.py, a layout-only reformatter)
├── studies/             your own studies of your account or plan (local only, not tracked)
└── results/             study outputs, written when you run scripts (not tracked)
```

## Running the studies and tests

```powershell
python -m pytest -m "not slow" -q   # fast unit tests (< 15 s)
python -m pytest -n 8 -q           # full suite including optimization tests (~3.5 min)
```

`-n 8` runs the tests on 8 processes (pytest-xdist), about 3½ minutes instead of much longer one at a time. Use a smaller number on a smaller machine, or leave `-n` off to run them one by one.

```powershell
python scripts/best_team_by_gold.py --help
```

- **Tests:** a few tests need locally generated `results/` or an app library, and are skipped without them.
- **Scripts:** each script's docstring says what it reads, what it writes and how to run it. Searches use 8 worker processes at below-normal priority.
- **The app's team library:** after you have run some studies, `python app/build_library.py` collects their best builds so the calculator loads teams instantly.

## Data sources and limits

- **Sources:** kit numbers come from Gachabase (live and beta builds), KQM's Theorycrafting Library and community data. Each entry in `data/unified/` carries `source` and `confidence` labels.
- **Assumptions:** values no source publishes, such as animation timings and boss timings, are labelled "assumed" where they are used.
- **Beta kits:** these change between beta builds. When one changes, edit the file under `data/unified/`, run the tests, and re-score saved builds.
