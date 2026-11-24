# Data

| Location | Used by | What |
| --- | --- | --- |
| `unified/characters/*.json` | `src/gdu` (current) | One file per character: base stats, talent values, passives, constellations, plus `source` and `confidence` labels. Beta kits come from Gachabase v7.2.51 |
| `unified/weapons/weapons.json` | `src/gdu` | Every weapon, with its class (standard, event, weapon-banner, ...) that the weapon rules use |
| `unified/artifacts/artifacts.json` | `src/gdu` | Artifact set effects |
| `unified/mechanics/frames.json` | `src/gdu` | Animation timings (mostly assumptions, labelled) |
| `unified/mechanics/stellar_conduct.json` | `src/gdu` | Stellar reaction constants |
| `unified/*_sources.json`, `vesna_*.json` | reference | Source notes carried over from the original engines |
| `account/` (not in the repository) | reference | Your own Genshin Optimizer exports, if you keep them here. The app's **My Account** page imports a GOOD export into `app/data/account.json` and `app/data/owned_weapons.json` (`src/gdu/owned.py`) |
| `lunar/flins_team.json` | `src/gdu/lunar.py` | Flins / Ineffa / Columbina / Sucrose kits and formulas |
| `hydro/` | `src/gdu/hydro.py`, `src/gdu/mavuika.py` | Neuvillette team kits and the Emperor of Fire and Iron boss |
| `characters/`, `weapons/`, `artifacts/`, `mechanics/`, `sources.json` | `src/gdo` (legacy) | The original Sandrone-only engine's data. Don't edit these for current work; use `unified/` |

When a kit changes, edit the file under `unified/`. Then run `python -m pytest -q`, and re-score saved builds with `python scripts/rescore_data_change.py before|after|apply --tag <name>` rather than re-searching.
