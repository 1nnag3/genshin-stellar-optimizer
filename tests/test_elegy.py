"""Elegy for the End (2026-11-26): data from meropide.cn and the party buff's Sigil timing."""
from types import SimpleNamespace

import numpy as np

from gdu.weapons import elegy_mask, weapon_data


def _tl(hit_times, owner=0):
    t = np.array(hit_times, dtype=float)
    return SimpleNamespace(arrays={'t': t, 'owner': np.full(len(t), owner), 'group': np.ones(len(t))})


def test_data_is_sourced():
    w = weapon_data('Elegy for the End')
    assert w['type'] == 'bow' and w['base'] == 608 and w['sub'] == ['er', 0.551]
    assert w['effect']['team_em'] == 100 and w['effect']['team_atk_pct'] == 0.20 and w['effect']['em'] == 60
    assert 'meropide' in w['source']


def test_four_sigils_then_twenty_second_lockout():
    e = weapon_data('Elegy for the End')['effect']
    # Hits 0.1 s apart only give a Sigil every 0.2 s; the 4th Sigil (t=0.6) starts 12 s of buff, and hits before t=20.6
    # give no Sigils, so the next buff starts at the 4th Sigil after the lockout.
    hits = [0.0, 0.1, 0.2, 0.4, 0.6, 5.0, 10.0, 21.0, 22.0, 23.0, 24.0, 30.0]
    mask = elegy_mask(_tl(hits), 0, e)
    on = dict(zip(hits, mask))
    assert not on[0.4] and on[0.6] and on[10.0] and not on[21.0] and on[24.0] and on[30.0]
