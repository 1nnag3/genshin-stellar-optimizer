"""Calibration of the model to real play.

Two kinds of numbers:
- Public (here): community leaderboards and charts against the model (stygian.moe, mhydps.cn, community dummy charts),
  and boss-timing estimates.
- Personal (data/account/calibration.json, git-ignored; data/account/calibration.sample.json when there is none): how much
  slower your real clears are than the model per team type, your damage scales, recorded clears and benchmarks.

The models stay as they are; these numbers are applied on top. Each personal number is one measured run.
"""
import json
from dataclasses import replace
from pathlib import Path

_DEFAULT_PERSONAL_FILE = Path(__file__).resolve().parents[2] / 'data' / 'account' / 'calibration.json'
_LEGACY_PERSONAL_FILE = Path(__file__).resolve().parents[2] / 'app' / 'data' / 'calibration.json'
PERSONAL_FILE = _DEFAULT_PERSONAL_FILE
_PERSONAL_CACHE: dict = {}


def _personal_stamp(path: Path):
    try:
        st = path.stat()
        return (str(path), st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def personal() -> dict:
    """The player's calibration file, or the neutral sample (auto-reloads when the file changes)."""
    candidates = [PERSONAL_FILE]
    if PERSONAL_FILE == _DEFAULT_PERSONAL_FILE:
        candidates.append(_LEGACY_PERSONAL_FILE)
    candidates.append(PERSONAL_FILE.with_name('calibration.sample.json'))
    for p in candidates:
        stamp = _personal_stamp(p)
        if stamp is None:
            continue
        if _PERSONAL_CACHE.get('stamp') == stamp:
            return _PERSONAL_CACHE['data']
        data = json.loads(p.read_text(encoding='utf-8'))
        _PERSONAL_CACHE['stamp'] = stamp
        _PERSONAL_CACHE['data'] = data
        return data
    _PERSONAL_CACHE.clear()
    return {}


def _clear_personal_cache():
    _PERSONAL_CACHE.clear()


personal.cache_clear = _clear_personal_cache


def overhead(team_type: str = 'stellar') -> float:
    """Real clear time / modelled kill time for a team type ('stellar', 'hydro', 'lunar'); 1.0 when not calibrated."""
    return float(personal().get('execution_overhead', {}).get(team_type, 1.0))


def damage_scale_for(name: str) -> float:
    """Per-carry damage calibration multiplier (1.0 when not calibrated)."""
    return float(personal().get('damage_scale', {}).get(name, 1.0))


# Back-compatible snapshots (functions above always reflect current calibration.json).
EXECUTION_OVERHEAD = overhead('stellar')
DAMAGE_SCALE = {'Flins': 1.0, 'Neuvillette': 1.0, 'Sandrone': 1.0, **personal().get('damage_scale', {})}

# Boss timing estimates (fitted on one recorded 7.2 Dire clear; boss mechanics, not player skill):
# Boss 1: Valiant starts about 5 s after a filling drink begins, so the first Valiant is at 15 s.
WAVEBINDER_DRINK_S = 5.
LUNAR_VALIANT_CUT_SCALE = 1.0
# Boss 2: about half of Neuvillette's AoE hits also land on the crabs.
EMPEROR_CRAB_HIT_SHARE = 0.5
# Boss 3: the anchor breaks late, about 30-35 s, near the 35 s limit.
MOONGECKO_WARD_S = 34.


def real_time(model_kill, overhead_=None, team_type='stellar'):
    """A modelled kill time scaled to what a real run takes. None (no kill) stays None."""
    k = overhead(team_type) if overhead_ is None else overhead_
    return None if model_kill is None else model_kill * k


def wavebinder():
    """The released boss 1 with the calibrated drink timing."""
    from .bosses import BOSSES
    return replace(BOSSES['wavebinder_n6_72'], drink_anim_s=WAVEBINDER_DRINK_S)


def wavebinder_lunar(fight, builds, boss=None, damage_scale=None, cut_scale=LUNAR_VALIANT_CUT_SCALE):
    """Boss 1 outcome for a Lunar-simulator team with the calibration applied."""
    import numpy as np
    from .bosses import outcome, electro_effects
    from .constants import ELECTRO
    from .lunar import STELLAR
    boss = boss or wavebinder()
    k = damage_scale_for('Flins') if damage_scale is None else damage_scale
    dn = fight.damage(builds, boss.res_normal) * k
    dv = fight.damage(builds, boss.res_valiant) * k
    z = np.zeros(len(fight.t))
    cut, drain = electro_effects(fight.element == ELECTRO, fight.applied().astype(float), z.astype(bool), boss)
    stellar = fight.kind == STELLAR
    return outcome(fight.t, dn, dv, stellar, stellar & (fight.element == ELECTRO), fight.m['field'].astype(float), z, boss,
                   fight.plan.fight_s, cut * cut_scale, drain)


# Community Mitya chart and the stygian.moe dummy leaderboard (results/unified/community_mitya, 2026-11-13).
# stygian.moe's verified real-gameplay dummy runs, for teams without Sucrose, sit at 0.92-1.18x the model (about 1.08 on
# average; Sandrone x2, Cyno x2). So real-gameplay dummy numbers are on roughly the model's scale.
REAL_OVER_MODEL_BASELINE = 1.08
# The Mitya chart's one team without Sucrose (Mitya C2 / Odette C2 / Valeriy / Cryo Traveler) is 1.63x the model, so on-field
# Mitya is about 1.63 / 1.08 = 1.5x what the model gives. That's one data point, consistent with the chart's Sucrose rows
# (1.6-2.35x) once Sucrose's own gap is allowed for. Applied as a displayed scale only (app), not in searches or boss times.
MITYA_CHART_SCALE = 1.5
# Superseded the same day by verified Dire clears (results/unified/stygian_moe_clears): real best clear time / model kill time
# averages 0.93 for Mitya teams without Sucrose (4 groups), 0.88 for Sandrone (9) and 0.84 for Vesna (7). Mitya sits no further
# from the model than Sandrone or Vesna do, so the chart's 1.5x isn't confirmed on bosses. The working scale is back to 1.0;
# MITYA_CHART_SCALE keeps the dummy-chart reading.
MITYA_ON_FIELD_SCALE = 1.0
# Teams with Sucrose sit 1.6-2.2x above the model on stygian.moe (Sandrone #70 1.69, Cryo Traveler #77 2.17) but only about
# 1.15x relative to Mitya's own gap in the Mitya chart, so it isn't a stable factor: Sucrose's kit needs fixing, not scaling.
CHART_OVER_MODEL = {'Mitya': 1.83}
CHART_OVER_MODEL_RANGE = {'Mitya': (1.60, 2.35)}


def chart_equivalent(dps, carry):
    """Model DPS on the community chart's scale for a carry with a fitted ratio, else None."""
    k = CHART_OVER_MODEL.get(carry)
    return None if k is None else dps * k


def mitya_calibrated(dps):
    """On-field Mitya team DPS on the community dummy chart's scale (model x 1.5); bosses don't confirm it."""
    return dps * MITYA_CHART_SCALE


# mhydps.cn (the Mitya chart's source; results/unified/mhydps, 2026-11-14): non-macro real runs at <= 10 gold, each team
# searched in the model. Median real DPS / model DPS per family (measured BEFORE the 2026-11-20 Sucrose fixes):
MHYDPS_REAL_OVER_MODEL = {'Vesna': 1.14, 'Sandrone': 1.31, 'Mitya': 1.41, 'Sandrone + Sucrose': 1.67, 'Mitya + Sucrose': 1.89}
# Relative to the families the plan compares, on-field Mitya is about 1.41/1.31 = 1.08 (2 runs) or 1.89/1.67 = 1.13 with Sucrose,
# and the verified boss clears put him slightly below Sandrone. So MITYA_ON_FIELD_SCALE stays 1.0 (range about 0.95-1.13).
# Pre-2026-11-20 Sucrose gap (kept for reference); the 2026-11-20 fixes (N1 VV weave, EM circlet, q_every) closed the gap
# on Sandrone and Tsaritsa Sucrose teams.
SUCROSE_TEAM_SCALE = 1.3

# Nov 19, 2026 community 5-star budget chart (results/unified/chart_2026_11_19, 2026-11-20).
# Post-fix median Chart / Model ratios across 21 exact chart teams (budgets 2-13, free_beams=True; Instructor omitted):
CHART_2026_11_19_OVER_MODEL_0E = {'Tsaritsa': 1.40, 'Sandrone': 1.49, 'Vesna': 1.57, 'Tsaritsa + Sucrose': 1.67, 'Sandrone + Sucrose': 1.56, 'Mitya + Sucrose': 1.70}
CHART_2026_11_19_OVER_MODEL_FE = {'Tsaritsa': 1.40, 'Sandrone': 1.32, 'Vesna': 1.59, 'Tsaritsa + Sucrose': 1.48, 'Sandrone + Sucrose': 1.36, 'Mitya + Sucrose': 1.68}

# Pinned stygian.moe DPS Dummy snapshot (data/benchmarks/stygian_moe_dummy.jsonl, 146 deduplicated verified runs,
# retrieved 2026-12-22; post-fix benchmark, KQM 'high' 20 liquid rolls vs top leaderboard artifacts ~25-34 rolls).
# Display-only reference ratios; never applied inside searches or boss kill times.
STYGIAN_DUMMY_2026_12_22_DATE = '2026-12-22'
STYGIAN_DUMMY_2026_12_22_COHORTS = {
    'all': {'n': 146, 'median': 1.39, 'iqr': (1.15, 1.68)},
    'clean_lv90_green': {'n': 70, 'median': 1.29, 'iqr': (1.08, 1.46)},
    'c0_clean_green': {'n': 55, 'median': 1.27, 'iqr': (1.07, 1.44)},
    'hand_only_clean': {'n': 36, 'median': 1.10, 'iqr': (1.03, 1.30)},
    'mixed_clean': {'n': 22, 'median': 1.42, 'iqr': (1.32, 1.57)},
    'scripted_only_clean': {'n': 12, 'median': 1.38, 'iqr': (1.21, 1.49)},
    'red_or_overlevel': {'n': 76, 'median': 1.51, 'iqr': (1.24, 1.76)},
}
STYGIAN_DUMMY_2026_12_22_CLEAN_BY_ARCHETYPE = {
    'Stellar-Swirl': {'n': 21, 'median': 1.08},
    'Stellar-Conduct': {'n': 15, 'median': 1.31},
    'Lunar-Crystallize': {'n': 8, 'median': 1.38},
    'Overload': {'n': 8, 'median': 1.43},
    'Lunar-Bloom': {'n': 6, 'median': 1.40},
    'Freeze': {'n': 4, 'median': 1.30},
    'Lunar-Charged': {'n': 3, 'median': 1.27},
    'Hexerei/Other': {'n': 3, 'median': 1.45},
    'Vaporize': {'n': 1, 'median': 2.25},
    'Burning': {'n': 1, 'median': 1.35},
}


def stygian_dummy_reference(archetype: str) -> dict | None:
    """Display-only clean Lv.90 Green stygian.moe real/model reference for an archetype, or None."""
    entry = STYGIAN_DUMMY_2026_12_22_CLEAN_BY_ARCHETYPE.get(archetype)
    if entry is None:
        return None
    return {
        'archetype': archetype,
        'median_real_over_model': entry['median'],
        'clean_runs': entry['n'],
        'snapshot_date': STYGIAN_DUMMY_2026_12_22_DATE,
        'source': 'https://www.stygian.moe/dps-dummy',
    }
