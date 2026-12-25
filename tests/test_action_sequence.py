"""Unit tests for the general action sequence prototype (#15). No file I/O."""
from dataclasses import replace
import json

import numpy as np
import pytest

from gdu import optimizer as opt
from gdu.action_sequence import (
    ActionSequence,
    ActionStep,
    SequenceContext,
    Visit,
    format_sequence_trace,
    plan_to_sequence,
    search_action_sequences,
    sequence_edits,
    sequence_from_dict,
    sequence_key,
    sequence_to_dict,
    simulate_sequence,
    validate_sequence,
)
from gdu.characters import Allocation
from gdu.rotation import BASELINE, default_plan, honor_plan, mitya_plan, mizuki_plan


@pytest.mark.parametrize('label,make_plan,entries,boss', [
    ('Sandrone_dummy', default_plan, (('Alyosha', 6, False), ('Odette', 2, False), ('Sandrone', 0, True), ('Yae', 1, False)), ''),
    ('SandroneC2_boss', default_plan, (('Odette', 2, False), ('Sandrone', 2, True), ('Vody', 2, True), ('Yae', 1, False)), 'Guardian'),
    ('Vesna_dummy', default_plan, (('Faruzan', 6, False), ('Odette', 2, False), ('Vesna', 2, True), ('Vody', 2, False)), ''),
    ('Honor_dummy', honor_plan, (('Alyosha', 6, False), ('Diona', 6, False), ('Odette', 2, False), ('Tsaritsa', 2, True)), ''),
    ('Mitya_Valeriy', mitya_plan, (('CMC', 6, False), ('Mitya', 2, True), ('Odette', 2, False), ('Valeriy', 6, False)), ''),
    ('Mizuki_dummy', mizuki_plan, (('Faruzan', 6, False), ('Mizuki', 0, False), ('Odette', 2, False), ('Vody', 2, False)), ''),
])
def test_plan_to_sequence_proves_replay_parity_hits_energy_cooldowns_and_boss_scores(label, make_plan, entries, boss):
    alloc = Allocation(tuple(sorted(entries)))
    members = alloc.as_members()
    plan = make_plan(members)
    sc = replace(BASELINE, require_bursts=True, boss=boss)
    ctx_plan = opt.FightContext(members, plan, sc)
    gear = opt._rebalance(ctx_plan, opt.initial_gear(ctx_plan))
    ev_plan = ctx_plan.ev(gear)

    seq = plan_to_sequence(members, plan)
    # Deterministic cache key and JSON round-trip.
    roundtripped = sequence_from_dict(json.loads(json.dumps(sequence_to_dict(seq))))
    assert sequence_key(roundtripped) == sequence_key(seq)

    ctx_seq = SequenceContext(members, roundtripped, sc)
    ev_seq = ctx_seq.ev(gear)

    # Exact replay parity: hits, hit times, MVs, casts (cooldowns), energy events, and boss/dummy score!
    assert ev_plan.tl.casts == ev_seq.tl.casts
    assert np.allclose(ev_plan.tl.arrays['t'], ev_seq.tl.arrays['t'])
    assert np.allclose(ev_plan.tl.arrays['mv_atk'], ev_seq.tl.arrays['mv_atk'])
    assert len(ev_plan.tl.energy_events) == len(ev_seq.tl.energy_events)
    assert ev_plan.dps(gear) == pytest.approx(ev_seq.dps(gear))


def test_validator_rejects_invalid_actions_impossible_cancels_unbounded_loops_and_illegal_swaps():
    members = Allocation((
        ('Danica', 0, False), ('Mitya', 2, True), ('Odette', 2, False), ('Yae', 1, False),
    )).as_members()

    # 1. Invalid action for kit (Yae cannot Burst in modeled kit).
    bad_action = ActionSequence(loop=(Visit('Yae', (ActionStep('burst'),)), Visit('Mitya', (ActionStep('skill'),))))
    with pytest.raises(ValueError, match='Invalid action'):
        validate_sequence(members, bad_action)

    # 2. Constellation-gated action (Danica c2_entry at C0).
    bad_cons = ActionSequence(loop=(Visit('Danica', (ActionStep('c2_entry'), ActionStep('skill'))), Visit('Odette', (ActionStep('skill'), ActionStep('coda')))))
    with pytest.raises(ValueError, match='C2'):
        validate_sequence(members, bad_cons)

    # 3. Impossible cancel parameter.
    bad_cancel = ActionSequence(loop=(Visit('Mitya', (ActionStep('skill', params=(('cancel', 'mid_beam'),)),)), Visit('Odette', (ActionStep('skill'),))))
    with pytest.raises(ValueError, match='Impossible cancel'):
        validate_sequence(members, bad_cancel)

    # 4. Unbounded / invalid loop repeat and empty loop.
    bad_repeat = ActionSequence(loop=(Visit('Yae', (ActionStep('skill', repeat=99),)), Visit('Odette', (ActionStep('skill'),))))
    with pytest.raises(ValueError, match='Unbounded'):
        validate_sequence(members, bad_repeat)
    with pytest.raises(ValueError, match='cannot be empty'):
        validate_sequence(members, ActionSequence(loop=()))

    # 5. Illegal swap to same character (adjacent or wrap-around).
    bad_swap = ActionSequence(loop=(Visit('Odette', (ActionStep('skill'),)), Visit('Odette', (ActionStep('coda'),))))
    with pytest.raises(ValueError, match='Illegal swap'):
        validate_sequence(members, bad_swap)
    bad_wrap = ActionSequence(loop=(
        Visit('Odette', (ActionStep('skill'),)),
        Visit('Yae', (ActionStep('skill'),)),
        Visit('Odette', (ActionStep('coda'),)),
    ))
    with pytest.raises(ValueError, match='wrap-around'):
        validate_sequence(members, bad_wrap)


def test_readable_trace_includes_actual_waits_and_skipped_optional_actions():
    members = Allocation((
        ('Mitya', 2, True), ('Odette', 2, False), ('Sucrose', 0, False), ('Valeriy', 6, False),
    )).as_members()
    seq = ActionSequence(
        loop=(
            Visit('Odette', (ActionStep('skill'), ActionStep('coda'))),
            Visit('Valeriy', (ActionStep('skill'), ActionStep('mortar', optional=True), ActionStep('burst', optional=True)), catch_wait_frames=12),
            Visit('Sucrose', (ActionStep('skill', optional=True), ActionStep('n1', optional=True))),
            Visit('Mitya', (ActionStep('hold_skill'), ActionStep('detonate'))),
        ),
        mitya_mode='overload',
        q_every=(('Mitya', 0), ('Odette', 0), ('Sucrose', 0), ('Valeriy', -1)),
    )
    tl = simulate_sequence(members, seq, replace(BASELINE, fight_seconds=35.))
    text = format_sequence_trace(tl, max_lines=60)
    assert 'catch_wait' in text
    assert 'skipped:' in text
    assert 'Valeriy E' in text
    assert '->' in seq.format_short()


def test_sequence_edits_and_search_with_er_screening_and_diverse_beam():
    alloc = Allocation((('Mitya', 2, True), ('Odette', 2, False), ('Sucrose', 6, False), ('Valeriy', 6, False)))
    members = alloc.as_members()
    plan = replace(mitya_plan(members), q_every={'Mitya': 1, 'Odette': 2, 'Sucrose': 0, 'Valeriy': 1})
    seq = plan_to_sequence(members, plan)
    edits = sequence_edits(members, seq, BASELINE, max_edits=30)
    assert len(edits) >= 5
    for e in edits:
        validate_sequence(members, e, BASELINE)

    sc = replace(BASELINE, require_bursts=True)
    ctx = SequenceContext(members, seq, sc)
    gear = opt._rebalance(ctx, opt.initial_gear(ctx))
    out = search_action_sequences(
        alloc, seq, gear, sc, 'high',
        mode='diverse', beam_width=2, max_rounds=2, screen='er', shortlist=4, max_evals=8,
    )
    assert out.best_dps > 0.
    replay = SequenceContext(members, out.best_sequence, sc).ev(out.best_gear).dps(out.best_gear)
    assert replay == pytest.approx(out.best_dps)
