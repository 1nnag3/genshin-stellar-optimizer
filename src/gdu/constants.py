"""Shared numeric enums and character-element lookup tables."""
import json
from pathlib import Path

CRYO, ELECTRO, ANEMO, HYDRO, NEUTRAL = 0, 1, 2, 3, 4
PYRO = 5
GEO = 6
DENDRO = 7
TALENT, STELLAR, SWIRL_REACTION, VORTEX, ORDINARY_SWIRL, SUPERCONDUCT = 0, 1, 2, 3, 4, 5
OVERLOADED = 6
# Hits of gdu.mixed_reactions. LUNAR is a character's own Lunar hit, LUNAR_REACTION one shared by the contributors.
BLOOM, HYPERBLOOM, BURGEON, BURNING, ELECTRO_CHARGED, LUNAR, LUNAR_REACTION = 7, 8, 9, 10, 11, 12, 13
TRANSFORMATIVE = (SUPERCONDUCT, OVERLOADED, BLOOM, HYPERBLOOM, BURGEON, BURNING, ELECTRO_CHARGED)
GROUP = {'na': 0, 'skill': 1, 'burst': 2, 'none': 3}  # 'none': damage with no NA/Skill/Burst tag
ATTACK_TYPE = {'normal': 0, 'charged': 1, 'plunge': 2}

# Jubilee passives upgrade specific reactions. Danica and Tsaritsa use their 7.3 beta kits.
STELLAR_CONDUCT_LINCHPINS = frozenset({'Sandrone', 'Odette', 'CMC', 'Tsaritsa', 'Mitya', 'Danica'})
STELLAR_SWIRL_LINCHPINS = frozenset({'Sandrone', 'Odette', 'CMC', 'Tsaritsa', 'Vesna'})

ELEMENT = {
    # Cryo
    'Sandrone': CRYO,
    'Tsaritsa': CRYO,
    'Odette': CRYO,
    'CMC': CRYO,
    'Qiqi': CRYO,
    'Diona': CRYO,
    'Escoffier': CRYO,
    'Wriothesley': CRYO,
    'Shenhe': CRYO,
    'Qingping': CRYO,
    'Chongyun': CRYO,
    'Ganyu': CRYO,
    'Ayaka': CRYO,
    # Electro
    'Danica': ELECTRO,
    'Yae': ELECTRO,
    'Mitya': ELECTRO,
    'Alyosha': ELECTRO,
    'Valeriy': ELECTRO,
    'Beidou': ELECTRO,
    'Cyno': ELECTRO,
    'Keqing': ELECTRO,
    # Anemo
    'Vesna': ANEMO,
    'Faruzan': ANEMO,
    'Sucrose': ANEMO,
    'Mizuki': ANEMO,
    'Xianyun': ANEMO,
    'Xiao': ANEMO,
    # Hydro
    'Vody': HYDRO,
    'Pingmo': HYDRO,
    'Yelan': HYDRO,
    'Furina': HYDRO,
    # Pyro
    'Hu Tao': PYRO,
    'Yanfei': PYRO,
    'Bennett': PYRO,
    'Xiangling': PYRO,
    'Mavuika': PYRO,
    # Geo
    'Zhongli': GEO,
}

ELEMENT_NAMES = {
    CRYO: 'Cryo',
    ELECTRO: 'Electro',
    ANEMO: 'Anemo',
    HYDRO: 'Hydro',
    NEUTRAL: 'Neutral',
    PYRO: 'Pyro',
    GEO: 'Geo',
    DENDRO: 'Dendro',
}


def _add_scripted_elements():
    """Read the elements of the characters described entirely by their data file."""
    codes = {label.lower(): code for code, label in ELEMENT_NAMES.items()}
    folder = Path(__file__).resolve().parents[2] / 'data' / 'unified' / 'characters'
    for path in sorted(folder.glob('*.json')):
        data = json.loads(path.read_text(encoding='utf-8'))
        if 'script' in data:
            ELEMENT.setdefault(data['name'], codes[data['element']])


_add_scripted_elements()

# Characters who become Hexerei after their Witch's Homework (assumed done). Two of them in a team unlock their extra bonuses.
# Source: "Witch's Eve Rite" passives on https://gi.gachabase.net, read 2026-12-21.
HEXEREI = ('Venti', 'Klee', 'Albedo', 'Mona', 'Fischl', 'Razor', 'Sucrose', 'Durin', 'Varka', 'Lohen', 'Prune', 'Nicole')
