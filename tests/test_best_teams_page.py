"""Best Teams page, Generic tab: the 'Leave out' choice reaches scripts/best_team_by_gold.py as --ban (no search is run)."""
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_leave_out_is_passed_as_ban(monkeypatch):
    testing = pytest.importorskip('streamlit.testing.v1')
    sys.path[:0] = [str(ROOT / 'app')]
    calls = []

    class Done:
        returncode = 1
        stdout = stderr = ''

    monkeypatch.setattr(subprocess, 'run', lambda cmd, **k: calls.append(cmd) or Done())
    at = testing.AppTest.from_file(str(ROOT / 'app/pages/6_Best_Teams.py'), default_timeout=60)
    at.run()
    ban = next(m for m in at.multiselect if m.label == 'Leave out')
    assert 'Odette' in ban.options or 'Odette' in [str(o) for o in ban.options]
    ban.set_value(['Odette', 'Danica']).run()
    next(b for b in at.button if b.label == 'Run the search').click().run()
    assert calls, 'the search was not started'
    cmd = calls[-1]
    assert cmd[cmd.index('--ban') + 1] == 'Odette,Danica' or set(cmd[cmd.index('--ban') + 1].split(',')) == {'Odette', 'Danica'}
    assert '_no_' in cmd[cmd.index('--suffix') + 1]


def test_ladder_table_shows_each_carry_and_gold(monkeypatch, tmp_path):
    testing = pytest.importorskip('streamlit.testing.v1')
    sys.path[:0] = [str(ROOT / 'app')]
    import engine as E
    team = [['Odette', 2, False], ['Sandrone', 0, False], ['Tsaritsa', 2, False], ['Danica', 0, False]]
    gear = [{'weapon': 'Exaiphanes Blade'}, {'weapon': "Wolf's Gravestone"}, {'weapon': 'Breezeborne Refrain'}, {'weapon': 'Makhaira Aquamarine'}]
    data = dict(built='test', rules='', carries={'Sandrone': {'8': dict(dps=449602., members=team, gear=gear, plan={}, runners_up=[])}})
    f = tmp_path / 'generic_ladder.json'
    f.write_text(__import__('json').dumps(data), encoding='utf-8')
    monkeypatch.setattr(E, 'GENERIC_LADDER', f)
    at = testing.AppTest.from_file(str(ROOT / 'app/pages/6_Best_Teams.py'), default_timeout=60)
    at.run()
    assert not at.exception
    assert any('Ladder' in s.value for s in at.subheader)
    frames = [d.value for d in at.dataframe]
    assert any('Sandrone' in df.columns and 449602 in df['Sandrone'].tolist() for df in frames)
    assert any('Weapons' in df.columns and "Wolf's Gravestone R1" in df['Weapons'].iloc[0] for df in frames)
