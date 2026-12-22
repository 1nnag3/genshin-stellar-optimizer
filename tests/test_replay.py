"""Replayed fights must match full simulations exactly (gdu.replay)."""
import random

import numpy as np
import pytest

from gdu import optimizer as opt
from gdu.replay import FightMemory, with_er
from gdu.rotation import BASELINE, Member, simulate, standard_plan

TEAMS = {
    'Sandrone': [('Odette', 2), ('Sandrone', 0), ('Alyosha', 6), ('Danica', 0)],
    'Vesna': [('Odette', 2), ('Vesna', 2), ('Tsaritsa', 0), ('Vody', 0)],
    'Mizuki': [('Mizuki', 6), ('Odette', 2), ('CMC', 6), ('Bennett', 6)],
    'Mitya': [('Mitya', 2), ('Valeriy', 6), ('Odette', 0), ('Beidou', 6)],
    'Keqing': [('Keqing', 0), ('Yelan', 0), ('Qingping', 6), ('Zhongli', 0)],
    'Xiao': [('Xiao', 1), ('Xianyun', 0), ('Faruzan', 6), ('Bennett', 6)],
    'Hu Tao': [('Hu Tao', 1), ('Yelan', 0), ('Furina', 2), ('Xianyun', 0)],
    'Ganyu': [('Ganyu', 0), ('Shenhe', 0), ('Diona', 6), ('Chongyun', 6)],
}


def _same(a, b):
    """Compare everything a finished fight records."""
    assert list(a.labels) == list(b.labels)
    assert set(a.arrays) == set(b.arrays)
    for key in a.arrays:
        assert np.array_equal(a.arrays[key], b.arrays[key]), key
    skip = {'arrays', 'labels', 'rows', 'members', 'favonius_hits', 'energy_events', 'end_energy', 'energy_wasted'}
    for key, value in a.__dict__.items():
        if key not in skip and not key.startswith('_'):
            assert value == b.__dict__[key], key
    assert a.end_energy == pytest.approx(b.end_energy)
    assert a.energy_wasted == pytest.approx(b.energy_wasted, abs=1e-6)
    assert len(a.energy_events) == len(b.energy_events)
    for x, y in zip(a.energy_events, b.energy_events):
        assert x == pytest.approx(y)
    assert len(a.favonius_hits) == len(b.favonius_hits)
    for x, y in zip(a.favonius_hits, b.favonius_hits):
        assert (x.holder, x.hit_time, x.chance, x.before_event) == (y.holder, y.hit_time, y.chance, y.before_event)
        assert x.energy == pytest.approx(y.energy)


def _profiles(members, count, seed=3):
    """Plausible gear changes: other ER values, weapons, CRIT Rates and sets."""
    rng = random.Random(seed)
    ctx = opt.FightContext(members, standard_plan(members), BASELINE)
    gear = opt.initial_gear(ctx)
    for _ in range(count):
        i = rng.randrange(4)
        g = gear[i]
        change = rng.choice(('er', 'er', 'weapon', 'circlet', 'set'))
        if change == 'er':
            g.rolls = {**g.rolls, 'er': rng.randint(0, 10)}
            opt.quick_rolls(g, name=ctx.names[i])
        elif change == 'weapon':
            g.weapon = rng.choice(opt._weapon_pool(BASELINE, ctx.members[i]))
        elif change == 'circlet':
            g.circlet = rng.choice(('cr', 'cd'))
        else:
            g.artifact_set = rng.choice(opt.allowed_sets(ctx.names[i], BASELINE))
        yield ctx, dict(ctx.profile_key(gear))


@pytest.mark.parametrize('team', TEAMS)
def test_shortcuts_match_the_full_simulation(team):
    members = sorted((Member(n, c) for n, c in TEAMS[team]), key=lambda m: m.name)
    memory = FightMemory()
    previous = None
    replays = 0
    for ctx, profile in _profiles(members, 12):
        full = simulate(members, ctx.plan, BASELINE, profile)
        _same(simulate(members, ctx.plan, BASELINE, profile, memory), full)
        if previous is not None and all(profile[n][1:] == previous[0][n][1:] for n in profile):
            replayed = with_er(previous[1], {n: profile[n][0] for n in profile})
            if replayed is not None:
                _same(replayed, full)
                replays += 1
        previous = profile, full
    assert replays


def test_er_replay_gives_up_when_a_burst_changes():
    members = [Member(n, c) for n, c in TEAMS['Sandrone']]
    ctx = opt.FightContext(members, standard_plan(members), BASELINE)
    fight = ctx.ev(opt.initial_gear(ctx)).tl
    assert with_er(fight, dict.fromkeys(fight.er_profile, .1)) is None
    assert with_er(fight, fight.er_profile).energy_events == fight.energy_events


def test_fight_memory_does_not_leak_weapon_er_bonus():
    members = sorted((Member(n, c) for n, c in TEAMS['Keqing']), key=lambda m: m.name)
    plan = standard_plan(members)
    p_fleuve = {m.name: (1.5, 'Fleuve Cendre Ferryman' if m.name == 'Keqing' else 'Favonius Lance', .5, '') for m in members}
    p_iron = {m.name: (1.5, 'Iron Sting' if m.name == 'Keqing' else 'Favonius Lance', .5, '') for m in members}
    memory = FightMemory()
    simulate(members, plan, BASELINE, p_fleuve, memory)
    _same(simulate(members, plan, BASELINE, p_iron, memory), simulate(members, plan, BASELINE, p_iron))


def test_ayato_energy_condition_disables_er_replay():
    from dataclasses import replace

    members = sorted([Member('Ayato', 0), Member('Bennett', 6), Member('Xiangling', 6), Member('Kazuha', 0)], key=lambda m: m.name)
    profile = {m.name: (1.2 if m.name == 'Ayato' else 2.5, 'Favonius Sword', .5, '') for m in members}
    tl = simulate(members, standard_plan(members), replace(BASELINE, start_full_energy=False), profile)
    assert not tl.er_replayable
    assert with_er(tl, {n: 1.5 if n == 'Ayato' else 2.5 for n in profile}) is None
