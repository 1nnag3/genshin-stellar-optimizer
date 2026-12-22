"""Check the five-star passives that need more than one rule (gdu.five_star_passives) and the bonuses weapons give to teammates."""
import numpy as np
import pytest

from fake_timeline import fake_timeline
from gdu import passives
from gdu.constants import GEO, PYRO
from gdu.data import character, scripted_names, weapons
from gdu.weapons import signature_of, weapon_data, weapon_effects


def _effects(weapon, times, name='Hu Tao', stat='talent', **extra):
    tl = fake_timeline(times, **extra)
    return weapon_effects(tl, 0, name, weapon)[stat]


def test_every_signature_is_in_the_weapon_data_and_fits():
    for name in scripted_names():
        signature = signature_of(name)
        if signature:
            assert weapon_data(signature)['type'] == character(name)['weapon_type'], name


def test_limited_five_stars_are_listed_once():
    names = [w['name'] for w in weapons()['alternatives']] + list(weapons()['signature_weapons'])
    assert len(names) == len(set(names))


def test_haran_turns_teammates_skills_into_normal_damage():
    casts = [('Bennett', 'skill', 1.), ('Bennett', 'skill', 2.), ('Bennett', 'skill', 3.), ('Hu Tao', 'skill', 4.)]
    bonus = _effects('Haran Geppaku Futsu', [3.5, 5., 12.5], names=('Hu Tao', 'Bennett'), casts=casts)
    # The 12% Elemental DMG Bonus is always there. Two stacks of 20% are kept at most, for eight seconds.
    assert bonus == pytest.approx([.12, .52, .12])


def test_disaster_and_remorse_keeps_itself_going_until_the_path_ends():
    times = [.5 * k for k in range(1, 50)]
    bonus = _effects('Disaster and Remorse', times, casts=[('Hu Tao', 'skill', 0.)])
    # Normal hits only extend the Skill and Burst bonus, so their own bonus ends after three seconds.
    assert bonus[np.array(times) <= 3.] == pytest.approx(.40)
    assert not bonus[np.array(times) > 3.].any()


def test_disaster_and_remorse_grows_with_two_hexerei_characters():
    names = ('Lohen', 'Nicole')
    tl = fake_timeline([1.], names=names, casts=[('Lohen', 'skill', 0.)])
    assert weapon_effects(tl, 0, 'Lohen', 'Disaster and Remorse')['talent'] == pytest.approx([.70])


def test_daybreak_fades_every_second_and_grows_with_hits():
    bonus = _effects('The Daybreak Chronicles', [0., 4., 5.])
    # Full at the start, 0.6 - 0.4 after four seconds, then one hit adds 0.1 and a second takes it away again.
    assert bonus == pytest.approx([.60, .20, .20])


def test_tulaytullah_counts_seconds_and_hits_up_to_its_limit():
    bonus = _effects("Tulaytullah's Remembrance", [.5, 1.5, 2.5, 8.5], casts=[('Hu Tao', 'skill', 0.)])
    assert bonus == pytest.approx([0., .048 * 3, .048 * 6, .048 * 10])


def test_surfs_up_loses_a_stack_per_normal_hit():
    bonus = _effects("Surf's Up", [1., 2., 3., 20.], casts=[('Hu Tao', 'skill', 0.)], scroll_reactions=[])
    # The hit after one second uses a stack. The next one only does so 1.5 s later.
    assert bonus == pytest.approx([.48, .36, .36, 0.])


def test_verdict_loses_its_seals_after_a_skill_hit():
    crystallize = [(0., 'Hu Tao', 'geo', 'pyro', False), (1.5, 'Hu Tao', 'geo', 'pyro', False)]
    bonus = _effects('Verdict', [2., 2.1, 3.], group='skill', scroll_reactions=crystallize)
    assert bonus == pytest.approx([.36, .36, 0.])


def test_polar_star_counts_attack_types():
    assert _effects('Polar Star', [0., 1.], stat='atk') == pytest.approx([0., .10])


def test_bond_of_life_weapon_reads_its_size():
    levels = {'Hu Tao': [(1., .25), (2., .5), (3., 0.)]}
    bonus = _effects("Crimson Moon's Semblance", [.5, 1.5, 2.5, 3.5], bond_levels=levels)
    assert bonus == pytest.approx([0., .12, .36, 0.])


def test_team_bonus_reaches_only_the_active_teammate_and_copies_do_not_stack():
    tl = fake_timeline([1.], group='burst', names=('Durin', 'Bennett', 'Xiangling'), active=1)
    tl.arrays['t'] = np.array([1., 2.])
    for key in ('owner', 'kind', 'group', 'element', 'active_owner', 'attack_type', 'aura'):
        tl.arrays[key] = np.repeat(tl.arrays[key], 2)
    stats = {name: {'atk_pct': np.zeros(2)} for name in tl.names}
    rules = passives.weapon_rules('Athame Artis')
    passives.apply_team_rules(tl, [(0, rules, 1), (0, rules, 1)], stats)
    assert stats['Bennett']['atk_pct'] == pytest.approx([0., .16])
    assert not stats['Durin']['atk_pct'].any() and not stats['Xiangling']['atk_pct'].any()


def test_team_bonus_that_grows_with_attack_is_capped():
    tl = fake_timeline([1.], names=('Nicole', 'Bennett'), casts=[('Nicole', 'shield', 0.)], active=1)
    stats = {'Nicole': {'atk': np.array([4000.]), 'talent': np.zeros(1)}, 'Bennett': {'atk': np.array([1000.]), 'talent': np.zeros(1)}}
    holders = [(0, passives.weapon_rules("Angelos' Heptades"), 1)]
    passives.apply_team_rules(tl, holders, stats)
    assert not stats['Bennett']['talent'].any()
    passives.apply_team_rules(tl, holders, stats, after_atk=True)
    assert stats['Bennett']['talent'] == pytest.approx([.26])


def test_active_geo_hits_double_uraku():
    tl = fake_timeline([0., 1.], element=GEO, group='skill', names=('Chiori',))
    assert weapon_effects(tl, 0, 'Chiori', 'Uraku Misugiri')['talent'] == pytest.approx([.24, .48])
    tl = fake_timeline([0., 1.], element=PYRO, group='skill', names=('Chiori',))
    assert weapon_effects(tl, 0, 'Chiori', 'Uraku Misugiri')['talent'] == pytest.approx([.24, .24])


def test_same_element_count_for_the_first_great_magic():
    tl = fake_timeline([0.], names=('Lyney', 'Bennett', 'Kazuha'))
    assert weapon_effects(tl, 0, 'Lyney', 'The First Great Magic')['atk'] == pytest.approx([.32])
