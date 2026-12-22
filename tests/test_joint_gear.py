"""Regression tests for joint theory gear search on simulated teams. No file I/O."""
from dataclasses import replace
from types import SimpleNamespace

import pytest

from gdu import optimizer as opt
from gdu.artifacts import budget
from gdu.characters import Allocation
from gdu.energy import EnergyLedger
from gdu.rotation import BASELINE, Member, Plan, WHEN_AVAILABLE


def test_floor_uses_paid_casts_refunds_temporary_er_and_full_opening():
    ledger = EnergyLedger({'Diona': 80.}, {'Diona': 2.})
    ledger.state['Diona'] = 80.
    ledger.gain(1, 'Diona', 1., 'opening', particle=True)
    ledger.spend(2, 'Diona')
    ledger.gain(3, 'Diona', 40., 'skill', particle=True, er_bonus=.25)
    ledger.gain(4, 'Diona', 10., 'refund')
    ledger.spend(5, 'Diona')
    tl = SimpleNamespace(scenario=replace(BASELINE, start_full_energy=True), energy_events=ledger.events, fight=120.)
    assert opt.rotation_er(tl, 'Diona', 2.) is None
    assert opt.rotation_er(tl, 'Diona', 2., include_casts=True) == pytest.approx(1.5)


def shell_team():
    members = [Member('Alyosha', 6), Member('Diona', 6), Member('Odette', 2), Member('Tsaritsa', 2, True)]
    plan = Plan(['Odette', 'Alyosha', 'Diona', 'Tsaritsa'], [],
                dict(Alyosha=0, Diona=0, Odette=0, Tsaritsa=1), tsaritsa_mode='honor', honor_pre=2, honor_tail=10)
    ctx = opt.FightContext(members, plan, replace(BASELINE, require_bursts=True))
    gear = opt.initial_gear(ctx)
    for g, w in zip(gear, ['Staff of Homa', 'The Stringless', 'Favonius Sword', 'Silverdawn']):
        g.weapon = w
        g.rolls = {'er': 1}
        opt.quick_rolls(g)
    return ctx, gear


def test_replacing_favonius_repairs_teammate_before_ranking():
    ctx, gear = shell_team()
    floors = opt.energy_requirements(ctx, gear)
    assert set(floors) == {'Tsaritsa'}
    changed = list(gear)
    changed[2] = replace(gear[2], weapon='Primordial Jade Cutter')
    assert ctx.ev(changed).counted_misses()
    assert opt.energy_requirements(ctx, changed)['Tsaritsa'] > floors['Tsaritsa']
    score, fitted = opt._weapon_trial(ctx, gear, 2, changed[2].weapon, list(opt._artifact_fields(ctx, 'Odette')))
    assert gear[2].weapon == 'Favonius Sword'
    assert fitted[3].rolls['er'] > gear[3].rolls['er']
    assert not ctx.ev(fitted).counted_misses()
    assert score[0] > 0.
    assert score[0] == pytest.approx(ctx.ev(fitted).dps(fitted))
    assert all(sum(g.rolls.values()) == budget()['liquid'] for g in fitted)
    restored = list(fitted)
    restored[2] = gear[2]
    assert opt._rebalance(ctx, restored)[3].rolls.get('er', 0) < fitted[3].rolls['er']


def test_weapon_losing_in_isolation_wins_with_artifacts_then_revisits_first_holder(monkeypatch):
    ctx, gear = shell_team()
    ctx = opt.FightContext(ctx.members, replace(ctx.plan, q_every={n: 0 for n in ctx.names}))
    pools = {n: [g.weapon] for n, g in zip(ctx.names, gear)}
    pools['Odette'].append('Primordial Jade Cutter')
    monkeypatch.setattr(opt, '_weapon_pool', lambda sc, member: pools[member.name])
    monkeypatch.setattr(opt, 'optimize_char_rolls', lambda *args: None)
    monkeypatch.setattr(opt, '_artifact_fields', lambda *args: [('circlet', ['cr', 'cd'])])

    def score(ctx, gear):
        jade = gear[2].weapon == 'Primordial Jade Cutter'
        return (10 - int(jade) + 3 * int(jade and gear[2].circlet == 'cd')
                + int(jade and gear[0].circlet == 'cd'), 0.)

    monkeypatch.setattr(opt, '_score_build', score)
    opt.search_gear(ctx, gear)
    assert gear[2].weapon == 'Primordial Jade Cutter'
    assert gear[0].circlet == gear[2].circlet == 'cd'
    assert score(ctx, gear)[0] == 13


def test_refine_revisits_gear_after_rotation_improves(monkeypatch):
    ctx, gear = shell_team()
    alloc = Allocation(tuple((m.name, m.cons, m.signature) for m in ctx.members))
    seed = opt._result(alloc, ctx, gear, 'seed')
    visited = []

    def sweep(ctx, gear, **kwargs):
        visited.append(ctx.plan.honor_tail)
        return gear

    def rotate(alloc, start, *args):
        if len(visited) == 1:
            return replace(start, dps=start.dps + 1., plan=replace(start.plan, honor_tail=5))
        return start

    monkeypatch.setattr(opt, 'search_gear', sweep)
    monkeypatch.setattr(opt, '_rotation_pass', rotate)
    monkeypatch.setattr(opt, '_weapon_pool', lambda sc, m: [gear[ctx.names.index(m.name)].weapon])
    opt.refine(alloc, seed, ctx.scenario)
    assert visited == [ctx.plan.honor_tail, 5]


def test_fixed_weapons_respect_pool_and_flexible_cadence_has_no_floor():
    ctx, gear = shell_team()
    ctx = opt.FightContext(ctx.members, replace(ctx.plan, q_every=dict(ctx.plan.q_every, Tsaritsa=WHEN_AVAILABLE)),
                           ctx.scenario)
    assert opt.energy_requirements(ctx, gear) == {}
    with pytest.raises(ValueError, match='not available'):
        opt.search_gear(ctx, gear, fixed_weapons={'Tsaritsa': 'Favonius Sword'})


def test_refinement_change_separates_cached_timelines(monkeypatch):
    from gdu import owned
    ctx, gear = shell_team()
    scenario = replace(ctx.scenario, account=True)
    ref = {'Favonius Sword': 1}
    monkeypatch.setattr(owned, 'weapons', lambda: dict(ref))

    def timeline():
        return opt.FightContext(ctx.members, ctx.plan, scenario).ev(gear).tl

    first = timeline()
    assert first is timeline()
    ref['Favonius Sword'] = 5
    assert first is not timeline()


def test_only_shortlisted_weapons_are_rebuilt_and_only_the_leader_deeply(monkeypatch):
    ctx, gear = shell_team()
    pools = {n: [g.weapon] for n, g in zip(ctx.names, gear)}
    extra = ['Primordial Jade Cutter', 'Mistsplitter Reforged', 'Skyward Blade', 'Aquila Favonia', "Lion's Roar"]
    pools['Odette'] += extra
    values = dict(zip(extra, (5., 4., 3., 2., 1.)))
    monkeypatch.setattr(opt, '_weapon_pool', lambda sc, member: pools[member.name])
    monkeypatch.setattr(opt, '_score_build', lambda ctx, gear: (values.get(gear[2].weapon, 0.), 0.))
    screened, rebuilt, deeply = [], [], []

    def trial(ctx, gear, i, weapon, fields, *, deep=False):
        if i == 2:
            seen = deeply if deep else screened if len(fields) == 1 else rebuilt
            seen.append(weapon)
        built = list(gear)
        built[i] = replace(gear[i], weapon=weapon)
        return (values.get(built[2].weapon, 0.), 0.), built

    monkeypatch.setattr(opt, '_weapon_trial', trial)
    opt.search_gear(ctx, gear, deep=True)
    assert gear[2].weapon == extra[0]
    assert sorted(screened) == sorted(pools['Odette'])  # Once, although the search revisits her.
    # First visit, then one more that finds nothing and settles her.
    assert rebuilt == [*extra[:3], 'Favonius Sword'] * 2
    assert deeply == [extra[0]] * 2


def test_alternative_start_far_behind_is_dropped_after_one_sweep(monkeypatch):
    ctx, gear = shell_team()
    alloc = Allocation(tuple((m.name, m.cons, m.signature) for m in ctx.members))
    seed = opt._result(alloc, ctx, gear, 'seed')
    weak, close = ([replace(g, rolls=dict(g.rolls)) for g in gear] for _ in range(2))
    for g in weak:
        g.rolls = {}
    sweeps = []

    def sweep(ctx, trial, **kwargs):
        sweeps.append(('weak' if trial is weak else 'close' if trial is close else 'main', kwargs['sweeps']))
        return trial

    monkeypatch.setattr(opt, 'search_gear', sweep)
    monkeypatch.setattr(opt, 'alt_gear_seeds', lambda ctx: [weak, close])
    monkeypatch.setattr(opt, '_rotation_pass', lambda alloc, start, *args, **kwargs: start)
    monkeypatch.setattr(opt, '_weapon_pool', lambda sc, m: [gear[ctx.names.index(m.name)].weapon])
    opt.refine(alloc, seed, ctx.scenario, deep=True, energy_search=False, set_handoffs=False)
    assert sweeps == [('main', 6), ('weak', 1), ('close', 1), ('close', 6)]
