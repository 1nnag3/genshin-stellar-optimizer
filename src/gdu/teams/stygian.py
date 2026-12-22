"""Replay specialized team hit logs against Stygian Dire encounters (7.2–7.5)."""

import numpy as np

from ..bosses import electro_effects, outcome as wavebinder_outcome
from ..calibration import LUNAR_VALIANT_CUT_SCALE, wavebinder as calibrated_wavebinder
from ..damage import res_multiplier
from ..stygian_74 import (
    AncientTree, Chizhang, Devourer, UndyingDerivative,
    ancient_tree_outcome, chizhang_outcome, derivative_outcome, devourer_outcome, glacial_wolf_outcome,
)
from ..wolf import Wolf


# Ability descriptions identify these as area attacks. Half coverage is a
# grouping assumption for the second ruler, with no cleave on other attacks.
_CLEAVE_SHARE = .50
_AREA_ATTACKS = {
    'Citlali': ('Dawnfrost Darkstar', 'Edict of Entwined Splendor', 'Frostfall Storm'),
    'Columbina': ('Lunar Ripple', 'Gravity Interference · charged', 'Gravity Interference · crystallize'),
    'Flins': ('Northland Spearstorm', 'Ancient Ritual', 'Thunderous Symphony'),
    'Kazuha': ('Chihayaburu', 'Midare Ranzan', 'Absorbed plunge', 'Kazuha Slash', 'Autumn Whirlwind'),
    'Mavuika': ('Flamestrider Charged spin', 'Flamestrider finisher', 'Sunfell Slice',
                'Searing Radiance', 'Scorching Ring of Searing Radiance'),
    'Nefer': ('Judgment of the False', 'Phantasm Performance', 'Phantasm shade'),
    'Neuvillette': ('Equitable Judgment', 'O Tears, I Shall Repay', 'O Tides, I Have Returned', 'Waterfall'),
    'Skirk': ('Seven-Phase N', 'Seven-Phase Charged Attack', 'Havoc: Annihilation'),
    'Sucrose': ('Astable Anemohypostasis', 'Forbidden Creation'),
    'Zibai': ('Spirit Steed', 'Tri-Sphere Eminence'),
}

# Documented Mavuika blunt-attack poise and Kazuha's Midare Ranzan plunge
# (Genshin Impact Wiki talent tables). The Tree's conversion is unpublished.
_BLUNT_POISE = {
    'Flamestrider N1': 76.6,
    'Flamestrider N2': 79.1,
    'Flamestrider N3': 93.6,
    'Flamestrider N4': 93.2,
    'Flamestrider N5': 121.7,
    'Flamestrider Charged spin': 60.,
    'Flamestrider finisher': 120.,
    'Sunfell Slice': 150.,
    'Midare Ranzan': 150.,
}
_GEO_WARD_PER_GAUGE = 2.  # Assumed from ordinary Geo ward behavior.
_POISE_PER_WARD_UNIT = 100.  # Assumed conversion for documented blunt hits.
_OPAL_SHIELD_S = 20.  # Citlali's Dawnfrost Darkstar talent duration.


def _swirls_for_wolf(hits):
    """Extract (time, 'pyro' | 'electro') Swirl events from specialized team hits."""
    swirls = []
    for hit in hits:
        if hit.reaction == 'Swirl' and hit.element in ('pyro', 'electro'):
            swirls.append((float(hit.t), hit.element))
        elif 'Swirl' in hit.label and hit.element in ('pyro', 'electro'):
            swirls.append((float(hit.t), hit.element))
    return swirls


def dire_estimates(result, *, base_resistance=.10, hits_taken=0, devourer_paralyze_s=15.):
    """Return Stygian Dire encounter results keyed by standard boss keys.

    Per-hit damage retains the rotation's RES shred and reaction calculations.
    Covers Chizhang, Ancient Tree, Undying Derivative (7.4), Devourer (7.5),
    Glacial Wolf (7.3), and Wavebinder: Stormfang (7.2).
    """
    hits = result.hits
    times = np.asarray([hit.t for hit in hits], dtype=float)
    elements = [hit.element for hit in hits]
    raw = np.asarray([hit.before_resistance for hit in hits], dtype=float)
    res_adjustment = np.asarray([hit.resistance - base_resistance for hit in hits], dtype=float)

    def damage_at_res(res):
        enemy_res = np.asarray([res.get(element, res['other']) for element in elements], dtype=float)
        return raw * res_multiplier(enemy_res + res_adjustment)

    coverage = [_CLEAVE_SHARE if hit.label.startswith(_AREA_ATTACKS.get(hit.owner, ())) else 0. for hit in hits]
    shields = tuple((action.t, action.t + _OPAL_SHIELD_S, 'cryo') for action in result.actions
                    if action.owner == 'Citlali' and 'Dawnfrost Darkstar' in action.label)
    units = [_BLUNT_POISE.get(hit.label, 0.) / _POISE_PER_WARD_UNIT
             + (hit.applied * _GEO_WARD_PER_GAUGE if hit.element == 'geo' else 0.) for hit in hits]

    twins = Chizhang()
    tree = AncientTree()
    deriv = UndyingDerivative()
    devour = Devourer()
    wolf_boss = Wolf()
    wb = calibrated_wavebinder()

    chizhang = chizhang_outcome(times, elements, damage_at_res, cleave=coverage, shield_windows=shields,
                               boss=twins, limit=result.duration)
    ancient_tree = ancient_tree_outcome(times, damage_at_res, units, boss=tree, limit=result.duration)
    # Non-Stellar teams do not trigger the Stellar field drop on Undying Derivative.
    no_field = np.zeros(len(times), dtype=bool)
    derivative = derivative_outcome(times, damage_at_res, no_field, hits_taken=hits_taken,
                                    boss=deriv, limit=result.duration)
    devourer = devourer_outcome(times, damage_at_res, paralyze_s=devourer_paralyze_s,
                                boss=devour, limit=result.duration)
    wolf = glacial_wolf_outcome(times, elements, damage_at_res, _swirls_for_wolf(hits),
                                boss=wolf_boss, limit=result.duration)

    # Wavebinder: Stormfang (7.2). Map numeric RES triples (normal/valiant) to element dict.
    wb_normal = damage_at_res({'electro': wb.res_normal[0], 'cryo': wb.res_normal[1], 'other': wb.res_normal[2]})
    wb_valiant = damage_at_res({'electro': wb.res_valiant[0], 'cryo': wb.res_valiant[1], 'other': wb.res_valiant[2]})
    is_electro = np.asarray([e == 'electro' for e in elements], dtype=bool)
    applied = np.asarray([hit.applied for hit in hits], dtype=float)
    lunar_charged = np.asarray(['Lunar-Charged' in hit.label or hit.reaction == 'Lunar-Charged' for hit in hits], dtype=bool)
    z_bool = np.zeros(len(times), dtype=bool)
    z_float = np.zeros(len(times), dtype=float)
    cut, drain = electro_effects(is_electro, applied, z_bool, wb)
    wavebinder = wavebinder_outcome(
        times, wb_normal, wb_valiant, lunar_charged, lunar_charged & is_electro,
        z_float, z_bool, wb, result.duration, cut * LUNAR_VALIANT_CUT_SCALE, drain,
    )

    return {
        'Chizhang': dict(chizhang, share=min(1., chizhang['damage'] / twins.hp)),
        'Ancient Tree': dict(ancient_tree, share=min(1., ancient_tree['damage'] / tree.hp)),
        'Derivative': dict(derivative, share=min(1., derivative['damage'] / deriv.hp)),
        'Devourer': dict(devourer, share=min(1., devourer['damage'] / devour.hp)),
        'Glacial Wolf': dict(wolf, share=min(1., wolf['damage'] / wolf_boss.hp)),
        'Wavebinder': dict(wavebinder, share=min(1., wavebinder['damage'] / wb.hp)),
    }
