"""Emblem of Severed Fate (2026-11-26): meropide.cn data, the 2pc ER and the 4pc Burst DMG from ER with its cap."""
from types import SimpleNamespace

from gdu.data import artifacts
from gdu.evaluate import Gear, base_stats
from gdu.optimizer import SETS_BY_ELEMENT


def _stats(aset, er_rolls=0):
    tl = SimpleNamespace(names=['Faruzan'], scenario=None)
    return base_stats('Faruzan', Gear('Favonius Warbow', aset, 'er', 'atk_pct', 'cr', {'er': er_rolls}), tl)


def test_data_is_sourced():
    s = artifacts()['sets']['EoSF']
    assert s['piece2'] == {'er': 0.2} and s['piece4'] == {'burst_dmg_per_er': 0.25, 'burst_dmg_cap': 0.75}
    assert 'meropide' in s['source']
    assert all('EoSF' in sets for sets in SETS_BY_ELEMENT.values())


def test_burst_dmg_from_er_and_cap():
    e = _stats('EoSF')
    other = _stats('NO')
    assert abs((e['er'] - other['er']) - 0.2) < 1e-9
    assert abs(e['burst_dmg'] - min(0.75, 0.25 * e['er'])) < 1e-9
    capped = _stats('EoSF', er_rolls=10)
    assert capped['burst_dmg'] <= 0.75 + 1e-9
