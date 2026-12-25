"""Unit tests for bounded diverse beam search (#9). Reads no external files and writes no files."""
from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace

import pytest

from gdu import optimizer as opt
from gdu.artifact_gap import as_stats
from gdu.beam_search import BeamEntry, beam_search_rotations, select_beam, strategy_key
from gdu.characters import Allocation
from gdu.rotation import BASELINE, Plan, default_plan


def _fake_result(plan, dps):
    return SimpleNamespace(plan=plan, dps=float(dps), gear=[], tl=None, stage='B')


def test_two_edits_together_beat_initial_plan_while_neither_edit_wins_alone():
    """Deterministic regression: greedy fails, score beam can get trapped in one strategy,
    and diverse beam retains the distinct lower-scoring strategy to unlock the two-step winner."""
    alloc = Allocation((('Alyosha', 6, False), ('Odette', 2, False), ('Sandrone', 0, True), ('Yae', 1, False)))
    p0 = Plan(['Odette', 'Yae', 'Alyosha', 'Sandrone'], [3, 3, 3],
              {'Odette': 0, 'Yae': 0, 'Alyosha': 1, 'Sandrone': 1})
    # Same strategy as p0 (same order + q_every), slightly weaker than p0 (99, 98) — distractors for score beam.
    p_same1 = replace(p0, sandrone_q_after=1)
    p_same2 = replace(p0, sandrone_q_after=2)
    # Distinct strategy (reordered supports), weaker alone (95 < 100), but unlocks a second edit (catch_wait) at 120!
    p_alt = replace(p0, order=['Yae', 'Odette', 'Alyosha', 'Sandrone'])
    p_win = replace(p_alt, catch_wait=('Alyosha', 20))
    # Independent second edit alone on p0 also loses (96 < 100).
    p_catch_only = replace(p0, catch_wait=('Alyosha', 20))

    scores = {
        opt.plan_key(p0): 100.,
        opt.plan_key(p_same1): 99.,
        opt.plan_key(p_same2): 98.,
        opt.plan_key(p_catch_only): 96.,
        opt.plan_key(p_alt): 95.,
        opt.plan_key(p_win): 120.,
    }

    def gen(parent):
        k = opt.plan_key(parent.plan)
        if k == opt.plan_key(p0):
            # Include duplicates on purpose to test deduplication.
            return [p_same1, p_same1, p_same2, p_catch_only, p_alt, p_alt]
        if k == opt.plan_key(p_alt):
            return [p_win, p0]
        return []

    def ev(plan, _parent):
        return _fake_result(plan, scores[opt.plan_key(plan)]), 0.

    start = _fake_result(p0, 100.)
    # Greedy (width=1) keeps only p0 and stops without expanding p_alt.
    greedy = beam_search_rotations(alloc, start, BASELINE, mode='greedy', max_rounds=4, patience=2,
                                   candidate_generator=gen, evaluate_candidate=ev)
    assert greedy.best.dps == 100.

    # Score beam of width=3 fills with p0 (100), p_same1 (99), p_same2 (98) and drops p_alt (95).
    score_beam = beam_search_rotations(alloc, start, BASELINE, mode='score', beam_width=3, max_rounds=4, patience=2,
                                       candidate_generator=gen, evaluate_candidate=ev)
    assert score_beam.best.dps == 100.

    # Diverse beam of width=3 keeps p0 (strategy A) AND p_alt (strategy B), then discovers p_win (120)!
    diverse_beam = beam_search_rotations(alloc, start, BASELINE, mode='diverse', beam_width=3, max_rounds=4, patience=2,
                                         candidate_generator=gen, evaluate_candidate=ev)
    assert diverse_beam.best.plan == p_win
    assert diverse_beam.best.dps == 120.


def test_select_beam_deduplicates_handles_ties_and_fills_unused_slots():
    p_a1 = Plan(['Odette', 'Yae', 'Alyosha', 'Sandrone'], [3, 3, 3], {'Sandrone': 1}, sandrone_q_after=0)
    p_a2 = Plan(['Odette', 'Yae', 'Alyosha', 'Sandrone'], [3, 3, 3], {'Sandrone': 1}, sandrone_q_after=1)
    p_a3 = Plan(['Odette', 'Yae', 'Alyosha', 'Sandrone'], [3, 3, 3], {'Sandrone': 1}, sandrone_q_after=2, catch_wait=('Alyosha', 10))
    p_b1 = Plan(['Yae', 'Odette', 'Alyosha', 'Sandrone'], [3, 3, 3], {'Sandrone': 1})

    entries = [
        BeamEntry(opt.plan_key(p_a1), strategy_key(p_a1), _fake_result(p_a1, 100.), 100., 0., 40, 0),
        BeamEntry(opt.plan_key(p_a1), strategy_key(p_a1), _fake_result(p_a1, 100.), 100., 0., 40, 1),  # duplicate
        BeamEntry(opt.plan_key(p_a2), strategy_key(p_a2), _fake_result(p_a2, 100.), 100., 5., 40, 2),  # tie broken by tie_score
        BeamEntry(opt.plan_key(p_a3), strategy_key(p_a3), _fake_result(p_a3, 99.), 99., 0., 41, 3),
        BeamEntry(opt.plan_key(p_b1), strategy_key(p_b1), _fake_result(p_b1, 90.), 90., 0., 40, 4),
    ]
    picked = select_beam(entries, width=3, diverse=True, per_strategy=1)
    assert len(picked) == 3
    # First: best of strategy A (p_a2 due to tie_score), second: strategy B (p_b1), third: filled by score (p_a1).
    assert [e.result.plan for e in picked] == [p_a2, p_b1, p_a1]


def test_search_limits_max_evals_and_patience():
    alloc = Allocation((('Alyosha', 6, False), ('Odette', 2, False), ('Sandrone', 0, True), ('Yae', 1, False)))
    p0 = Plan(['Odette', 'Yae', 'Alyosha', 'Sandrone'], [3, 3, 3], {'Sandrone': 1})
    chain = [replace(p0, catch_wait=('Alyosha', i + 1)) for i in range(10)]

    def gen(parent):
        return chain

    def ev(plan, _parent):
        return _fake_result(plan, 90.), 0.

    start = _fake_result(p0, 100.)
    limited = beam_search_rotations(alloc, start, BASELINE, mode='diverse', beam_width=4, max_rounds=6,
                                    patience=2, max_evals=3, candidate_generator=gen, evaluate_candidate=ev)
    assert limited.evaluations == 3
    assert limited.stopped_reason == 'max_evals'
    assert limited.best.dps == 100.


def test_beam_preserves_fixed_gear_deadlines_favonius_and_boss_scoring():
    alloc = Allocation((('Alyosha', 6, False), ('Odette', 2, False), ('Sandrone', 0, True), ('Yae', 1, False)))
    members = alloc.as_members()
    plan = replace(default_plan(members), sandrone_q_after=2)
    scenario = replace(BASELINE, boss='Guardian')
    ctx = opt.FightContext(members, plan, scenario)
    theory = opt._rebalance(ctx, opt.initial_gear(ctx))
    fixed_gear = [as_stats(n, g, ctx.holder) for n, g in zip(ctx.names, theory)]
    original = deepcopy(fixed_gear)
    start = opt._result(alloc, ctx, fixed_gear, 'B')
    assert start.dps > 0.

    outcome = beam_search_rotations(
        alloc, start, scenario, 'high', mode='diverse', beam_width=2, max_rounds=2,
        patience=2, max_evals=6, include_energy=True,
    )
    assert outcome.best.gear == original
    assert fixed_gear == original
    # Independent replay must match score, deadlines, and Favonius reliability.
    replay_ev = opt.FightContext(members, outcome.best.plan, scenario).ev(outcome.best.gear)
    assert replay_ev.dps(outcome.best.gear) == pytest.approx(outcome.best.dps)
    assert not replay_ev.counted_misses()
    assert not replay_ev.unreliable_favonius()
