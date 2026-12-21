"""Check Energy funding, watched account changes and restricted theory gear with in-memory teams."""
import copy
import math
from dataclasses import replace
from types import SimpleNamespace

import pytest

from gdu import optimizer as opt, owned
from gdu.characters import Allocation
from gdu.energy import EnergyLedger
from gdu.rotation import BASELINE, Member, Plan


def _team(scenario, **kwargs):
    members = [Member('Alyosha', 6), Member('Diona', 6), Member('Odette', 2), Member('Tsaritsa', 2, True)]
    plan = Plan(['Odette', 'Alyosha', 'Diona', 'Tsaritsa'], [],
                dict(Alyosha=0, Diona=0, Odette=0, Tsaritsa=2), tsaritsa_mode='honor', honor_pre=2)
    ctx = opt.FightContext(members, plan, scenario, **kwargs)
    gear = opt.initial_gear(ctx)
    for piece, weapon in zip(gear, ['Staff of Homa', 'The Stringless', 'Primordial Jade Cutter', 'Silverdawn']):
        piece.weapon = weapon
        piece.rolls = {'er': 1}
        opt.quick_rolls(piece)
    return ctx, gear


def test_unfunded_request_after_paid_burst_needs_infinite_er():
    ledger = EnergyLedger({'Diona': 80.}, {'Diona': 2.})
    ledger.gain(1., 'Diona', 40., 'skill', particle=True)
    assert ledger.spend(2., 'Diona')
    ledger.gain(15., 'Diona', 15., 'C1')
    assert not ledger.spend(22., 'Diona')
    tl = SimpleNamespace(fight=120., energy_events=ledger.events)
    assert opt.rotation_er(tl, 'Diona', 2., [(22., 'Diona')], include_casts=True) == math.inf
    assert opt.rotation_er(tl, 'Diona', 2., [], include_casts=True) == pytest.approx(2.)


def test_no_particles_cannot_be_repaired_by_spending_more_rolls():
    ctx, gear = _team(replace(BASELINE, require_bursts=True, particle_factor=0.))
    before = copy.deepcopy(gear)
    assert opt.energy_requirements(ctx, gear) == {'Tsaritsa': math.inf}
    assert opt.fit_er(ctx, gear) == before
    assert opt._rebalance(ctx, gear) == before
    assert ctx.dps(gear) == 0.


def test_explicit_opening_caps_survive_cache_reuse_and_external_mutation():
    caps = {'Tsaritsa': 1.1}
    scenario = replace(BASELINE, require_bursts=True)
    ctx, gear = _team(scenario, opening_caps=caps)
    caps['Tsaritsa'] = 3.
    ctx.er_cap(gear)['Tsaritsa'] = 3.
    ev = ctx.ev(gear)
    assert ev.tl.burst_missed and not ev.counted_misses()
    ev.er_cap['Tsaritsa'] = 3.
    assert ctx.ev(gear).er_cap == {'Tsaritsa': 1.1}
    assert opt.energy_requirements(ctx, gear)['Tsaritsa'] <= 1.1
    other, _ = _team(scenario)
    assert other.ev(gear).counted_misses()
    assert opt.energy_requirements(other, gear)['Tsaritsa'] > 1.1


def test_same_context_refreshes_refinements_talents_and_er_caps(monkeypatch):
    ctx, gear = _team(replace(BASELINE, account=True, require_bursts=True))
    gear[2].weapon = 'Favonius Sword'
    refs = {'Favonius Sword': 1}
    levels = {'Odette': {'skill': 4}}
    monkeypatch.setattr(owned, 'weapons', lambda: refs)
    monkeypatch.setattr(owned, 'talents', lambda: levels)
    first = ctx.ev(gear)
    assert first is ctx.ev(gear)
    cap = ctx.er_cap(gear)
    ctx._er_cap_cache[('Odette', gear[2].weapon, gear[2].artifact_set)] = -1.
    refs['Favonius Sword'] = 5
    assert ctx.er_cap(gear) == cap
    second = ctx.ev(gear)
    assert second.tl is not first.tl
    levels['Odette']['skill'] = 9
    assert ctx.ev(gear).tl is not second.tl
    # Even a weapon without an Energy passive can change the cached damage evaluator.
    third = ctx.ev(gear)
    refs['The Stringless'] = 4
    assert ctx.ev(gear) is not third
    assert len(ctx._ev_cache) == 1


def test_set_options_apply_to_the_seed_and_every_weapon_trial(monkeypatch):
    ctx, gear = _team(replace(BASELINE, require_bursts=True))
    alloc = Allocation(tuple((m.name, m.cons, m.signature) for m in ctx.members))
    seed = opt._result(alloc, ctx, gear, 'seed')
    monkeypatch.setattr(opt, '_weapon_pool', lambda sc, m: [gear[ctx.names.index(m.name)].weapon])
    monkeypatch.setattr(opt, '_rotation_pass', lambda alloc, start, *args, **kwargs: start)
    options = {'Odette': ('HotF',), 'Tsaritsa': ('DDS', 'BS')}
    result = opt.refine(alloc, seed, ctx.scenario, fixed_weapons=True, set_options=options, max_rounds=1, sweeps=1)
    assert result.gear[2].artifact_set == 'HotF'
    assert result.gear[3].artifact_set in options['Tsaritsa']
    assert seed.gear[2].artifact_set != 'HotF'
    for invalid in ({'Odette': ()}, {'Odette': ('VV',)}, {'Yae': ('HotF',)}):
        with pytest.raises(ValueError, match='artifact set'):
            opt.search_gear(ctx, gear, set_options=invalid)


def test_deep_trial_can_win_only_after_refitting_main_stat_and_revisiting_set(monkeypatch):
    ctx, gear = _team(BASELINE)
    gear[2].weapon = 'Favonius Sword'
    fields = [('artifact_set', ['Starspark', 'DDS']), ('circlet', ['cr', 'cd'])]
    weapon = 'Primordial Jade Cutter'

    # Synthetic scores isolate a losing weapon that needs a different circlet and
    # CRIT roll balance before the previously rejected set becomes an improvement.
    def score(ctx, team):
        piece = team[2]
        if piece.weapon != weapon:
            return (10., 0.)
        balanced = piece.circlet == 'cd' and piece.rolls['cr'] == 10
        if balanced:
            return (11. if piece.artifact_set == 'DDS' else 9., 0.)
        return (8. - int(piece.circlet == 'cd') - int(piece.artifact_set == 'DDS'), 0.)

    def fit(ev, team, i):
        if team[i].circlet == 'cd':
            team[i].rolls = {'er': 1, 'cr': 10, 'cd': 9}

    monkeypatch.setattr(opt, '_score_build', score)
    monkeypatch.setattr(opt, 'optimize_char_rolls', fit)
    regular, _ = opt._weapon_trial(ctx, gear, 2, weapon, fields)
    deep, trial = opt._weapon_trial(ctx, gear, 2, weapon, fields, deep=True)
    assert regular < score(ctx, gear) < deep
    assert trial[2].artifact_set == 'DDS'
    assert trial[2].circlet == 'cd'
    assert gear[2].weapon == 'Favonius Sword'
