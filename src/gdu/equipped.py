"""Read equipped items from GOOD without replacing the theoretical account model."""
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
import json
import math
from pathlib import Path
from tempfile import NamedTemporaryFile

from .data import ROOT, artifacts, character
from .evaluate import Gear
from .owned import GOOD_KEY, norm
from .weapons import owned_weapons, refinement, weapon_data


INVENTORY = ROOT / 'app/data/equipped_good.json'
SET_KEYS = {norm(v['name'].split(' (ID')[0]): k for k, v in artifacts()['sets'].items()}
STAT_KEYS = {'hp': 'hp_flat', 'atk': 'flat', 'def': 'def_flat', 'hp_': 'hp_pct',
             'atk_': 'atk_pct', 'def_': 'def_pct', 'eleMas': 'em', 'enerRech_': 'er',
             'critRate_': 'cr', 'critDMG_': 'cd', 'heal_': 'healing', 'physical_dmg_': 'phys'}
ELEMENTS = ('anemo', 'cryo', 'dendro', 'electro', 'geo', 'hydro', 'pyro')
STAT_KEYS.update({f'{e}_dmg_': e for e in ELEMENTS})
SLOTS = {
    'flower': {'hp'}, 'plume': {'atk'}, 'sands': {'hp_', 'atk_', 'def_', 'enerRech_', 'eleMas'},
    'goblet': {'hp_', 'atk_', 'def_', 'eleMas', 'physical_dmg_', *(f'{e}_dmg_' for e in ELEMENTS)},
    'circlet': {'hp_', 'atk_', 'def_', 'eleMas', 'critRate_', 'critDMG_', 'heal_'},
}


@lru_cache(maxsize=1)
def main_stat_table():
    path = ROOT / 'data/unified/artifacts/good_main_stats.json'
    return json.loads(path.read_text(encoding='utf-8'))['rarities']


def artifact_stats(piece):
    key = piece.get('mainStatKey')
    slot = piece.get('slotKey')
    if slot not in SLOTS or key not in SLOTS[slot]:
        raise ValueError(f'Invalid artifact main stat {key!r} for {slot!r}.')
    level = piece.get('level')
    table_key = 'elemental_dmg_' if STAT_KEYS[key] in ELEMENTS else key
    table = main_stat_table().get(str(piece.get('rarity')), {}).get(table_key, [])
    if type(level) is not int or not 0 <= level < len(table):
        raise ValueError(f'Invalid artifact level {level!r} for rarity {piece.get("rarity")!r}.')
    main = table[level]
    stats = Counter({STAT_KEYS[key]: math.floor(main + .5) if key == 'eleMas' else main})
    for sub in piece.get('substats', []):
        substat = sub.get('key')
        if not substat:
            continue
        value = sub.get('value')
        if substat not in STAT_KEYS or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
            raise ValueError(f'Invalid artifact substat {substat!r} or value {value!r}.')
        stats[STAT_KEYS[substat]] += value / 100 if substat.endswith('_') else value
    return stats


def validate_good(data):
    if not isinstance(data, dict) or data.get('format') != 'GOOD' or data.get('version') not in (1, 2, 3):
        raise ValueError('Choose a GOOD v1–v3 export.')
    for key in ('characters', 'weapons', 'artifacts'):
        rows = data.get(key, [])
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            raise ValueError(f'Invalid GOOD {key} list.')
    return data


def available_export():
    if INVENTORY.is_file():
        return INVENTORY
    return max((ROOT / 'data/account').glob('go_database_*.json'), default=None)


def save_export(data):
    validate_good(data)
    with NamedTemporaryFile(mode='w', encoding='utf-8', dir=INVENTORY.parent, suffix='.tmp', delete=False) as stream:
        temp_path = Path(stream.name)
        try:
            json.dump({key: data[key] for key in ('format', 'version', 'characters', 'weapons', 'artifacts') if key in data}, stream)
            stream.close()
            temp_path.replace(INVENTORY)
        finally:
            stream.close()
            temp_path.unlink(missing_ok=True)


@dataclass
class Loadout:
    name: str
    constellation: int
    weapon: dict
    pieces: dict
    stats: Counter

    @property
    def sets(self):
        return Counter(p['setKey'] for p in self.pieces.values())

    def main(self, slot):
        piece = self.pieces.get(slot)
        return STAT_KEYS[piece['mainStatKey']] if piece else '—'


def loadout(data, name):
    key = norm(GOOD_KEY.get(name, name))
    locations = {key, 'traveler'} if name == 'CMC' else {key}
    row = next((c for c in data.get('characters', []) if norm(c.get('key', '')) == key), None)
    if not row:
        raise ValueError(f'{name} is absent from this export.')
    # All three combat engines currently use level-90 character and weapon base stats.
    if row.get('level') != 90 or row.get('ascension') != 6:
        raise ValueError(f'{name} needs a level-90, fully ascended snapshot for this model.')
    weapons = [w for w in data.get('weapons', []) if norm(w.get('location', '')) in locations]
    if len(weapons) != 1 or weapons[0].get('level') != 90 or weapons[0].get('ascension') != 6:
        raise ValueError(f'{name} needs one equipped level-90 weapon in this export.')
    pieces = {}
    stats = Counter()
    for piece in data.get('artifacts', []):
        if norm(piece.get('location', '')) not in locations:
            continue
        slot = piece.get('slotKey')
        if slot in pieces or not piece.get('setKey'):
            raise ValueError(f'{name} has ambiguous artifact equipment at {slot!r}.')
        stats.update(artifact_stats(piece))
        pieces[slot] = piece
    cons = row.get('constellation')
    if type(cons) is not int or not 0 <= cons <= 6:
        raise ValueError(f'{name} has an invalid constellation.')
    return Loadout(name, cons, weapons[0], pieces, stats)


def stellar_gear(loadout, weapon_names):
    name = loadout.name
    weapon_key = loadout.weapon['key']
    weapon_name = weapon_names.get(norm(weapon_key))
    if weapon_name is None:
        raise ValueError(f'{name} equips {weapon_key}, which the Stellar model does not support.')
    weapon = weapon_data(weapon_name)
    # Account mode scales any owned weapon to its imported refinement (gdu.weapons.account_refined / refinement_scale).
    expected = owned_weapons().get(weapon_name, refinement(weapon))
    if loadout.weapon.get('refinement') != expected:
        raise ValueError(f'{name} equips {weapon_name} at R{loadout.weapon.get("refinement")}. '
                         f'The Stellar model uses R{expected}.')
    if weapon['type'] != character(name)['weapon_type']:
        raise ValueError(f'{name} cannot use {weapon_name}.')
    equipped_stats = loadout.stats.copy()
    full_set = ''
    for set_name, count in loadout.sets.items():
        if count < 2:
            continue
        set_key = SET_KEYS.get(norm(set_name))
        if not set_key:
            raise ValueError(f'{name} equips {count} pieces of {set_name}, whose active bonus is unsupported.')
        equipped_stats.update(artifacts()['sets'][set_key]['piece2'])
        if count >= 4:
            full_set = set_key
    return Gear(weapon_name, full_set, loadout.main('sands'), loadout.main('goblet'),
                loadout.main('circlet'), artifact_stats=dict(equipped_stats))
