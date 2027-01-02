"""Unit tests for independent opening actions (#12), starting with Danica on Tsaritsa Honor. No file I/O."""
from dataclasses import asdict, replace
import json

import numpy as np
import pytest

from gdu import optimizer as opt
from gdu.characters import Allocation
from gdu.rotation import BASELINE, Plan, default_plan, honor_plan, simulate


def _honor_danica_team(danica_cons=0, fourth=('Alyosha', 6, False)):
    alloc = Allocation(tuple(sorted((
        ('Danica', danica_cons, False),
        ('Odette', 2, False),
        ('Tsaritsa', 2, True),
        fourth,
    ))))
    members = alloc.as_members()
    plan = honor_plan(members)
    return alloc, members, plan


def test_disabled_opener_replays_identically_and_json_roundtrips():
    _, members, plan = _honor_danica_team(danica_cons=2)
    assert plan.opening_actions == {}
    split = replace(
        plan,
        opening_order=['Danica', 'Alyosha', 'Danica', 'Odette', 'Tsaritsa'],
        opening_actions={'Danica': 'setup_then_burst', 'Tsaritsa': 'short_tail_0'},
    )
    loaded = Plan(**json.loads(json.dumps(asdict(split))))
    assert loaded.opening_actions == split.opening_actions
    assert opt.plan_key(loaded) == opt.plan_key(split)
    assert opt.plan_from_key(opt.plan_key(loaded)).opening_actions == split.opening_actions

    # Old saved plan without opening_actions replays bit-for-bit identically.
    old_dict = asdict(plan)
    del old_dict['opening_actions']
    restored = Plan(**old_dict)
    tl_a = simulate(members, plan, BASELINE)
    tl_b = simulate(members, restored, BASELINE)
    assert np.array_equal(tl_a.arrays['t'], tl_b.arrays['t'])
    assert np.array_equal(tl_a.arrays['mv_atk'], tl_b.arrays['mv_atk'])


def test_c0_c1_danica_split_opener_sets_anchor_then_enters_and_attempts_single_burst():
    _, members, base = _honor_danica_team(danica_cons=1)
    plan = replace(
        base,
        order=['Alyosha', 'Danica', 'Odette', 'Tsaritsa'],
        opening_order=['Danica', 'Alyosha', 'Odette', 'Danica', 'Tsaritsa'],
        opening_actions={'Danica': 'setup_then_burst'},
    )
    opt.validate_opening(members, plan)
    sc = replace(BASELINE, require_bursts=True)
    ctx = opt.FightContext(members, plan, sc)
    gear = opt._rebalance(ctx, opt.initial_gear(ctx))
    tl = ctx.ev(gear).tl

    # Cycle 0 visits: Danica (skill) -> Alyosha -> Odette -> Danica (entry + burst) -> Tsaritsa.
    c0_actions = [a for a in tl.actions if a['cycle'] == 0]
    assert [a['character'] for a in c0_actions] == ['Danica', 'Alyosha', 'Odette', 'Danica', 'Tsaritsa']
    # Cycle 1 uses the ordinary repeating order (Danica only once).
    c1_actions = [a for a in tl.actions if a['cycle'] == 1]
    assert [a['character'] for a in c1_actions] == ['Alyosha', 'Danica', 'Odette', 'Tsaritsa']

    # First visit casts Skill only; second visit casts Entry and attempts Burst (no duplicate Burst in cycle 0!).
    c0_end = tl.cycle_starts[1]
    dan_c0_casts = [(kind, t) for who, kind, t in tl.casts if who == 'Danica' and t < c0_end]
    kinds = [k for k, _ in dan_c0_casts]
    assert kinds[:2] == ['skill', 'entry']
    assert kinds.count('burst') <= 1
    # With C1 (+20 flat energy on Entry + particles from Skill + Alyosha), Danica funds her cycle-0 Burst!
    assert 'burst' in kinds


def test_c2_danica_split_opener_uses_entry_once_and_does_not_stall_on_visit_two():
    _, members, base = _honor_danica_team(danica_cons=2)
    plan = replace(
        base,
        order=['Alyosha', 'Danica', 'Odette', 'Tsaritsa'],
        opening_order=['Danica', 'Alyosha', 'Danica', 'Odette', 'Tsaritsa'],
        opening_actions={'Danica': 'setup_then_burst'},
    )
    sc = replace(BASELINE, require_bursts=True)
    ctx = opt.FightContext(members, plan, sc)
    gear = opt._rebalance(ctx, opt.initial_gear(ctx))
    tl = ctx.ev(gear).tl

    c0_end = tl.cycle_starts[1]
    dan_c0_casts = [(kind, t) for who, kind, t in tl.casts if who == 'Danica' and t < c0_end]
    # Visit 1 uses C2 once-per-fight entry + skill; visit 2 goes straight to burst without waiting 16 s for entry CD!
    assert [k for k, _ in dan_c0_casts] == ['entry', 'skill', 'burst']
    dan_c0_visits = [a for a in tl.actions if a['cycle'] == 0 and a['character'] == 'Danica']
    assert len(dan_c0_visits) == 2
    # Second visit should finish well before 16 s entry CD (no 13 s stall!).
    assert dan_c0_visits[1]['end'] < 10.0
    # Verify cycle 1 preserves state cleanly (Danica uses normal entry + burst once anchor is live).
    c1_start, c1_end = tl.cycle_starts[1], tl.cycle_starts[2]
    dan_c1_casts = [kind for who, kind, t in tl.casts if who == 'Danica' and c1_start <= t < c1_end]
    assert dan_c1_casts == ['entry', 'burst']


def test_payable_vs_unreachable_opening_burst_and_reject_dropped_required_cast():
    _, members, base = _honor_danica_team(danica_cons=0)
    sc = replace(BASELINE, require_bursts=True)
    # Genuinely unreachable opening Burst: zero particles (particle_factor=0), C0 Danica cannot reach 60 Energy.
    split = replace(
        base,
        order=['Alyosha', 'Danica', 'Odette', 'Tsaritsa'],
        opening_order=['Danica', 'Alyosha', 'Danica', 'Odette', 'Tsaritsa'],
        opening_actions={'Danica': 'setup_then_burst'},
    )
    dry_sc = replace(sc, particle_factor=0.)
    ev_dry = opt.FightContext(members, split, dry_sc).ev(opt.initial_gear(opt.FightContext(members, split, dry_sc)))
    # Danica's cycle-0 Burst failed because zero particles arrived.
    assert any(who == 'Danica' for _, who in ev_dry.tl.burst_missed)

    # Dropping a character with a strict cycle-0 Burst (Alyosha q_every=1) must be rejected by validate_opening
    # AND penalized by Simulator.run via burst_timing_misses.
    dropped = replace(base, opening_order=['Danica', 'Odette', 'Tsaritsa'])
    with pytest.raises(ValueError, match='silently drops required cycle-0 Burst'):
        opt.validate_opening(members, dropped)
    ctx_drop = opt.FightContext(members, dropped, sc)
    ev_drop = ctx_drop.ev(opt.initial_gear(ctx_drop))
    assert any(who == 'Alyosha' for _, who in ev_drop.tl.burst_timing_misses)
    assert ev_drop.dps(opt.initial_gear(ctx_drop)) == 0.

    # Omitting a character whose Burst is NOT scheduled (q_every=0) IS legal in a shorter opener.
    _, members_yae, base_yae = _honor_danica_team(danica_cons=2, fourth=('Yae', 1, False))
    assert base_yae.q_every['Yae'] == 0
    shorter = replace(base_yae, opening_order=['Danica', 'Odette', 'Tsaritsa'])
    opt.validate_opening(members_yae, shorter)
    # opening_trials produces distinct legal openers (current, split Danica, shorter opener) holding repeating plan fixed.
    trials = list(opt.opening_trials(members_yae, base_yae))
    assert len(trials) >= 3
    assert all(t.order == base_yae.order and t.honor_tail == base_yae.honor_tail for t in trials)
    assert any(t.opening_actions.get('Danica') == 'setup_then_burst' for t in trials)
    assert any(t.opening_actions.get('Tsaritsa', '').startswith('short_tail_') for t in trials)


def test_older_double_visit_opener_can_retry_a_burst_it_could_not_afford():
    """opening_prime sends the Traveler in twice. The second visit may Burst when the first one lacked Energy."""
    alloc = Allocation((('Alyosha', 6, False), ('CMC', 6, False), ('Odette', 0, False), ('Vesna', 0, True)))
    members = alloc.as_members()
    plan = replace(default_plan(members), opening_prime='CMC')
    ctx = opt.FightContext(members, plan, replace(BASELINE, require_bursts=True))
    tl = ctx.ev(opt._rebalance(ctx, opt.initial_gear(ctx))).tl

    first_cycle_end = tl.cycle_starts[1]
    first_visit_end = next(a['end'] for a in tl.actions if a['character'] == 'CMC')
    missed = [t for t, who in tl.burst_missed if who == 'CMC' and t < first_cycle_end]
    cast = [t for who, kind, t in tl.casts if (who, kind) == ('CMC', 'burst') and t < first_cycle_end]
    assert len(missed) == 1 and missed[0] <= first_visit_end
    assert len(cast) == 1 and cast[0] > first_visit_end
