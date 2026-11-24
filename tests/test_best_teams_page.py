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
