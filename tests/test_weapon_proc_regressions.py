"""Focused attack, reaction, and duration tests for audited weapon passives."""
from types import SimpleNamespace

import numpy as np

from gdu import weapons
from gdu.constants import CRYO, NEUTRAL, STELLAR, TALENT


def timeline(times, names, **overrides):
    count = len(times)
    arrays = {
        't': np.array(times),
        'owner': np.zeros(count, dtype=int),
        'active_owner': np.zeros(count, dtype=int),
        'group': np.zeros(count, dtype=int),
        'kind': np.full(count, TALENT),
        'element': np.full(count, CRYO),
        'reaction': np.zeros(count),
        'in_field': np.ones(count),
    }
    arrays.update({key: np.array(value) for key, value in overrides.items()})
    return SimpleNamespace(names=names, arrays=arrays, casts=[], triggers={}, swirl_triggers={},
                           other_triggers={}, on_field=[], labels=np.full(count, 'Normal'))


def test_starsealed_earns_stacks_from_party_reactions_and_resets_on_recast():
    tl = timeline([0., 1., 1.1, 3.1, 5., 5.1, 6.], ['Mitya', 'Qiqi'])
    tl.casts = [('Mitya', 'skill', 0.), ('Mitya', 'skill', 5.)]
    tl.triggers = {'Qiqi': [1., 3.]}
    tl.other_triggers = {'Mitya': [2., 5.4]}
    output = weapons.weapon_effects(tl, 0, 'Mitya', 'Starsealed Edict')
    np.testing.assert_allclose(output['em'], [48., 48., 72., 120., 48., 48., 72.])
    np.testing.assert_allclose(output['stellar_cd'], [0., 0., .12, .36, 0., 0., .12])


def test_astral_vulture_requires_swirl_and_counts_different_element_teammates():
    tl = timeline([0., 1., 2.], ['Tsaritsa', 'Sandrone', 'Vody', 'Yae'], group=[0, 2, 0])
    tl.labels = np.array(['Tsaritsa: Charged Attack', 'Tsaritsa: Burst', 'Tsaritsa: Normal'])
    tl.triggers = {'Tsaritsa': [0.]}
    weapon = "Astral Vulture's Crimson Plumage"
    output = weapons.weapon_effects(tl, 0, 'Tsaritsa', weapon)
    np.testing.assert_allclose(output['atk'], [0., 0., 0.])
    np.testing.assert_allclose(output['talent'], [.48, .24, 0.])
    tl.swirl_triggers = {'Tsaritsa': [1.]}
    output = weapons.weapon_effects(tl, 0, 'Tsaritsa', weapon)
    np.testing.assert_allclose(output['atk'], [0., .24, .24])


def test_blazing_suns_extension_rate_cap_and_element_requirement():
    tl = timeline([0., 1., 1.1, 2., 3., 7., 11.9, 12.1], ['Sandrone'],
                  group=[1, 0, 0, 0, 0, 1, 2, 2],
                  element=[CRYO, CRYO, CRYO, NEUTRAL, CRYO, CRYO, CRYO, CRYO],
                  kind=[TALENT, STELLAR, STELLAR, TALENT, STELLAR, TALENT, TALENT, TALENT])
    tl.casts = [('Sandrone', 'skill', 0.)]
    weapon = 'A Thousand Blazing Suns'
    output = weapons.weapon_effects(tl, 0, 'Sandrone', weapon)
    np.testing.assert_allclose(output['atk'], [.28] * 6 + [0., 0.])
    tl.arrays['group'][5] = 0
    output = weapons.weapon_effects(tl, 0, 'Sandrone', weapon)
    np.testing.assert_allclose(output['atk'], [.28] * 7 + [0.])


def test_teaspoon_cannot_gain_multiple_stacks_from_fast_hits():
    tl = timeline([0., .1, .2, .4], ['Sandrone'])
    tl.labels = np.full(4, 'Sandrone: Sweeping fire')
    output = weapons.weapon_effects(tl, 0, 'Sandrone', 'A Teaspoon of Transcendence')
    np.testing.assert_allclose(output['stellar'], [.16, .16, .32, .48])


def test_torrents_enhancement_cannot_leak_into_a_new_measure():
    times = np.array([14., 17., 18., 20., 21., 35.])
    assert weapons.torrents_enhanced(times, [0., 18.], [14., 21.], 15.).tolist() == [
        True, False, False, False, True, False,
    ]
    assert weapons.torrents_enhanced(times, [0., 15., 30.], [14.], 15.).all()


def test_latest_millennial_attack_buff_replaces_earlier_stronger_one(monkeypatch):
    tl = timeline([0., .25, .5, .75, 2., 3., 4., 13.], ['Odette', 'Tsaritsa'],
                  owner=[1, 1, 1, 1, 0, 0, 0, 0], group=[1, 1, 1, 1, 2, 0, 2, 0])
    tl.other_triggers = {'Odette': [2., 3.]}
    gear = [SimpleNamespace(weapon='Freedom-Sworn'), SimpleNamespace(weapon='Elegy for the End')]
    output = {name: {stat: np.zeros(8) for stat in ['atk_pct', 'em', 'talent']} for name in tl.names}
    monkeypatch.setattr(weapons, 'owned_weapons', lambda: {'Elegy for the End': 5})
    weapons.apply_team_weapon_effects(tl, gear, output, SimpleNamespace(account=True), tl.arrays['t'])
    for stats in output.values():
        np.testing.assert_allclose(stats['atk_pct'], [0., 0., 0., .40, .40, .20, .20, .20])
        np.testing.assert_allclose(stats['em'], [0., 0., 0., 200., 200., 200., 200., 0.])
        np.testing.assert_allclose(stats['talent'], [0., 0., 0., 0., 0., .16, 0., .16])
