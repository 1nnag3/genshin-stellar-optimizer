"""Build inputs for the Lunar, Melt, Freeze, and Hydro team calculators."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, replace
import json

from ..artifacts import budget, roll_value
from ..data import ROOT, artifacts, talent_ratio
from ..equipped import STAT_KEYS, artifact_stats, loadout, validate_good
from ..owned import GOOD_KEY, norm
from ..weapons import weapon_data


def _read(path):
    return json.loads((ROOT / 'data' / path).read_text(encoding='utf-8'))


DATA = _read('teams/kit_data.json')
LUNAR = _read('lunar/flins_team.json')
HYDRO = _read('hydro/neuvillette_team.json')
CHARACTERS = DATA['characters']
SET_DATA = DATA['sets']
SET_KEYS = {norm(k): k for k in SET_DATA}
DEFAULT_ROLLS = {
    'atk_pct': (('atk_pct', 4), ('cr', 8), ('cd', 8)),
    'hp_pct': (('hp_pct', 4), ('cr', 8), ('cd', 8)),
    'def_pct': (('def_pct', 4), ('cr', 8), ('cd', 8)),
    'em': (('em', 8), ('cr', 6), ('cd', 6)),
}
MAIN_STATS = {
    **{key: value for key, value in artifacts()['main_stats'].items() if isinstance(value, (float, int))},
    **dict.fromkeys(('anemo', 'cryo', 'dendro', 'electro', 'geo', 'hydro', 'pyro'), .466),
    'def_pct': .583,
    'healing': .359,
    'phys': .583,
}
SLOT_STATS = (
    ('atk_pct', 'hp_pct', 'def_pct', 'em', 'er'),
    ('atk_pct', 'hp_pct', 'def_pct', 'em', 'anemo', 'cryo', 'dendro', 'electro', 'geo', 'hydro', 'pyro', 'phys'),
    ('atk_pct', 'hp_pct', 'def_pct', 'em', 'cr', 'cd', 'healing'),
)
ROLL_STATS = tuple(DEFAULT_ROLLS) + ('cr', 'cd', 'er')


@dataclass(frozen=True)
class Build:
    name: str
    weapon: str
    refinement: int = 1
    cons: int = 0
    talents: tuple[int, int, int] = (10, 10, 10)
    sets: tuple[tuple[str, int], ...] = ()
    mains: tuple[str, str, str] = ('atk_pct', 'atk_pct', 'cr')
    rolls: tuple[tuple[str, int], ...] = ()
    exact: dict[str, float] | None = None

    @property
    def kit(self):
        return CHARACTERS[self.name]

    def has(self, aset):
        return dict(self.sets).get(aset, 0) >= 4

    def level_multiplier(self, group):
        return talent_ratio({'constellations': self.kit}, group, self.cons,
                            dict(zip(('na', 'skill', 'burst'), self.talents)))


def default_build(name):
    """A level-90 C0 character with a farmable or commonly available weapon and standard substats."""
    kit = CHARACTERS[name]
    weapon, rank = kit['default_weapon']
    rolls = DEFAULT_ROLLS[kit['scale']]
    energy = kit.get('default_er_rolls', 0)
    if energy:
        rolls = tuple((stat, amount - energy // 2 if stat in ('cr', 'cd') else amount)
                      for stat, amount in rolls) + (('er', energy),)
    return Build(name, weapon, rank, sets=((kit['sets'][0], 4),), mains=tuple(kit['mains']), rolls=rolls)


def weapon_info(name):
    entry = DATA['weapons'].get(name)
    if entry:
        kind, base, stat, amount = entry
        return kind, base, stat, amount
    w = weapon_data(name)
    return w['type'], w['base'], *w['sub']


def build_from_good(export, name):
    """Use the exact stats, artifact sets and weapon refinement from one GOOD export."""
    validate_good(export)
    equipment = loadout(export, name)
    key = norm(GOOD_KEY.get(name, name))
    char = next(c for c in export['characters'] if norm(c['key']) == key)
    available = {norm(w): w for w in CHARACTERS[name]['weapons']}
    weapon = available.get(norm(equipment.weapon['key']))
    if weapon is None:
        raise ValueError(f'{name} equips an unsupported weapon ({equipment.weapon["key"]}).')
    talents = char.get('talent') or {}
    sets = tuple((SET_KEYS.get(norm(set_name), set_name), count) for set_name, count in equipment.sets.items())
    if type(equipment.weapon.get('refinement')) is not int:
        raise ValueError(f'{name} has an invalid weapon refinement in the export.')
    if not isinstance(talents, dict) or any(type(talents.get(k, 10)) is not int for k in ('auto', 'skill', 'burst')):
        raise ValueError(f'{name} has invalid talent levels in the export.')
    return Build(name, weapon, equipment.weapon['refinement'], equipment.constellation,
                 tuple(int(talents.get(k, 10)) for k in ('auto', 'skill', 'burst')), sets,
                 tuple(equipment.main(s) for s in ('sands', 'goblet', 'circlet')), exact=dict(equipment.stats))


def build_from_pieces(base_build: Build, pieces) -> Build:
    """Rebuild a specialized Build with exact stats, sets, and mains from GOOD artifact dicts."""
    stats = Counter()
    set_counts = Counter()
    by_slot = {}
    for piece in pieces:
        stats.update(artifact_stats(piece))
        set_key = piece.get('setKey', '')
        if set_key:
            set_counts[SET_KEYS.get(norm(set_key), set_key)] += 1
        by_slot[piece['slotKey']] = piece
    mains = tuple(
        STAT_KEYS[by_slot[slot]['mainStatKey']] if slot in by_slot else '—'
        for slot in ('sands', 'goblet', 'circlet')
    )
    return replace(base_build, sets=tuple(set_counts.items()), mains=mains, exact=dict(stats))


def validate_build(build):
    if build.name not in CHARACTERS:
        raise ValueError(f'{build.name} has no kit in these teams.')
    if build.weapon not in build.kit['weapons'] or weapon_info(build.weapon)[0] != build.kit['weapon_type']:
        raise ValueError(f'{build.weapon} is unsupported for {build.name}.')
    if not 0 <= build.cons <= 6 or not 1 <= build.refinement <= 5:
        raise ValueError(f'{build.name} needs C0 to C6 and a weapon at R1 to R5.')
    if len(build.talents) != 3 or not all(1 <= level <= 10 for level in build.talents):
        raise ValueError(f'{build.name} needs three base talent levels from 1 to 10.')
    if build.exact is None:
        if len(build.mains) != 3 or any(stat not in choices for stat, choices in zip(build.mains, SLOT_STATS)):
            raise ValueError(f'{build.name} has invalid artifact main stats.')
        limits = budget()
        rolls = dict(build.rolls)
        if len(rolls) != len(build.rolls) or sum(rolls.values()) > limits['liquid'] or any(
                key not in ROLL_STATS or not 0 <= count <= limits['max_per_type'] for key, count in rolls.items()):
            raise ValueError(f'{build.name} has invalid artifact substat rolls.')


def stat_inputs(build):
    """Level-90 base stats, static weapon/set effects and artifact stats before timed buffs."""
    kit = build.kit
    base = (HYDRO if kit.get('base_table') == 'hydro' else LUNAR).get(build.name, {}).get('base', {})
    base = {**base, **kit.get('base', {})}
    _, weapon_atk, stat, amount = weapon_info(build.weapon)
    result = {'base_atk': base['atk'] + weapon_atk, 'base_hp': base['hp'], 'base_def': base['def'],
              'cr': .05, 'cd': .50, 'er': 1.}
    for key in ('cr', 'cd', 'em', 'def_pct', 'anemo', 'hp_pct_asc'):
        if key in base:
            out = 'hp_pct' if key == 'hp_pct_asc' else key
            result[out] = result.get(out, 0.) + base[key]
    for key, value in kit.get('ascension', {}).items():
        result[key] = result.get(key, 0.) + value
    result[stat] = result.get(stat, 0.) + amount
    if build.exact is None:
        result['hp_flat'], result['flat'] = 4780., 311.
        for key in build.mains:
            result[key] = result.get(key, 0.) + MAIN_STATS[key]
        fixed = budget()['fixed_per_type']
        for key in ROLL_STATS:
            result[key] = result.get(key, 0.) + (fixed + dict(build.rolls).get(key, 0.)) * roll_value(key)
        result['flat'] += fixed * roll_value('atk_flat')
        result['hp_flat'] += fixed * roll_value('hp_flat')
        result['def_flat'] = fixed * roll_value('def_flat')
        if build.has('Instructor'):
            # Model a 5-star off-piece goblet. The other four pieces are 4-star.
            result['hp_flat'] -= 4780. - 3571.
            result['flat'] -= 311. - 232.
            for key in (build.mains[0], build.mains[2]):
                result[key] -= .25 * MAIN_STATS[key]
            for key in ROLL_STATS:
                result[key] -= .20 * (fixed + dict(build.rolls).get(key, 0.)) * roll_value(key)
    else:
        for key, value in build.exact.items():
            result[key] = result.get(key, 0.) + value
    for name, count in build.sets:
        if count >= 2:
            for key, value in SET_DATA.get(name, {}).items():
                result[key] = result.get(key, 0.) + value
    return result


def gear_variants(build):
    """One field at a time, for a bounded coordinate search over the selected weapon."""
    kit = build.kit
    for name in kit['sets']:
        if build.sets != ((name, 4),):
            yield replace(build, sets=((name, 4),))
    scale = kit['scale']
    for i, options in enumerate(((scale, 'er', 'em'), (scale, kit['element'], 'em'), ('cr', 'cd', scale))):
        for stat in dict.fromkeys(options):
            if stat != build.mains[i]:
                yield replace(build, mains=build.mains[:i] + (stat,) + build.mains[i + 1:])
    # ER is simulated, so a higher-Energy profile competes directly with offensive rolls.
    for er in (0, 4, 8, 10):
        rem = 20 - er - 10
        rolls = ((scale, 10), ('cr', rem // 2), ('cd', rem - rem // 2), ('er', er))
        yield replace(build, rolls=tuple((stat, amount) for stat, amount in rolls if amount))
        for cr in (4, 8, 10):
            cd = min(10, 20 - er - cr)
            rolls = ((scale, 20 - er - cr - cd), ('cr', cr), ('cd', cd), ('er', er))
            yield replace(build, rolls=tuple((stat, amount) for stat, amount in rolls if amount))
