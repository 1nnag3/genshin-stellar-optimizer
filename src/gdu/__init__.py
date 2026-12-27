"""Genshin Impact hit-by-hit combat simulator, team/artifact optimizer, and pull planner.

Primary entry points for Python and coding agents:
- Account data & what-if overrides: gdu.owned (import_good, override, search_cache, characters, weapons)
- Core simulation & standard rotations: gdu.rotation (Member, Plan, Scenario, BASELINE, standard_plan, simulate)
- Theorycrafted search & evaluation: gdu.optimizer (FightContext, screen, refine, fit_er, energy_requirements)
- Real GOOD artifact fitting: gdu.translation (optimise_from_theory, freeze_theory, translate_artifacts)
- High-level build lookup, boss times & diagnostics: gdu.planner, gdu.diagnostics, gdu.equipped_score, gdu.robustness
- Artifact leveling, Elixir crafting & stop policy: gdu.upgrades
- Mixed multi-team Stygian Dire splits: gdu.splits
- Public DPS benchmarks & display-only reference lookups: gdu.benchmarks
- Specialized non-Stellar archetypes: gdu.teams (TEAMS, simulate, optimize, optimize_good, build_from_good)
"""
from . import (
    account,
    artifact_dp,
    artifact_gap,
    audit,
    beam_search,
    benchmarks,
    calibration,
    diagnostics,
    equipped,
    equipped_score,
    inventory,
    optimizer,
    owned,
    planner,
    robustness,
    rotation,
    rotation_search,
    splits,
    stygian,
    teams,
    translation,
    upgrades,
)

__all__ = [
    'account',
    'artifact_dp',
    'artifact_gap',
    'audit',
    'beam_search',
    'benchmarks',
    'calibration',
    'diagnostics',
    'equipped',
    'equipped_score',
    'inventory',
    'optimizer',
    'owned',
    'planner',
    'robustness',
    'rotation',
    'rotation_search',
    'splits',
    'stygian',
    'teams',
    'translation',
    'upgrades',
]
