# Data

| Location | Used by | What |
| --- | --- | --- |
| `unified/characters/*.json` | `src/gdu` | One file per character: base stats, talent values, passives, constellations, plus `source`, canonical `confidence` (`verified_live`, `beta_datamine`, `community`, `inferred`, `assumed`, `reference`), and optional `confidence_note` |
| `unified/weapons/weapons.json` | `src/gdu` | Every weapon, with its class (`standard`, `event`, `weapon_banner`, `limited_5star`, ...) used by weapon policies |
| `unified/artifacts/artifacts.json` | `src/gdu` | Artifact set effects and substat roll tiers |
| `unified/mechanics/frames.json` | `src/gdu` | Animation timings (labelled with `confidence` / `confidence_note`) |
| `unified/mechanics/stellar_conduct.json`, `enlightenment.json`, `carry_start_gear.json` | `src/gdu` | Stellar reaction constants, 7.4 beta Liyue Enlightenment alignments, and carry starting-gear rankings |
| `unified/*_sources.json`, `vesna_*.json` | reference | Historical source notes carried over from the original engines |
| `account/` (git-ignored except `*.sample.json`) | `src/gdu/owned.py`, `planner.py`, `calibration.py` | Imported GOOD exports, `account.json`, `owned_weapons.json`, `equipped_good.json`, `calibration.json`, and local saved builds |
| `benchmarks/` | `src/gdu/benchmarks.py`, `gdu bench`, `gdu check --bench` | Pinned offline public DPS snapshots (`stygian_moe_dummy.jsonl`, `stygian_moe_clears.jsonl`, plus `.meta.json`) for simulator validation, regression diffs, and display-only reference lookups |
| `teams/kit_data.json` | `src/gdu/teams/` | Kit data for the six specialized non-Stellar archetypes (Flins, Nefer, Zibai, Mavuika, Skirk, Neuvillette) |
| `lunar/flins_team.json`, `hydro/` | `src/gdu/lunar.py`, `hydro.py`, `mavuika.py`, `teams/` | Base tables and boss data for Lunar, Hydro, and Mavuika team models |

When a kit changes, edit the file under `unified/`, run `gdu audit --beta` and `python -m pytest -n 8 -m "not slow" -q`, then re-score saved builds with `python scripts/rescore_data_change.py before|after|apply --tag <name>`.
