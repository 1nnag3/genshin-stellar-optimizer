"""Repeatable benchmarks for rotation search experiments #11, #12, #13, #14, and #15.

Reads shipped kit data and prints structured CSV tables. Writes no files.
Run:
  python scripts/benchmark_rotation_experiments.py --exp 11
  python scripts/benchmark_rotation_experiments.py --exp 12
  python scripts/benchmark_rotation_experiments.py --exp 13
  python scripts/benchmark_rotation_experiments.py --exp 14
  python scripts/benchmark_rotation_experiments.py --exp 15
  python scripts/benchmark_rotation_experiments.py --all
"""
import argparse
from concurrent.futures import ProcessPoolExecutor
import csv
from dataclasses import replace
from pathlib import Path
import sys
from time import perf_counter

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

from gdu import optimizer as opt
from gdu.action_sequence import SequenceContext, plan_to_sequence, search_action_sequences
from gdu.beam_search import beam_search_rotations
from gdu.characters import Allocation
from gdu.robustness import verify_timing
from gdu.rotation import BASELINE, default_plan, honor_plan, mitya_plan
from gdu.unified_pipeline import lower_priority


def _timing_summary(ctx, gear):
    rep = verify_timing(ctx, gear, delays=(0, 2, 4))
    scores = [round(s.score, 1) for s in rep.samples]
    rel = ''.join('P' if s.reliable else 'F' for s in rep.samples)
    return scores[0], scores[1], scores[2], rel


def _first_burst(tl, name):
    casts = [t for who, k, t in tl.casts if who == name and k == 'burst']
    return round(min(casts), 2) if casts else None


def _swap_count(tl):
    return max(0, len(tl.actions) - 1)


# === #11: Valeriy support action order ========================================


def _job_11(fourth):
    name, cons, sig = fourth
    alloc = Allocation(tuple(sorted((('Mitya', 2, True), ('Odette', 2, False), ('Valeriy', 6, False), fourth))))
    members = alloc.as_members()
    sc = replace(BASELINE, require_bursts=True)

    # Independently refit Burst-first vs Burst-last (1 shallow round, 1 sweep, fixed weapons).
    base_plan = mitya_plan(members)
    ctx0 = opt.FightContext(members, base_plan, sc)
    seed = opt._result(alloc, ctx0, opt.initial_gear(ctx0), 'seed')

    # Burst-first search (valeriy_burst_last locked False)
    opt._timeline.cache_clear()
    t0 = perf_counter()
    # Start with a fixed-weapons gear sweep on Burst-first, then evaluate rotation_trials(valeriy_orders=False).
    g_first = list(seed.gear)
    opt.search_gear(ctx0, g_first, sweeps=1, fixed_weapons=True)
    s_first = opt._result(alloc, ctx0, g_first, 'B')
    plans_f = list(opt.rotation_trials(members, s_first.plan, openings=False, valeriy_orders=False))
    r_first = opt._evaluate_rotation_candidates(alloc, s_first, plans_f, sc, 'high', rotation_screen='full')
    t_first = perf_counter() - t0

    # Burst-last search (start from same seed with valeriy_burst_last=True and search both orders)
    opt._timeline.cache_clear()
    t1 = perf_counter()
    ctx_l0 = opt.FightContext(members, replace(base_plan, valeriy_burst_last=True), sc)
    g_last = list(seed.gear)
    opt.search_gear(ctx_l0, g_last, sweeps=1, fixed_weapons=True)
    s_last = opt._result(alloc, ctx_l0, g_last, 'B')
    plans_l = list(opt.rotation_trials(members, s_last.plan, openings=False, valeriy_orders=True))
    r_last = opt._evaluate_rotation_candidates(alloc, s_last, plans_l, sc, 'high', rotation_screen='full')
    t_last = perf_counter() - t1

    # Fixed-build replay on r_last's gear and plan, toggling ONLY valeriy_burst_last.
    p_fixed_last = replace(r_last.plan, valeriy_burst_last=True)
    p_fixed_first = replace(r_last.plan, valeriy_burst_last=False)
    ctx_fl = opt.FightContext(members, p_fixed_last, sc)
    ctx_ff = opt.FightContext(members, p_fixed_first, sc)

    fl0, fl2, fl4, fl_rel = _timing_summary(ctx_fl, r_last.gear)
    ff0, ff2, ff4, ff_rel = _timing_summary(ctx_ff, r_last.gear)
    rf0, rf2, rf4, rf_rel = _timing_summary(opt.FightContext(members, r_first.plan, sc), r_first.gear)
    rl0, rl2, rl4, rl_rel = _timing_summary(opt.FightContext(members, r_last.plan, sc), r_last.gear)

    return [
        (f'{name} C{cons}', 'fixed_build', 'burst_first', _first_burst(ctx_ff.ev(r_last.gear).tl, 'Valeriy'), ff0, ff2, ff4, ff_rel, 0.0),
        (f'{name} C{cons}', 'fixed_build', 'burst_last', _first_burst(ctx_fl.ev(r_last.gear).tl, 'Valeriy'), fl0, fl2, fl4, fl_rel, 0.0),
        (f'{name} C{cons}', 'refitted', 'burst_first', _first_burst(r_first.tl, 'Valeriy'), rf0, rf2, rf4, rf_rel, round(t_first, 3)),
        (f'{name} C{cons}', 'refitted', 'burst_last' if r_last.plan.valeriy_burst_last else 'burst_first(won)', _first_burst(r_last.tl, 'Valeriy'), rl0, rl2, rl4, rl_rel, round(t_last, 3)),
    ]


def run_exp_11():
    fourths = (('Sucrose', 6, False), ('CMC', 6, False), ('Diona', 6, False), ('Yae', 1, False))
    with ProcessPoolExecutor(max_workers=4, initializer=lower_priority) as pool:
        nested = list(pool.map(_job_11, fourths))
    print('=== EXP 11: Valeriy support action order ===')
    w = csv.writer(sys.stdout)
    w.writerow(['fourth', 'comparison', 'order', 'val_first_q_s', 'dps_0f', 'dps_2f', 'dps_4f', 'rel_024', 'search_s'])
    for group in nested:
        w.writerows(group)


# === #12: Independent opening actions (Danica on Tsaritsa Honor) ==============


def _job_12(spec):
    dan_cons, fourth, boss = spec
    alloc = Allocation(tuple(sorted((('Danica', dan_cons, False), ('Odette', 2, False), ('Tsaritsa', 2, True), fourth))))
    members = alloc.as_members()
    sc = replace(BASELINE, require_bursts=True, boss=boss)
    loop_order = [fourth[0], 'Danica', 'Odette', 'Tsaritsa']
    base_plan = replace(honor_plan(members), order=loop_order, honor_pre=2, honor_tail=10)
    ctx_base = opt.FightContext(members, base_plan, sc)
    gear = opt._rebalance(ctx_base, opt.initial_gear(ctx_base))
    opt.search_gear(ctx_base, gear, sweeps=1, fixed_weapons=True)

    split_plan = replace(
        base_plan,
        opening_order=['Danica', fourth[0], 'Danica', 'Odette', 'Tsaritsa'],
        opening_actions={'Danica': 'setup_then_burst'},
    )
    short_plan = replace(
        base_plan,
        opening_order=list(loop_order),
        opening_actions={'Tsaritsa': 'short_tail_0'},
    )
    split_short = replace(
        base_plan,
        opening_order=['Danica', fourth[0], 'Danica', 'Odette', 'Tsaritsa'],
        opening_actions={'Danica': 'setup_then_burst', 'Tsaritsa': 'short_tail_0'},
    )

    rows = []
    # Fixed repeating plan and fixed gear comparisons.
    for tag, plan in (('current', base_plan), ('split_danica', split_plan), ('short_opener', short_plan), ('split_short', split_short)):
        ctx = opt.FightContext(members, plan, sc)
        ev = ctx.ev(gear)
        s0, s2, s4, rel = _timing_summary(ctx, gear)
        kill = ev.boss_score_and_kill(gear)[1] if boss else None
        rows.append((f'DanicaC{dan_cons}+{fourth[0]}', boss or 'dummy', 'fixed_gear', tag,
                     _first_burst(ev.tl, 'Danica'), _first_burst(ev.tl, 'Tsaritsa'),
                     s0, s2, s4, rel, round(kill, 2) if kill else '', 0.0))

    # Opener search with ER refitting (holding repeating plan fixed).
    t0 = perf_counter()
    start = opt._result(alloc, ctx_base, gear, 'B')
    trials = list(opt.opening_trials(members, base_plan))
    best = opt._evaluate_rotation_candidates(alloc, start, trials, sc, 'high', rotation_screen='full')
    elapsed = perf_counter() - t0
    bctx = opt.FightContext(members, best.plan, sc)
    bs0, bs2, bs4, brel = _timing_summary(bctx, best.gear)
    bkill = bctx.ev(best.gear).boss_score_and_kill(best.gear)[1] if boss else None
    rows.append((f'DanicaC{dan_cons}+{fourth[0]}', boss or 'dummy', 'opener_search',
                 f'{best.plan.opening_actions or "current"}',
                 _first_burst(best.tl, 'Danica'), _first_burst(best.tl, 'Tsaritsa'),
                 bs0, bs2, bs4, brel, round(bkill, 2) if bkill else '', round(elapsed, 3)))
    return rows


def run_exp_12():
    specs = (
        (0, ('Alyosha', 6, False), ''),
        (1, ('Alyosha', 6, False), ''),
        (2, ('Alyosha', 6, False), ''),
        (2, ('Mitya', 2, False), ''),
        (2, ('Alyosha', 6, False), 'Guardian'),
    )
    with ProcessPoolExecutor(max_workers=5, initializer=lower_priority) as pool:
        nested = list(pool.map(_job_12, specs))
    print('=== EXP 12: Independent opening actions (Danica on Tsaritsa Honor) ===')
    w = csv.writer(sys.stdout)
    w.writerow(['team', 'scenario', 'mode', 'opener', 'dan_q1_s', 'ts_q1_s', 'score_0f', 'score_2f', 'score_4f', 'rel_024', 'kill_s', 'search_s'])
    for group in nested:
        w.writerows(group)


# === #13: Mid-rotation support revisit (Mitya + Sucrose) ======================


def _sucrose_buff_coverage(ev, gear):
    tl = ev.tl
    a = tl.arrays
    t = a['t']
    m = (t >= 0.) & (t < tl.fight)
    mi = tl.names.index('Mitya')
    mitya_hits = m & (a['owner'] == mi)
    if not np.any(mitya_hits):
        return 0., 0.
    a4_cov = float(np.mean(a['p_suc_share'][mi, mitya_hits] > 0.) * 100.)
    vv_cov = float(np.mean(ev._vv_shred[tl.names.index('Sucrose'), mitya_hits]) * 100.)
    return round(vv_cov, 1), round(a4_cov, 1)


def run_exp_13():
    alloc = Allocation((('Mitya', 2, True), ('Odette', 2, False), ('Sucrose', 6, False), ('Valeriy', 6, False)))
    members = alloc.as_members()
    sc = replace(BASELINE, require_bursts=True)
    base = replace(
        mitya_plan(members),
        order=['Odette', 'Valeriy', 'Sucrose', 'Mitya'],
        q_every={'Mitya': 1, 'Odette': 2, 'Sucrose': 0, 'Valeriy': 1},
        mitya_field_s=14.0,
        mitya_min_beacons=3,
    )
    ctx_base = opt.FightContext(members, base, sc)
    gear = opt._rebalance(ctx_base, opt.initial_gear(ctx_base))
    opt.search_gear(ctx_base, gear, sweeps=1, fixed_weapons=True)

    candidates = (
        ('uninterrupted', base),
        ('revisit_skill_or_n1_b1', replace(base, revisit=('Mitya', 'Sucrose', 'skill_or_n1', 1))),
        ('revisit_skill_or_n1_b2', replace(base, revisit=('Mitya', 'Sucrose', 'skill_or_n1', 2))),
        ('revisit_n1_b1', replace(base, revisit=('Mitya', 'Sucrose', 'n1', 1))),
        ('revisit_skill_if_ready_b1', replace(base, revisit=('Mitya', 'Sucrose', 'skill_if_ready', 1))),
    )
    print('=== EXP 13: Mid-rotation support revisit (Mitya -> Sucrose -> Mitya) ===')
    w = csv.writer(sys.stdout)
    w.writerow(['mode', 'variant', 'swaps', 'vv_mitya_pct', 'a4_mitya_pct', 'dps_0f', 'dps_2f', 'dps_4f', 'rel_024', 'elapsed_s'])
    for mode in ('fixed_gear', 'er_refit'):
        for label, plan in candidates:
            t0 = perf_counter()
            ctx = opt.FightContext(members, plan, sc)
            use_gear = gear if mode == 'fixed_gear' else opt._rebalance(ctx, gear)
            ev = ctx.ev(use_gear)
            vv_pct, a4_pct = _sucrose_buff_coverage(ev, use_gear)
            s0, s2, s4, rel = _timing_summary(ctx, use_gear)
            elapsed = perf_counter() - t0
            w.writerow([mode, label, _swap_count(ev.tl), vv_pct, a4_pct, s0, s2, s4, rel, round(elapsed, 3)])


# === #14: Legal carry combo variants (Vesna & Sandrone) =======================


def _job_14(spec):
    carry, cons, boss = spec
    if carry == 'Vesna':
        alloc = Allocation(tuple(sorted((('Faruzan', 6, False), ('Odette', 2, False), ('Vesna', cons, True), ('Vody', 2, False)))))
    else:
        alloc = Allocation(tuple(sorted((('Alyosha', 6, False), ('Odette', 2, False), ('Sandrone', cons, True), ('Yae', 1, False)))))
    members = alloc.as_members()
    sc = replace(BASELINE, require_bursts=True, boss=boss)
    plan = default_plan(members)
    if carry == 'Sandrone' and cons == 0:
        plan = replace(plan, sandrone_q_after=2)
    ctx = opt.FightContext(members, plan, sc)
    gear = opt._rebalance(ctx, opt.initial_gear(ctx))
    opt.search_gear(ctx, gear, sweeps=1, fixed_weapons=True)
    start = opt._result(alloc, ctx, gear, 'B')

    # Current character-specific search (without new combo variants).
    t0 = perf_counter()
    base_trials = list(opt.rotation_trials(members, start.plan, openings=False, free_beams=sc.free_beams, combo_search=False))
    base_res = opt._evaluate_rotation_candidates(alloc, start, base_trials, sc, 'high', rotation_screen='full')
    t_base = perf_counter() - t0

    # New carry combo variants on the same gear (from base_res's best plan & gear).
    t1 = perf_counter()
    combo_plans = list(opt.carry_combo_trials(members, base_res.plan, free_beams=sc.free_beams))
    combo_res = opt._evaluate_rotation_candidates(alloc, base_res, combo_plans, sc, 'high', rotation_screen='full')
    t_combo = perf_counter() - t1

    bctx = opt.FightContext(members, base_res.plan, sc)
    cctx = opt.FightContext(members, combo_res.plan, sc)
    bs0, bs2, bs4, brel = _timing_summary(bctx, base_res.gear)
    cs0, cs2, cs4, crel = _timing_summary(cctx, combo_res.gear)
    # Timing-scale sensitivity check (plausible +/-5% timing assumptions).
    sc_slow = replace(sc, timing_scale=1.05)
    base_slow = opt.FightContext(members, base_res.plan, sc_slow).ev(base_res.gear).dps(base_res.gear)
    combo_slow = opt.FightContext(members, combo_res.plan, sc_slow).ev(combo_res.gear).dps(combo_res.gear)
    combo_label = combo_res.plan.vesna_combo if carry == 'Vesna' else combo_res.plan.sandrone_combo
    return [
        (f'{carry} C{cons}', boss or 'dummy', 'current', len(base_trials), '', bs0, bs2, bs4, brel, round(base_slow, 1), round(t_base, 3)),
        (f'{carry} C{cons}', boss or 'dummy', 'with_combos', len(combo_plans), ' '.join(combo_label) or 'default', cs0, cs2, cs4, crel, round(combo_slow, 1), round(t_combo, 3)),
    ]


def run_exp_14():
    specs = (
        ('Vesna', 0, ''),
        ('Vesna', 1, ''),
        ('Vesna', 2, ''),
        ('Vesna', 2, 'Guardian'),
        ('Sandrone', 0, ''),
        ('Sandrone', 2, ''),
        ('Sandrone', 2, 'Guardian'),
    )
    with ProcessPoolExecutor(max_workers=7, initializer=lower_priority) as pool:
        nested = list(pool.map(_job_14, specs))
    print('=== EXP 14: Carry combo variants (Vesna & Sandrone) ===')
    w = csv.writer(sys.stdout)
    w.writerow(['carry', 'scenario', 'method', 'trials', 'winner_combo', 'score_0f', 'score_2f', 'score_4f', 'rel_024', 'ts105_score', 'elapsed_s'])
    for group in nested:
        w.writerows(group)


# === #15: General action sequence search vs targeted edits ====================


def _job_15(spec):
    label, make_plan, entries, boss, eval_budget = spec
    alloc = Allocation(tuple(sorted(entries)))
    members = alloc.as_members()
    sc = replace(BASELINE, require_bursts=True, boss=boss)
    plan = make_plan(members)
    if label == 'Sandrone':
        plan = replace(plan, sandrone_q_after=2)
    if label == 'MityaSucrose':
        plan = replace(plan, q_every={**plan.q_every, 'Sucrose': 0})
    ctx0 = opt.FightContext(members, plan, sc)
    gear = opt._rebalance(ctx0, opt.initial_gear(ctx0))
    opt.search_gear(ctx0, gear, sweeps=1, fixed_weapons=True)
    start = opt._result(alloc, ctx0, gear, 'seed')

    # 1. Targeted edits (#11-#14 combined via beam_search_rotations at equal eval_budget).
    def targeted_gen(parent):
        yield from opt.rotation_trials(
            members, parent.plan, openings=False, free_beams=sc.free_beams,
            honor_grid=False, valeriy_orders=True, opener_search=True,
            revisit_search=True, combo_search=True,
        )
        if parent.tl is not None:
            yield from opt.energy_trials(parent.plan, parent.tl)

    opt._timeline.cache_clear()
    tgt = beam_search_rotations(
        alloc, start, sc, 'high', mode='diverse', beam_width=4, max_rounds=3,
        patience=2, rotation_screen='full', max_evals=eval_budget,
        candidate_generator=targeted_gen,
    )
    tctx = opt.FightContext(members, tgt.best.plan, sc)
    ts0, ts2, ts4, trel = _timing_summary(tctx, tgt.best.gear)
    tgt_swaps = _swap_count(tgt.best.tl)

    # 2. General action sequence search (#15): full vs ER screening (#8), greedy vs diverse (#9).
    seed_seq = plan_to_sequence(members, start.plan)
    rows = [(label, boss or 'dummy', 'targeted_diverse_full', round(start.dps, 1),
             ts0, ts2, ts4, trel, tgt_swaps, tgt.evaluations, round(tgt.elapsed_s, 3))]

    for tag, mode, screen in (
        ('seq_greedy_full', 'greedy', 'full'),
        ('seq_diverse_full', 'diverse', 'full'),
        ('seq_diverse_er', 'diverse', 'er'),
    ):
        opt._timeline.cache_clear()
        out = search_action_sequences(
            alloc, seed_seq, start.gear, sc, 'high',
            mode=mode, beam_width=4, max_rounds=3, patience=2,
            screen=screen, shortlist=8, max_evals=eval_budget,
        )
        sctx = SequenceContext(members, out.best_sequence, sc)
        ss0, ss2, ss4, srel = _timing_summary(sctx, out.best_gear)
        rows.append((label, boss or 'dummy', tag, round(start.dps, 1),
                     ss0, ss2, ss4, srel, _swap_count(out.best_tl), out.evaluations, round(out.elapsed_s, 3)))
    return rows


def run_exp_15():
    specs = (
        ('MityaSucrose', mitya_plan, (('Mitya', 2, True), ('Odette', 2, False), ('Sucrose', 6, False), ('Valeriy', 6, False)), '', 30),
        ('Sandrone', default_plan, (('Alyosha', 6, False), ('Odette', 2, False), ('Sandrone', 0, True), ('Yae', 1, False)), '', 30),
        ('Vesna', default_plan, (('Faruzan', 6, False), ('Odette', 2, False), ('Vesna', 2, True), ('Vody', 2, False)), '', 30),
        ('HonorDanica', honor_plan, (('Alyosha', 6, False), ('Danica', 2, False), ('Odette', 2, False), ('Tsaritsa', 2, True)), '', 30),
        ('MityaSucrose', mitya_plan, (('Mitya', 2, True), ('Odette', 2, False), ('Sucrose', 6, False), ('Valeriy', 6, False)), 'Guardian', 30),
    )
    with ProcessPoolExecutor(max_workers=5, initializer=lower_priority) as pool:
        nested = list(pool.map(_job_15, specs))
    print('=== EXP 15: Targeted edits vs General ActionSequence search ===')
    w = csv.writer(sys.stdout)
    w.writerow(['team', 'scenario', 'method', 'seed_score', 'score_0f', 'score_2f', 'score_4f', 'rel_024', 'swaps', 'evals', 'elapsed_s'])
    for group in nested:
        w.writerows(group)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--exp', type=int, choices=(11, 12, 13, 14, 15))
    parser.add_argument('--all', action='store_true')
    args = parser.parse_args()
    targets = (11, 12, 13, 14, 15) if args.all else ((args.exp,) if args.exp else (11,))
    runners = {11: run_exp_11, 12: run_exp_12, 13: run_exp_13, 14: run_exp_14, 15: run_exp_15}
    for num in targets:
        runners[num]()


if __name__ == '__main__':
    main()
