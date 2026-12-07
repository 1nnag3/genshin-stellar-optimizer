"""Shared numeric enums and character-element lookup tables."""

CRYO, ELECTRO, ANEMO, HYDRO, NEUTRAL = 0, 1, 2, 3, 4
TALENT, STELLAR, SWIRL_REACTION, VORTEX, ORDINARY_SWIRL, SUPERCONDUCT = 0, 1, 2, 3, 4, 5
GROUP = {'na': 0, 'skill': 1, 'burst': 2, 'none': 3}  # 'none': damage with no NA/Skill/Burst tag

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
    # Electro
    'Danica': ELECTRO,
    'Yae': ELECTRO,
    'Mitya': ELECTRO,
    'Alyosha': ELECTRO,
    'Valeriy': ELECTRO,
    'Beidou': ELECTRO,
    'Cyno': ELECTRO,
    # Anemo
    'Vesna': ANEMO,
    'Faruzan': ANEMO,
    'Sucrose': ANEMO,
    'Mizuki': ANEMO,
    # Hydro
    'Vody': HYDRO,
}

ELEMENT_NAMES = {
    CRYO: 'Cryo',
    ELECTRO: 'Electro',
    ANEMO: 'Anemo',
    HYDRO: 'Hydro',
    NEUTRAL: 'Neutral',
}
