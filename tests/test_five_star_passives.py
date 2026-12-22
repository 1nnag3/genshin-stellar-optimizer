"""Check the five-star passives that need more than one rule (gdu.five_star_passives)."""
import numpy as np
import pytest

from fake_timeline import fake_timeline
from gdu.data import weapons
from gdu.weapons import weapon_effects


def _effects(weapon, times, name='Hu Tao', stat='talent', **extra):
    tl = fake_timeline(times, **extra)
    return weapon_effects(tl, 0, name, weapon)[stat]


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
