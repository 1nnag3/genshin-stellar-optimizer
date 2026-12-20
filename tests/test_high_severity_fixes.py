"""Regression tests for all high-severity fixes across engine, kits, optimizer, bosses, hydro, and app."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path
import json
import sys
from types import SimpleNamespace

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / 'app') not in sys.path:
    sys.path.insert(0, str(ROOT / 'app'))
if str(ROOT / 'scripts') not in sys.path:
    sys.path.insert(0, str(ROOT / 'scripts'))

from gdu import inventory as INV
from gdu import owned
from gdu.owned import weapon_copies as real_weapon_copies
from gdu import stygian as ST
from gdu.constants import ANEMO, CRYO, ELECTRO, ELEMENT, HYDRO, STELLAR, TALENT
from gdu.evaluate import Gear, optimize_char_rolls
from gdu.hydro import Team as HydroTeam
from gdu.optimizer import FightContext, _TEAMS, fit_er, initial_gear, normalize_gear, quick_rolls, rotation_er, strip_er
from gdu.reactions import ICD, Polestar
from gdu.rotation import BASELINE, WHEN_AVAILABLE, Member, Plan, Simulator, carry_plan, default_plan, honor_plan, mitya_plan, mizuki_plan, simulate


def test_tsaritsa_love_post_seal_sharing_and_c6_triumph():
    # Live C6 Love keeps regular unsealing Triumph at 1.0x and adds an extra 2.0x C6 Triumph on swap-out after Skill.
    m5 = sorted([Member('Odette', 2), Member('Sandrone', 2, True), Member('Tsaritsa', 5), Member('Yae', 1)], key=lambda m: m.name)
    m6 = sorted([Member('Odette', 2), Member('Sandrone', 2, True), Member('Tsaritsa', 6), Member('Yae', 1)], key=lambda m: m.name)
    tl5 = simulate(m5, default_plan(m5), BASELINE)
    tl6 = simulate(m6, default_plan(m6), BASELINE)
    i5 = [i for i, l in enumerate(tl5.labels) if l == 'Tsaritsa: Palestar Edict: Triumph']
    i6 = [i for i, l in enumerate(tl6.labels) if l == 'Tsaritsa: Palestar Edict: Triumph']
    c6 = [i for i, l in enumerate(tl6.labels) if l == 'Tsaritsa: C6 Palestar Edict: Triumph']
    assert i5 and i6 and c6
    assert tl6.arrays['mv_atk'][i6[0]] == pytest.approx(tl5.arrays['mv_atk'][i5[0]])
    assert tl6.arrays['mv_atk'][c6[0]] == pytest.approx(2.0 * tl5.arrays['mv_atk'][i5[0]])

    # Love mode Accolade sharing stays active for 8 s after ts_seal_until.
    sim = Simulator(m5, default_plan(m5), BASELINE)
    sim.ts_accolade_until = 50.
    sim.ts_sealed_from = 0.
    sim.ts_seal_until = 10.
    sim.ts_share_until = 18.
    snap_post = sim.snapshot('Sandrone', 14., CRYO)
    snap_after = sim.snapshot('Sandrone', 20., CRYO)
    assert snap_post['cd'] > snap_after['cd'] + 0.15


def test_mizuki_no_em_double_conversion_and_14th_tick_radiance_extra_in_dd():
    ms = sorted([Member('CMC', 6), Member('Mizuki', 6), Member('Odette', 2), Member('Vody', 2)], key=lambda m: m.name)
    ctx = FightContext(ms, mizuki_plan(ms), replace(BASELINE, free_beams=True))
    g = initial_gear(ctx)
    ev = ctx.ev(g)
    a = ev.tl.arrays
    # Every Radiance extra hit must land inside Dreamdrifter (no strict-< boundary drop on the 14th tick).
    extra = np.array([l == 'Mizuki: Radiance extra' for l in ev.tl.labels])
    assert extra.any()
    assert np.all(a['miz_dd'][extra] == 1.)

    # Mizuki's 10% EM share must not be re-converted into her Swirl/C2/C6 buffs.
    stats, _ = ev.stat_arrays(g)
    dd = a['miz_dd'] == 1.
    assert dd.any()
    em_after = stats['Mizuki']['em'][dd]
    em_before = em_after / 1.10
    expected_swirl = 0.45 * em_before / 100.
    assert np.allclose(stats['Mizuki']['miz_swirl'][dd], expected_swirl)


def test_escoffier_parfait_token_prevents_overlap():
    ms = sorted([Member('Escoffier', 0), Member('Mizuki', 0), Member('Odette', 2), Member('Vody', 2)], key=lambda m: m.name)
    tl = simulate(ms, mizuki_plan(ms), BASELINE)
    parf = np.sort(tl.arrays['t'][np.array([l == 'Escoffier: Frosty Parfait' for l in tl.labels])])
    assert len(parf) > 10
    # Minimum gap between Parfait ticks must never drop below ~1.5 s (no double-summon overlap).
    assert np.min(np.diff(parf)) >= 1.49


def test_sucrose_burst_no_icd_and_c6_covers_final_tick():
    ms = sorted([Member('Odette', 2), Member('Sandrone', 2, True), Member('Sucrose', 6), Member('Yae', 1)], key=lambda m: m.name)
    tl = simulate(ms, default_plan(ms), replace(BASELINE, start_full_energy=True))
    a = tl.arrays
    q_anemo = np.array([l == 'Sucrose: Burst' for l in tl.labels])
    assert q_anemo.sum() >= 4
    # Every Burst Anemo tick applies Anemo (no ICD).
    assert np.all(a['applied'][q_anemo] == 1.)
    # Final absorbed Burst tick still receives Sucrose C6 when active.
    q_abs = np.flatnonzero(np.array([l == 'Sucrose: Burst absorbed' for l in tl.labels]))
    assert len(q_abs) > 0
    assert a['suc_c6'][q_abs[-1]] > 0.


def test_odette_skill_and_coda_dot_separate_icd():
    ms = sorted([Member('Odette', 2), Member('Sandrone', 2, True), Member('Vody', 2), Member('Yae', 1)], key=lambda m: m.name)
    plan = replace(default_plan(ms), q_every={**default_plan(ms).q_every, 'Odette': 0})
    tl = simulate(ms, plan, BASELINE)
    coda_idx = [i for i, l in enumerate(tl.labels) if l == 'Odette: Coda DoT']
    assert coda_idx
    # First Coda DoT tick after Skill must apply Cryo (not blocked by Skill's ICD tag).
    assert tl.arrays['applied'][coda_idx[0]] == 1.


def test_standard_icd_hit_proc_does_not_reset_timer():
    icd = ICD(hits=3, seconds=2.5)
    assert icd.check(0.0) is True   # hit 1 -> applies, timer starts at 0.0
    assert icd.check(0.5) is False  # hit 2
    assert icd.check(1.0) is False  # hit 3
    assert icd.check(1.5) is True   # hit 4 -> hit-counter proc; must NOT reset timer from 0.0
    assert icd.check(2.6) is True   # 2.6 - 0.0 >= 2.5 -> time-based proc fires!


def test_wriothesley_c6_icicle_keeps_per_hit_buffs():
    ms = sorted([Member('Odette', 2), Member('Vody', 2), Member('Wriothesley', 6), Member('Yae', 1)], key=lambda m: m.name)
    tl = simulate(ms, carry_plan(ms, 'Wriothesley'), BASELINE)
    a = tl.arrays
    icicles = np.flatnonzero(np.array([l == 'Wriothesley: C6 icicle' for l in tl.labels]))
    assert len(icicles) > 0
    wi = tl.names.index('Wriothesley')
    # Wriothesley C6 adds +10% CR and +80% CD to C6 icicles.
    assert np.all(a['p_cd'][wi, icicles] >= 0.80 - 1e-6)
    assert np.all(a['p_cr'][wi, icicles] >= 0.10 - 1e-6)


def test_mitya_beacon_add_does_not_resurrect_expired_polestar():
    ms = sorted([Member('Mitya', 2), Member('Odette', 2), Member('Valeriy', 6), Member('Yae', 1)], key=lambda m: m.name)
    sim = Simulator(ms, mitya_plan(ms), BASELINE)
    sim.pole.trigger(0.0)
    assert sim.pole.active(5.0)
    assert not sim.pole.active(10.0)
    # Adding a beacon after Polestar has expired must NOT revive the dead field.
    sim.beacon_add(10.0)
    assert not sim.pole.active(10.0)
    assert sim.pole.state(10.0) == (1.0, 0.0, False)


def test_initial_gear_respects_account_weapons_and_copy_limits(monkeypatch):
    monkeypatch.setattr(owned, 'weapons', lambda: {'Favonius Sword': 5, 'Amenoma Kageuchi': 5, 'Favonius Codex': 5, 'Thrilling Tales of Dragon Slayers': 5, 'Favonius Warbow': 5})
    monkeypatch.setattr(owned, 'weapon_copies', lambda: {'Favonius Sword': 1, 'Amenoma Kageuchi': 1, 'Favonius Codex': 1, 'Thrilling Tales of Dragon Slayers': 1, 'Favonius Warbow': 1})
    ms = sorted([Member('Mizuki', 0), Member('Odette', 2), Member('Sucrose', 6), Member('Tsaritsa', 2)], key=lambda m: m.name)
    sc = replace(BASELINE, account=True, free_beams=True)
    ctx = FightContext(ms, mizuki_plan(ms), sc)
    gear = initial_gear(ctx)
    owned_set = set(owned.weapons())
    assert all(g.weapon in owned_set for g in gear)
    # Single-copy weapons must not be duplicated across teammates.
    weapons_used = [g.weapon for g in gear]
    assert len(weapons_used) == len(set(weapons_used))


def test_rotation_er_skips_unpayable_opening_miss_to_fit_later_bursts():
    # Synthetic energy timeline: opening miss at t=0.7 with 0 raw particles, then fixable miss at t=20 with 30 raw particles.
    tl = SimpleNamespace(
        fight=60.,
        energy_events=[
            dict(t=0.7, character='Qiqi', event='missed_burst', amount=0.),
            dict(t=5.0, character='Qiqi', event='particle', amount=30.),
            dict(t=20.0, character='Qiqi', event='missed_burst', amount=0.),
        ],
    )
    need = rotation_er(tl, 'Qiqi', 1.0, counted={(0.7, 'Qiqi'), (20.0, 'Qiqi')})
    assert need is not None and need == pytest.approx(80. / 30.)


def test_quick_rolls_strip_er_and_vody_40k_hp_cliff():
    gv = Gear('Favonius Codex', 'NO', 'er', 'hp_pct', 'cr', {'er': 6})
    quick_rolls(gv, name='Vody')
    assert gv.rolls.get('hp_pct', 0) > 0
    stripped = strip_er(gv, name='Vody')
    assert stripped.sands == 'hp_pct' and stripped.rolls.get('hp_pct', 0) == 10

    gm = Gear('Favonius Codex', 'GD', 'er', 'em', 'em', {'er': 6})
    assert strip_er(gm, name='Sucrose').sands == 'em'

    # Vody below 40k HP cliff: optimize_char_rolls must climb past 40k HP instead of allocating 0 hp_pct rolls.
    ms = sorted([Member('Odette', 2), Member('Sandrone', 2, True), Member('Vody', 0), Member('Yae', 1)], key=lambda m: m.name)
    ctx = FightContext(ms, default_plan(ms), BASELINE)
    gear = initial_gear(ctx)
    vi = ctx.names.index('Vody')
    gear[vi] = Gear('Favonius Codex', 'NO', 'er', 'hp_pct', 'cr', {'er': 0})
    ev = ctx.ev(gear)
    optimize_char_rolls(ev, gear, vi)
    assert gear[vi].rolls.get('hp_pct', 0) > 0
    assert all(v > 0 for v in gear[vi].rolls.values())


def test_inventory_keeps_4star_instructor_all_4pc_sets_blank_ids_and_unsorted_members():
    # 4-star Instructor pieces are kept even at default min_rarity=5, and blank IDs get unique fallbacks.
    export = dict(artifacts=[
        dict(id='', rarity=4, level=16, slotKey=slot, setKey='Instructor', mainStatKey=main, substats=[])
        for slot, main in [('flower', 'hp'), ('plume', 'atk'), ('sands', 'eleMas'), ('goblet', 'eleMas'), ('circlet', 'eleMas')]
    ])
    pieces = INV.inventory(export)
    assert len(pieces) == 5
    assert all(p.set_key == 'INS' for p in pieces)
    assert len({p.id for p in pieces}) == 5

    # candidates() with default top_sets=None returns ALL allowed 4pc sets (not truncated at 6).
    sets_8 = ['DisenchantmentInDeepShadow', 'HeartOfTheFurnace', 'EpochalAdvent', 'TenacityOfTheMillelith',
              'NoblesseOblige', 'GildedDreams', 'EmblemOfSeveredFate', 'Instructor']
    pool = []
    for k, sgood in enumerate(sets_8):
        skey = INV.SET_KEYS[INV.norm(sgood)]
        for slot in INV.SLOTS:
            pool.append(INV.Piece(f'{k}_{slot}', slot, sgood, skey, 'atk_pct', (('atk_pct', 0.1 + 0.01 * k),), '', 20))
    cands = INV.candidates(pool, {'atk_pct': 1.})
    assert len(cands) == 1 + len(sets_8)


def test_search_pruning_within_limit_preserves_group_representatives():
    from search_pruning import within
    rows = [(100 - i, ('A', i)) for i in range(10)] + [(50, ('B', 0)), (40, ('C', 0))]
    kept = within(rows, fraction=0.70, groups=lambda x: x[0], limit=5)
    groups_kept = {r[1][0] for r in kept}
    assert len(kept) == 5
    assert groups_kept == {'A', 'B', 'C'}


def test_carry_ladder_mitya_tsaritsa_target_and_stat_options(monkeypatch):
    import carry_ladder as L
    assert 'em' in L.stat_options('Sucrose', 'circlet')
    assert 'em' in L.stat_options('Mitya', 'circlet')
    monkeypatch.setattr(L, 'record', lambda res, sc: dict(dps=300_000.))
    # Even when Tsaritsa is in a Mitya team, passing carry='Mitya' files target under 'Mitya'.
    m = (('Mitya', 2, True), ('Odette', 2, False), ('Tsaritsa', 2, False), ('Valeriy', 6, False))
    rec = L.finish(SimpleNamespace(), m, carry='Mitya')
    assert rec['target'] == 'Mitya'


def test_stygian_lion_unbroken_ward_pioneer_backlash_and_domovoy_limit():
    # Lion: when Radiance is never active, ward never breaks -> 0 damage, kill=None, ward_break=None.
    n = 100
    t = np.linspace(0., 120., n, endpoint=False)
    zeros = np.zeros(n)
    fake_tl = SimpleNamespace(
        names=['Sandrone'],
        fight=120.,
        arrays=dict(t=t, element=np.full(n, CRYO), kind=np.full(n, STELLAR), in_field=zeros, reaction=zeros),
    )

    class _Ev:
        def __init__(self):
            self.tl = fake_tl
            self.scenario = BASELINE

        def damage(self, gear):
            return np.full(n, 500_000.)

    r_lion = ST.lion(_Ev(), None)
    assert r_lion['kill'] is None and r_lion['damage'] == 0. and r_lion['ward_break'] is None

    # Domovoy: limit=60 must ignore hits at t >= 60.
    r_dom60 = ST.domovoy(_Ev(), None, limit=60.)
    r_dom120 = ST.domovoy(_Ev(), None, limit=120.)
    assert r_dom60['damage'] < r_dom120['damage']


def test_hydro_no_summon_overlap_artifact_stats_all_supports_ca_dmg_and_a1():
    # Furina Salon hits must not overlap across recasts.
    tm = HydroTeam(('Furina', 'Kazuha', 'Xilonen'))
    es = sorted(h.t for h in tm.hits if h.tag == 'furina_e')
    w0 = sum(1 for h in tm.hits if h.tag == 'salon' and es[0] + 1 <= h.t < es[0] + 11)
    w1 = sum(1 for h in tm.hits if h.tag == 'salon' and es[1] + 1 <= h.t < es[1] + 11)
    assert abs(w1 - w0) <= 2

    # support_stat with artifact_stats works for all 6 supports and gives Citlali c2_self_em (125), not 250.
    stats_map = {n: {'em': 500., 'hp_pct': 0.5, 'def_pct': 0.5} for n in ('Neuvillette', 'Furina', 'Kazuha', 'Xilonen', 'Citlali', 'Escoffier', 'Vody')}
    for trio in (('Furina', 'Kazuha', 'Xilonen'), ('Furina', 'Citlali', 'Vody'), ('Furina', 'Citlali', 'Escoffier')):
        ht = HydroTeam(trio, artifact_stats=stats_map)
        for s in trio:
            st = ht.support_stat(s)
            assert st['hp'] > 0
        if 'Citlali' in trio:
            cit = ht.support_stat('Citlali')
            # base 115 + weapon 265 + starcaller_em 100 + c2_self_em 125 + art 500 = 1105 (not 1230!)
            assert cit['em'] == pytest.approx(115 + 265 + 100 + 125 + 500)

    # Dummy DPS on 2-element team (Furina/Vody/Escoffier) uses 2 A1 stacks (1.25x), not 3 (1.60x).
    t2 = HydroTeam(('Furina', 'Vody', 'Escoffier'))
    sup = {n: t2.support_stat(n) for n in t2.sup}
    ca_hit = next(h for h in t2.hits if h.group == 'ca')
    dmg_boss = t2._hit_damage(ca_hit, ca_hit.t, False, True, sup, dummy=False)[1]
    dmg_dummy = t2._hit_damage(ca_hit, ca_hit.t, False, True, sup, dummy=True)[1]
    assert dmg_boss / dmg_dummy == pytest.approx(1.60 / 1.25)


def test_diagnostics_vv_real_uptime_kit_shred_and_when_available_misses():
    import diagnostics as D
    ms = sorted([Member('Odette', 2), Member('Sandrone', 2, True), Member('Sucrose', 6), Member('Yae', 1)], key=lambda m: m.name)
    plan = default_plan(ms)
    plan = replace(plan, q_every={**plan.q_every, 'Sandrone': WHEN_AVAILABLE})
    ctx = FightContext(ms, plan, BASELINE)
    gear = initial_gear(ctx)
    build = dict(members=[[m.name, m.cons, m.signature] for m in ms], gear=[g.__dict__ for g in gear], plan=plan.__dict__, mode='generic')
    diag = D.rotation_diagnostics(build)
    buff_map = {b['buff']: b['uptime_pct'] for b in diag['buffs']}
    assert buff_map.get('4pc Viridescent Venerer', 0.) > 20.
    assert buff_map.get('Kit RES Shred', 0.) > 0.
    # WHEN_AVAILABLE (-1) must never count as missed bursts.
    san_row = next(r for r in diag['characters'] if r['character'] == 'Sandrone')
    assert san_row['missed'] == 0


def test_adapt_clamps_c0_sandrone_beams_and_respects_weapon_copies(monkeypatch):
    import engine as E
    c2_team = [['Odette', 2, False], ['Sandrone', 2, True], ['Vody', 2, True], ['Yae', 1, False]]
    c0_team = [['Odette', 0, False], ['Sandrone', 0, False], ['Vody', 0, False], ['Yae', 1, False]]
    ms = [Member(*m) for m in c2_team]
    plan = replace(default_plan(ms), ca_beams=[4, 4])
    gear = initial_gear(FightContext(ms, plan, E.SCENARIO))
    src = dict(dps=400_000., members=c2_team, gear=[g.__dict__ for g in gear], plan=plan.__dict__)
    adapted = E._adapt(c0_team, src)
    assert adapted is not None
    assert all(b <= 3.0 for b in adapted['plan']['ca_beams'])


def test_owned_weapon_copies_cached_traveler_key_and_invalidate_clears_timeline(tmp_path, monkeypatch):
    wpn_file = tmp_path / 'owned_weapons.json'
    wpn_file.write_text(json.dumps({'Favonius Sword': {'refinement': 5, 'copies': 2}}), encoding='utf-8')
    monkeypatch.setattr(owned, 'WEAPONS', wpn_file)
    monkeypatch.setattr(owned, '_watching', False)
    owned.invalidate()
    reads = [0]
    orig_read = owned._read

    def counting_read(path):
        reads[0] += 1
        return orig_read(path)

    monkeypatch.setattr(owned, '_read', counting_read)
    assert real_weapon_copies()['Favonius Sword'] == 2
    assert real_weapon_copies()['Favonius Sword'] == 2
    assert reads[0] == 1  # second call served from cache

    # from_good matches bare 'Traveler' key as CMC.
    chars, _, _ = owned.from_good(dict(characters=[dict(key='Traveler', constellation=6, level=90)], weapons=[]))
    assert 'CMC' in chars and chars['CMC']['cons'] == 6

    # invalidate() clears optimizer._TEAMS timeline cache.
    _TEAMS['dummy'] = {}
    owned.invalidate()
    assert 'dummy' not in _TEAMS


def test_cheapest_clear_dedupes_count_filters_offfield_supports_and_falls_back_to_ladder(monkeypatch, tmp_path):
    import engine as E
    team = [['Odette', 2, False], ['Sandrone', 2, True], ['Tsaritsa', 2, False], ['Vody', 2, True]]
    plan_san = default_plan([Member(*m) for m in team]).__dict__
    # Tsaritsa in Love mode beside Sandrone must NOT match a Tsaritsa-carry filter.
    assert E._matches_carry(team, plan_san, 'Sandrone') is True
    assert E._matches_carry(team, plan_san, 'Tsaritsa') is False
    # Overlapping key in library and my_builds must not be double-counted.
    k = E.key(team)
    monkeypatch.setattr(E, 'library', lambda: {'teams': {k: dict(members=team, dps=400_000.)}})
    monkeypatch.setattr(E, 'my_builds', lambda: {k: dict(members=team, dps=410_000.)})
    assert E.saved_build_count() == 1
    # Empty library and my_builds fall back to a local generic_ladder.json, when one has been built.
    monkeypatch.setattr(E, 'library', lambda: {'teams': {}})
    monkeypatch.setattr(E, 'my_builds', lambda: {})
    ladder = tmp_path / 'generic_ladder.json'
    ladder.write_text(json.dumps({'carries': {'Sandrone': {'8': dict(dps=400_000., members=team, gear=[{}] * 4, plan=plan_san)}}}),
                      encoding='utf-8')
    monkeypatch.setattr(E, 'GENERIC_LADDER', ladder)
    assert E.saved_build_count() > 0
    # Without a ladder file there is nothing to fall back on.
    monkeypatch.setattr(E, 'GENERIC_LADDER', tmp_path / 'missing.json')
    assert E.saved_build_count() == 0


def test_start_gear_equips_bought_signature_without_saved_build(monkeypatch):
    """A team that buys a signature starts the screen with it, even for a character with no saved build (2026-12-05:
    Tsaritsa C6R1 was screened with a generic bow, scored like C6R0, and never refined)."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
    import carry_ladder as L
    from gdu.weapons import signature_of
    # Account mode (the bug didn't show in Generic), with a saved build for someone else only, so builds() doesn't read
    # results/ and Tsaritsa has none.
    monkeypatch.setattr(L, 'SC', replace(L.SC, account=True))
    monkeypatch.setattr(L, 'BUILDS', {'Yae': {'weapon': 'The Widsith', 'artifact_set': 'HotF', 'sands': 'atk_pct', 'goblet': 'atk_pct', 'circlet': 'cr', 'rolls': {'cr': 10, 'cd': 10}}})
    with_sig = L.team_of((('Alyosha', 6, False), ('Odette', 2, False), ('Tsaritsa', 6, True), ('Yae', 1, False)))
    without = L.team_of((('Alyosha', 6, False), ('Odette', 2, False), ('Tsaritsa', 6, False), ('Yae', 1, False)))
    tsaritsa = [m.name for m in with_sig].index('Tsaritsa')
    assert L.start_gear('Tsaritsa', with_sig)[tsaritsa].weapon == signature_of('Tsaritsa')
    assert L.start_gear('Tsaritsa', without)[tsaritsa].weapon != signature_of('Tsaritsa')


def test_start_gear_gives_carry_the_ranked_weapon_and_set(monkeypatch):
    """Without a bought signature the carry starts on the first weapon of data/unified/mechanics/carry_start_gear.json that
    it may use, with the listed set and main stats, not a support default (2026-12-05: Tsaritsa C6R0 screened on
    Favonius Warbow and Starspark, 385k against 654k refined, and was never refined)."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
    import carry_ladder as L
    from gdu.weapons import account_weapons, signature_of
    monkeypatch.setattr(L, 'SC', replace(L.SC, account=True))
    monkeypatch.setattr(L, 'BUILDS', {'Yae': {'weapon': 'The Widsith', 'artifact_set': 'HotF', 'sands': 'atk_pct', 'goblet': 'atk_pct', 'circlet': 'cr', 'rolls': {'cr': 10, 'cd': 10}}})
    row = L.start_gear_table()['Tsaritsa']
    team = L.team_of((('Alyosha', 6, False), ('Odette', 2, False), ('Tsaritsa', 6, False), ('Yae', 1, False)))
    i = [m.name for m in team].index('Tsaritsa')
    g = L.start_gear('Tsaritsa', team)[i]
    pool = account_weapons('Tsaritsa', False, L.SC)
    assert g.weapon == next(w for w in row['weapons'] if w in pool)
    assert (g.artifact_set, g.sands, g.goblet, g.circlet) == (row['artifact_set'], row['sands'], row['goblet'], row['circlet'])
    bought = L.team_of((('Alyosha', 6, False), ('Odette', 2, False), ('Tsaritsa', 6, True), ('Yae', 1, False)))
    assert L.start_gear('Tsaritsa', bought)[i].weapon == signature_of('Tsaritsa')


def test_start_gear_reserves_a_bought_signature(monkeypatch):
    """Characters who buy their signature pick their weapon first, so a support earlier in name order can't take the only
    copy (2026-12-06: Odette took the only Beyond the Chrysalis before Vesna C1R1 was equipped)."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
    import carry_ladder as L
    import gdu.account
    from gdu.weapons import signature_of, weapons_for
    sig = signature_of('Vesna')
    monkeypatch.setattr(L, 'SC', replace(L.SC, account=True))
    monkeypatch.setattr(gdu.account, 'weapon_copies_available', lambda w: 1)
    monkeypatch.setattr(L, 'account_weapons', lambda n, s, sc: ([sig] if n in ('Odette', 'Vesna') else []) + weapons_for(n, False, True)[:3])
    monkeypatch.setattr(L, 'BUILDS', {'Odette': {'weapon': sig, 'artifact_set': 'HotF', 'sands': 'atk_pct', 'goblet': 'atk_pct', 'circlet': 'cr', 'rolls': {'cr': 10, 'cd': 10}}})
    team = L.team_of((('Odette', 2, False), ('Qiqi', 2, False), ('Vesna', 1, True), ('Yae', 1, False)))
    gear = dict(zip([m.name for m in team], L.start_gear('Vesna', team, ranked=False)))
    assert gear['Vesna'].weapon == sig
    assert gear['Odette'].weapon != sig


def test_screen_keeps_saved_gear_as_a_candidate(monkeypatch):
    """The carry's ranked gear is a second starting point, not a replacement for a saved build: the screen scores both
    and keeps the better (2026-12-06: ranked artifacts dropped a saved Silverdawn Tsaritsa build from 418.0k to 373.7k)."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
    import carry_ladder as L
    from gdu.optimizer import FightContext
    row = L.start_gear_table()['Tsaritsa']
    other = next(s for s in L.SETS_BY_ELEMENT[L.ELEMENT['Tsaritsa']] if s != row['artifact_set'])
    monkeypatch.setattr(L, 'BUILDS', {'Tsaritsa': {'weapon': row['weapons'][-1], 'artifact_set': other, 'sands': 'atk_pct', 'goblet': 'atk_pct', 'circlet': 'cd', 'rolls': {'cr': 10, 'cd': 10}}})
    team = L.team_of((('Alyosha', 6, False), ('Odette', 2, False), ('Tsaritsa', 6, False), ('Yae', 1, False)))
    i = [m.name for m in team].index('Tsaritsa')
    cands = L.start_candidates('Tsaritsa', team)
    assert len(cands) == 2
    assert cands[0][i].artifact_set == other
    assert cands[1][i].artifact_set == row['artifact_set']
    ctx = FightContext(team, L.PLANS['Tsaritsa'](team), L.SC)
    dps, gear = L.best_start('Tsaritsa', team, L.SC)
    assert dps == max(ctx.dps(g) for g in cands)
    assert gear in cands


def test_local_honor_timing_finds_second_basin_and_preserves_incumbent(monkeypatch):
    from gdu import optimizer

    plan = Plan(order=['Yae', 'Odette', 'Alyosha', 'Tsaritsa'], ca_beams=[], q_every={},
                tsaritsa_mode='honor', honor_pre=1, honor_tail=12)
    calls = []

    def score(p):
        near_peak = 100 - 5 * (abs(p.honor_pre - 4) + abs(p.honor_tail - 1))
        near_trap = 90 - abs(p.honor_pre - 1) - abs(p.honor_tail - 12)
        return max(near_peak, near_trap)

    def context(members, p, scenario, quality):
        def dps(gear):
            calls.append((p.honor_pre, p.honor_tail))
            return score(p)

        return SimpleNamespace(plan=p, dps=dps)

    def result(alloc, ctx, gear, stage):
        return SimpleNamespace(dps=score(ctx.plan), plan=ctx.plan, gear=gear, stage=stage)

    monkeypatch.setattr(optimizer, 'FightContext', context)
    monkeypatch.setattr(optimizer, '_result', result)
    seed = SimpleNamespace(dps=score(plan), plan=plan, gear=[], stage='B')
    best = optimizer.honor_descent(None, [], seed)
    assert (best.plan.honor_pre, best.plan.honor_tail) == (4, 1)
    assert len(calls) == len(set(calls)) < len(optimizer.HONOR_STEPS) ** 2

    off_grid = SimpleNamespace(dps=101, plan=replace(plan, honor_pre=6, honor_tail=8), gear=[], stage='B')
    assert optimizer.honor_descent(None, [], off_grid) is off_grid


def test_honor_rotation_trials_keep_full_grid_for_other_callers():
    from itertools import product

    from gdu.optimizer import HONOR_STEPS, rotation_trials

    members = [Member('Alyosha', 6), Member('Odette', 2), Member('Tsaritsa', 2), Member('Yae', 1)]
    plan = honor_plan(members)

    def timings(**kwargs):
        return {(p.honor_pre, p.honor_tail) for p in rotation_trials(members, plan, **kwargs)}

    assert timings() == set(product(HONOR_STEPS, repeat=2))
    assert timings(honor_grid=False) == {(plan.honor_pre, plan.honor_tail)}


@pytest.mark.parametrize('owns_jade', [False, True])
def test_account_warm_seed_keeps_legal_exact_build(tmp_path, monkeypatch, owns_jade):
    import best_team_by_gold as search

    team = (('Alyosha', 6, False), ('Odette', 2, False), ('Tsaritsa', 2, False), ('Yae', 1, False))
    parent = team[:2] + (('Tsaritsa', 1, False), team[-1])
    fixture_weapons = {
        'Alyosha': ['Favonius Lance'], 'Odette': ['Favonius Sword'],
        'Tsaritsa': ['Favonius Warbow'] + (['Jade Vista'] if owns_jade else []), 'Yae': ['The Widsith'],
    }
    monkeypatch.setattr(search, 'ROOT', tmp_path)
    monkeypatch.setattr(search, 'MODE', {'account': True})
    monkeypatch.setattr(search.L, 'SC', replace(search.L.SC, account=True))
    monkeypatch.setattr(search, 'account_weapons', lambda name, signature, scenario: fixture_weapons[name])
    monkeypatch.setattr(search.L, 'gold_of', lambda members: sum(c + 1 for n, c, _ in members if n == 'Tsaritsa'))

    def record(members, weapon, dps, tail):
        plan = replace(honor_plan(search.L.team_of(members)), honor_tail=tail)
        weapons = ['Favonius Lance', 'Favonius Sword', weapon, 'The Widsith']
        gear = [dict(weapon=w, artifact_set='DDS', sands='atk_pct', goblet='atk_pct', circlet='cd', rolls={})
                for w in weapons]
        # Saved records need not put their members in alphabetical order.
        return dict(members=members[::-1], gear=gear[::-1], plan=vars(plan), dps=dps)

    directory = tmp_path / 'results' / 'unified' / 'best_team_by_gold'
    directory.mkdir(parents=True)
    (directory / 'targets_test.json').write_text(json.dumps([
        record(team, 'Jade Vista', 300, 1), record(team, 'Favonius Warbow', 200, 2),
        record(parent, 'Favonius Warbow', 250, 3),
    ]), encoding='utf-8')
    monkeypatch.setattr(search, 'rescore', lambda job: 300 if job[3] and job[3][2]['weapon'] == 'Jade Vista' else 200)
    seeds = search.seeds('Tsaritsa', 3, SimpleNamespace(map=map))
    exact = [(p, g) for m, p, g in seeds if m == team]
    assert len(exact) == 1
    plan, gear = exact[0]
    assert gear[2]['weapon'] == ('Jade Vista' if owns_jade else 'Favonius Warbow')
    assert plan['honor_tail'] == (1 if owns_jade else 2)


def test_account_warm_seed_requires_enough_weapon_copies(monkeypatch):
    import best_team_by_gold as search
    from gdu import account

    team = (('Odette', 2, False), ('Vesna', 1, False))
    build = dict(weapon='Favonius Sword', artifact_set='DDS', sands='atk_pct', goblet='atk_pct', circlet='cd', rolls={})
    monkeypatch.setattr(search.L, 'SC', replace(search.L.SC, account=True))
    monkeypatch.setattr(search, 'account_weapons', lambda name, signature, scenario: ['Favonius Sword'])
    monkeypatch.setattr(account, 'weapon_copies_available', lambda weapon: 1)
    assert not search.account_gear_ok(team, [build, build])
    assert not search.account_gear_ok(team, [build])
    monkeypatch.setattr(account, 'weapon_copies_available', lambda weapon: 2)
    assert search.account_gear_ok(team, [build, build])
