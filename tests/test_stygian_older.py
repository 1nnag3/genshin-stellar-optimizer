"""Rules of the older Stygian bosses, on small made-up fights. Reads the boss data file and writes nothing."""
from types import SimpleNamespace

import numpy as np
import pytest

from gdu import stygian, stygian_older
from gdu.constants import CRYO, ELECTRO, ELECTRO_CHARGED, HYDRO, PYRO, TALENT
from gdu.stygian_older import ELEMENTS, Fight, older_bosses

OPEN = {'res': {'other': 0.}}


def fight(phases, hits, limit=120., **boss):
    """Play a boss with 100 HP against (time, element, damage[, kind]) hits. RES 0 lets the full damage through."""
    rows = [(*hit, TALENT)[:4] for hit in hits]
    count = len(rows)
    element = np.array([row[1] for row in rows])
    arrays = dict(t=np.array([row[0] for row in rows], dtype=float), element=element, kind=np.array([row[3] for row in rows]),
                  owner=np.zeros(count, dtype=int), applied=np.ones(count))
    raw = np.array([row[2] for row in rows], dtype=float)
    ev = SimpleNamespace(tl=SimpleNamespace(arrays=arrays, names=['Someone']))
    play = Fight(ev, None, {'hp': 100., 'phases': phases, **boss}, limit)
    play.damage_at = lambda table: raw / 100. * np.array([max(0., 1. - table.get(e, table['other'])) for e in element])
    return play.run()


@pytest.mark.parametrize('key', older_bosses())
def test_boss_data_is_complete(key):
    boss = older_bosses()[key]
    kinds = {*ELEMENTS, *stygian_older.LUNAR_KIND, 'lunar', 'electro_charged', 'bloom', 'plunge', 'nightsoul', 'other'}
    phases = boss['phases']
    reached = {'start'}
    for phase in phases.values():
        assert 'other' in phase['res']
        outcomes = [phase.get('after', {})]
        for meter in phase.get('meters', ()):
            outcomes.append(meter['do'])
            assert meter['count'] in ('damage', 'hits', 'gauge', 'record')
            weights = meter.get('weights', {})
            assert set(weights if isinstance(weights, dict) else ()) <= kinds
        for outcome in outcomes:
            reached |= {outcome['to']} if 'to' in outcome else set()
            back = outcome.get('back', {})
            assert set(back if isinstance(back, dict) else ()) <= kinds
        assert ('seconds' in phase) == ('after' in phase)
    assert reached == set(phases)
    assert stygian.HP[key] == boss['hp']
    assert boss['confidence_note'] and boss['source'].startswith('https://')


def test_shield_gives_damage_back_up_to_its_cap():
    shield = {'res': {'other': 0.}, 'take': 0., 'meters': [
        {'size': .3, 'count': 'damage', 'do': {'lose': .1, 'back': {'pyro': 1., 'other': .5}, 'cap': .2, 'to': 'open'}}]}
    phases = {'start': shield, 'open': OPEN}
    assert fight(phases, [(1, CRYO, 20), (2, PYRO, 10)])['damage'] == pytest.approx(10 + 20)
    assert fight(phases, [(1, CRYO, 30)])['damage'] == pytest.approx(10 + 15)
    assert fight(phases, [(1, CRYO, 29)])['damage'] == 0.


def test_kill_time_and_time_limit():
    hits = [(t, PYRO, 10) for t in range(1, 20)]
    assert fight({'start': OPEN}, hits)['kill'] == 10.
    assert fight({'start': OPEN}, hits, limit=8.)['kill'] is None
    assert fight({'start': OPEN}, hits, limit=8.)['damage'] == pytest.approx(70)


def test_layers_repair_until_electro_charged_pauses_it():
    layer = {'size': .1, 'count': 'damage', 'layers': 2, 'rate': -.05, 'pause': {'of': ['electro_charged'], 's': 3.}, 'do': {'lose': .06, 'to': 'open'}}
    phases = {'start': {'res': {'other': 0.}, 'take': 0., 'meters': [layer]}, 'open': OPEN}
    plain = [(t, CRYO, 5) for t in range(1, 9)]
    charged = [(t, ELECTRO, 5, ELECTRO_CHARGED) for t in range(1, 9)]
    assert fight(phases, plain)['damage'] == 0.
    result = fight(phases, charged)
    assert [name for _, name in result['phases']] == ['start', 'open']
    assert result['damage'] == pytest.approx(12 + 4 * 5)


def test_hp_locks_absorb_the_strongest_element():
    result = fight({'start': OPEN}, [(1, PYRO, 40), (2, PYRO, 40), (3, CRYO, 10)], locks={'at': [.75], 'absorb': 2.})
    assert result['damage'] == pytest.approx(25 + 0 + 10)


def test_timers_heal_and_never_above_full():
    phases = {'start': {**OPEN, 'seconds': 5., 'after': {'heal': .5, 'to': 'rest'}}, 'rest': OPEN}
    assert fight(phases, [(1, PYRO, 30), (6, PYRO, 10)])['damage'] == pytest.approx(10)


def test_second_recording_of_the_same_element_takes_three_times_as_long():
    record = {'res': {'other': 1.}, 'seconds': 10., 'meters': [
        {'size': 5., 'count': 'record', 'weights': {'pyro': 1., 'hydro': 1., 'other': 0.}, 'do': {}}]}
    phases = {'start': {**record, 'after': {'to': 'again'}}, 'again': {**record, 'after': {'records': [.1, .2], 'to': 'end'}}, 'end': OPEN}
    first = [(t, PYRO, 0) for t in range(1, 6)]
    assert fight(phases, [*first, *[(t, PYRO, 0) for t in range(11, 17)]])['damage'] == pytest.approx(10)
    assert fight(phases, [*first, *[(t, HYDRO, 0) for t in range(11, 17)]])['damage'] == pytest.approx(30)


def test_elemental_shield_counts_units_not_damage():
    phases = {'start': {'res': {'other': 0.}, 'take': 0., 'meters': [{'size': 4., 'count': 'gauge', 'weights': {'hydro': 2., 'other': 0.}, 'do': {'to': 'open'}}]},
              'open': OPEN}
    result = fight(phases, [(1, HYDRO, 1), (2, CRYO, 90), (3, HYDRO, 1), (4, CRYO, 7)])
    assert result['damage'] == pytest.approx(7)
