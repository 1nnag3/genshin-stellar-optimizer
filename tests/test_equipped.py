import json
from types import SimpleNamespace

import pytest
import numpy as np

from gdu import equipped
from gdu.evaluate import Gear, base_stats, expected_swirl_contributions


def test_stellar_swirl_ranks_each_crit_outcome():
    noncrit = np.array([[100.], [100.]])
    crit_rate = np.full_like(noncrit, .5)
    result = expected_swirl_contributions(noncrit, crit_rate, np.ones_like(noncrit))
    assert result.sum() == pytest.approx(142.5)


def test_good_main_and_substats_have_separate_units():
    piece = dict(slotKey='goblet', rarity=5, level=20, mainStatKey='cryo_dmg_', substats=[
        {'key': 'atk_', 'value': 11.7}, {'key': 'eleMas', 'value': 23}, {'key': '', 'value': 0},
    ])
    assert equipped.artifact_stats(piece) == pytest.approx({'cryo': .466, 'atk_pct': .117, 'em': 23})
    piece.update(slotKey='sands', mainStatKey='eleMas', level=0, substats=[])
    assert equipped.artifact_stats(piece) == {'em': 28}
    with pytest.raises(ValueError, match='Invalid artifact level'):
        equipped.artifact_stats(dict(piece, level=-1))


def test_equipped_stats_replace_theoretical_rolls_and_main_stats():
    tl = SimpleNamespace(names=['Sandrone'])
    gear = Gear('A Teaspoon of Transcendence', 'DDS', rolls={'cr': 99},
                artifact_stats={'flat': 123, 'hp_flat': 1000, 'er': .367})
    stats = base_stats('Sandrone', gear, tl)
    assert stats['flat'] == 123
    assert stats['hp_flat'] == 1000
    assert stats['er'] == pytest.approx(1.367)


def test_traveler_loadout_follows_shared_good_location():
    data = dict(format='GOOD', version=3,
                characters=[dict(key='TravelerCryo', level=90, ascension=6, constellation=6)],
                weapons=[dict(key='ExaiphanesBlade', level=90, ascension=6, refinement=5, location='Traveler')],
                artifacts=[dict(setKey='NoblesseOblige', slotKey='flower', rarity=5, level=20,
                                mainStatKey='hp', location='Traveler')])
    row = equipped.loadout(data, 'CMC')
    assert row.weapon['key'] == 'ExaiphanesBlade'
    assert row.stats == {'hp_flat': 4780}
    assert row.main('goblet') == '—'
    data['artifacts'].append(dict(data['artifacts'][0], location='TravelerCryo'))
    with pytest.raises(ValueError, match='ambiguous artifact equipment'):
        equipped.loadout(data, 'CMC')


def test_saving_a_snapshot_replaces_only_the_snapshot(tmp_path, monkeypatch):
    account = tmp_path / 'account.json'
    account.write_text('{}', encoding='utf-8')
    snapshot = tmp_path / 'inventory.json'
    monkeypatch.setattr(equipped, 'INVENTORY', snapshot)
    equipped.save_export(dict(format='GOOD', version=3, artifacts=[{'id': 'first'}]))
    equipped.save_export(dict(format='GOOD', version=3, artifacts=[{'id': 'second'}], teams=[]))
    assert json.loads(snapshot.read_text(encoding='utf-8'))['artifacts'] == [{'id': 'second'}]
    assert account.read_text(encoding='utf-8') == '{}'
    assert set(tmp_path.iterdir()) == {account, snapshot}
