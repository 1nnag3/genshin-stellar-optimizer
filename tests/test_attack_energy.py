"""Flat Energy from on-field Normal and Charged Attack hits, at its average."""
from dataclasses import replace

import numpy as np
import pytest

from gdu.constants import ATTACK_TYPE
from gdu.data import mechanics
from gdu.rotation import BASELINE, Member, Simulator, standard_plan

RULE = mechanics()['general']['attack_energy']
NORMAL, CHARGED, PLUNGE = (ATTACK_TYPE[k] for k in ('normal', 'charged', 'plunge'))


def simulator(name='Ayaka', er=1.5, **scenario):
    members = [Member(name, 0), Member('Zhongli')]
    sim = Simulator(members, standard_plan(members), replace(BASELINE, **scenario), {m.name: (er, None) for m in members})
    sim.onfield_segments = [(0., 100., name)]
    return sim


def energy_after(sim, times, name='Ayaka', attack=NORMAL):
    for t in times:
        sim.now = t
        sim.attack_hit_energy(t, name, attack)
    return sim.ledger.state[name]


def rolled_average(weapon, times, trials=40000):
    """The same rule played out with random rolls."""
    rng = np.random.default_rng(0)
    first, step = RULE['first_chance'][weapon], RULE['chance_per_miss'][weapon]
    misses = np.zeros(trials)
    free_at = np.full(trials, -1.)
    total = np.zeros(trials)
    for t in times:
        can_roll = free_at <= t + 1e-9
        hit = can_roll & (rng.random(trials) < first + step * misses)
        total += hit
        misses = np.where(hit, 0., misses + (can_roll & ~hit))
        free_at = np.where(hit, t + RULE['cooldown_s'], free_at)
    return total.mean()


@pytest.mark.parametrize('name,weapon', [('Ayaka', 'sword'), ('Hu Tao', 'polearm'), ('Ganyu', 'bow'), ('Wriothesley', 'catalyst'), ('Diluc', 'claymore')])
@pytest.mark.parametrize('gap', [.05, .3])
def test_average_matches_random_rolls(name, weapon, gap):
    times = [gap * k for k in range(30)]
    assert energy_after(simulator(name), times, name) == pytest.approx(rolled_average(weapon, times), rel=.02)


def test_first_sword_hit_gives_its_ten_percent_chance_and_er_does_not_matter():
    assert energy_after(simulator(er=1.), [1.]) == pytest.approx(.1)
    assert energy_after(simulator(er=3.), [1.]) == pytest.approx(.1)


def test_charged_attacks_count_and_plunges_do_not():
    assert energy_after(simulator(), [1.], attack=CHARGED) == pytest.approx(.1)
    assert energy_after(simulator(), [1.], attack=PLUNGE) == 0.


def test_off_field_hits_give_nothing():
    sim = simulator()
    sim.onfield_segments = [(0., 100., 'Zhongli')]
    assert energy_after(sim, [1., 2., 3.]) == 0.


def test_the_chance_starts_over_after_a_swap():
    sim = simulator()
    sim.onfield_segments = [(0., 5., 'Ayaka'), (5., 10., 'Zhongli'), (10., 20., 'Ayaka')]
    before = energy_after(sim, [1., 2., 3.])
    assert energy_after(sim, [11.]) - before == pytest.approx(.1)


def test_the_option_turns_it_off_and_a_real_fight_records_it():
    members = [Member('Ayaka', 6), Member('Furina', 2), Member('Vody', 2), Member('Escoffier', 2)]
    er = {m.name: (1.5, None) for m in members}
    fights = [Simulator(members, standard_plan(members), replace(BASELINE, attack_energy=on), er).run() for on in (True, False)]
    given = [tl.energy_by_source.get(('Ayaka', 'Attack hits'), 0.) for tl in fights]
    assert 30. < given[0] < 70.
    assert given[1] == 0.
    assert all(e['event'] == 'refund' for e in fights[0].energy_events if e['source'] == 'Attack hits')
