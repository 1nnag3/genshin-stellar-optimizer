"""Regression tests pinning the live Genshin 7.3 (v7.3.0 Rev. 49815652) audit fixes."""
from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest

from gdu import artifacts as A
from gdu import weapons as W
from gdu.constants import ANEMO, CRYO, ELECTRO, HYDRO, STELLAR, SWIRL_REACTION, TALENT, VORTEX
from gdu.data import character
from gdu.evaluate import Gear, TeamEval
from gdu.optimizer import FightContext, initial_gear
from gdu.rotation import BASELINE, Member, Plan, Simulator, default_plan, honor_plan, simulate


def test_tsaritsa_c1_c4_love_accolades_match_live_split_and_donor_element():
    members = sorted([Member('Odette', 0), Member('Sandrone', 0), Member('Tsaritsa', 1), Member('Yae', 0)], key=lambda m: m.name)
    sim = Simulator(members, default_plan(members), BASELINE)
    sim.ts_accolade_until = 50.0
    sim.ts_sealed_from = 0.0
    sim.ts_seal_until = 10.0
    sim.ts_share_until = 18.0

    # At C1 while Anastasya is Sealed: she keeps her own Accolade, Cryo ally gets 24% CD + 30% ATK,
    # non-Cryo ally gets 24% CD + 15% ATK (Anastasya's Cryo share) + 60 EM (own).
    ts = sim.snapshot('Tsaritsa', 5.0, CRYO)
    cryo_ally = sim.snapshot('Sandrone', 5.0, CRYO)
    elec_ally = sim.snapshot('Yae', 5.0, ELECTRO)
    assert ts['cd'] == pytest.approx(0.12)
    assert ts['atk'] == pytest.approx(0.15)
    assert cryo_ally['cd'] == pytest.approx(0.24)
    assert cryo_ally['atk'] == pytest.approx(0.30)
    assert cryo_ally['em'] == pytest.approx(0.0)
    assert elec_ally['cd'] == pytest.approx(0.24)
    assert elec_ally['atk'] == pytest.approx(0.15)
    assert elec_ally['em'] == pytest.approx(60.0)

    # At C0 while Sealed: Anastasya's Accolade is dispelled and split 1/3 (+4% CD -> 16% total) to allies.
    m0 = sorted([Member('Odette', 0), Member('Sandrone', 0), Member('Tsaritsa', 0), Member('Yae', 0)], key=lambda m: m.name)
    s0 = Simulator(m0, default_plan(m0), BASELINE)
    s0.ts_accolade_until = 50.0
    s0.ts_sealed_from = 0.0
    s0.ts_seal_until = 10.0
    s0.ts_share_until = 18.0
    assert s0.snapshot('Tsaritsa', 5.0, CRYO)['cd'] == pytest.approx(0.0)
    assert s0.snapshot('Sandrone', 5.0, CRYO)['cd'] == pytest.approx(0.16)
    assert s0.snapshot('Tsaritsa', 14.0, CRYO)['cd'] == pytest.approx(0.12)

    # At C4: all Accolade stats scale by 1.3x.
    m4 = sorted([Member('Odette', 0), Member('Sandrone', 0), Member('Tsaritsa', 4), Member('Yae', 0)], key=lambda m: m.name)
    s4 = Simulator(m4, default_plan(m4), BASELINE)
    s4.ts_accolade_until = 50.0
    s4.ts_sealed_from = 0.0
    s4.ts_seal_until = 10.0
    s4.ts_share_until = 18.0
    elec4 = s4.snapshot('Yae', 5.0, ELECTRO)
    assert elec4['cd'] == pytest.approx(0.24 * 1.3)
    assert elec4['atk'] == pytest.approx(0.15 * 1.3)
    assert elec4['em'] == pytest.approx(60.0 * 1.3)


def test_tsaritsa_honor_accolades_use_donor_element_and_unseal_allies_post_seal():
    # 2 Cryo (Tsaritsa, Odette) + 2 Electro (Danica, Yae) -> Anastasya gets 48% CD, 30% ATK, 120 EM at C1.
    m1 = sorted([Member('Danica', 0), Member('Odette', 0), Member('Tsaritsa', 1), Member('Yae', 0)], key=lambda m: m.name)
    s1 = Simulator(m1, honor_plan(m1), BASELINE)
    s1.ts_accolade_until = 50.0
    s1.ts_honor_from = 0.0
    s1.ts_honor_until = 6.0
    ts = s1.snapshot('Tsaritsa', 3.0, CRYO)
    assert ts['cd'] == pytest.approx(0.48)
    assert ts['atk'] == pytest.approx(0.30)
    assert ts['em'] == pytest.approx(120.0)
    assert s1.snapshot('Yae', 3.0, ELECTRO)['em'] == pytest.approx(60.0)

    # At C0: sealed allies lose their own Accolade during the Seal, and recover it during the 8 s post-seal window.
    m0 = sorted([Member('Danica', 0), Member('Odette', 0), Member('Tsaritsa', 0), Member('Yae', 0)], key=lambda m: m.name)
    s0 = Simulator(m0, honor_plan(m0), BASELINE)
    s0.ts_accolade_until = 50.0
    s0.ts_honor_from = 0.0
    s0.ts_honor_until = 6.0
    assert s0.snapshot('Yae', 3.0, ELECTRO)['cd'] == pytest.approx(0.0)
    assert s0.snapshot('Yae', 10.0, ELECTRO)['cd'] == pytest.approx(0.12)


def test_tsaritsa_c6_love_triggers_swap_out_triumph_on_rotation_one():
    members = sorted([Member('Odette', 0), Member('Sandrone', 0), Member('Tsaritsa', 6), Member('Yae', 0)], key=lambda m: m.name)
    plan = replace(default_plan(members), q_every={m.name: 0 for m in members})
    tl = simulate(members, plan, BASELINE)
    c6_hits = [i for i, l in enumerate(tl.labels) if l == 'Tsaritsa: C6 Palestar Edict: Triumph']
    reg_hits = [i for i, l in enumerate(tl.labels) if l == 'Tsaritsa: Palestar Edict: Triumph']
    assert c6_hits
    assert not reg_hits
    assert tl.arrays['t'][c6_hits[0]] < 15.0
    # C6 Love 10% Elevation applies on top of C2's 5% Elevation -> 15% total.
    assert tl.arrays['elevation'][c6_hits[0]] == pytest.approx(0.15)


def test_tsaritsa_love_burst_crown_hit_fires_without_radiance_and_particles_match_live():
    sim = Simulator([Member('Tsaritsa', 0)], Plan(['Tsaritsa'], [], {'Tsaritsa': 1}), BASELINE)
    sim.push(0.0, sim.ts_skill, 0.0)
    sim.push(1.0, sim.ts_burst, 1.0)
    sim.drive(10.0)
    labels = [row['label'] for row in sim.tl.rows]
    assert 'Tsaritsa: Crown Burst Stellar' in labels
    skill_particles = [count for _, source, count, _ in sim.tl.particles if source == 'Tsaritsa']
    # Live 7.3: 5 Cryo particles on Skill cast, 0 from Crown ticks.
    assert skill_particles == [5.0]


def test_tsaritsa_honor_live_seal_reduction_lands_doom_inside_c2():
    members = [Member('Diona', 6), Member('Odette', 2), Member('Qiqi', 2), Member('Tsaritsa', 2)]
    plan = Plan(order=['Tsaritsa'], ca_beams=[], q_every={m.name: (1 if m.name == 'Tsaritsa' else 0) for m in members}, tsaritsa_mode='honor')
    tl = simulate(members, plan, BASELINE)
    doom1 = next(i for i, l in enumerate(tl.labels) if l == 'Tsaritsa: Doom 1')
    doom3 = next(i for i, l in enumerate(tl.labels) if l == 'Tsaritsa: Doom 3')
    assert tl.arrays['mult'][doom1] == pytest.approx(1.30)
    assert tl.arrays['mult'][doom3] == pytest.approx(1.30)


def test_tsaritsa_swirl_a4_defaults_to_all_stellar_and_swirl_kit_synced():
    cfg = character('Tsaritsa')['swirl_kit']['constellations']
    assert cfg['c2_love_stellar_cd'] == pytest.approx(0.5)
    assert cfg['c6_love_triumph_factor'] == pytest.approx(2.0)
    assert cfg['c6_honor_doom_factor'] == pytest.approx(2.5)
    assert BASELINE.tsaritsa_swirl_a4 == 'all_stellar'

    team = sorted([Member('CMC', 6), Member('Tsaritsa', 0), Member('Vesna', 2, True), Member('Vody', 0)], key=lambda m: m.name)
    ctx_all = FightContext(team, default_plan(team), BASELINE)
    ctx_rxn = FightContext(team, default_plan(team), replace(BASELINE, tsaritsa_swirl_a4='reaction_only'))
    gear = initial_gear(ctx_all)
    assert ctx_all.dps(gear) > ctx_rxn.dps(gear)


def test_danica_a4_non_stacking_and_c6_elevation_and_c2_opener():
    # Danica C0: A4 gives +20% ATK flat after Will to Protect, not +60%.
    m0 = sorted([Member('Danica', 0), Member('Odette', 0), Member('Sandrone', 0), Member('Yae', 0)], key=lambda m: m.name)
    s0 = Simulator(m0, default_plan(m0), BASELINE)
    s0.danica_anchor_until = 50.0
    s0.danica_in_maid = True
    s0.danica_entry_count = 3
    assert s0.snapshot('Danica', 5.0, ELECTRO)['atk'] == pytest.approx(0.20)
    # Casting regular Skill resets Attendant Form (Maid: Royal Guard).
    s0.push(6.0, s0.dan_skill, 6.0)
    s0.drive(6.0)
    assert s0.danica_in_maid is False
    assert s0.snapshot('Danica', 6.5, ELECTRO)['atk'] == pytest.approx(0.0)
    # Initial Skill emits 5 Electro particles.
    assert [count for _, src, count, _ in s0.tl.particles if src == 'Danica'] == [5.0]

    # Danica C6: +15% is Elevation (not additive stellar DMG bonus) and excludes Stellar Swirl.
    m6 = sorted([Member('Danica', 6), Member('Odette', 0), Member('Vesna', 0), Member('Vody', 0)], key=lambda m: m.name)
    s6 = Simulator(m6, default_plan(m6), BASELINE)
    s6.danica_anchor_until = 50.0
    s6.pole.trigger(0.0)
    snap_sc = s6.snapshot('Odette', 2.0, CRYO)
    assert snap_sc['elevation'] == pytest.approx(0.15)
    assert snap_sc['stellar'] == pytest.approx(0.0)
    # Under Stellar Swirl only (no Polestar Field), Danica C6 does not elevate Anemo/Cryo Swirl,
    # and A1 bonus RES shred (+15% Electro / +30% Cryo) does not activate.
    s6.pole.expiry = -1e9
    s6.swirl_until = 50.0
    snap_sw_cryo = s6.snapshot('Odette', 2.0, CRYO)
    snap_sw_anemo = s6.snapshot('Vesna', 2.0, ANEMO)
    snap_sw_elec = s6.snapshot('Danica', 2.0, ELECTRO)
    assert snap_sw_cryo['elevation'] == pytest.approx(0.0)
    assert snap_sw_anemo['elevation'] == pytest.approx(0.0)
    assert snap_sw_cryo['res'] == pytest.approx(0.0)
    assert snap_sw_elec['res'] == pytest.approx(0.15)

    # Danica C2 opener casts Will to Protect on her very first turn and consumes Raise a Chorus on SC hits only.
    m2 = sorted([Member('Danica', 2), Member('Odette', 0), Member('Sandrone', 0), Member('Yae', 0)], key=lambda m: m.name)
    tl2 = simulate(m2, default_plan(m2), BASELINE)
    dan_casts = [(ability, t) for n, ability, t in tl2.casts if n == 'Danica']
    assert dan_casts[0][0] == 'entry'
    # The opener has no Storm Anchor to reset, so she still summons one with her Skill straight after.
    assert dan_casts[1][0] == 'skill'
    assert dan_casts[1][1] - dan_casts[0][1] < 2.0
    assert sum(1 for ability, _ in dan_casts if ability == 'skill') >= 1
    assert tl2.arrays['toast'][tl2.arrays['kind'] == TALENT].max() == 0.0
    assert tl2.arrays['toast'][(tl2.arrays['kind'] == STELLAR) & (tl2.arrays['reaction'] == 0.0)].max() == pytest.approx(0.8)


def test_danica_coord_requires_electro_or_cryo_and_c4_requires_royal_aegis_and_sc():
    members = sorted([Member('Danica', 4), Member('Odette', 0), Member('Vesna', 0), Member('Vody', 0)], key=lambda m: m.name)
    sim = Simulator(members, default_plan(members), BASELINE, {m.name: (1.0, None) for m in members})
    sim.onfield_segments = [(0.0, 20.0, 'Vody')]
    sim.danica_anchor_until = 20.0
    sim.danica_in_maid = False

    # Hydro hit by active Vody must NOT trigger Danica's off-field coordinated attack.
    sim.push(1.0, sim.add_hit, 1.0, 'Vody', 'Hydro probe', TALENT, HYDRO, 'skill', 1.0)
    sim.drive(2.0)
    assert not any('Anchor coordinated attack' in r['label'] for r in sim.tl.rows)

    # Active Cryo hit triggers Danica's coordinated attack.
    sim.onfield_segments = [(0.0, 20.0, 'Odette')]
    sim.push(3.0, sim.add_hit, 3.0, 'Odette', 'Cryo probe', TALENT, CRYO, 'skill', 1.0)
    sim.drive(4.0)
    assert any('Anchor coordinated attack' in r['label'] for r in sim.tl.rows)

    # C4 must NOT fire before Royal Aegis (danica_in_maid=False), nor on Stellar Swirl hits.
    sim.push(5.0, sim.add_hit, 5.0, 'Odette', 'SC before shield', STELLAR, CRYO, 'skill', 1.0)
    sim.drive(5.5)
    assert not any(src == 'Danica C4' for _, _, _, src in sim.tl.flat_energy)

    sim.danica_in_maid = True
    sim.swirl_until = 20.0
    sim.push(6.0, sim.add_hit, 6.0, 'Odette', 'Swirl hit', STELLAR, CRYO, 'skill', 1.0)
    sim.drive(6.5)
    assert not any(src == 'Danica C4' for _, _, _, src in sim.tl.flat_energy)

    # Under Stellar-Conduct with Royal Aegis active, C4 refunds 3 Energy to other party members.
    sim.pole.trigger(7.0)
    sim.push(7.5, sim.add_hit, 7.5, 'Odette', 'SC with shield', STELLAR, CRYO, 'skill', 1.0)
    sim.drive(8.0)
    c4_recipients = {who for _, who, amt, src in sim.tl.flat_energy if src == 'Danica C4' and amt == pytest.approx(3.0)}
    assert c4_recipients == {'Danica', 'Vesna', 'Vody'}


def test_epochal_advent_does_not_buff_anemo_swirl_reaction_cr():
    t = np.array([1.0, 2.0, 3.0, 4.0])
    arrays = {
        't': t,
        'owner': np.zeros(4, dtype=int),
        'active_owner': np.zeros(4, dtype=int),
        'group': np.array([1, 1, 3, 3]),
        'kind': np.array([TALENT, STELLAR, SWIRL_REACTION, VORTEX]),
        'element': np.array([CRYO, CRYO, ANEMO, CRYO]),
        'reaction': np.array([0.0, 1.0, 1.0, 1.0]),
        'in_field': np.ones(4),
        'onfield': np.ones(4),
    }
    tl = SimpleNamespace(
        names=['Tsaritsa'],
        arrays=arrays,
        casts=[('Tsaritsa', 'skill', 0.5)],
        on_field=[(0.0, 1.0, 'Tsaritsa')],
        triggers={},
        other_triggers={},
        swirl_events=[],
        labels=np.array(['Tsaritsa: Tap Skill', 'Tsaritsa: Crown Stellar', 'Stellar Swirl trigger', 'Stellar Vortex']),
    )
    cr = A.set_effects(tl, 0, 'Tsaritsa', 'Starspark', True)['cr']
    np.testing.assert_allclose(cr, [0.20, 0.40, 0.0, 0.40])


def test_silverdawn_live_r5_scaling_and_extension_icd(monkeypatch):
    monkeypatch.setattr(W, 'owned_weapons', lambda: {'Silverdawn': 5})
    W._REFINED_CACHE.clear()
    refined = W.account_refined()['Silverdawn']
    assert refined['cast_atk_pct'] == pytest.approx(0.88)
    assert refined['cast_stellar_cd'] == pytest.approx(0.88)
    assert refined['energy'] == pytest.approx(12.0)

    # Two hits 0.02 s apart (< 0.1 s extension ICD) must extend only once (+3 s -> end at 9.0 s, not 12.0 s).
    t = np.array([0.0, 1.0, 1.02, 8.9, 9.5])
    arrays = {
        't': t,
        'owner': np.zeros(5, dtype=int),
        'active_owner': np.zeros(5, dtype=int),
        'group': np.array([1, 1, 2, 1, 1]),
        'kind': np.array([TALENT, STELLAR, STELLAR, TALENT, TALENT]),
        'element': np.full(5, CRYO),
        'reaction': np.zeros(5),
        'in_field': np.ones(5),
    }
    tl = SimpleNamespace(
        names=['Tsaritsa'],
        arrays=arrays,
        casts=[('Tsaritsa', 'skill', 0.0)],
        triggers={},
        swirl_triggers={},
        other_triggers={},
        on_field=[],
        labels=np.full(5, 'Tsaritsa: Hit'),
    )
    fx = W.weapon_effects(tl, 0, 'Tsaritsa', 'Silverdawn')
    np.testing.assert_allclose(fx['atk'], [0.40, 0.40, 0.40, 0.40, 0.0])

    # A Stellar reaction trigger (without a direct STELLAR hit) also extends White Crown's Bequest.
    tl.arrays['kind'] = np.full(5, TALENT)
    tl.triggers = {'Tsaritsa': [1.0]}
    fx_trig = W.weapon_effects(tl, 0, 'Tsaritsa', 'Silverdawn')
    np.testing.assert_allclose(fx_trig['atk'], [0.40, 0.40, 0.40, 0.40, 0.0])
