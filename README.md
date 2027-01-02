# Genshin Stellar-team optimizer and pull planner

A hit-by-hit simulator, team/artifact optimizer, and pull planner for Genshin Impact, built for CLI, Python, and coding-agent workflows (Codex, Claude Code, Gemini CLI):
- **Stellar carries:** Sandrone, Vesna, Tsaritsa, and Mitya, plus Mizuki as an on-field Stellar Swirl driver. Danica is modelled as a support only.
- **Supports & classic / 7.4 beta Liyue kits:** Odette, Yae, Vodyanitsa, Cryo Traveler, Bennett, Xiangling, Furina, Mavuika, Ayaka, Escoffier, and the 7.4 beta Liyue Enlightenment roster (`src/gdu/kits/`).
- **Everyone else:** 96 more characters described as data (`data/unified/characters/`) and played by `src/gdu/kits/scripted.py`. Timings no source publishes are marked as assumed in each file.
- **Specialized teams (`src/gdu/teams/`):** Flins Lunar-Charged, Nefer Lunar-Bloom, Zibai Lunar-Crystallize, Mavuika Melt, Skirk Freeze, and Neuvillette.
- **Bosses:** Stygian Onslaught Dire boss models (`src/gdu/stygian.py`, `stygian_74.py`, `bosses.py`, `moongecko.py`, `wolf.py`, and `stygian_older.py` for every boss from 5.7 to 7.2).

> **Everything is a model estimate.** Many kits are beta data, animation timings are partly assumed, and every search is limited by time. Treat the numbers as comparisons between teams, not as exact in-game DPS.

## Quick start

Commands below work in Windows PowerShell, Command Prompt, or a macOS/Linux terminal. Run them from this folder (on Windows, use `py` if `python` isn't found).

1. **Install** Python 3.10 or newer, then:

   ```powershell
   pip install -r requirements.txt
   pip install -e . --no-deps
   ```

2. **Import your account** from a [Genshin Optimizer](https://frzyc.github.io/genshin-optimizer/) GOOD export (`.json`):

   ```powershell
   gdu import path/to/export.json
   ```

   This writes `data/account/account.json`, `data/account/owned_weapons.json`, and `data/account/equipped_good.json` (all git-ignored; until you import, `data/account/*.sample.json` is used).

3. **Run checks, searches, or artifact fits:**

   ```powershell
   gdu check Odette,Tsaritsa,Vesna,Vody --standard --timing
   gdu fit path/to/export.json Danica,Qiqi,Sandrone,Yae Odette,Tsaritsa,Vesna,Vody --reserve Flins,Ineffa --lock Tsaritsa="Jade Vista"
   gdu best --gold 6 --carries Tsaritsa
   gdu test
   ```

## Working on it with a coding agent

Open this folder in Codex, Claude Code, or Gemini CLI. `AGENTS.md` documents the layout, conventions, and Python/CLI entry points (`CLAUDE.md` and `GEMINI.md` point to it). For example, ask: *"Import my GOOD export from ~/Downloads/export.json, fit real artifacts for my two Stellar teams with Flins reserved, and tell me the strongest 3-gold upgrade."*

## CLI commands (`gdu`)

| Command | What it does |
| --- | --- |
| `gdu import <export.json>` | Imports characters, weapons (refinements + copies), and equipped gear snapshot into `data/account/`. Supports `--keep-existing`, `--no-equipped`, `--json`. |
| `gdu check <Team>` | Scores a 4-character team (`Name` or `Name:cons:sig`) in `account`, `generic`, or `equipped` mode: dummy DPS, per-character breakdown, Stygian boss clear times, energy/buff diagnostics, optional `--timing` swap-delay check, and optional `--bench` display-only `stygian.moe` reference lookup (`--standard`, `--all-bosses`, `--json`). |
| `gdu fit <export.json> <Team1> [Team2 ...]` | Forwards to `scripts/fit_artifacts.py`: theory-first real artifact fitting across one or more simultaneous teams on `optimizer.standard_rotation` (`--reserve`, `--lock Char=Weapon`, `--full`, `--out`). |
| `gdu upgrades <Team1> [Team2 ...]` | Ranks unlevelled 5★ GOOD pieces at expected +20 (`gdu.upgrades`), optional talent-to-10 gains (`--talents`), and greedy Sanctifying Elixir crafts (`--elixirs N`, `--json`). |
| `gdu split <Team1=Boss1> [Team2=Boss2 ...]` | Evaluates or fits (`--fit`) a disjoint multi-team Stygian Dire split across any mix of Stellar teams and `gdu.teams` archetypes (`flins`, `mavuika`, `nefer`, `zibai`, `skirk`, `neuvillette`). |
| `gdu audit [--team ...] [--beta] [--assumed]` | Audits canonical `confidence` tags (`verified_live`, `beta_datamine`, `community`, `inferred`, `assumed`, `reference`) across `data/unified/` (`--json`). |
| `gdu bench [--target dummy\|clears] [--smoke] [--clean] [--slice ...] [--carry ...] [--boss ...] [--diff BASELINE.json]` | Benchmarks the simulator against the pinned `stygian.moe` snapshots (`data/benchmarks/stygian_moe_dummy.jsonl` or `stygian_moe_clears.jsonl`), printing summaries and optional regression diffs (`--out`, `--resume`, `--workers`, `--json`). |
| `gdu best ...` | Forwards to `scripts/best_team_by_gold.py`: best protected team per carry at a gold budget. |
| `gdu team ...` | Forwards to `scripts/team_check.py`: score and refine fixed team lists. |
| `gdu test [--all]` | Runs the fast unit test suite (`-m "not slow"`), or the full suite with `--all`. |

**Gold** is the planning unit: a new limited five-star costs 1 gold, and each constellation or signature weapon costs 1 more. `C2R1` means constellation 2 with the signature weapon.

### Specialized teams (`src/gdu/teams/`)

Each model scores either a standard build or level-90 equipped gear from a GOOD export (`gdu.teams.simulate`, `optimize`, `build_from_good`, `stygian.dire_estimates`):

| Archetype | Lineup |
| --- | --- |
| Flins Lunar-Charged (`flins`) | Flins, Ineffa, Columbina, Sucrose |
| Nefer Lunar-Bloom (`nefer`) | Nefer, Lauma, Columbina, Nilou |
| Zibai Lunar-Crystallize (`zibai`) | Zibai, Linnea, Columbina, Illuga |
| Mavuika Melt (`mavuika`) | Mavuika, Bennett, Xilonen, Citlali |
| Skirk Freeze (`skirk`) | Skirk, Furina, Escoffier, and either Vodyanitsa or Shenhe |
| Neuvillette (`neuvillette`) | Neuvillette plus any three of Vodyanitsa, Escoffier, Furina, Kazuha, Xilonen, and Citlali |

These teams use a single-target simulator with per-hit reactions, Energy, and a rotation trace. Hit offsets, particle arrival, and some periodic attack timings are estimates.

### 7.4 beta Liyue teams

The general simulator supports Pingmo, Zhongli, Hu Tao, Xiao, Ganyu, Keqing, Yanfei, Chongyun, Yelan, Shenhe, Xianyun, and Qingping from the third 7.4 beta (internal build v7.3.52, revision 50224778, read December 28), along with the Empyrean Sojourn artifact set (`ES`) and the beta signature polearms (`pingmo_sig`, A Reed to Sing the Seasons; `zhongli_sig`, Goldbound Pact). The simulator assumes their Enlightenment quests are complete. Include an on-field carry to run a full rotation, such as Xiao with Xianyun, Pingmo, and Qingping; Pingmo can lead a team at C6.

## Two modes: Generic and Account

Every result is in one of two modes. Reports and scripts say which.

| | **Generic** (a hypothetical account) | **Account** (your GOOD import) |
| --- | --- | --- |
| Used for | 8-gold targets, rankings, "how good is this team in general" | your pull plan, your teams, real artifacts |
| Characters | nothing owned; free four-stars at fixed constellations | your characters and constellations; new pulls cost gold |
| Talents | level 10 | your talent levels; characters you'd newly pull at 10 |
| Weapons | every four-star at R5, weapon-banner-only four-stars at R1, standard five-stars at R1 | only weapons you own, at your refinement and copy count |
| Signatures | bought with the character (1 gold) | owned, or bought as part of the plan (1 gold) |
| Code | `Scenario.account = False` | `Scenario.account = True` (`gdu.owned`, `gdu.weapons.account_weapons`) |

Without an import, Account mode falls back to Generic weapons so a fresh checkout still runs.

## How the model works

- **The fight.** Each team is simulated hit by hit against a level-100 dummy with 10% RES (`src/gdu/rotation.py`). The default is a Stygian fight, 120 seconds from zero Energy; `Scenario.fight_seconds` and `start_full_energy` change it, and DPS is damage over the fight's length. The simulation covers Energy and particles, cooldowns, field time, auras, Stellar reactions (`reactions.py`), buffs, and damage (`evaluate.py`, `damage.py`).
- **The search.** For a fixed rotation, `optimizer.py` tries each legal weapon with its own artifact sets, main stats, and KQM-style substat allocation. It updates one character at a time until convergence, then tries rotations with weapons fixed, refits ER, and repeats gear search if the rotation improves (six passes max by default).
- **Your real artifacts.** Use `gdu.translation` to translate a paid theory build into GOOD pieces with fixed weapons, artifact set bonuses, ER floors, and rotation. `translation.optimise_from_theory` runs both steps on fixed rotations, limited to sets with real pieces, competing against worn weapons/sets. `gdu fit` (`scripts/fit_artifacts.py`) runs it for one or more teams on `optimizer.standard_rotation`, favoring the weakest team, with optional `--reserve` and `--lock Character=Weapon`. `--full` runs the joint search in `inventory.optimise_joint` on one team instead.
- **Energy & Favonius reliability.** On-field Normal and Charged Attack hits give their average flat Energy (`Scenario.attack_energy`; chances per weapon type from the Genshin wiki, short cooldown and reset on swap assumed). `refine` defaults to paying for planned Bursts. Explicit dummy scenarios follow `Scenario.require_bursts`; boss searches, `inventory`, and `translation` always enforce planned Bursts and require each Favonius-dependent Burst window to have at least a `Scenario.min_fav_probability` (default `0.90`) chance of receiving enough Energy. Check `ctx.ev(gear).counted_misses()` and `ctx.ev(gear).favonius_windows()`.
- **Swap timing.** Use `gdu.robustness.verify_timing(ctx, gear)` (or `gdu check ... --timing`) to replay a finalist with 0, 2, and 4 extra frames per swap at 60 fps and flag missed Bursts or unreliable Favonius windows.
- **Energy & shared artifact sets.** Deep theory search tries particle-catch wait frames (`catch_wait`, `energy_search=False` to disable) and coordinated team-buff set transfers (`set_handoffs=False` to disable).
- **Dire Shellspinner.** The [December 7.3 listing](https://alioth.wiki/en/gi/stygian) gives 37,738,913 HP. The spin starts 6 s after full Rage and lasts 6 s, or 2.1 s under Radiance ([stygian.moe](https://stygian.moe/boss/starfish)). The model assumes 10 Rage on Cryo Stellar Swirl/Vortex hits (use `Shellspinner(rage_reading='superconduct')` for the narrower reading).
- **Calibration** against community calcs is in `src/gdu/calibration.py`. Personal real-play overhead (real clear time ÷ modelled kill time, per team type) lives in `data/account/calibration.json` (copy `calibration.sample.json`; defaults to 1.0×).

**Default rules for account plans** (`src/gdu/account.py`):
- Every team needs a healer or shielder.
- Limited characters are capped at C2.
- Simultaneous teams share no characters and no single-copy weapons.

## Translating theory builds into owned artifacts

```python
from gdu.optimizer import FightContext
from gdu.translation import ArtifactInventory, freeze_theory, translate_artifacts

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

For each wearer, a bounded dynamic program (`gdu.artifact_dp`) combines five slots with up to one off-piece, tracking ER, CRIT Rate, CRIT DMG, the highest per-roll scaling stat (ATK%, HP%, EM, or DEF%), and weighted damage. Every piece can appear at most once across all teams, and all required Bursts and Favonius reliability checks are verified by full replay.

## Folder map

```
├── src/gdu/             the simulator, optimizer, planner facade, CLI, audit tools, public benchmarks, and specialized teams (src/gdu/kits/ has one module per character + registry)
├── data/unified/        kit, weapon, artifact, and mechanics data, each labelled with source and canonical confidence level
├── data/benchmarks/     pinned offline public DPS snapshots (stygian.moe DPS Dummy + Dire Clears) for regression benchmarking and display-only reference lookups
├── data/account/        your imported account, GOOD exports, and saved builds (git-ignored; *.sample.json are tracked)
├── scripts/             general CLI tools: searches, artifact fitting, data re-scoring, benchmarks; see scripts/README.md
├── tests/               the test suite
├── tools/               maintenance tools (split_statements.py layout-only reformatter)
├── studies/             your own local account studies (git-ignored)
└── results/             study outputs (git-ignored)
```

## Running tests

```powershell
python -m pytest -n 8 -m "not slow" -q   # fast unit tests (~10–15 s)
python -m pytest -n 8 -q                 # full suite including slow optimization tests
```

## Data sources and limits

- **Sources:** kit numbers come from Gachabase (live and beta builds), KQM's Theorycrafting Library, and community data. Entries in `data/unified/` carry `source` and `confidence` labels.
- **Assumptions:** unpublished values (animation timings, boss timings) are labelled "assumed" where used.
- **Beta kits:** edit files under `data/unified/`, run the tests, and re-score saved builds with `scripts/rescore_data_change.py`.
