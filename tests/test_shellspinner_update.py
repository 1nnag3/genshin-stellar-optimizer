"""Replay synthetic Dire Shellspinner hits and real Swirl events in memory, with no file output."""
from types import SimpleNamespace

import numpy as np
import pytest

from gdu import stygian
from gdu.constants import ANEMO, CRYO, ELECTRO, ORDINARY_SWIRL, STELLAR, TALENT, VORTEX
from gdu.damage import res_multiplier
from gdu.rotation import BASELINE, Member, Plan, Simulator


# A spin that starts one second after full Rage and stops at once, for tests of the Rage and Radiance rules alone.
QUICK_SPIN = dict(spin_start_s=1., interrupt_s=0.)


def fight(times, *, kind=STELLAR, element=CRYO, raw=None, conduct=(), swirl=(), reaction=0):
    """Unit raw damage unless supplied. Radiance starts are independent of damaging hits."""
    times = np.array(times)
    arrays = dict(t=times, kind=np.full(len(times), kind), element=np.full(len(times), element),
                  in_field=np.zeros(len(times)), reaction=np.full(len(times), reaction))
    tl = SimpleNamespace(arrays=arrays, conduct_triggers=conduct, swirl_events=swirl)
    ev = SimpleNamespace(tl=tl, scenario=BASELINE)
    ev.damage = lambda gear: np.asarray(raw if raw is not None else 1.) * res_multiplier(ev.scenario.enemy_res)
    return ev


def test_dire_hp_matches_alioth_december_listing():
    assert stygian.HP['Shellspinner'] == stygian.Shellspinner().hp == 37_738_913


@pytest.mark.parametrize('kind,element,reaction,gain', [
    (STELLAR, CRYO, 0, 10), (STELLAR, CRYO, 1, 10), (VORTEX, CRYO, 1, 10),
    (ORDINARY_SWIRL, CRYO, 0, 3), (TALENT, CRYO, 0, 3), (STELLAR, ELECTRO, 0, 1),
])
def test_rage_only_upgrades_cryo_stellar_damage(kind, element, reaction, gain):
    ev = fight([0., 1.], kind=kind, element=element, reaction=reaction, conduct=[0.])
    ev.tl.arrays['in_field'][1] = 1
    for threshold, cycles in [(gain, 1), (gain + 1, 0)]:
        boss = stygian.Shellspinner(rage_spin=threshold, rage_mid=0, **QUICK_SPIN)
        assert stygian.shellspinner(ev, None, boss, limit=1.5)['cycles'] == cycles


def test_no_rage_from_zero_damage():
    ev = fight([0., 1., 2., 3.], raw=[0., 1., 1., 0.], conduct=[0.])
    ev.tl.arrays['in_field'][:] = 1
    assert stygian.shellspinner(ev, None, stygian.Shellspinner(rage_spin=30, **QUICK_SPIN))['cycles'] == 0


def test_interrupt_when_radiance_appears_late_and_between_hits():
    boss = stygian.Shellspinner(hp=1000., rage_spin=10, **QUICK_SPIN)
    # The fill leaves just under 5% HP. The next hit is in the spin, before Radiance starts.
    raw = 951. / res_multiplier(boss.res_shell)
    ev = fight([0., 1.25], raw=[raw, 1.], conduct=[3.])
    assert stygian.shellspinner(ev, None, boss, limit=3.)['kill'] is None
    result = stygian.shellspinner(ev, None, boss, limit=4.)
    assert result['kill'] == 3.
    assert result['cycles'] == 1


def test_spin_timeout_does_not_slide_to_next_hit():
    boss = stygian.Shellspinner(rage_spin=10, spin_start_s=2., spin_s=4., vuln_s=3.)
    # No intermediate hits. The spin ends at six and the shell returns at nine.
    ev = fight([0., 6., 9.], conduct=[6.])
    result = stygian.shellspinner(ev, None, boss, limit=9.5)
    assert result['cycles'] == 0
    assert result['damage'] == pytest.approx(2 * res_multiplier(boss.res_shell) + res_multiplier(boss.res_vuln_cryo))


def test_active_radiance_during_windup_only_counts_if_it_lasts_into_spin():
    ev = fight([7.], conduct=[0.])
    boss = stygian.Shellspinner(rage_spin=10, spin_start_s=.75)
    assert stygian.shellspinner(ev, None, boss)['cycles'] == 1
    assert stygian.shellspinner(ev, None, stygian.Shellspinner(rage_spin=10, spin_start_s=1.25))['cycles'] == 0


@pytest.mark.parametrize('vody_active,expected', [(False, 0), (True, 1)])
def test_swirl_respects_simulated_vody_extension(vody_active, expected):
    names = ['Odette', 'Vesna', 'Vody', 'Yae']
    sim = Simulator([Member(n) for n in names], Plan(names, []))
    sim.vody_until = 5. if vody_active else 0.
    for t, character, element in [(0., 'Odette', CRYO), (1., 'Vesna', ANEMO)]:
        sim.push(t, sim.add_hit, t, character, 'Test', TALENT, element, 'skill', 1., 0., 1., None, 'free')
        sim.drive(t)
    ev = fight([8.], swirl=sim.tl.swirl_events)
    # Spin starts at 9 s, exactly when an ordinary Swirl expires.
    assert stygian.shellspinner(ev, None, stygian.Shellspinner(rage_spin=10, **QUICK_SPIN))['cycles'] == expected


def test_mitya_keeps_radiance_alive_without_new_conduct_trigger():
    names = ['Mitya', 'Odette']
    sim = Simulator([Member(n) for n in names], Plan(names, []))
    sim.pole.trigger(0.)
    sim.tl.conduct_triggers.append(0.)
    sim.beacon_add(7.)
    assert sim.radiance(10.)
    assert sim.tl.conduct_triggers == [0.]
    ev = fight([9.])
    sim.tl.arrays = ev.tl.arrays
    ev.tl = sim.tl
    assert stygian.shellspinner(ev, None, stygian.Shellspinner(rage_spin=10, **QUICK_SPIN))['cycles'] == 1


def test_pending_backlash_cannot_outlive_a_short_timeline():
    ev = fight([59.5], conduct=[57.])
    ev.tl.fight = 60.
    assert stygian.shellspinner(ev, None, stygian.Shellspinner(rage_spin=10, **QUICK_SPIN))['cycles'] == 0


def test_older_swirl_trace_uses_observed_radiance_inside_the_spin():
    ev = fight([0., 1., 2.], swirl=[dict(t=0., event='trigger')])
    ev.tl.arrays['in_field'][2] = 1
    assert stygian.shellspinner(ev, None, stygian.Shellspinner(rage_spin=10, **QUICK_SPIN))['cycles'] == 1


@pytest.mark.parametrize('conduct,weak_from', [([6.], 8.1), ([], 12.)])
def test_weak_window_starts_when_the_published_spin_ends(conduct, weak_from):
    boss = stygian.Shellspinner(rage_spin=10, interrupt_loss=0.)
    ev = fight([0., weak_from - .05, weak_from + .05], conduct=conduct)
    expected = sum(res_multiplier(res) for res in (boss.res_shell, boss.res_mid, boss.res_vuln_cryo))
    assert stygian.shellspinner(ev, None, boss)['damage'] == pytest.approx(expected)


def test_no_rage_for_half_a_second_after_reaching_the_second_shell():
    boss = stygian.Shellspinner(rage_mid=10, rage_spin=20, **QUICK_SPIN)
    during_pause = fight([0., .4], conduct=[1.])
    after_pause = fight([0., .5], conduct=[1.])
    assert stygian.shellspinner(during_pause, None, boss)['cycles'] == 0
    assert stygian.shellspinner(after_pause, None, boss)['cycles'] == 1
