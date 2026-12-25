"""Unit and regression tests for Valeriy support action order (#11). No file I/O."""
from copy import deepcopy
from dataclasses import asdict, replace
import json

import pytest

from gdu import optimizer as opt
from gdu.characters import Allocation
from gdu.robustness import verify_timing
from gdu.rotation import BASELINE, Member, Plan, Simulator, mitya_plan, simulate


def _valeriy_team(fourth=('Diona', 6, False)):
    alloc = Allocation(tuple(sorted((
        ('Mitya', 2, True),
        ('Odette', 2, False),
        ('Valeriy', 6, False),
        fourth,
    ))))
    members = alloc.as_members()
    plan = mitya_plan(members)
    return alloc, members, plan


def test_old_plan_defaults_burst_first_and_roundtrips_json_and_cache_key():
    _, members, plan = _valeriy_team()
    assert plan.valeriy_burst_last is False
    burst_last = replace(plan, valeriy_burst_last=True)
    loaded = Plan(**json.loads(json.dumps(asdict(burst_last))))
    assert loaded.valeriy_burst_last is True
    assert opt.plan_key(plan) != opt.plan_key(loaded)
    assert opt.plan_from_key(opt.plan_key(loaded)).valeriy_burst_last is True

    # Old saved dict omitting valeriy_burst_last replays identically to Burst-first.
    old_dict = asdict(plan)
    del old_dict['valeriy_burst_last']
    restored = Plan(**old_dict)
    assert restored.valeriy_burst_last is False
    tl_a = simulate(members, plan, BASELINE)
    tl_b = simulate(members, restored, BASELINE)
    assert tl_a.casts == tl_b.casts
    assert len(tl_a.arrays['t']) == len(tl_b.arrays['t'])


def test_valeriy_orders_preserve_momentum_skipped_burst_and_first_cast_funding():
    _, members, plan = _valeriy_team(('Sucrose', 6, False))
    sc = replace(BASELINE, require_bursts=True)
    # 1. Skipped Burst: neither order casts Valeriy's Burst.
    no_q = replace(plan, q_every={**plan.q_every, 'Valeriy': 0})
    for burst_last in (False, True):
        tl = simulate(members, replace(no_q, valeriy_burst_last=burst_last), sc)
        assert not [c for c in tl.casts if c[0] == 'Valeriy' and c[1] == 'burst']
        assert any(c[0] == 'Valeriy' and c[1] == 'mortar' for c in tl.casts)

    # 2. Insufficient Momentum: if momentum_threshold exceeds Valeriy's gain, Mortar is skipped in both orders
    # while Skill and Burst still follow their scheduled order.
    for burst_last in (False, True):
        sim = Simulator(members, replace(plan, valeriy_burst_last=burst_last), replace(sc, start_full_energy=True))
        sim.cfg['Valeriy'] = {**sim.cfg['Valeriy'], 'momentum_threshold': 999}
        tl = sim.run()
        val_casts = [c[1] for c in tl.casts if c[0] == 'Valeriy'][:4]
        assert 'mortar' not in [c[1] for c in tl.casts if c[0] == 'Valeriy']
        if burst_last:
            assert val_casts[:2] == ['skill', 'burst']
        else:
            assert val_casts[:2] == ['burst', 'skill']

    # 3. First-cast funding from zero Energy: Skill -> Mortar -> Burst funds Valeriy's first Burst
    # in cycle 0 (~5.85 s) using Skill particles + C1 Mortar flat energy + Favonius, whereas Burst-first waits until cycle 1!
    _, diona_members, diona_plan = _valeriy_team(('Diona', 6, False))
    funded_order = ['Odette', 'Diona', 'Valeriy', 'Mitya']
    funded_q = {'Diona': 1, 'Mitya': 1, 'Odette': 0, 'Valeriy': 1}
    funded_profile = {
        'Diona': (1.9, 'Favonius Warbow', 0.75, 'ToM'),
        'Mitya': (1.11, None, 0.0, 'DDS'),
        'Odette': (1.11, None, 0.0, 'HotF'),
        'Valeriy': (2.1, 'Favonius Sword', 0.75, 'INS'),
    }
    tl_first = simulate(diona_members, replace(diona_plan, order=funded_order, q_every=funded_q, valeriy_burst_last=False), sc, funded_profile)
    tl_last = simulate(diona_members, replace(diona_plan, order=funded_order, q_every=funded_q, valeriy_burst_last=True), sc, funded_profile)
    first_q_before = min(t for who, kind, t in tl_first.casts if who == 'Valeriy' and kind == 'burst')
    first_q_after = min(t for who, kind, t in tl_last.casts if who == 'Valeriy' and kind == 'burst')
    assert first_q_after < 8.0 < first_q_before


def test_rotation_trials_searches_both_orders_and_keeps_original_available():
    _, members, plan = _valeriy_team()
    with_both = list(opt.rotation_trials(members, plan, openings=False, valeriy_orders=True))
    assert any(p.valeriy_burst_last for p in with_both)
    assert any(not p.valeriy_burst_last for p in with_both)
    orig_only = list(opt.rotation_trials(members, plan, openings=False, valeriy_orders=False))
    assert all(not p.valeriy_burst_last for p in orig_only)


def test_nominal_gain_and_delayed_favonius_failure_exposed_in_timing_report():
    """Self-contained fixture reproducing issue #11's exact regression case:
    Burst-last gains +2.53% nominally (368,539 vs 359,428, first Burst 5.85 s vs 23.50 s),
    but fails Favonius reliability at +2 frames (Mitya 20.3%) and +4 frames (Valeriy 55.0%)."""
    from gdu.evaluate import Gear

    _, members, base_plan = _valeriy_team(('Diona', 6, False))
    sc = replace(BASELINE, require_bursts=True)
    plan_last = replace(
        base_plan,
        order=['Odette', 'Diona', 'Valeriy', 'Mitya'],
        q_every={'Diona': 1, 'Mitya': 1, 'Odette': 0, 'Valeriy': 1},
        mitya_field_s=12.0,
        mitya_min_beacons=1,
        valeriy_burst_last=True,
    )
    plan_first = replace(plan_last, valeriy_burst_last=False)
    gear = [
        Gear('Favonius Warbow', 'ToM', 'atk_pct', 'atk_pct', 'cr', {'er': 1, 'cr': 9, 'cd': 10}),
        Gear('Starsealed Edict', 'DDS', 'em', 'em', 'cr', {'cr': 3, 'cd': 7, 'em': 10}),
        Gear('Emberwell', 'HotF', 'atk_pct', 'atk_pct', 'cr', {'cr': 10, 'cd': 10}),
        Gear('Favonius Sword', 'INS', 'atk_pct', 'atk_pct', 'cr', {'er': 7, 'atk_pct': 10, 'cd': 3}),
    ]

    ctx_last = opt.FightContext(members, plan_last, sc)
    ctx_first = opt.FightContext(members, plan_first, sc)

    first_q_last = min(t for who, k, t in ctx_last.ev(gear).tl.casts if who == 'Valeriy' and k == 'burst')
    first_q_first = min(t for who, k, t in ctx_first.ev(gear).tl.casts if who == 'Valeriy' and k == 'burst')
    assert first_q_last == pytest.approx(5.85, abs=0.05)
    assert first_q_first == pytest.approx(23.50, abs=0.05)

    rep_last = verify_timing(ctx_last, gear, delays=(0, 2, 4))
    rep_first = verify_timing(ctx_first, gear, delays=(0, 2, 4))

    # Nominal gain for Burst-last on identical gear; Burst-first stays reliable across all delays.
    assert rep_last.nominal.reliable and rep_first.reliable
    assert rep_last.nominal.score > rep_first.nominal.score

    # Delayed swaps break Burst-last and expose the exact failed Favonius windows in verify_timing.
    assert not rep_last.reliable
    s2, s4 = rep_last.samples[1], rep_last.samples[2]
    assert s2.delay_frames == 2 and s2.score == 0. and not s2.reliable
    assert any(w.character == 'Mitya' and w.probability < 0.90 for w in s2.unreliable_favonius)
    assert s4.delay_frames == 4 and s4.score == 0. and not s4.reliable
    assert any(w.character == 'Valeriy' and w.probability < 0.90 for w in s4.unreliable_favonius)
