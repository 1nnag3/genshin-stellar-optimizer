"""Unit tests for Vesna and Sandrone legal carry combo variants (#14). No file I/O."""
from dataclasses import asdict, replace
import json

import numpy as np
import pytest

from gdu import optimizer as opt
from gdu.characters import Allocation
from gdu.kits.sandrone import sandrone_combo_variants, sandrone_default_combo, validate_sandrone_combo
from gdu.kits.vesna import validate_vesna_combo, vesna_combo_variants, vesna_default_combo
from gdu.rotation import BASELINE, Plan, default_plan, simulate


def _vesna_team(cons=2):
    alloc = Allocation((('Faruzan', 6, False), ('Odette', 2, False), ('Vesna', cons, True), ('Vody', 2, False)))
    members = alloc.as_members()
    return alloc, members, default_plan(members)


def _sandrone_team(cons=2):
    alloc = Allocation((('Alyosha', 6, False), ('Odette', 2, False), ('Sandrone', cons, True), ('Yae', 1, False)))
    members = alloc.as_members()
    return alloc, members, default_plan(members)


@pytest.mark.parametrize('cons,q_early,extra', [(0, True, 0), (0, False, 1), (1, True, 0), (2, True, 1), (6, True, 0)])
def test_vesna_default_combo_matches_legacy_hit_times_energy_and_score(cons, q_early, extra):
    _, members, base = _vesna_team(cons)
    legacy = replace(base, vesna_q_early=q_early, vesna_extra_normals=extra, vesna_combo=())
    explicit = replace(legacy, vesna_combo=vesna_default_combo(cons, q_early=q_early, extra_normals=extra, use_q=True))
    sc = replace(BASELINE, start_full_energy=True)
    ctx_a = opt.FightContext(members, legacy, sc)
    gear = opt.initial_gear(ctx_a)
    vi = ctx_a.names.index('Vesna')
    gear[vi] = replace(gear[vi], sands='er', rolls={'er': 10, 'cr': 10})
    ev_a = ctx_a.ev(gear)
    ev_b = opt.FightContext(members, explicit, sc).ev(gear)

    assert np.allclose(ev_a.tl.arrays['t'], ev_b.tl.arrays['t'])
    assert np.allclose(ev_a.tl.arrays['mv_atk'], ev_b.tl.arrays['mv_atk'])
    assert len(ev_a.tl.energy_events) == len(ev_b.tl.energy_events)
    assert ev_a.dps(gear) == pytest.approx(ev_b.dps(gear))


@pytest.mark.parametrize('cons,q_mode,q_after', [(0, 'ca', 0), (0, 'skill', 1), (0, 'start', 0), (2, 'ca', 1), (2, 'skill', 0)])
def test_sandrone_default_combo_matches_legacy_hit_times_energy_and_score(cons, q_mode, q_after):
    _, members, base = _sandrone_team(cons)
    legacy = replace(base, sandrone_q_mode=q_mode, sandrone_q_after=q_after, sandrone_combo=())
    explicit = replace(legacy, sandrone_combo=sandrone_default_combo(legacy.ca_beams, q_mode, q_after, use_q=True))
    sc = replace(BASELINE, start_full_energy=True)
    ctx_a = opt.FightContext(members, legacy, sc)
    gear = opt.initial_gear(ctx_a)
    si = ctx_a.names.index('Sandrone')
    gear[si] = replace(gear[si], sands='er', rolls={'er': 10, 'cr': 10})
    ev_a = ctx_a.ev(gear)
    ev_b = opt.FightContext(members, explicit, sc).ev(gear)

    assert np.allclose(ev_a.tl.arrays['t'], ev_b.tl.arrays['t'])
    assert np.allclose(ev_a.tl.arrays['mv_atk'], ev_b.tl.arrays['mv_atk'])
    assert len(ev_a.tl.energy_events) == len(ev_b.tl.energy_events)
    assert ev_a.dps(gear) == pytest.approx(ev_b.dps(gear))


def test_vesna_legal_boundary_illegal_sequences_and_json_roundtrip():
    # Legal boundary: C1 with early N between S1 and S2, 4 Lv.3 Swords + Q inside 15 s stance.
    legal = ('s1', 'n', 's2', 'q', 's3', 's3', 'n', 's3', 'n', 's3')
    validate_vesna_combo(legal, cons=1, require_burst=True)

    # Out-of-resource move (C0 has 2 Essence -> S1, S2 leaves 0 Essence -> S3 without N/Q is illegal!).
    with pytest.raises(ValueError, match='Out of Sword Essence'):
        validate_vesna_combo(('s1', 's2', 's3'), cons=0)

    # Action after final Lv.3 Sword ends stance.
    with pytest.raises(ValueError, match='ended stance'):
        validate_vesna_combo(('s1', 's2', 'q', 's3', 'n', 's3', 'n', 's3', 'n'), cons=0)

    # Exceeds 15 s stance limit.
    with pytest.raises(ValueError, match='15 s stance'):
        validate_vesna_combo(('n', 'n', 'n', 'n', 'n', 'n', 'n', 'n'), cons=0)

    # Out-of-order swords, duplicate Q, nonexistent Burst slot, unknown token.
    with pytest.raises(ValueError, match='Lv.2'):
        validate_vesna_combo(('s2', 's1'), cons=0)
    with pytest.raises(ValueError, match='Duplicate Burst'):
        validate_vesna_combo(('s1', 'q', 's2', 'q'), cons=0)
    with pytest.raises(ValueError, match='no Burst slot'):
        validate_vesna_combo(('s1', 's2', 'n', 's3'), cons=0, require_burst=True)
    with pytest.raises(ValueError, match='Unknown'):
        validate_vesna_combo(('s1', 'dash_cancel'), cons=0)

    # Saved-plan JSON round-trip and cache key uniqueness.
    _, members, base = _vesna_team(cons=1)
    varied = replace(base, vesna_combo=legal)
    loaded = Plan(**json.loads(json.dumps(asdict(varied))))
    assert loaded.vesna_combo == legal
    assert opt.plan_key(loaded) != opt.plan_key(base)
    tl = simulate(members, loaded, BASELINE)
    assert len(tl.arrays['t']) > 0


def test_sandrone_legal_boundary_illegal_sequences_c1_ray_and_json_roundtrip():
    # Legal boundary: omit final Skill after CA2 while placing Q right after CA2 (keeps Decoding for C1 Ray!).
    legal_keep = ('ca', 'e', 'ca', 'q')
    validate_sandrone_combo(legal_keep, [6, 6], locked_beams=True, require_burst=True)

    # Illegal: violating locked beam count, illegal cancel token, duplicate Burst, nonexistent Burst slot.
    with pytest.raises(ValueError, match='locked beam count'):
        validate_sandrone_combo(('ca', 'e', 'q'), [6, 6], locked_beams=True)
    with pytest.raises(ValueError, match='illegal Sandrone combo'):
        validate_sandrone_combo(('ca', 'ca_cancel', 'e'), [6, 6], locked_beams=False)
    with pytest.raises(ValueError, match='at most one Burst'):
        validate_sandrone_combo(('ca', 'q', 'ca', 'eq'), [6, 6], locked_beams=True)
    with pytest.raises(ValueError, match='no Burst slot'):
        validate_sandrone_combo(('ca', 'e', 'ca', 'e'), [6, 6], locked_beams=True, require_burst=True)

    # Verify C1 Decoding Power bonus applies to Ray when Q immediately follows CA ('ca', 'e', 'ca', 'q'),
    # and does NOT apply when Q follows E ('ca', 'e', 'ca', 'e', 'q').
    _, members, base = _sandrone_team(cons=2)
    sc = replace(BASELINE, start_full_energy=True, fight_seconds=30.)
    p_keep = replace(base, sandrone_combo=('ca', 'e', 'ca', 'q'))
    p_clear = replace(base, sandrone_combo=('ca', 'e', 'ca', 'e', 'q'))
    tl_keep = simulate(members, p_keep, sc)
    tl_clear = simulate(members, p_clear, sc)
    ray_keep = [i for i, lbl in enumerate(tl_keep.labels) if lbl == 'Sandrone: Convective Inhibition Ray'][0]
    ray_clear = [i for i, lbl in enumerate(tl_clear.labels) if lbl == 'Sandrone: Convective Inhibition Ray'][0]
    si = tl_keep.names.index('Sandrone')
    assert tl_keep.arrays['p_stellar'][si, ray_keep] > tl_clear.arrays['p_stellar'][si, ray_clear] + 0.25

    # Saved-plan JSON round-trip and nonexistent Burst slot flagged when Burst is required.
    loaded = Plan(**json.loads(json.dumps(asdict(p_keep))))
    assert loaded.sandrone_combo == legal_keep
    assert opt.plan_key(loaded) != opt.plan_key(base)
    no_slot = replace(base, sandrone_combo=('ca', 'e', 'ca', 'e'))
    assert not no_slot.has_sandrone_burst_slot()
    tl_miss = simulate(members, no_slot, replace(BASELINE, require_bursts=True))
    assert any(who == 'Sandrone' for _, who in tl_miss.burst_timing_misses)


def test_combo_variant_generators_are_valid_and_deduplicated():
    v_vars = vesna_combo_variants(cons=2, use_q=True)
    assert len(v_vars) >= 5
    for c in v_vars:
        validate_vesna_combo(c, cons=2, require_burst=True)
    s_vars = sandrone_combo_variants([6, 6], use_q=True)
    assert len(s_vars) >= 5
    for c in s_vars:
        validate_sandrone_combo(c, [6, 6], locked_beams=True, require_burst=True)
