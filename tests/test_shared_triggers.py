"""Rules that cross from one character's kit to another's: Cores, Favonius, cheap Bursts, Resolve and Normal Attack triggers."""

import pytest

from gdu.energy import burst_summary, short_burst_er
from gdu.optimizer import FightContext, initial_gear, rotation_er
from gdu.rotation import BASELINE, Member, Simulator, simulate, standard_plan


def team(*names, **cons):
    return [Member(n, cons.get(n, 0)) for n in sorted(names)]


def fitted(members, plan=None):
    ctx = FightContext(members, plan or standard_plan(members), BASELINE)
    gear = initial_gear(ctx)
    return ctx, gear, ctx.ev(gear)


# ---- Flins's 30-Energy Burst --------------------------------------------------
def symphony(monkeypatch, energy, ready=True, every=1):
    """(cast, Energy left, Burst hits, sim) for one Thunderous Symphony."""
    monkeypatch.setattr(Simulator, 'run', lambda self: self)
    members = team('Flins', 'Keqing', 'Bennett', 'Columbina')
    plan = standard_plan(members)
    plan.q_every['Flins'] = every
    sim = simulate(members, plan, BASELINE, {m.name: (1., None, 0., '') for m in members})
    sim.energy['Flins'] = energy
    if ready:
        sim.script_open('Flins', 'ready', 0., 6.)
    end = sim.script_action('Flins', 'symphony', 1., 0, wait=False)
    left = sim.energy['Flins']
    sim.drive(5.)
    hits = sum('Flins: Burst:' in row['label'] for row in sim.tl.rows)
    return end > 1., left, hits, sim


@pytest.mark.parametrize('energy, cast, left', [(0., False, 0.), (29., False, 29.), (30., True, 0.), (60., True, 30.)])
def test_symphony_costs_exactly_thirty_energy(monkeypatch, energy, cast, left):
    did_cast, now, hits, sim = symphony(monkeypatch, energy)
    assert (did_cast, now) == (cast, left)
    assert (hits > 0) == cast
    assert len(sim.tl.energy_requests) == cast == sum(ability == 'burst' for _, ability, _ in sim.tl.casts)


def test_symphony_needs_its_window_and_its_place_in_the_plan(monkeypatch):
    assert symphony(monkeypatch, 60., ready=False)[:3] == (False, 60., 0)
    assert symphony(monkeypatch, 60., every=0)[:3] == (False, 60., 0)


def test_symphony_casts_agree_with_the_summary():
    _, _, ev = fitted(team('Flins', 'Ineffa', 'Columbina', 'Sucrose'))
    tl = ev.tl
    casts = sum((name, ability) == ('Flins', 'burst') for name, ability, _ in tl.casts)
    assert casts == burst_summary(tl)['Flins']['cast'] > 0
    assert casts == sum(e['character'] == 'Flins' and e['event'] == 'burst' for e in tl.energy_events)


def test_leftover_energy_counts_towards_the_next_cheap_burst():
    def gain(t, base):
        return dict(t=t, character='Flins', event='particle', base=base)

    def pay(t):
        return dict(t=t, character='Flins', event='burst', cost=30)

    # 40 base Energy pays for one Burst with 10 to spare, so the second needs 20 more, not 30.
    events = [gain(1., 40.), pay(2.), gain(3., 20.), pay(4.)]
    assert short_burst_er(events, 'Flins', 60.) == pytest.approx(1., abs=1e-4)
    # The cap still applies: 100 base Energy at once leaves at most 30.
    assert short_burst_er([gain(1., 100.), pay(2.), pay(3.), gain(4., 15.), pay(5.)], 'Flins', 60.) == pytest.approx(2., abs=1e-4)
    assert short_burst_er([pay(1.)], 'Flins', 60.) == float('inf')


def test_er_requirement_of_a_real_flins_fight_is_enough():
    _, gear, ev = fitted(team('Flins', 'Ineffa', 'Columbina', 'Sucrose'))
    tl = ev.tl
    need = rotation_er(tl, 'Flins', tl.er_profile['Flins'], include_casts=True)
    assert 0. < need <= tl.er_profile['Flins'] + 1e-6
