"""Check per-Burst Favonius reliability using synthetic hit sequences and simulated effects. No file I/O."""
from dataclasses import replace
from math import inf
from types import SimpleNamespace

import pytest

from gdu import favonius, owned
from gdu.constants import TALENT
from gdu.energy import EnergyLedger
from gdu.rotation import BASELINE, Member, Simulator, default_plan


def _hit(t, chance, *, holder='A', amount=6., index=0, cooldown=6.):
    return favonius.Opportunity(holder, t, chance, cooldown, index, {'B': amount})


def _ledger():
    return EnergyLedger({'B': 50.}, {'B': 1.})


def _windows(ledger, hits, **kwargs):
    tl = SimpleNamespace(energy_events=ledger.events, er_profile=ledger.er,
                         favonius_hits=hits, scenario=replace(BASELINE, **kwargs))
    return favonius.windows(tl)


def _single(hits, shortfall=6.):
    ledger = _ledger()
    ledger.gain(8., 'B', 50. - shortfall, 'skill', particle=True)
    ledger.gain(9., 'B', shortfall, 'Favonius (A)', particle=True)
    assert ledger.spend(10., 'B')
    return _windows(ledger, hits)


@pytest.mark.parametrize('count,cr,passes', [(1, .9, True), (1, .899, False), (2, .684, True),
                                             (2, .683, False), (3, .536, True), (3, .535, False)])
def test_per_window_minimum(count, cr, passes):
    window, = _single([_hit(i * .1, cr) for i in range(count)])
    assert window.probability == pytest.approx(1 - (1 - cr)**count)
    assert (window.probability >= BASELINE.min_fav_probability) is passes
    assert window.er_without_fav == pytest.approx(50. / 44.)


def test_separate_holders_and_hits_with_different_cr():
    hits = [_hit(0., .6), _hit(.1, .75), _hit(.2, .5, holder='C')]
    window, = _single(hits)
    assert window.holders == ('A', 'C')
    assert window.probability == pytest.approx(.95)
    both, = _single(hits, shortfall=12.)
    assert both.probability == pytest.approx(.45)


def test_cooldown_can_block_the_second_proc_and_carry_across_spends():
    two, = _single([_hit(0., .9), _hit(5.99, 1.), _hit(6., .9)], shortfall=12.)
    assert two.probability == pytest.approx(.81)
    ledger = _ledger()
    ledger.gain(1., 'B', 50., 'skill', particle=True)
    ledger.spend(2., 'B')
    ledger.gain(3., 'B', 44., 'skill', particle=True)
    ledger.gain(4., 'B', 6., 'Favonius (A)', particle=True)
    ledger.spend(5., 'B')
    # The first hit would put the weapon on cooldown during the second window.
    hits = [_hit(0., .1), _hit(3., 1., index=3)]
    window, = _windows(ledger, hits)
    assert window.time == 5.
    assert window.probability == pytest.approx(.9)


def test_only_particles_collected_before_spend_count():
    # Index 2 is immediately before spend, index 3 immediately after it.
    window, = _single([_hit(1., .2, amount=3.), _hit(2., .9, index=2), _hit(9., 1., index=3)])
    assert window.probability == pytest.approx(.8 * .9)


def test_uncapped_income_and_flat_refunds_remove_dependency():
    ledger = _ledger()
    ledger.gain(1., 'B', 6., 'Favonius (A)', particle=True)
    ledger.gain(2., 'B', 36., 'skill', particle=True, er_bonus=.25)
    ledger.gain(3., 'B', 5., 'refund')
    assert ledger.spend(4., 'B')
    assert not _windows(ledger, [_hit(0., .2)])
    # Removing one point of refund leaves a real shortfall.
    ledger.events[2]['amount'] = 4.
    window, = _windows(ledger, [_hit(0., .2)])
    assert window.er_without_fav == pytest.approx((50. - 4. - 9.) / 36.)


def test_full_opener_does_not_waive_later_windows_or_bank_surplus():
    ledger = _ledger()
    ledger.state['B'] = 50.
    ledger.gain(1., 'B', 50., 'Favonius (A)', particle=True)
    assert ledger.spend(3., 'B')
    ledger.gain(5., 'B', 44., 'refund')
    ledger.gain(8., 'B', 6., 'Favonius (A)', particle=True)
    assert ledger.spend(9., 'B')
    window, = _windows(ledger, [_hit(0., .2), _hit(7., .8, index=3)], start_full_energy=True)
    assert window.time == 9.
    assert window.probability == pytest.approx(.8)
    assert window.er_without_fav == inf


@pytest.mark.parametrize('refinement,per_hit,cooldown', [(1, .54, 12.), (5, .90, 6.)])
def test_simulator_records_only_on_field_hits_and_uses_actual_pickup_and_refinement(
        monkeypatch, refinement, per_hit, cooldown):
    members = [Member('Yae'), Member('Sandrone')]
    profile = {'Yae': (1., 'Favonius Codex', .90), 'Sandrone': (1.5, None)}
    monkeypatch.setattr(owned, 'weapons', lambda: {'Favonius Codex': refinement})
    sim = Simulator(members, default_plan(members), replace(BASELINE, account=True), profile)
    sim.onfield_segments = [(0., 4., 'Sandrone'), (4., 4.8, 'Yae'), (4.8, 10., 'Sandrone')]
    for time in (1., 4., 4.1, 4.2):
        sim.energy_hooks(time, 'Yae', TALENT, False)
    sim.drive(6.)
    assert len(sim.tl.favonius_hits) == 3
    for h in sim.tl.favonius_hits:
        assert h.chance == pytest.approx(per_hit)
        assert h.cooldown == cooldown
        assert h.energy == pytest.approx({'Sandrone': 9., 'Yae': 3.6})
    # Three hypothetical drops do not turn into three live particle packets.
    assert len(sim.tl.particles) == 1
    assert sim.energy == pytest.approx({'Sandrone': 9., 'Yae': 3.6})


@pytest.mark.parametrize('minimum', [-.1, 1.01, float('nan')])
def test_reject_invalid_probabilities(minimum):
    with pytest.raises(ValueError, match='min_fav_probability'):
        replace(BASELINE, min_fav_probability=minimum)


def test_pickups_during_cooldown_wait_cannot_fund_an_earlier_energy_check():
    ledger = _ledger()
    ledger.gain(1., 'B', 44., 'skill', particle=True)
    ledger.gain(2., 'B', 6., 'Favonius (A)', particle=True)
    ledger.gain(3., 'B', 6., 'skill', particle=True)
    ledger.spend(4., 'B')
    ledger.events[-1]['check_index'] = 2
    window, = _windows(ledger, [_hit(1., .60, index=1), _hit(2., 1., holder='C', index=3)])
    assert window.holders == ('A',)
    assert window.probability == pytest.approx(.6)
