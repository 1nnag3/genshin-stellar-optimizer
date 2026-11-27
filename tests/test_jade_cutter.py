"""Primordial Jade Cutter (2026-11-26): data from meropide.cn, and its HP-to-ATK bonus in the evaluator."""
from gdu.evaluate import base_stats
from gdu.weapons import weapon_data


def test_data_is_sourced():
    w = weapon_data('Primordial Jade Cutter')
    assert w['type'] == 'sword' and w['base'] == 542 and w['sub'] == ['cr', 0.441]
    assert w['effect'] == {'hp_pct': 0.20, 'hp_to_atk': 0.012} and 'meropide' in w['source']


def test_hp_bonus_is_static():
    from gdu.evaluate import Gear
    from types import SimpleNamespace
    tl = SimpleNamespace(names=['Odette'], scenario=None)
    with_cutter = base_stats('Odette', Gear('Primordial Jade Cutter', 'NO', 'atk_pct', 'atk_pct', 'cr', {}), tl)
    with_other = base_stats('Odette', Gear('Favonius Sword', 'NO', 'atk_pct', 'atk_pct', 'cr', {}), tl)
    assert abs((with_cutter['hp_pct'] - with_other['hp_pct']) - 0.20) < 1e-9
