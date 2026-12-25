"""Unit tests for mid-rotation support revisits and split carry field time (#13). No file I/O."""
from dataclasses import asdict, replace
import json

import pytest

from gdu import optimizer as opt
from gdu.characters import Allocation
from gdu.rotation import BASELINE, Plan, Simulator, default_plan, honor_plan, mitya_plan, simulate


def _mitya_sucrose_team(sucrose_cons=6):
    alloc = Allocation((
        ('Mitya', 2, True),
        ('Odette', 2, False),
        ('Sucrose', sucrose_cons, False),
        ('Valeriy', 6, False),
    ))
    members = alloc.as_members()
    plan = replace(
        mitya_plan(members),
        order=['Odette', 'Valeriy', 'Sucrose', 'Mitya'],
        mitya_field_s=14.0,
        mitya_min_beacons=3,
    )
    return alloc, members, plan


def test_valid_mitya_sucrose_mitya_return_charges_swaps_refreshes_buffs_and_prevents_dup_burst():
    _, members, base = _mitya_sucrose_team(sucrose_cons=6)
    revisit_plan = replace(base, revisit=('Mitya', 'Sucrose', 'skill_or_n1', 1))
    loaded = Plan(**json.loads(json.dumps(asdict(revisit_plan))))
    assert loaded.revisit == revisit_plan.revisit
    assert opt.plan_key(loaded) != opt.plan_key(base)

    sc = replace(BASELINE, require_bursts=True)
    ctx = opt.FightContext(members, revisit_plan, sc)
    gear = opt._rebalance(ctx, opt.initial_gear(ctx))
    tl = ctx.ev(gear).tl

    # Cycle 0/1 should show Mitya -> Sucrose -> Mitya split inside the cycle.
    c1_chars = [a['character'] for a in tl.actions if a['cycle'] == 1]
    assert c1_chars == ['Odette', 'Valeriy', 'Sucrose', 'Mitya', 'Sucrose', 'Mitya']

    # Verify both swaps charge >= 1.0 s swap cooldown (and extra swap_delay_frames when set).
    c1_acts = [a for a in tl.actions if a['cycle'] == 1]
    mitya1, suc2, mitya2 = c1_acts[3], c1_acts[4], c1_acts[5]
    assert suc2['start'] - mitya1['start'] >= 1.0 - 1e-9
    assert mitya2['start'] - suc2['start'] >= 1.0 - 1e-9

    # In cycle 0 Sucrose starts with 2 charges so she casts Skill on both visits (2 Skills),
    # while in cycle 1 sequential 15 s recharge limits her to 1 Skill + N1 fallback, and NEVER a duplicate Burst!
    c0_start, c0_end = tl.cycle_starts[0], tl.cycle_starts[1]
    c1_start, c1_end = tl.cycle_starts[1], tl.cycle_starts[2]
    suc_skills_c0 = [t for who, kind, t in tl.casts if who == 'Sucrose' and kind == 'skill' and c0_start <= t < c0_end]
    suc_skills_c1 = [t for who, kind, t in tl.casts if who == 'Sucrose' and kind == 'skill' and c1_start <= t < c1_end]
    suc_bursts = [t for who, kind, t in tl.casts if who == 'Sucrose' and kind == 'burst' and c1_start <= t < c1_end]
    mitya_bursts = [t for who, kind, t in tl.casts if who == 'Mitya' and kind == 'burst' and c1_start <= t < c1_end]
    assert len(suc_skills_c0) == 2
    assert len(suc_skills_c1) == 1
    assert len(suc_bursts) <= 1
    assert len(mitya_bursts) <= 1

    # Mitya's return visit performed a Gradient Detonation while core and Beacons were still live.
    gd_hits_on_return = [
        t for t, lbl in zip(tl.arrays['t'], tl.labels)
        if lbl == 'Mitya: Gradient Detonation Stellar' and mitya2['start'] <= t <= mitya2['end'] + 0.5
    ]
    assert len(gd_hits_on_return) >= 1


def test_unavailable_skill_and_case_where_extra_visit_loses_damage():
    # C0 Sucrose has only 1 Skill charge (15 s CD), so her Skill is unavailable mid-Mitya!
    _, members_c0, base_c0 = _mitya_sucrose_team(sucrose_cons=0)
    sc = replace(BASELINE, require_bursts=False)

    # 1. skill_if_ready: does NOT cast Skill on cooldown (only 1 Skill cast in cycle 1).
    p_ready = replace(base_c0, revisit=('Mitya', 'Sucrose', 'skill_if_ready', 1))
    tl_ready = simulate(members_c0, p_ready, sc)
    c1_start, c1_end = tl_ready.cycle_starts[1], tl_ready.cycle_starts[2]
    suc_skills = [t for who, kind, t in tl_ready.casts if who == 'Sucrose' and kind == 'skill' and c1_start <= t < c1_end]
    assert len(suc_skills) == 1

    # 2. skill_or_n1: falls back to N1 Swirl when Skill is unavailable.
    p_n1 = replace(base_c0, revisit=('Mitya', 'Sucrose', 'skill_or_n1', 1))
    tl_n1 = simulate(members_c0, p_n1, sc)
    c1_acts = [a for a in tl_n1.actions if a['cycle'] == 1]
    suc_revisit = c1_acts[4]
    assert suc_revisit['character'] == 'Sucrose'
    n1_hits = [
        t for t, lbl in zip(tl_n1.arrays['t'], tl_n1.labels)
        if lbl == 'Sucrose: Normal 1' and suc_revisit['start'] <= t <= suc_revisit['end'] + 0.1
    ]
    assert len(n1_hits) >= 1

    # 3. Forced 'skill' on C0 Sucrose waits out her 15 s Skill CD, losing substantial DPS vs uninterrupted turn!
    p_wait = replace(base_c0, revisit=('Mitya', 'Sucrose', 'skill', 1))
    ctx_base = opt.FightContext(members_c0, base_c0, sc)
    gear = opt.initial_gear(ctx_base)
    dps_base = ctx_base.ev(gear).dps(gear)
    dps_wait = opt.FightContext(members_c0, p_wait, sc).ev(gear).dps(gear)
    assert dps_wait < dps_base


def test_beacon_expiry_during_long_swap_prevents_return_detonation():
    # Two-character team (Mitya + C0 Sucrose) so no off-field Cryo regenerates fresh Beacons during the swap.
    # C0 Sucrose forcing 'skill' waits out her 15 s Skill CD (> 10 s Beacon lifetime), so Beacons expire before return!
    alloc = Allocation((('Mitya', 2, True), ('Sucrose', 0, False)))
    members = alloc.as_members()
    p_expire = replace(
        mitya_plan(members),
        order=['Sucrose', 'Mitya'],
        q_every={'Mitya': 1, 'Sucrose': 0},
        mitya_field_s=8.0,
        mitya_min_beacons=1,
        revisit=('Mitya', 'Sucrose', 'skill', 1),
    )
    sc = replace(BASELINE, fight_seconds=45., start_full_energy=True, require_bursts=False)
    tl = simulate(members, p_expire, sc)
    c0_acts = [a for a in tl.actions if a['cycle'] == 0]
    mitya_visits = [a for a in c0_acts if a['character'] == 'Mitya']
    assert len(mitya_visits) == 2
    # Wait > 10 s after Mitya's Beacon creation during C0 Sucrose's 15 s Skill CD wait:
    # Sucrose's A4 (8 s) and Mitya's Beacons (10 s) both expire before return, so Mitya fires no return detonation.
    mitya2 = mitya_visits[1]
    assert mitya2['start'] - mitya_visits[0]['start'] > 10.0
    return_detonations = [
        t for t, lbl in zip(tl.arrays['t'], tl.labels)
        if lbl == 'Mitya: Gradient Detonation' and mitya2['start'] <= t <= mitya2['end'] + 0.1
    ]
    assert len(return_detonations) == 0


def test_tsaritsa_seal_forbids_swap_and_vesna_swap_ends_stance():
    # 1. Tsaritsa Honor: swapping to a support during her Seal must raise ValueError!
    honor_members = Allocation((
        ('Alyosha', 6, False), ('Diona', 6, False), ('Odette', 2, False), ('Tsaritsa', 2, True),
    )).as_members()
    bad_seal_split = replace(honor_plan(honor_members), revisit=('Tsaritsa', 'Odette', 'skill_if_ready', 1))
    with pytest.raises(ValueError, match='Seal'):
        simulate(honor_members, bad_seal_split, replace(BASELINE, start_full_energy=True, fight_seconds=30.))

    # 2. Vesna: swapping off Vesna mid-stance ends her 15 s stance immediately!
    vesna_members = Allocation((
        ('Faruzan', 6, False), ('Odette', 2, False), ('Vesna', 2, True), ('Vody', 2, False),
    )).as_members()
    vesna_split = replace(default_plan(vesna_members), revisit=('Vesna', 'Odette', 'skill_if_ready', 1))
    sim = Simulator(vesna_members, vesna_split, replace(BASELINE, fight_seconds=25.))
    tl = sim.run()
    # After swapping out of Vesna to Odette, Vesna's stance ended (no Windborne 3 hits in cycle 0!).
    assert not any(lbl.startswith('Vesna: Windborne 3') for lbl in tl.labels)


def test_revisit_trials_deduplicates_and_keeps_uninterrupted_turn():
    _, members, base = _mitya_sucrose_team(sucrose_cons=6)
    trials = list(opt.revisit_trials(members, base))
    assert any(p.revisit == () for p in trials)
    assert any(p.revisit[:2] == ('Mitya', 'Sucrose') for p in trials)
    assert len({opt.plan_key(p) for p in trials}) == len(trials)
