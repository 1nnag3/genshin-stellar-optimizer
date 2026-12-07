"""Regression coverage for the Blessing of Love Crown timer in the event queue."""

import pytest

from gdu.rotation import BASELINE, Member, Plan, Simulator


@pytest.mark.parametrize(('burst_at', 'last_tick'), [(None, 20), (6., 40), (21., 20)])
@pytest.mark.parametrize('cons', [0, 1, 2])
def test_love_burst_pauses_only_a_live_crown_timer(burst_at, last_tick, cons):
    sim = Simulator([Member('Tsaritsa', cons)], Plan(['Tsaritsa'], [], {}), BASELINE)
    sim.push(0., sim.ts_skill, 0.)
    if burst_at is not None:
        sim.push(burst_at, sim.ts_burst, burst_at)
    sim.drive(45.)

    ticks = [row['t'] for row in sim.tl.rows if row['label'] == 'Tsaritsa: Crown']
    assert ticks == pytest.approx(list(range(2, last_tick + 1, 2)))


def test_love_burst_overlapping_windows_count_once_after_crown_refresh():
    sim = Simulator([Member('Tsaritsa', 0)], Plan(['Tsaritsa'], [], {}), BASELINE)
    sim.push(0., sim.ts_skill, 0.)
    sim.push(1., sim.ts_burst, 1.)
    sim.push(19., sim.ts_skill, 19.)
    sim.push(20., sim.ts_burst, 20.)
    sim.drive(62.)

    ticks = [row['t'] for row in sim.tl.rows if row['label'] == 'Tsaritsa: Crown']
    assert ticks == pytest.approx([*range(2, 20, 2), *range(21, 61, 2)])
