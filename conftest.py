"""Test-wide example account, so the tests never depend on whichever GOOD export is imported locally.

It is a made-up example account: the characters below, a set of limited five-stars, a few weapon-banner four-stars,
R1 battle-pass weapons and the common gacha four-stars at R5.
"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT / 'src')]

EXAMPLE_CHARACTERS = {'Sandrone': (2, True), 'Odette': (2, False), 'Yae': (1, False), 'Vesna': (1, True), 'Vody': (2, True),
                      'Qiqi': (2, False), 'Diona': (6, False), 'Alyosha': (6, False), 'CMC': (6, False), 'Faruzan': (6, False),
                      'Valeriy': (6, False), 'Beidou': (6, False), 'Sucrose': (6, False)}


def example_weapons():
    from gdu.data import weapons
    own = {w['name']: 1 for w in weapons()['alternatives'] if w['class'] == 'limited_5star'}
    own.update({'Splendor of Tranquil Waters': 1, 'A Thousand Blazing Suns': 1, 'Mistsplitter Reforged': 1,
                'New Bough': 1, "Winter's Heavy Heart": 1, 'Wandering Evenstar': 3, 'Makhaira Aquamarine': 1,
                'Jade Vista': 1, 'Frostbreath': 1, 'Exaiphanes Blade': 5})
    # Common gacha and craftable four-stars, as most accounts own them (account mode only uses owned weapons).
    for w in ('Favonius Sword', 'Favonius Greatsword', 'Favonius Lance', 'Favonius Codex', 'Favonius Warbow',
              'Sacrificial Sword', 'Sacrificial Greatsword', 'Sacrificial Fragments', 'Sacrificial Bow', 'The Widsith',
              'The Stringless', 'The Flute', "Lion's Roar", 'Eye of Perception', 'Thrilling Tales of Dragon Slayers',
              'Prototype Amber', 'Prototype Archaic', 'Sacrificial Jade', 'Harbinger of Dawn'):
        own[w] = 5
    return own


EXAMPLE_COPIES = {'Favonius Sword': 3, 'Favonius Greatsword': 3, 'Favonius Lance': 3, 'Favonius Codex': 3,
                  'Favonius Warbow': 3, 'Sacrificial Sword': 2, 'Sacrificial Greatsword': 2, 'Sacrificial Fragments': 2,
                  'Sacrificial Bow': 2, 'The Widsith': 2, 'Thrilling Tales of Dragon Slayers': 2}


@pytest.fixture(autouse=True)
def example_account(monkeypatch):
    from gdu import owned
    monkeypatch.setattr(owned, 'characters', lambda: dict(EXAMPLE_CHARACTERS))
    weapons = example_weapons()
    monkeypatch.setattr(owned, 'weapons', lambda: dict(weapons))
    monkeypatch.setattr(owned, 'weapon_copies', lambda: {w: EXAMPLE_COPIES.get(w, 1) for w in weapons})
    monkeypatch.setattr(owned, 'copies_at_refinement', lambda: owned.weapon_copies())
    monkeypatch.setattr(owned, 'talents', lambda: {})   # every character at talent level 10 unless a test sets levels
    yield
