"""Check scripts/fit_artifacts.py's command line with a made-up export. The search itself is replaced."""
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import fit_artifacts as fit
from gdu import owned


@pytest.fixture
def export(tmp_path, monkeypatch):
    monkeypatch.setattr(owned, 'characters', lambda: {n: (2, False) for n in ('CMC', 'Qiqi', 'Vesna', 'Vody', 'Danica')})
    rows = [dict(id=i, setKey='NoblesseOblige', slotKey='flower', mainStatKey='hp', rarity=5, level=20, substats=[], location=where)
            for i, where in enumerate(('Traveler', 'Danica', 'Qiqi', ''))]
    weapons = [dict(key='FavoniusSword', level=90, ascension=6, refinement=5, location=where) for where in ('Traveler', 'Danica')]
    path = tmp_path / 'export.json'
    path.write_text(json.dumps(dict(format='GOOD', version=3, source='test', artifacts=rows, weapons=weapons, characters=[])), encoding='utf-8')
    return str(path)


def test_reserved_gear_and_the_travelers_weapon(export, monkeypatch, capsys):
    seen = {}

    def search(plans, scenario, stock, *, worn_weapons):
        seen.update(stock=stock, held=worn_weapons)
        return [dict(dps=2., start_dps=1., plan=plan, gear=[], pieces=[]) for _, plan in plans]

    monkeypatch.setattr(fit.translation, 'optimise_from_theory', search)
    fit.main([export, 'CMC,Qiqi,Vesna,Vody', '--reserve', 'Danica'])
    assert [a['id'] for a in seen['stock']['artifacts']] == ['0', '2', '3']
    assert [w['location'] for w in seen['stock']['weapons']] == ['Traveler']
    assert seen['held'] == {'CMC': 'Favonius Sword'}
    assert 'CMC, Qiqi, Vesna, Vody: 2 DPS' in capsys.readouterr().out


@pytest.mark.parametrize('args, message', [(['CMC,Qiqi,Vesna,Vody', '--reserve', 'Qiqi'], 'only one team'),
                                           (['CMC,Qiqi,Vesna'], 'four different'), (['CMC,Qiqi,Vesna,Amber'], 'Amber'),
                                           (['CMC,Qiqi,Vesna,Vody', '--lock', 'Qiqi'], 'Character=Weapon')])
def test_bad_teams_are_explained(export, args, message):
    with pytest.raises(SystemExit, match=message):
        fit.main([export, *args])


def test_lock_passes_fixed_weapons(export, monkeypatch):
    seen = {}

    def search(plans, scenario, stock, *, worn_weapons, fixed_weapons=None):
        seen['locks'] = fixed_weapons
        return [dict(dps=2., start_dps=1., plan=plan, gear=[], pieces=[]) for _, plan in plans]

    monkeypatch.setattr(fit.translation, 'optimise_from_theory', search)
    fit.main([export, 'CMC,Qiqi,Vesna,Vody', '--lock', 'Qiqi=Favonius Sword'])
    assert seen['locks'] == {'Qiqi': 'Favonius Sword'}
