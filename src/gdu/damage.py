"""Damage formulas. Everything here works on floats and on numpy arrays."""
from __future__ import annotations

import numpy as np


def def_multiplier(char_level=90, enemy_level=100, def_reduction=0.0, def_ignore=0.0):
    """Standard DEF multiplier. Stellar damage never uses this."""
    enemy = (enemy_level + 100) * (1 - def_reduction) * (1 - def_ignore)
    return (char_level + 100) / (char_level + 100 + enemy)


def res_multiplier(res):
    """RES multiplier, including the halving rule below zero and the rule above 75%."""
    res = np.asarray(res, dtype=float)
    # All branches evaluate, and the high-RES one is undefined at -25% RES, where it is never selected.
    with np.errstate(divide="ignore"):
        out = np.where(res < 0, 1 - res / 2, np.where(res < 0.75, 1 - res, 1 / (4 * res + 1)))
    return float(out) if out.ndim == 0 else out


def crit_multiplier(cr, cd):
    """Expected CRIT multiplier. CRIT Rate clamps to the 0-100% range."""
    return 1 + np.clip(cr, 0.0, 1.0) * cd


def em_bonus_stellar(em):
    """Stellar Glimmer EM bonus, 6*EM/(EM+2000), from the KQM guide."""
    em = np.maximum(em, 0.0)
    return 6.0 * em / (em + 2000.0)


def total_atk(base, atk_pct, flat):
    return base * (1 + atk_pct) + flat


def talent_hit(stat, mv, dmg_bonus, cr, cd, res, def_mult, additive=0.0, *, res_mult=None):
    """Regular talent damage. Uses DEF and RES and regular DMG% bonuses."""
    if res_mult is None:
        res_mult = res_multiplier(res)
    return (stat * mv + additive) * (1 + dmg_bonus) * crit_multiplier(cr, cd) * res_mult * def_mult


def stellar_hit(stat, mv, reaction_mult, base_bonus, em, reaction_bonus, cr, cd, res, elevation=0.0, additive=0.0, *, res_mult=None):
    """Direct Stellar-Conduct damage from the KQM formula.

    (ReactionMult * Stat * MV * (1+Base%) * (1+EM%+Reaction%) + Additive) * CRIT * RES * Elevation
    No DEF, no level, no regular DMG%.
    """
    core = reaction_mult * stat * mv * (1 + base_bonus) * (1 + em_bonus_stellar(em) + reaction_bonus) + additive
    if res_mult is None:
        res_mult = res_multiplier(res)
    return core * crit_multiplier(cr, cd) * res_mult * (1 + elevation)
