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
- **The search.** For a fixed rotation, `optimizer.py` tries each legal weapon with its own artifact sets, main stats and KQM-style substat allocation. It updates one character at a time and repeats until a full pass finds no improvement. It then tries rotations with weapons fixed, refits ER and repeats the gear search if the rotation improves. Both loops default to six passes at most. This is a local search, so starting builds can affect the result.
- **Your real artifacts.** Use `gdu.translation` to translate a theory build that meets its Burst requirements into GOOD pieces. This fixes the team, weapons, artifact set bonuses, ER floors and rotation. `translation.optimise_from_theory` runs both steps on fixed rotations, limited to sets with real pieces, and compares the result with the weapons and sets worn now. `scripts/fit_artifacts.py` runs it for one or more teams on `rotation.standard_plan`, favoring the weakest team. Its `--full` option runs the joint search in `inventory.optimise_joint` on one team instead. By default that joint search also changes weapons and rotations on the real pieces. The app uses it via its existing `inventory.optimise` alias.
- **Energy.** `refine` defaults to paying for planned Bursts. An explicit dummy scenario follows its `require_bursts` flag. Boss searches and inventory optimization always enforce planned Bursts. Changes to particle generation, refunds or Favonius CRIT Rate can change ER requirements for the whole team. The search checks Energy before waiting for cooldown and starts the next interval when the Burst spends Energy. A required Burst that misses its deadline or has no valid cast slot fails the rotation. A later retry cannot rescue that deadline. Bursts used when available have no fixed ER floor. A zero-Energy opening request that no build can meet is exempt if the character later Bursts.
- **Favonius reliability.** With Burst funding enforced, each cast relying on Favonius needs at least a 90% chance of receiving enough Energy in its window. The search compares raising the holder’s CRIT Rate with raising the recipient’s ER. It tries giving surplus ER rolls back to damage and verifies each change by replay. The check uses the CRIT Rate of each on-field hit, weapon refinement, cooldowns, particle arrivals and who catches them. Eligible hits roll independently. Three eligible R5 hits with the same CRIT Rate need about 53.6% CRIT Rate for one drop. Several casts can depend on the same drop. This is a per-window target, so the full fight can have a lower success probability. Two conservative assumptions apply to unusual builds. Yanfei’s Blazing Eye depends on a preceding CRIT and gets no extra roll. Mizuki C6 uses her base and live hit EM before any additional EM transfers calculated during damage scoring.
- **Replaying a build.** For a boss search, pass a scenario such as `replace(BASELINE, account=True, free_beams=True, boss="Shellspinner")` to `refine`. With a `FightContext` for the returned plan, `energy_requirements(ctx, result.gear)` gives total static ER factors for scheduled Bursts (2.0 means 200%). `ctx.ev(result.gear).counted_misses()` checks the returned gear without automatically adding ER. The search ranks clears by kill time and unfinished fights by damage dealt. Check `ctx.ev(result.gear).favonius_windows()` for dependent casts, their probabilities and the ER each would require without Favonius. The deterministic ER floor alone cannot certify reliability. Use `Scenario.min_fav_probability` to change the target, or set it to zero to reproduce searches without the reliability check.
- **Talents.** Multipliers are level-10 values scaled by the game's standard talent table; Account mode uses your imported levels (C3/C5 add 3).
- **Your account.** Account searches use the highest imported refinement of each weapon. Only copies at that refinement can be equipped together. For older imports with several copies and a highest refinement above R1, the optimizer checks the saved GOOD snapshot. If the weapon’s rank or total count cannot be verified, only one copy is available until you reimport. Batch searches skip teams that cannot be equipped.
- **Bosses and other teams.** Boss mechanics sit on top of the hit list (`stygian.py`, `bosses.py`, `moongecko.py`, `wolf.py`). The Team Calculator's specialized rotations use `src/gdu/teams/`. The Flins, Mavuika, and Neuvillette research scripts use `lunar.py`, `mavuika.py`, and `hydro.py`.
- **Calibration** against community calcs is in `src/gdu/calibration.py`. Your own real-play factor (real clear time ÷ modelled kill time, per team type) goes in `app/data/calibration.json`; copy `calibration.sample.json` and fill in one measured clear. Without it, estimated times are the modelled times.

**Default rules for account plans** (`src/gdu/account.py`):
- Every team needs a healer or shielder.
- Limited characters are capped at C2.
- Two teams fighting at once share no characters and no single-copy weapons.

### Checking optimized builds

- **Swap timing.** In Team Calculator → Rotation, turn on **Check swap timing** for the displayed Stellar build. It replays the same gear and rotation on the dummy or a selected boss with 0, 2 and 4 extra frames per swap at 60 fps. These are illustrative delays after a legal swap becomes possible. The mean weights the three cases equally. Boss times use 120 seconds from zero Energy before calibration. The table flags missed Bursts and unreliable Favonius windows even if the boss dies before the failure. In Python use `gdu.robustness.verify_timing(ctx, gear)` on a finalist.
- **Energy.** The deep theory search and Tune rotation use the recorded particle arrivals to try changing the support order or staying on one character a little longer. A saved `catch_wait` gives the character and frames to wait after their actions, overlapping any remaining swap cooldown. The search replays the whole fight before accepting a change. Use `energy_search=False` to disable this step.
- **Shared artifact sets.** The joint inventory search and deep theory search can move a team buff to another wearer and rebuild both characters together. They refit the two most promising transfers with weapons and rotation fixed. Use `set_handoffs=False` to skip this. Translation still preserves the chosen sets.
- **Dire Shellspinner.** The [December 7.3 listing](https://alioth.wiki/en/gi/stygian) gives 37,738,913 HP. The model assumes a 1 s windup and a 6 s spin. Radiance can interrupt throughout the spin. Cryo Stellar Swirl and Vortex damage are assumed to give 10 Rage like Cryo Stellar Conduct. For the previous, narrower interpretation use `Shellspinner(rage_reading='superconduct')`. The December 23 encounter still needs in-game verification.

## Translating theory builds into owned artifacts

For one or more simultaneous teams, first finish theory optimization with `optimizer.refine`. Supply the scenario used to find each result. A boss scenario always enforces Burst funding. Use the same roll budget in both stages.

```python
from gdu.optimizer import FightContext
from gdu.translation import ArtifactInventory, freeze_theory, translate_artifacts

# theory_results contains (result, scenario) pairs. good is a parsed GOOD export.
targets = []
for result, scenario in theory_results:
    ctx = FightContext(result.allocation.as_members(), result.plan, scenario)
    targets.append(freeze_theory(ctx, result.gear))

stock = ArtifactInventory(good, leveled_only=True, min_weapon_level=90)
problems = stock.check(targets)
if problems:
    raise ValueError(problems)
translated = translate_artifacts(targets, stock)
for team in translated.teams:
    print(team.score, team.er, team.ids)
```

- The example limits eligible pieces to +20 five-stars and +16 supported four-stars. By default all usable pieces retain their imported levels. When the export includes weapons, Account mode checks copies at the simulated refinement. Newly planned signatures are allowed. Put reserved weapons in the theory scenario’s `banned_weapons`.
- If stock is short, rerun theory with eligible sets, for example `set_options={"Tsaritsa": ("DDS",)}` in `refine`. The stock check catches individual ER ceilings and shared set shortages. It cannot guarantee that all floors can be met simultaneously.
- For each wearer, a bounded dynamic program combines five slots with up to one off-piece. The `ATK2` option requires two different supported sets that each grant 18% ATK for two pieces. It tracks ER, CRIT Rate, CRIT DMG, ATK% and estimated damage. By default it retains up to 16 states per stage and proposes six leading builds plus special ER and Favonius options. Main stats and substats can change. Each piece can appear only once across all teams.
- During translation every required Burst must be paid. Each candidate must reproduce the theory fight’s actual Burst times and field turns, including the timing of flexible Bursts. For plans that Burst when ready, `freeze_theory(..., flexible_timing=True)` keeps the character order and lets Bursts move with the real pieces' ER. The theory opening policy stays fixed. A changed Favonius proc can invalidate an otherwise adequate ER total. `replay_artifacts(targets, stock, ids)` verifies saved pieces by ID, where `ids` maps every character across the teams to five IDs.
- The search repeats character passes and tries same-slot exchanges within and across teams. It prioritizes the slower boss clear using score divided by boss HP. Six sweeps are allowed by default. A bounded search can miss a feasible assignment or a stronger build.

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
