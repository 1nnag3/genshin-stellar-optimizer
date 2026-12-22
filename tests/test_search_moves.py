"""Replay Generic search proposals with synthetic teams and in-memory gear. No files are written."""
from copy import deepcopy
from dataclasses import asdict, replace
import json

import pytest

from gdu import optimizer as opt
from gdu.characters import Allocation
from gdu.rotation import BASELINE, Plan, default_plan


def example():
    alloc = Allocation((('Alyosha', 6, False), ('Odette', 2, False), ('Sandrone', 2, True), ('Yae', 1, False)))
    members = alloc.as_members()
    plan = default_plan(members)
    ctx = opt.FightContext(members, plan, replace(BASELINE, require_bursts=True))
    return alloc, ctx, opt.initial_gear(ctx)


def test_particle_catch_wait_survives_cache_and_saved_plan():
    _, ctx, gear = example()
    old_key = opt.plan_key(ctx.plan)
    held = replace(ctx.plan, catch_wait=('Alyosha', 25))
    loaded = Plan(**json.loads(json.dumps(asdict(held))))
    assert dict(old_key)['catch_wait'] == ()
    assert opt.plan_key(loaded) != old_key
    assert opt.plan_from_key(opt.plan_key(loaded)).catch_wait == held.catch_wait
    first = ctx.ev(gear).tl
    second = opt.FightContext(ctx.members, loaded, ctx.scenario).ev(gear).tl
    assert first is not second

    def received(tl):
        return next(e['amount'] for e in tl.energy_events if e['source'] == e['character'] == 'Alyosha')

    assert received(second) > received(first)


def test_proposals_use_actual_particle_time_and_preserve_carry():
    _, ctx, gear = example()
    before = deepcopy(ctx.plan)
    tl = ctx.ev(gear).tl
    trials = list(opt.energy_trials(ctx.plan, tl))
    assert ctx.plan == before
    assert ('Alyosha', 25) in {p.catch_wait for p in trials}
    # Yae's next particle would normally go to Odette.
    assert ['Odette', 'Yae', 'Alyosha', 'Sandrone'] in [p.order for p in trials]
    assert all(p.order[-1] == 'Sandrone' and sorted(p.order) == ctx.names for p in trials)
    assert len({opt.plan_key(p) for p in trials}) == len(trials)
    assert all(p.ca_beams == before.ca_beams for p in trials)
    skipped = replace(ctx.plan, q_every=dict.fromkeys(ctx.names, 0))
    assert not list(opt.energy_trials(skipped, tl))
    assert any(not p.catch_wait for p in opt.energy_trials(replace(skipped, catch_wait=('Alyosha', 25)), tl))


def test_theory_handoff_escapes_single_member_optimum_and_respects_locks(monkeypatch):
    _, ctx, gear = example()
    # Isolate set ownership on a strict rotation without any Burst requests.
    ctx = opt.FightContext(ctx.members, replace(ctx.plan, q_every=dict.fromkeys(ctx.names, 0)), ctx.scenario)
    gear[0] = replace(gear[0], artifact_set='ToM')
    gear[1] = replace(gear[1], artifact_set='GT')
    choices = {n: (g.artifact_set,) for n, g in zip(ctx.names, gear)}
    flexible = dict(choices, Alyosha=('ToM', 'GT'), Odette=('GT', 'ToM'))

    def value(ctx, team):
        pair = tuple(g.artifact_set for g in team[:2])
        return {('ToM', 'GT'): 100., ('GT', 'ToM'): 110.}.get(pair, 90.), 0.

    monkeypatch.setattr(opt, '_score_build', value)
    monkeypatch.setattr(opt, '_rebalance', lambda ctx, team: team)
    monkeypatch.setattr(opt, 'optimize_char_rolls', lambda *args: None)
    baseline = deepcopy(gear)
    opt.search_gear(ctx, baseline, sweeps=1, fixed_weapons=True, set_options=flexible)
    assert value(ctx, baseline)[0] == 100.
    result = opt.theory_handoff(ctx, baseline, flexible)
    assert value(ctx, result)[0] == 110.
    assert [g.weapon for g in result] == [g.weapon for g in gear]
    assert opt.theory_handoff(ctx, baseline, choices) == baseline == gear


def test_delay_already_in_the_replay_counts_toward_catch():
    _, ctx, gear = example()
    scenario = replace(ctx.scenario, swap_delay_frames=2)
    delayed = opt.FightContext(ctx.members, ctx.plan, scenario)
    tl = delayed.ev(gear).tl
    waits = {p.catch_wait for p in opt.energy_trials(ctx.plan, tl)}
    assert ('Sandrone', 29) in waits
    assert ('Alyosha', 25) not in waits


def test_two_anemo_members_can_trade_viridescent(monkeypatch):
    from gdu.rotation import mizuki_plan

    members = Allocation((('Faruzan', 6, False), ('Mizuki', 0, False),
                          ('Odette', 2, False), ('Vody', 2, False))).as_members()
    ctx = opt.FightContext(members, mizuki_plan(members), BASELINE)
    gear = opt.initial_gear(ctx)
    gear[0] = replace(gear[0], artifact_set='VV')
    gear[1] = replace(gear[1], artifact_set='SP')
    options = {n: (g.artifact_set,) for n, g in zip(ctx.names, gear)}
    options.update(Faruzan=('VV', 'SP'), Mizuki=('VV', 'SP'))
    monkeypatch.setattr(opt, '_score_build', lambda ctx, team: (1. + (team[1].artifact_set == 'VV'), 0.))
    monkeypatch.setattr(opt, 'optimize_char_rolls', lambda *args: None)
    result = opt.theory_handoff(ctx, gear, options)
    assert [g.artifact_set for g in result[:2]] == ['SP', 'VV']


@pytest.mark.slow
def test_equipped_tuning_uses_wait_without_changing_artifacts():
    from gdu.artifact_gap import as_stats
    from gdu.inventory import rotation_only
    from gdu.rotation import mizuki_plan

    members = Allocation((('Faruzan', 6, False), ('Mizuki', 0, False),
                          ('Odette', 2, False), ('Vody', 2, False))).as_members()
    plan = mizuki_plan(members)
    ctx = opt.FightContext(members, plan, BASELINE)
    gear = [as_stats(n, g, ctx.holder) for n, g in zip(ctx.names, opt.initial_gear(ctx))]
    original = deepcopy(gear)
    base = rotation_only(members, plan, BASELINE, gear, energy_search=False)
    result = rotation_only(members, plan, BASELINE, gear)
    assert result['plan'].catch_wait[0] == 'Faruzan'
    assert result['dps'] > base['dps']
    assert gear == original
    assert opt.FightContext(members, result['plan'], BASELINE).ev(gear).dps(gear) == pytest.approx(result['dps'])
