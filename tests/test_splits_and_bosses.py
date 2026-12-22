"""Tests for 7.4/7.5/Glacial Wolf unified boss adapters, gdu.teams.optimize_good, and gdu.splits."""
from dataclasses import replace
import json

import pytest

from gdu import cli, splits as SP, stygian as ST, teams as TM
from gdu.optimizer import FightContext, initial_gear
from gdu.rotation import BASELINE, Member, default_plan
from gdu.stygian_74 import Devourer, UndyingDerivative, derivative_outcome, devourer_outcome
from gdu.teams.stygian import dire_estimates


def _good_export_with_flins_and_stellar():
    def arts(loc, set_key, *, cr=10.0, cd=20.0):
        return [
            {'id': f'{loc}_{slot}', 'setKey': set_key, 'slotKey': slot, 'mainStatKey': main,
             'rarity': 5, 'level': 20, 'location': loc,
             'substats': [{'key': 'critRate_', 'value': cr}, {'key': 'critDMG_', 'value': cd}, {'key': 'enerRech_', 'value': 12.0}]}
            for slot, main in (('flower', 'hp'), ('plume', 'atk'), ('sands', 'atk_'), ('goblet', 'atk_'), ('circlet', 'critRate_'))
        ]

    characters = [
        {'key': key, 'level': 90, 'ascension': 6, 'constellation': cons, 'talent': {'auto': 10, 'skill': 10, 'burst': 10}}
        for key, cons in (
            ('Flins', 0), ('Ineffa', 0), ('Columbina', 0), ('Sucrose', 6),
            ('Sandrone', 2), ('Odette', 2), ('YaeMiko', 1), ('Vodyanitsa', 2),
        )
    ]
    weapons = [
        {'key': 'BloodsoakedRuins', 'level': 90, 'ascension': 6, 'refinement': 1, 'location': 'Flins'},
        {'key': 'FracturedHalo', 'level': 90, 'ascension': 6, 'refinement': 1, 'location': 'Ineffa'},
        {'key': 'SacrificialJade', 'level': 90, 'ascension': 6, 'refinement': 5, 'location': 'Columbina'},
        {'key': 'AThousandFloatingDreams', 'level': 90, 'ascension': 6, 'refinement': 1, 'location': 'Sucrose'},
        {'key': 'ATeaspoonOfTranscendence', 'level': 90, 'ascension': 6, 'refinement': 1, 'location': 'Sandrone'},
        {'key': 'FavoniusSword', 'level': 90, 'ascension': 6, 'refinement': 5, 'location': 'Odette'},
        {'key': 'TheWidsith', 'level': 90, 'ascension': 6, 'refinement': 5, 'location': 'YaeMiko'},
        {'key': 'HymnOfTheMaelstrom', 'level': 90, 'ascension': 6, 'refinement': 1, 'location': 'Vodyanitsa'},
    ]
    artifacts = (
        arts('Flins', 'NightOfTheSkysUnveiling', cr=6.0, cd=12.0)
        + arts('Ineffa', 'SilkenMoonsSerenade', cr=6.0, cd=12.0)
        + arts('Columbina', 'AubadeOfMorningstarAndMoon', cr=6.0, cd=12.0)
        + arts('Sucrose', 'ViridescentVenerer', cr=6.0, cd=12.0)
        + arts('Sandrone', 'DisenchantmentInDeepShadow')
        + arts('Odette', 'NoblesseOblige')
        + arts('YaeMiko', 'GildedDreams')
        + arts('Vodyanitsa', 'TenacityOfTheMillelith')
        + [
            # Strong spare off-piece flower for Flins to pick up during optimize_good.
            {'id': 'spare_mega_flower', 'setKey': 'NightOfTheSkysUnveiling', 'slotKey': 'flower', 'mainStatKey': 'hp',
             'rarity': 5, 'level': 20, 'location': '',
             'substats': [{'key': 'critRate_', 'value': 18.0}, {'key': 'critDMG_', 'value': 35.0}, {'key': 'atk_', 'value': 15.0}]},
        ]
    )
    return {'format': 'GOOD', 'version': 3, 'characters': characters, 'weapons': weapons, 'artifacts': artifacts}


def test_derivative_devourer_and_glacial_wolf_work_across_both_engines():
    members = sorted([Member('Odette', 2), Member('Sandrone', 2, True), Member('Vody', 2, True), Member('Yae', 1)],
                     key=lambda m: m.name)
    ctx = FightContext(members, default_plan(members), BASELINE)
    gear = initial_gear(ctx)
    ev = ctx.ev(gear)

    d0 = ST.derivative(ev, gear, hits_taken=0)
    d6 = ST.derivative(ev, gear, hits_taken=6)
    assert d0['damage'] > 0
    if d0['kill'] is not None and d6['kill'] is not None:
        assert d6['kill'] >= d0['kill']

    fast = ST.devourer(ev, gear, paralyze_s=10.)
    fail = ST.devourer(ev, gear, paralyze_s=None)
    assert fast['damage'] >= fail['damage']

    # Direct synthetic check for UndyingDerivative & Devourer kill logic.
    times = [float(i) for i in range(1, 120)]
    big_hit = derivative_outcome(times, lambda res: [1_000_000.] * len(times), [True] * len(times), boss=UndyingDerivative())
    assert big_hit['kill'] is not None and big_hit['kill'] < 80.
    big_dev = devourer_outcome(times, lambda res: [1_000_000.] * len(times), paralyze_s=10., boss=Devourer())
    assert big_dev['kill'] is not None and big_dev['kill'] < 60.

    # Specialized Flins team scores all unified Dire bosses including Glacial Wolf and Wavebinder.
    flins_res = TM.simulate('flins')
    est = dire_estimates(flins_res)
    assert set(est) == {'Chizhang', 'Ancient Tree', 'Derivative', 'Devourer', 'Glacial Wolf', 'Wavebinder'}
    assert est['Glacial Wolf']['break_s'] is not None
    assert est['Wavebinder']['damage'] > 0


def test_teams_optimize_good_improves_dps_and_respects_banned_ids():
    export = _good_export_with_flins_and_stellar()
    opt_free = TM.optimize_good('flins', export, seconds=30., max_sweeps=2)
    assert opt_free['dps'] > opt_free['start_dps']
    assert 'spare_mega_flower' in opt_free['used_ids']

    opt_banned = TM.optimize_good('flins', export, banned_ids={'spare_mega_flower'}, seconds=30., max_sweeps=2)
    assert 'spare_mega_flower' not in opt_banned['used_ids']
    assert opt_banned['dps'] <= opt_free['dps']


def test_evaluate_split_combines_stellar_and_specialized_and_rejects_overlap(tmp_path, capsys):
    export = _good_export_with_flins_and_stellar()
    specs = [
        SP.parse_team_spec('Odette,Sandrone,Vody,Yae=Guardian'),
        SP.parse_team_spec('flins=Glacial Wolf'),
    ]
    report = SP.evaluate_split(specs, export, fit=False)
    assert len(report['teams']) == 2
    assert report['teams'][0]['kind'] == 'stellar' and report['teams'][0]['boss'] == 'Guardian'
    assert report['teams'][1]['kind'] == 'specialized' and report['teams'][1]['boss'] == 'Glacial Wolf'
    assert all(row['dps'] > 0 for row in report['teams'])

    with pytest.raises(ValueError, match='multiple teams'):
        SP.evaluate_split([
            SP.parse_team_spec('Odette,Sandrone,Sucrose,Yae=Guardian'),
            SP.parse_team_spec('flins=Glacial Wolf'),
        ], export)

    path = tmp_path / 'export.json'
    path.write_text(json.dumps(export), encoding='utf-8')
    cli.main(['split', 'Odette,Sandrone,Vody,Yae=Guardian', 'flins=Glacial Wolf', '--export', str(path), '--json'])
    out = json.loads(capsys.readouterr().out)
    assert len(out['teams']) == 2
