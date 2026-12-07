"""Artifact trigger types, cooldowns and stack durations from the KQM Theorycrafting Library."""

from types import SimpleNamespace

import numpy as np
import pytest

from gdu.artifacts import set_effects, team_set_effects
from gdu.constants import GROUP, TALENT


def timeline(names, times, owners=None, groups=None):
    return SimpleNamespace(
        names=names,
        arrays={
            't': np.asarray(times),
            'owner': np.asarray(owners) if owners is not None else np.zeros(len(times)),
            'kind': np.full(len(times), TALENT),
            'group': np.asarray([GROUP[g] for g in groups]) if groups is not None else np.full(len(times), GROUP['na']),
        },
        triggers={},
        other_triggers={},
        swirl_events=[],
        hp_changes={},
        on_field=[],
    )


def test_gilded_dreams_ordinary_reaction_triggers_but_does_not_get_buff():
    tl = timeline(['Mitya', 'Beidou', 'Vody', 'Tsaritsa'], [0., 1., 7., 9., 14., 14., 15.])
    tl.other_triggers['Mitya'] = [0.]
    tl.triggers['Mitya'] = [7., 14.]

    fx = set_effects(tl, 0, 'Mitya', 'GD')

    # The first reaction buffs later hits even off-field. The 7 s trigger cannot extend the buff.
    np.testing.assert_allclose(fx['em'], [0, 100, 100, 0, 0, 0, 100])
    np.testing.assert_allclose(fx['atk'], [0, .14, .14, 0, 0, 0, .14])


def test_scarlet_proof_requires_wearers_stellar_swirl_trigger():
    tl = timeline(['Vesna', 'Faruzan'], [1., 11., 13., 16., 19., 29.])
    tl.triggers['Vesna'] = [0., 18.]
    tl.other_triggers['Vesna'] = [10.]
    tl.swirl_events = [
        {'t': 12., 'event': 'trigger', 'owner': 'Faruzan'},
        {'t': 15., 'event': 'vortex', 'owner': 'Vesna'},
        {'t': 18., 'event': 'trigger', 'owner': 'Vesna'},
    ]

    fx = set_effects(tl, 0, 'Vesna', 'SP')

    np.testing.assert_allclose(fx['cr'], [0, 0, 0, 0, .16, 0])
    np.testing.assert_allclose(fx['sw_only_stellar'], [0, 0, 0, 0, .40, 0])


def test_marechaussee_refreshes_all_stacks_and_cannot_gain_them_off_field():
    tl = timeline(['Wriothesley'], [.5, 6.5, 7.5, 9.1, 13.1])
    tl.hp_changes['Wriothesley'] = [1., 4., 4., 7., 13.]
    tl.on_field = [(0., 5., 'Wriothesley'), (12., 15., 'Wriothesley')]

    fx = set_effects(tl, 0, 'Wriothesley', 'MH')

    # Simultaneous on-field changes add two stacks. The off-field change at 7 s does not refresh them.
    np.testing.assert_allclose(fx['cr'], [0, .36, .36, 0, .12])


@pytest.mark.parametrize(('name', 'crit'), [('Sucrose', .20), ('Qiqi', 0), ('Diona', 0)])
def test_rising_winds_needs_attack_and_completed_witchs_homework_for_crit(name, crit):
    tl = timeline(
        [name, 'Odette'], [0., 2., 4., 7., 9., 9.2],
        owners=[0, 1, 0, 1, 0, 1],
        groups=['skill', 'na', 'none', 'na', 'burst', 'na'],
    )

    fx = set_effects(tl, 0, name, 'RW', full_self=True)

    # An artifact holder's reaction damage at 4 s does not extend the Skill proc beyond 6 s.
    np.testing.assert_allclose(fx['atk'][[1, 3, 5]], [.25, 0, .25])
    np.testing.assert_allclose(fx['cr'][[1, 3, 5]], [crit, 0, crit])


def test_tenacity_respects_each_wearers_proc_cooldown_without_stacking():
    tl = timeline(
        ['Vody', 'Escoffier', 'Vesna'], [0., .2, .3, .4, 3.1, 3.4],
        owners=[0, 0, 1, 2, 2, 2],
        groups=['skill', 'skill', 'skill', 'na', 'na', 'na'],
    )
    tom = SimpleNamespace(artifact_set='ToM')
    filler = SimpleNamespace(artifact_set='ATK2')

    single = team_set_effects(tl, [tom, filler, filler])
    double = team_set_effects(tl, [tom, tom, filler])

    assert single['atk'][4] == 0
    np.testing.assert_allclose(double['atk'][3:], [.20, .20, 0])
