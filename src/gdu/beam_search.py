"""Bounded beam search with strategy diversity for rotation exploration (#9).

Reads no files and writes no files. Reuses Plan, rotation_trials, energy_trials,
and FightContext to compare greedy, top-score beam, and diverse beam exploration.
"""
from __future__ import annotations

from dataclasses import dataclass
from time import perf_counter
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from .optimizer import (
    FightContext,
    _on_field_honor,
    _rebalance,
    _result,
    _score_build,
    energy_trials,
    plan_key,
    rotation_trials,
)
from .rotation_search import estimate_er_prices, shortlist_rotations


@dataclass(frozen=True)
class BeamEntry:
    """One evaluated candidate rotation inside the beam pool."""
    key: tuple
    strategy: tuple
    result: object
    score: float
    tie_score: float
    complexity: int
    order_index: int


@dataclass(frozen=True)
class BeamSearchOutcome:
    """Result and instrumentation from one bounded rotation beam search."""
    best: object
    beam: Tuple[object, ...]
    rounds: int
    evaluations: int
    screen_evaluations: int
    elapsed_s: float
    stopped_reason: str


def strategy_key(plan) -> tuple:
    """Coarse rotation strategy bucket: turn order and Burst cadence policy."""
    return (
        tuple(plan.order),
        tuple(sorted(plan.q_every.items())),
    )


def plan_complexity(plan) -> int:
    """Simple deterministic complexity measure for breaking exact score ties."""
    score = len(plan.order) * 10
    if plan.opening_order:
        score += len(plan.opening_order)
    if plan.opening_prime:
        score += 2
    if plan.catch_wait:
        score += 1
    if getattr(plan, 'revisit', ()):
        score += 3
    if getattr(plan, 'vesna_combo', ()):
        score += len(plan.vesna_combo)
    if getattr(plan, 'sandrone_combo', ()):
        score += len(plan.sandrone_combo)
    return score


def select_beam(pool: Sequence[BeamEntry], width: int, *, diverse: bool = True,
                per_strategy: int = 1) -> List[BeamEntry]:
    """Select up to `width` distinct entries, preferring distinct strategies when `diverse` is True.

    Deduplicates identical plans by `entry.key`, prefers `per_strategy` representative(s)
    per `strategy_key` initially, and fills any remaining slots by score.
    """
    if width < 1:
        raise ValueError('beam_width must be positive')
    if per_strategy < 1:
        raise ValueError('per_strategy must be positive')

    dedup: Dict[tuple, BeamEntry] = {}
    for entry in pool:
        rank = (entry.score, entry.tie_score, -entry.complexity, -entry.order_index)
        prev = dedup.get(entry.key)
        if prev is None:
            dedup[entry.key] = entry
        else:
            prev_rank = (prev.score, prev.tie_score, -prev.complexity, -prev.order_index)
            if rank > prev_rank:
                dedup[entry.key] = entry

    ordered = sorted(
        dedup.values(),
        key=lambda e: (e.score, e.tie_score, -e.complexity, -e.order_index),
        reverse=True,
    )
    if not diverse or len(ordered) <= 1:
        return ordered[:width]

    chosen: List[BeamEntry] = []
    passed: List[BeamEntry] = []
    counts: Dict[tuple, int] = {}
    for entry in ordered:
        if len(chosen) >= width:
            break
        n = counts.get(entry.strategy, 0)
        if n >= per_strategy:
            passed.append(entry)
            continue
        counts[entry.strategy] = n + 1
        chosen.append(entry)
    if len(chosen) < width:
        chosen.extend(passed[:width - len(chosen)])
    return chosen


def beam_search_rotations(
    alloc,
    start,
    scenario,
    quality: str = 'high',
    *,
    mode: str = 'diverse',
    beam_width: int = 4,
    max_rounds: int = 6,
    patience: int = 2,
    per_strategy: int = 1,
    deep: bool = False,
    include_energy: bool = True,
    rotation_screen: str = 'full',
    shortlist: int = 8,
    probe_misses: bool = False,
    max_evals: Optional[int] = None,
    time_budget_s: Optional[float] = None,
    candidate_generator: Optional[Callable[[object], Iterable]] = None,
    evaluate_candidate: Optional[Callable[[object, object], Tuple[object, float]]] = None,
) -> BeamSearchOutcome:
    """Explore rotations with greedy (single winner), top-score beam, or diverse beam search.

    Always keeps the best fully replayed build throughout. A lower-scoring parent can remain
    in the beam for exploration. Fixed gear (artifact_stats is not None) is never mutated.
    """
    if mode not in ('greedy', 'score', 'diverse'):
        raise ValueError(f'Unknown beam mode: {mode}')
    if beam_width < 1:
        raise ValueError('beam_width must be positive')
    if max_rounds < 0:
        raise ValueError('max_rounds must be nonnegative')
    if patience < 1:
        raise ValueError('patience must be positive')
    if max_evals is not None and max_evals < 0:
        raise ValueError('max_evals must be nonnegative')
    if time_budget_s is not None and time_budget_s <= 0.:
        raise ValueError('time_budget_s must be positive')

    t0 = perf_counter()
    members = alloc.as_members()
    width = 1 if mode == 'greedy' else beam_width
    use_diverse = mode == 'diverse'
    prices = None
    if rotation_screen == 'er' and scenario.require_bursts and evaluate_candidate is None:
        base_ctx = FightContext(members, start.plan, scenario, quality)
        prices = estimate_er_prices(base_ctx, start.gear)

    def default_gen(parent):
        local_honor = not deep and _on_field_honor(parent.plan)
        yield from rotation_trials(
            members, parent.plan, openings=deep, free_beams=scenario.free_beams,
            honor_grid=not local_honor,
        )
        if include_energy and parent.tl is not None:
            yield from energy_trials(parent.plan, parent.tl)

    def default_eval(plan, _parent):
        ctx = FightContext(members, plan, scenario, quality)
        gear = _rebalance(ctx, start.gear)
        res = _result(alloc, ctx, gear, start.stage)
        tie = _score_build(ctx, res.gear)[1]
        return res, tie

    gen = candidate_generator or default_gen
    evaluator = evaluate_candidate or default_eval

    if evaluate_candidate is None:
        start_ctx = FightContext(members, start.plan, scenario, quality)
        start_tie = _score_build(start_ctx, start.gear)[1]
    else:
        start_tie = 0.

    counter = 0
    start_key = plan_key(start.plan)
    start_entry = BeamEntry(
        key=start_key,
        strategy=strategy_key(start.plan),
        result=start,
        score=float(start.dps),
        tie_score=float(start_tie),
        complexity=plan_complexity(start.plan),
        order_index=counter,
    )
    best_entry = start_entry
    beam: List[BeamEntry] = [start_entry]
    visited = {start_key}
    expanded = set()
    evaluations = 0
    screen_evaluations = 0
    rounds_done = 0
    no_improve = 0
    stopped_reason = 'max_rounds'

    def budget_exhausted() -> Optional[str]:
        if max_evals is not None and evaluations >= max_evals:
            return 'max_evals'
        if time_budget_s is not None and (perf_counter() - t0) >= time_budget_s:
            return 'time_budget'
        return None

    for _ in range(max_rounds):
        reason = budget_exhausted()
        if reason is not None:
            stopped_reason = reason
            break
        parents = [entry for entry in beam if entry.key not in expanded]
        if not parents:
            stopped_reason = 'exhausted'
            break

        unseen: List[Tuple[tuple, object, BeamEntry]] = []
        round_seen = set()
        for parent in parents:
            expanded.add(parent.key)
            for cand_plan in gen(parent.result):
                ckey = plan_key(cand_plan)
                if ckey in visited or ckey in round_seen:
                    continue
                round_seen.add(ckey)
                unseen.append((ckey, cand_plan, parent))

        if not unseen:
            stopped_reason = 'exhausted'
            break

        rounds_done += 1
        to_eval = unseen
        if rotation_screen in ('raw', 'er') and scenario.require_bursts and evaluate_candidate is None:
            cap = shortlist * max(1, len(parents))
            if len(unseen) > cap:
                screen_evaluations += len(unseen)
                plan_to_item = {ckey: (ckey, p, par) for ckey, p, par in unseen}
                screened = shortlist_rotations(
                    members, [p for _, p, _ in unseen], start.gear, scenario, quality,
                    mode=rotation_screen, shortlist=cap, prices=prices, probe_misses=probe_misses,
                )
                to_eval = [plan_to_item[plan_key(s.plan)] for s in screened]

        round_entries: List[BeamEntry] = []
        improved = False
        for ckey, cand_plan, parent in to_eval:
            reason = budget_exhausted()
            if reason is not None:
                stopped_reason = reason
                break
            visited.add(ckey)
            res, tie = evaluator(cand_plan, parent.result)
            evaluations += 1
            counter += 1
            entry = BeamEntry(
                key=ckey,
                strategy=strategy_key(cand_plan),
                result=res,
                score=float(res.dps),
                tie_score=float(tie),
                complexity=plan_complexity(cand_plan),
                order_index=counter,
            )
            round_entries.append(entry)
            if (entry.score > best_entry.score + 1e-6 or
                    (abs(entry.score - best_entry.score) <= 1e-6 and entry.tie_score > best_entry.tie_score + 1e-6)):
                best_entry = entry
                improved = True

        # Keep current beam alongside newly evaluated candidates so strong parents and
        # distinct-strategy explorers can both survive across rounds.
        pool = list(beam) + round_entries
        beam = select_beam(pool, width, diverse=use_diverse, per_strategy=per_strategy)

        if improved:
            no_improve = 0
        else:
            no_improve += 1
            if no_improve >= patience:
                stopped_reason = 'patience'
                break
        if stopped_reason in ('max_evals', 'time_budget'):
            break

    return BeamSearchOutcome(
        best=best_entry.result,
        beam=tuple(entry.result for entry in beam),
        rounds=rounds_done,
        evaluations=evaluations,
        screen_evaluations=screen_evaluations,
        elapsed_s=perf_counter() - t0,
        stopped_reason=stopped_reason,
    )
