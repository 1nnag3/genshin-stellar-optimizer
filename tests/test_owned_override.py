"""GDU_ACCOUNT_FILE / GDU_WEAPONS_FILE point gdu.owned at what-if files (read at import, so checked in a fresh process)."""
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_env_overrides_account_and_weapon_files(tmp_path):
    account = tmp_path / 'account.json'
    weapons = tmp_path / 'owned_weapons.json'
    account.write_text(json.dumps({'Danica': {'cons': 0, 'signature': False}}), encoding='utf-8')
    weapons.write_text(json.dumps({'Blazing Lionfang': {'refinement': 5, 'copies': 1}}), encoding='utf-8')
    env = dict(os.environ, GDU_ACCOUNT_FILE=str(account), GDU_WEAPONS_FILE=str(weapons))
    code = ('import json, gdu.owned as O; '
            'print(json.dumps([O.characters(), O.weapons()]))')
    out = subprocess.run([sys.executable, '-c', code], env=dict(env, PYTHONPATH=str(ROOT / 'src')),
                         capture_output=True, text=True, check=True).stdout
    chars, owned = json.loads(out)
    assert chars == {'Danica': [0, False]}
    assert owned == {'Blazing Lionfang': 5}
