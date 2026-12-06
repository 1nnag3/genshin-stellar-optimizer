"""Replay specialized team hit logs against the leaked 7.4 Dire encounters."""

import numpy as np

from ..damage import res_multiplier
from ..stygian_74 import AncientTree, Chizhang, ancient_tree_outcome, chizhang_outcome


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


def dire_estimates(result, *, base_resistance=.10):
    """Return encounter results keyed by their Team Calculator boss keys.

    Per-hit damage retains the rotation's RES shred and reaction calculations.
    Citlali's shield is assumed to survive matching charges while active.
    Lunar teams get ordinary Geo ward depletion on Geo application.
    """
    hits = result.hits
    times = np.asarray([hit.t for hit in hits])
    elements = [hit.element for hit in hits]
    raw = np.asarray([hit.before_resistance for hit in hits])
    res_adjustment = np.asarray([hit.resistance - base_resistance for hit in hits])

    def damage_at_res(res):
        enemy_res = np.asarray([res.get(element, res['other']) for element in elements])
        return raw * res_multiplier(enemy_res + res_adjustment)

    coverage = [_CLEAVE_SHARE if hit.label.startswith(_AREA_ATTACKS.get(hit.owner, ())) else 0. for hit in hits]
    shields = tuple((action.t, action.t + _OPAL_SHIELD_S, 'cryo') for action in result.actions
                    if action.owner == 'Citlali' and 'Dawnfrost Darkstar' in action.label)
    units = [_BLUNT_POISE.get(hit.label, 0.) / _POISE_PER_WARD_UNIT
             + (hit.applied * _GEO_WARD_PER_GAUGE if hit.element == 'geo' else 0.) for hit in hits]

    twins = Chizhang()
    tree = AncientTree()
    chizhang = chizhang_outcome(times, elements, damage_at_res, cleave=coverage, shield_windows=shields,
                               boss=twins, limit=result.duration)
    ancient_tree = ancient_tree_outcome(times, damage_at_res, units, boss=tree, limit=result.duration)
    return {
        'Chizhang': dict(chizhang, share=min(1., chizhang['damage'] / twins.hp)),
        'Ancient Tree': dict(ancient_tree, share=min(1., ancient_tree['damage'] / tree.hp)),
    }
