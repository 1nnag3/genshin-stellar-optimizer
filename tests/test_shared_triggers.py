"""Rules that cross from one character's kit to another's: Cores, Favonius, cheap Bursts, Resolve and Normal Attack triggers."""

import numpy as np
import pytest

from gdu.constants import BLOOM
from gdu.energy import burst_summary, short_burst_er
from gdu.kit_buffs import fixed_cr_buffs, live_cr, window_stacks
from gdu.optimizer import FightContext, initial_gear, rotation_er
from gdu.rotation import BASELINE, Member, Simulator, carry_plan, simulate, standard_plan


def team(*names, **cons):
    return [Member(n, cons.get(n, 0)) for n in sorted(names)]


def fitted(members, plan=None):
    ctx = FightContext(members, plan or standard_plan(members), BASELINE)
    gear = initial_gear(ctx)
    return ctx, gear, ctx.ev(gear)


# ---- Nefer's Seeds of Deceit --------------------------------------------------
def test_no_core_bursts_while_nefer_holds_seeds():
    _, _, ev = fitted(team('Nefer', 'Lauma', 'Columbina', 'Nilou'))
    tl = ev.tl
    t = tl.arrays['t']
    bloom = tl.arrays['kind'] == BLOOM
    seeds = window_stacks(tl, 'Nefer', 'seeds', t) > 0
    assert seeds.any()
    assert not (bloom & seeds).any()
    # Lunar-Bloom reactions still happen inside the window, so Verdant Dew and Veils keep coming.
    start, end = tl.windows['Nefer', 'seeds'][0]
    assert any(start < when < end and reaction == 'lunar_bloom' for when, _, reaction in tl.mixed_reactions)


def core_fight(monkeypatch, seeds):
    """Times of ordinary Bloom hits when Cores appear at 1, 4 and 9 s and Seeds are held during the given window."""
    hits = []
    monkeypatch.setattr(Simulator, 'run', lambda self: self)
    sim = simulate(team('Nefer', 'Lauma', 'Columbina', 'Nilou'))
    monkeypatch.setattr(sim, 'core_hit', lambda reaction, name: hits.append(round(sim.now, 2)))
    monkeypatch.setattr(sim, 'bountiful', lambda t: False)
    for when in (1., 4., 9.):
        sim.push(when, sim.new_core, when, 'Lauma')
    if seeds:
        start, end = seeds
        sim.push(start, sim.script_open, 'Nefer', 'seeds', start, end - start)
        sim.push(start, sim.remove_cores)
    sim.drive(20.)
    return hits


def test_seeds_take_over_cores_and_normal_cores_return_afterwards(monkeypatch):
    assert core_fight(monkeypatch, None) == [7., 10., 15.]
    # The Core from 1 s is taken away at 3 s, the one at 4 s never forms, and 9 s is after the window.
    assert core_fight(monkeypatch, (3., 8.)) == [15.]


def test_nilou_cores_still_burst_without_nefer():
    tl = simulate(team('Nilou', 'Nahida', 'Kokomi', 'Lauma'))
    assert (tl.arrays['kind'] == BLOOM).sum() > 20


# ---- Favonius -----------------------------------------------------------------
def test_kokomi_cannot_proc_favonius():
    ctx, gear, ev = fitted(team('Kokomi', 'Fischl', 'Xingqiu', 'Kazuha'))
    assert gear[ctx.names.index('Kokomi')].weapon == 'Favonius Codex'
    hits = [hit for hit in ev.tl.favonius_hits if hit.holder == 'Kokomi']
    assert hits
    assert all(hit.chance == 0. for hit in hits)
    assert not [p for p in ev.tl.particles if p[1] == 'Favonius (Kokomi)']


def test_favonius_uses_a_crit_buff_only_inside_its_window():
    _, _, ev = fitted(team('Clorinde', 'Fischl', 'Nahida', 'Kazuha'))
    tl = ev.tl
    buffs = fixed_cr_buffs(tl)
    start, end = tl.windows['Clorinde', 'vigil'][0]
    hit = {'owner': tl.names.index('Clorinde'), 'label': 'Clorinde: test'}
    assert live_cr(tl, buffs, {**hit, 't': (start + end) / 2.}) == pytest.approx(.2)
    assert live_cr(tl, buffs, {**hit, 't': start - .1}) == 0.
    other = {'owner': tl.names.index('Fischl'), 'label': 'Fischl: test'}
    assert live_cr(tl, buffs, {**other, 't': (start + end) / 2.}) == 0.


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


# ---- Raiden's Resolve ---------------------------------------------------------
def burst_events():
    """A list that fills with (time, source) of the Bursts scripts hear about, and the method that fills it."""
    seen = []
    original = Simulator.script_event

    def watched(self, on, source, *args, **kwargs):
        if on == 'burst_cast':
            seen.append((self.now, source))
        return original(self, on, source, *args, **kwargs)

    return seen, watched


def test_raiden_gets_resolve_from_every_teammate(monkeypatch):
    members = team('Raiden', 'Xiangling', 'Xingqiu', 'Bennett')
    seen, watched = burst_events()
    monkeypatch.setattr(Simulator, 'script_event', watched)
    tl = simulate(members, standard_plan(members))
    first = list(tl.labels).index('Raiden: Burst: musou no hitotachi base')
    # 46 Resolve: 0.2 for each Energy that Bennett (60), Xingqiu (80) and Xiangling (80) spent, plus 2 from particles.
    assert tl.arrays['mv_atk'][first] == pytest.approx(10.433664, abs=1e-6)
    casts = [(t, name) for name, ability, t in tl.casts if ability == 'burst']
    assert sorted(seen) == sorted(casts)


# ---- Yelan and Xingqiu --------------------------------------------------------
def test_ayato_triggers_yelan():
    members = team('Ayato', 'Yelan', 'Xingqiu', 'Bennett')
    tl = simulate(members, standard_plan(members))
    waves = (tl.labels == 'Yelan: Exquisite Throw 1') & (tl.arrays['t'] < 14.)
    assert waves.sum() == 7


@pytest.mark.parametrize('effect, first, group, key, expected', [
    ({}, 'e_shunsuiken_1_hit_dmg', 'na', 'slash', True),
    ({'type': 'charged'}, 'ca', 'na', 'charge', False),
    ({'type': 'plunge'}, 'plunge_high', 'na', 'plunge', False),
    ({}, 'c6_shunsuiken', 'na', 'slash', False),
    ({'lunar': 'bloom'}, 'c6_na', 'na', 'normal_c6', False),
    ({}, 'na_1', 'na', 'trigger 2', False),
    ({}, 'e_skill_dmg', 'skill', 'skill', False),
    ({'input': 'normal'}, 'q_1_hit_dmg', 'burst', 'sword', True),
])
def test_which_scripted_hits_are_normal_attack_inputs(effect, first, group, key, expected):
    assert bool(Simulator.script_normal_input(effect, first, group, key)) == expected


def test_raiden_burst_swings_trigger_yelan_and_xingqiu():
    members = team('Raiden', 'Yelan', 'Xingqiu', 'Bennett')
    tl = simulate(members, carry_plan(members, 'Raiden'))
    raiden = tl.arrays['active_owner'] == tl.names.index('Raiden')
    assert ((tl.labels == 'Yelan: Exquisite Throw 1') & raiden).any()
    assert (np.char.startswith(tl.labels.astype(str), 'Xingqiu: ') & raiden).any()


# ---- Bennett ------------------------------------------------------------------
def test_bennett_uses_his_skill_before_his_burst():
    members = team('Bennett', 'Xiangling', 'Xingqiu', 'Raiden')
    tl = simulate(members, standard_plan(members))
    mine = [(ability, t) for name, ability, t in tl.casts if name == 'Bennett']
    bursts = [i for i, (ability, _) in enumerate(mine) if ability == 'burst']
    assert len(bursts) >= 5
    assert all(i and mine[i - 1][0] == 'skill' and mine[i][1] - mine[i - 1][1] < 3. for i in bursts)
