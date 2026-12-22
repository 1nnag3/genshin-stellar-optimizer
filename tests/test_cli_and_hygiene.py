"""Unit tests for gdu CLI, build_library, equipped_score, owned overrides/import, pipeline, calibration, and hygiene."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_cli_forwards_flags_for_all_subcommands(monkeypatch):
    from gdu import cli

    calls = []

    def fake_call(cmd, cwd=None):
        calls.append((cmd, cwd))
        return 0

    monkeypatch.setattr(cli.subprocess, 'call', fake_call)

    for argv, expected_tail in (
        (['best', '--gold', '8', '--account'], ['best_team_by_gold.py', '--gold', '8', '--account']),
        (['team', '--', '--gold', '6'], ['team_check.py', '--gold', '6']),
        (['fit', 'export.json', 'Odette,Tsaritsa,Vesna,Vody'], ['fit_artifacts.py', 'export.json', 'Odette,Tsaritsa,Vesna,Vody']),
        (['test', '-k', 'foo'], ['-m', 'pytest', '-q', '-m', 'not slow', '-k', 'foo']),
        (['test', '--all', '-n', '4'], ['-m', 'pytest', '-q', '-n', '4']),
    ):
        calls.clear()
        with pytest.raises(SystemExit) as exc:
            cli.main(argv)
        assert exc.value.code == 0
        assert len(calls) == 1
        cmd, cwd = calls[0]
        assert cwd == ROOT
        assert cmd[-len(expected_tail):] == expected_tail or any(str(cmd[-len(expected_tail)]).endswith(expected_tail[0]) for _ in [0])


def test_cli_help_and_unknown_command_exit_cleanly():
    from gdu import cli

    with pytest.raises(SystemExit) as ok:
        cli.main(['--help'])
    assert ok.value.code == 0
    with pytest.raises(SystemExit) as bad:
        cli.main(['nonexistent_cmd'])
    assert bad.value.code == 2
    with pytest.raises(SystemExit) as retired:
        cli.main(['app'])
    assert retired.value.code == 2


def test_build_library_collect_and_score_synthetic(tmp_path, monkeypatch):
    sys.path.insert(0, str(ROOT / 'scripts'))
    import build_library as BL
    from gdu.optimizer import FightContext, initial_gear
    from gdu.rotation import BASELINE, Member, default_plan

    members = sorted([Member('Odette', 2), Member('Sandrone', 2, True), Member('Vody', 2, True), Member('Yae', 1)], key=lambda m: m.name)
    plan = default_plan(members)
    ctx = FightContext(members, plan, BASELINE)
    gear = initial_gear(ctx)
    rec = dict(
        members=[[m.name, m.cons, m.signature] for m in members],
        gear=[dict(g.__dict__) for g in gear],
        plan=dict(plan.__dict__),
    )
    good_file = tmp_path / 'sample.json'
    good_file.write_text(json.dumps([rec, rec]), encoding='utf-8')
    skip_dir = tmp_path / 'historical'
    skip_dir.mkdir()
    (skip_dir / 'old.json').write_text(json.dumps([rec]), encoding='utf-8')

    monkeypatch.setattr(BL, 'R', tmp_path)
    collected = BL.collect()
    assert len(collected) == 1

    scored = BL.score(collected[0])
    assert scored is not None
    assert scored['dps'] > 0
    assert len(scored['members']) == 4
    assert len(scored['gear']) == 4


def test_equipped_calc_scores_synthetic_stellar_export(monkeypatch):
    from gdu import equipped_score as EC, planner as E

    def make_arts(char_key, set_key):
        return [
            {'setKey': set_key, 'slotKey': 'flower', 'level': 20, 'rarity': 5, 'mainStatKey': 'hp', 'location': char_key,
             'substats': [{'key': 'critRate_', 'value': 10.0}, {'key': 'critDMG_', 'value': 20.0}]},
            {'setKey': set_key, 'slotKey': 'plume', 'level': 20, 'rarity': 5, 'mainStatKey': 'atk', 'location': char_key,
             'substats': [{'key': 'critRate_', 'value': 10.0}, {'key': 'atk_', 'value': 10.0}]},
            {'setKey': set_key, 'slotKey': 'sands', 'level': 20, 'rarity': 5, 'mainStatKey': 'atk_', 'location': char_key,
             'substats': [{'key': 'enerRech_', 'value': 15.0}]},
            {'setKey': set_key, 'slotKey': 'goblet', 'level': 20, 'rarity': 5, 'mainStatKey': 'atk_', 'location': char_key,
             'substats': [{'key': 'eleMas', 'value': 40.0}]},
            {'setKey': set_key, 'slotKey': 'circlet', 'level': 20, 'rarity': 5, 'mainStatKey': 'critRate_', 'location': char_key,
             'substats': [{'key': 'critDMG_', 'value': 20.0}]},
        ]

    export = {
        'format': 'GOOD',
        'version': 3,
        'characters': [
            {'key': 'Sandrone', 'level': 90, 'ascension': 6, 'constellation': 2, 'talent': {'auto': 10, 'skill': 10, 'burst': 10}},
            {'key': 'Odette', 'level': 90, 'ascension': 6, 'constellation': 2, 'talent': {'auto': 10, 'skill': 10, 'burst': 10}},
            {'key': 'YaeMiko', 'level': 90, 'ascension': 6, 'constellation': 1, 'talent': {'auto': 10, 'skill': 10, 'burst': 10}},
            {'key': 'Vodyanitsa', 'level': 90, 'ascension': 6, 'constellation': 2, 'talent': {'auto': 10, 'skill': 10, 'burst': 10}},
        ],
        'weapons': [
            {'key': 'ATeaspoonOfTranscendence', 'level': 90, 'ascension': 6, 'refinement': 1, 'location': 'Sandrone'},
            {'key': 'Emberwell', 'level': 90, 'ascension': 6, 'refinement': 5, 'location': 'Odette'},
            {'key': 'TheWidsith', 'level': 90, 'ascension': 6, 'refinement': 5, 'location': 'YaeMiko'},
            {'key': 'ThrillingTalesOfDragonSlayers', 'level': 90, 'ascension': 6, 'refinement': 5, 'location': 'Vodyanitsa'},
        ],
        'artifacts': (
            make_arts('Sandrone', 'DisenchantmentInDeepShadow')
            + make_arts('Odette', 'HeartOfTheFurnace')
            + make_arts('YaeMiko', 'GildedDreams')
            + make_arts('Vodyanitsa', 'TenacityOfTheMillelith')
        ),
    }
    monkeypatch.setattr(E, 'my_builds', lambda: {})
    monkeypatch.setattr(E, 'library', lambda: {'teams': {}})

    res = EC.score(export, ['Sandrone', 'Odette', 'Yae', 'Vody'])
    assert res['dps'] > 0
    assert len(res['builds']) == 4
    assert res['bosses']
    assert 'build' in res
    with pytest.raises(ValueError):
        EC.score(export, ['Sandrone', 'Sandrone', 'Yae', 'Vody'])


def test_pipeline_imports_and_runs_stage_a():
    from gdu import pipeline

    out = pipeline.run_stage_a((('Odette', 2, False), ('Sandrone', 0, True), ('Tsaritsa', 2, False), ('Yae', 1, False)))
    assert out['dps'] > 0
    assert out['stage'] == 'A'


def test_calibration_personal_auto_reloads_on_change(tmp_path, monkeypatch):
    from gdu import calibration as K

    cfg = tmp_path / 'calibration.json'
    cfg.write_text(json.dumps({'execution_overhead': {'stellar': 1.15}}), encoding='utf-8')
    monkeypatch.setattr(K, 'PERSONAL_FILE', cfg)
    K.personal.cache_clear()
    assert K.overhead('stellar') == pytest.approx(1.15)
    cfg.write_text(json.dumps({'execution_overhead': {'stellar': 1.25}, 'damage_scale': {'Flins': 0.95}}), encoding='utf-8')
    assert K.overhead('stellar') == pytest.approx(1.25)
    assert K.damage_scale_for('Flins') == pytest.approx(0.95)
    K.personal.cache_clear()


def test_write_json_atomic_and_split_statements_check(tmp_path):
    from gdu.data import write_json_atomic

    target = tmp_path / 'nested' / 'out.json'
    write_json_atomic(target, {'ok': True, 'count': 3}, indent=2)
    assert json.loads(target.read_text(encoding='utf-8')) == {'ok': True, 'count': 3}

    sys.path.insert(0, str(ROOT / 'tools'))
    import split_statements as ss

    dirty = tmp_path / 'dirty.py'
    dirty.write_text('a=1; b=2\n', encoding='utf-8')
    assert ss.main(['--check', str(dirty)]) == 1
    assert ss.main([str(dirty)]) == 0
    assert ss.main(['--check', str(dirty)]) == 0


def test_owned_override_and_import_good_and_cli_import_check(tmp_path, monkeypatch, capsys):
    from gdu import cli, equipped, owned, planner

    before_chars = owned.characters()
    with owned.override(characters={'Tsaritsa': (2, True)}, weapons={'Whitelake Frostfeather': 3}):
        assert owned.characters()['Tsaritsa'] == (2, True)
        assert owned.weapons()['Whitelake Frostfeather'] == 3
        assert owned.weapon_copies()['Whitelake Frostfeather'] >= 1
        assert owned.copies_at_refinement()['Whitelake Frostfeather'] >= 1
    assert owned.characters() == before_chars
    assert 'Whitelake Frostfeather' not in owned.weapons()

    export = {
        'format': 'GOOD',
        'version': 3,
        'characters': [
            {'key': 'Sandrone', 'level': 90, 'ascension': 6, 'constellation': 2, 'talent': {'auto': 10, 'skill': 10, 'burst': 10}},
            {'key': 'Odette', 'level': 90, 'ascension': 6, 'constellation': 2, 'talent': {'auto': 10, 'skill': 10, 'burst': 10}},
            {'key': 'YaeMiko', 'level': 90, 'ascension': 6, 'constellation': 1, 'talent': {'auto': 10, 'skill': 10, 'burst': 10}},
            {'key': 'Vodyanitsa', 'level': 90, 'ascension': 6, 'constellation': 2, 'talent': {'auto': 10, 'skill': 10, 'burst': 10}},
        ],
        'weapons': [
            {'key': 'ATeaspoonOfTranscendence', 'level': 90, 'ascension': 6, 'refinement': 1, 'location': 'Sandrone'},
            {'key': 'FavoniusSword', 'level': 90, 'ascension': 6, 'refinement': 5, 'location': 'Odette'},
        ],
        'artifacts': [],
    }
    good_path = tmp_path / 'export.json'
    good_path.write_text(json.dumps(export), encoding='utf-8')
    monkeypatch.setattr(owned, 'ACCOUNT', tmp_path / 'account.json')
    monkeypatch.setattr(owned, 'WEAPONS', tmp_path / 'owned_weapons.json')
    monkeypatch.setattr(equipped, 'INVENTORY', tmp_path / 'equipped_good.json')

    cli.main(['import', str(good_path), '--json'])
    imported = json.loads(capsys.readouterr().out)
    assert imported['imported_characters'] == 4
    assert imported['weapons'] == 2
    assert (tmp_path / 'account.json').is_file()
    assert (tmp_path / 'owned_weapons.json').is_file()
    assert (tmp_path / 'equipped_good.json').is_file()

    monkeypatch.setattr(planner, 'my_builds', lambda: {})
    monkeypatch.setattr(planner, 'library', lambda: {'teams': {}})
    cli.main(['check', 'Odette:2:0,Sandrone:2:1,Vody:2:1,Yae:1:0', '--mode', 'generic', '--standard', '--json'])
    checked = json.loads(capsys.readouterr().out)
    assert checked['dps'] > 0
    assert len(checked['breakdown']) == 4
    assert len(checked['bosses']) > 0
    assert 'diagnostics' in checked
