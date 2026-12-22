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


def test_aura_units_are_exported_and_used_by_shield_meters():
    from gdu.rotation import BASELINE, Member, simulate, standard_plan

    members = sorted([Member('Zhongli', 0), Member('Bennett', 6), Member('Xiangling', 6), Member('Xingqiu', 6)], key=lambda m: m.name)
    tl = simulate(members, standard_plan(members), BASELINE)
    assert 'aura_units' in tl.arrays
    assert np.max(tl.arrays['aura_units']) >= 4. - 1e-9


def test_negative_meter_weights_clamp_at_zero():
    meter = {'size': 1., 'count': 'hits', 'weights': {'pyro': .5, 'hydro': -.5, 'other': 0.}, 'do': {'to': 'open'}}
    phases = {'start': {'res': {'other': 0.}, 'take': 0., 'meters': [meter]}, 'open': OPEN}
    # Many Hydro hits should clamp at 0 rather than digging a negative hole; two Pyro hits still break it.
    hits = [(1, HYDRO, 0), (2, HYDRO, 0), (3, HYDRO, 0), (4, HYDRO, 0), (5, PYRO, 0), (6, PYRO, 0), (7, PYRO, 10)]
    result = fight(phases, hits)
    assert [name for _, name in result['phases']] == ['start', 'open']
    assert result['damage'] == pytest.approx(10)


def test_phase_timer_advances_clock_for_next_phase_rate():
    # Previous phase has a hit at t=1 and ends at t=10; next phase's meter should start filling from t=10, not t=1.
    rate_meter = {'size': 5., 'count': 'hits', 'weights': 0., 'rate': 1., 'do': {'to': 'open'}}
    phases = {
        'start': {'res': {'other': 0.}, 'take': 0., 'seconds': 10., 'after': {'to': 'charge'}},
        'charge': {'res': {'other': 0.}, 'take': 0., 'meters': [rate_meter]},
        'open': OPEN,
    }
    # At t=11 (only 1 s into charge), the meter is at 1/5, NOT 10/5.
    result = fight(phases, [(1, PYRO, 10), (11, PYRO, 10), (12, PYRO, 10)])
    assert [name for _, name in result['phases']] == ['start', 'charge']
    assert result['damage'] == 0.


def test_pause_drains_unpaused_gap_before_pausing():
    # Meter at 0.08/0.10 at t=1, paused until t=4. Next EC hit at t=6 has 2 s unpaused (drains 0.10 -> 0) before adding 0.05.
    layer = {'size': .1, 'count': 'damage', 'rate': -.05, 'pause': {'of': ['electro_charged'], 's': 3.}, 'do': {'to': 'open'}}
    phases = {'start': {'res': {'other': 0.}, 'take': 0., 'meters': [layer]}, 'open': OPEN}
    hits = [(1, ELECTRO, 8, ELECTRO_CHARGED), (6, ELECTRO, 5, ELECTRO_CHARGED), (7, PYRO, 4)]
    result = fight(phases, hits)
    assert [name for _, name in result['phases']] == ['start']
    assert result['damage'] == 0.


def test_drake_ignores_physical_and_retains_multiple_absorbed_elements():
    from gdu.constants import NEUTRAL

    # First lock at 75% HP: 20 Physical + 10 Pyro -> absorbs Pyro (ignores Physical).
    # Second lock at 50% HP: 30 Cryo -> absorbs Cryo while retaining Pyro RES.
    hits = [(1, NEUTRAL, 20), (2, PYRO, 10), (3, CRYO, 30), (4, PYRO, 10), (5, CRYO, 10)]
    result = fight({'start': OPEN}, hits, locks={'at': [.75, .50], 'absorb': 2.})
    # Lock 1 clamps at 25 dmg (absorbs Pyro); lock 2 clamps at 50 dmg (absorbs Cryo); hits 4 and 5 both hit 200% RES (0 in fake model).
    assert result['damage'] == pytest.approx(50)


def test_cut_outcome_triggers_other_meter_on_same_hit():
    phases = {
        'start': {'res': {'other': 0.}, 'take': 0., 'meters': [
            {'size': 10., 'count': 'hits', 'weights': {'hydro': 1., 'other': 0.}, 'do': {'to': 'open'}},
            {'size': 1., 'count': 'hits', 'weights': {'hydro': 1., 'other': 0.}, 'do': {'cut': [0, 9.]}},
        ]},
        'open': OPEN,
    }
    # First hydro hit fills meter 0 to 1 and breaks meter 1 which cuts 9 more -> meter 0 reaches 10 on the SAME hit!
    result = fight(phases, [(1, HYDRO, 0), (2, HYDRO, 15)])
    assert [name for _, name in result['phases']] == ['start', 'open']
    assert result['damage'] == pytest.approx(15)
