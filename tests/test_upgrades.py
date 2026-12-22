"""Unit tests for gdu.upgrades: artifact projection, leveling priority, Elixir crafts, talent ROI, and stop policy."""
from dataclasses import replace

import pytest

from gdu import inventory as inv, owned, upgrades as U
from gdu.evaluate import Gear
from gdu.optimizer import FightContext
from gdu.rotation import BASELINE, Member, Plan, standard_plan


def _synthetic_team_and_export():
    members = sorted([Member('Odette', 2), Member('Sandrone', 2, True), Member('Vody', 2, True), Member('Yae', 1)],
                     key=lambda m: m.name)
    plan = standard_plan(members)
    sc = replace(BASELINE, account=True, free_beams=True, fight_seconds=25.)
    sets = {'Odette': 'NoblesseOblige', 'Sandrone': 'DisenchantmentInDeepShadow',
            'Vody': 'TenacityOfTheMillelith', 'Yae': 'GildedDreams'}
    weapons = {'Odette': 'Favonius Sword', 'Sandrone': 'A Teaspoon of Transcendence',
               'Vody': 'Hymn of the Maelstrom', 'Yae': "Kagura's Verity"}
    mains = [('flower', 'hp'), ('plume', 'atk'), ('sands', 'atk_'), ('goblet', 'atk_'), ('circlet', 'critRate_')]
    arts = []
    for m in members:
        loc = 'YaeMiko' if m.name == 'Yae' else ('Vodyanitsa' if m.name == 'Vody' else m.name)
        for slot, main in mains:
            arts.append({
                'id': f'{m.name}_{slot}',
                'setKey': sets[m.name],
                'slotKey': slot,
                'mainStatKey': main,
                'rarity': 5,
                'level': 20,
                'location': loc,
                'substats': [{'key': 'hp', 'value': 600.0}, {'key': 'atk_', 'value': 6.0},
                             {'key': 'critRate_', 'value': 3.5}, {'key': 'enerRech_', 'value': 11.0}],
            })
    # Add a strong unlevelled +0 flower for Sandrone's set.
    arts.append({
        'id': 'cand_strong_flower',
        'setKey': 'DisenchantmentInDeepShadow',
        'slotKey': 'flower',
        'mainStatKey': 'hp',
        'rarity': 5,
        'level': 0,
        'location': '',
        'substats': [
            {'key': 'critRate_', 'value': 3.9},
            {'key': 'critDMG_', 'value': 7.8},
            {'key': 'atk_', 'value': 5.8},
            {'key': 'eleMas', 'value': 23.0},
        ],
    })
    # And a weak unlevelled +16 4-line pure-DEF/low-flat flower strictly worse than every worn flower.
    arts.append({
        'id': 'cand_weak_flower',
        'setKey': 'DisenchantmentInDeepShadow',
        'slotKey': 'flower',
        'mainStatKey': 'hp',
        'rarity': 5,
        'level': 16,
        'location': '',
        'substats': [
            {'key': 'def', 'value': 40.0},
            {'key': 'def_', 'value': 18.0},
            {'key': 'hp', 'value': 200.0},
            {'key': 'atk', 'value': 14.0},
        ],
    })
    export = {'format': 'GOOD', 'version': 3, 'characters': [], 'weapons': [], 'artifacts': arts}
    pool = {p.id: p for p in inv.inventory(export)}
    worn = [[pool[f'{m.name}_{slot}'] for slot, _ in mains] for m in members]
    gear = [inv.gear_for(weapons[m.name], row) for m, row in zip(members, worn)]
    state = U.TeamState(members, plan, sc, gear, worn)
    return state, export


def test_project_piece_handles_three_and_four_line_artifacts():
    three_line = {
        'setKey': 'NoblesseOblige', 'slotKey': 'flower', 'mainStatKey': 'hp', 'rarity': 5, 'level': 0,
        'substats': [{'key': 'critRate_', 'value': 3.5}, {'key': 'critDMG_', 'value': 7.0}, {'key': 'atk_', 'value': 5.0}],
        'unactivatedSubstats': [{'key': 'enerRech_', 'value': 5.5}],
    }
    proj3 = U.project_piece(three_line, target_level=20)
    assert proj3['level'] == 20 and proj3['unactivatedSubstats'] == []
    assert len(proj3['substats']) == 4
    # 3-line piece opens 4th line at +4, then 4 upgrades split evenly (+1 average roll each).
    subs3 = {s['key']: s['value'] for s in proj3['substats']}
    assert subs3['critRate_'] == pytest.approx(3.5 + 0.85 * U.max_good_rolls()['critRate_'])
    assert subs3['enerRech_'] == pytest.approx(5.5 + 0.85 * U.max_good_rolls()['enerRech_'])

    four_line = {**three_line, 'substats': [*three_line['substats'], {'key': 'enerRech_', 'value': 5.5}],
                 'unactivatedSubstats': []}
    proj4 = U.project_piece(four_line, target_level=20)
    subs4 = {s['key']: s['value'] for s in proj4['substats']}
    # 4-line piece gets 5 upgrades (+1.25 average rolls each).
    assert subs4['critRate_'] == pytest.approx(3.5 + 1.25 * 0.85 * U.max_good_rolls()['critRate_'])


def test_elixir_piece_expected_roll_totals_and_validation():
    piece = U.elixir_piece('DisenchantmentInDeepShadow', 'goblet', 'cryo_dmg_', ('critRate_', 'critDMG_'), four_line_rate=0.0)
    subs = {s['key']: s['value'] for s in piece['substats']}
    max_r = U.max_good_rolls()
    assert subs['critRate_'] == pytest.approx(2.5 * 0.85 * max_r['critRate_'])
    assert subs['critDMG_'] == pytest.approx(2.5 * 0.85 * max_r['critDMG_'])
    assert 'cryo_dmg_' not in subs
    with pytest.raises(ValueError):
        U.elixir_piece('NoblesseOblige', 'circlet', 'critRate_', ('critRate_', 'critDMG_'))


def test_leveling_priority_talent_roi_and_elixir_craft_on_synthetic_team():
    state, export = _synthetic_team_and_export()
    ranked = U.rank_leveling_candidates([state], export, min_gain=0.001)
    assert ranked
    assert ranked[0]['artifact_id'] == 'cand_strong_flower'
    assert ranked[0]['gain'] > 0.01
    assert all(r['artifact_id'] != 'cand_weak_flower' for r in ranked)

    with owned.override(talents={'Sandrone': {'na': 6, 'skill': 6, 'burst': 6}}):
        talents = U.rank_talent_upgrades([state], target_level=10)
    san_row = next(r for r in talents if r['character'] == 'Sandrone')
    assert san_row['gain'] > 0.10

    crafted = U.rank_elixir_crafts([state], count=1, top_alternatives=2)
    assert len(crafted['rounds']) == 1
    first = crafted['rounds'][0]
    assert first['gain'] > 0.02
    assert crafted['end_dps'][0] > crafted['start_dps'][0]
    assert len(first['alternatives']) <= 2


def test_optimal_level_policy_supports_cv_and_stat_weighted_modes():
    cv_policy = U.optimal_level_policy(target_cv=35.0, samples=10_000, seed=42)
    assert cv_policy['mode'] == 'cv'
    assert 1e5 < cv_policy['exp_per_success'] < 5e7
    assert cv_policy['keep_thresholds_cv'][16][2] is not None

    weighted = U.optimal_level_policy(
        stat_weights={'em': 100., 'er': 5000., 'cr': 3000.},
        target_rolls=5.0,
        samples=10_000,
        seed=42,
    )
    assert weighted['mode'] == 'weighted'
    assert weighted['exp_per_success'] > ARTIFACT_EXP_MIN
    assert 'eleMas' in weighted['relative_roll_weights']


ARTIFACT_EXP_MIN = U.ARTIFACT_EXP[20]
