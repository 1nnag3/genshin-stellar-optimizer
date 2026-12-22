"""Unit tests for all Stygian Dire bosses (gdu.stygian) and Glacial Wolf (gdu.wolf)."""
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest

from gdu import stygian, wolf
from gdu.constants import ANEMO, CRYO, ELECTRO, HYDRO, STELLAR, SWIRL_REACTION, TALENT
from gdu.damage import res_multiplier
from gdu.optimizer import FightContext, initial_gear
from gdu.rotation import BASELINE, Member, default_plan
from gdu.stygian_74 import AncientTree, Chizhang, ancient_tree_outcome, chizhang_outcome


class _FakeEval:
    """Minimal synthetic TeamEval stub for deterministic boss state-machine tests."""

    def __init__(self, t, kind, element, base_dmg, *, in_field=None, reaction=None, conduct_triggers=()):
        n = len(t)
        self.base_dmg = np.asarray(base_dmg, dtype=float)
        self.scenario = BASELINE
        self.tl = SimpleNamespace(
            arrays={
                't': np.asarray(t, dtype=float),
                'kind': np.asarray(kind, dtype=float),
                'element': np.asarray(element, dtype=float),
                'in_field': np.ones(n, dtype=float) if in_field is None else np.asarray(in_field, dtype=float),
                'reaction': np.zeros(n, dtype=float) if reaction is None else np.asarray(reaction, dtype=float),
            },
            conduct_triggers=list(conduct_triggers),
        )

    def damage(self, gear):
        return self.base_dmg * res_multiplier(self.scenario.enemy_res)


def test_pioneer_breaks_shield_uses_raw_backlash_and_kills():
    # Shield = 1000 HP, backlash cap = 40% (400 HP). Two Cryo Stellar hits of 250 raw deal 2.5x to shield (625 each).
    t = [1.0, 2.0, 4.0, 5.0]
    kind = [STELLAR, STELLAR, STELLAR, STELLAR]
    elem = [CRYO, CRYO, CRYO, CRYO]
    # At 0.10 RES, res_multiplier = 0.9, so base_dmg = 250 / 0.9 gives d_sh = 250.
    base = [250.0 / 0.9, 250.0 / 0.9, 600.0 / 1.2, 600.0 / 1.2]
    ev = _FakeEval(t, kind, elem, base)
    boss = stygian.Pioneer(hp=1000.0, drones=0, backlash_cap=0.40)
    out = stygian.pioneer(ev, None, boss, limit=20.0)
    # After hits at t=1 and t=2: shield took 1250 -> broken; raw taken = 500, capped at 400 backlash -> 600 HP left.
    # Hit at t=4 (stunned, -40% RES -> mult 1.2) deals 600 -> kill at t=4.0!
    assert out['kill'] == pytest.approx(4.0)
    assert out['damage'] == pytest.approx(1000.0)


def test_pioneer_timeout_resets_shield_without_backlash():
    t = [1.0, 50.0]
    ev = _FakeEval(t, [TALENT, TALENT], [HYDRO, HYDRO], [100.0, 100.0])
    boss = stygian.Pioneer(hp=1000.0, charge_s=45.0, drones=0)
    out = stygian.pioneer(ev, None, boss, limit=120.0)
    assert out['kill'] is None
    assert out['damage'] == 0.0


def test_lion_ward_break_and_unbroken_cases():
    t = np.linspace(1.0, 100.0, 100)
    kind = np.full(100, STELLAR)
    elem = np.full(100, CRYO)
    base = np.full(100, 100_000.0)
    # Unbroken ward (no Radiance -> in_field = 0) deals 0 damage and never kills.
    ev_no_rad = _FakeEval(t, kind, elem, base, in_field=np.zeros(100))
    res_no_break = stygian.lion(ev_no_rad, None, limit=120.0)
    assert res_no_break == {'kill': None, 'damage': 0.0, 'ward_break': None}

    # With Radiance, 3 shockwaves at 10, 26, 42 break the 40U ward at 42.0 s.
    ev_rad = _FakeEval(t, kind, elem, base, in_field=np.ones(100))
    boss = stygian.Lion(hp=5_000_000.0)
    res_break = stygian.lion(ev_rad, None, boss, limit=120.0)
    assert res_break['ward_break'] == pytest.approx(42.0)
    assert res_break['kill'] is not None and res_break['kill'] >= 42.0
    assert res_break['damage'] >= boss.hp


def test_lion_fast_break_and_electro_ward_immunity():
    t = [2.0, 4.0, 6.0]
    ev = _FakeEval(t, [STELLAR, STELLAR, STELLAR], [ELECTRO, ELECTRO, ELECTRO], [1_000.0, 1_000.0, 1_000.0])
    boss = stygian.Lion(hp=5_000.0, fast_break=True)
    res = stygian.lion(ev, None, boss, limit=10.0)
    assert res['ward_break'] == pytest.approx(2.0)
    # Pre-break burst is 0 (no hits before t=2, and Electro is immune during ward), post-break hits at t=2,4,6 land.
    assert res['damage'] > 0


def test_domovoy_explosions_shred_res_and_respect_limit():
    t = [9.0, 25.0, 41.0, 130.0]
    ev = _FakeEval(t, [STELLAR, STELLAR, STELLAR, STELLAR], [CRYO, CRYO, CRYO, CRYO], [100.0, 100.0, 100.0, 1e9])
    boss = stygian.Domovoy(hp=5_000_000.0)
    res = stygian.domovoy(ev, None, boss, limit=120.0)
    assert res['explosions'] == 3
    assert res['kill'] is None
    assert res['damage'] < 3_500_000.0


def test_guardian_triggers_floor_shield_break_and_timeout_heal():
    # Shield break path: 20% damage drops boss to 80% floor, opens 15% HP shield, breaking deals 19% loss.
    t = [1.0, 2.0, 3.0, 4.0, 5.0]
    ev = _FakeEval(t, [TALENT] * 5, [CRYO] * 5, [300.0 / 0.9, 200.0 / 0.9, 500.0 / 1.2, 500.0 / 1.2, 500.0 / 1.2])
    boss = stygian.Guardian(hp=1000.0, max_shields=1)
    res = stygian.guardian(ev, None, boss, limit=30.0)
    assert res['kill'] is not None and res['kill'] <= 5.0

    # Timeout path: shield not broken in 20 s heals 10% HP.
    t_slow = [1.0, 2.0, 25.0]
    ev_slow = _FakeEval(t_slow, [TALENT] * 3, [CRYO] * 3, [300.0 / 0.9, 10.0 / 0.9, 10.0 / 0.9])
    res_slow = stygian.guardian(ev_slow, None, boss, limit=30.0)
    assert res_slow['kill'] is None
    assert res_slow['damage'] < 200.0


def test_shellspinner_rage_cycles_and_swirl_reading():
    # 32 Cryo Stellar-Conduct hits give 320 Rage -> spin_wait -> interrupted -> vuln cycle.
    t = [0.5 * i for i in range(1, 50)]
    kind = [STELLAR] * len(t)
    elem = [CRYO] * len(t)
    base = [100_000.0] * len(t)
    ev_sc = _FakeEval(t, kind, elem, base, reaction=np.zeros(len(t)))
    ev_sw = _FakeEval(t, kind, elem, base, reaction=np.ones(len(t)))
    boss = stygian.Shellspinner(hp=50_000_000.0, rage_reading='superconduct')
    r_sc = stygian.shellspinner(ev_sc, None, boss, limit=30.0)
    r_sw = stygian.shellspinner(ev_sw, None, boss, limit=30.0)
    assert r_sc['cycles'] >= 1
    assert r_sw['cycles'] == 0
    assert r_sc['damage'] > r_sw['damage']


def test_chizhang_tracks_two_hp_bars_and_revives_after_12_seconds():
    boss = Chizhang(hp_each=100., charge_res=0.)
    elements = ['hydro', 'hydro']

    def damage(res):
        return np.full(2, 120. * res_multiplier(res['other']))

    cleaving = chizhang_outcome([1., 2.], elements, damage, cleave=[1., 0.], boss=boss)
    assert cleaving['kill'] == 1.
    assert cleaving['damage'] == boss.hp

    timely = chizhang_outcome([1., 12.9], elements, damage, boss=boss)
    assert timely['kill'] == 12.9
    assert timely['revivals'] == 0

    late = chizhang_outcome([1., 13.], elements, damage, boss=boss, limit=14.)
    assert late['kill'] is None
    assert late['revivals'] == 1
    assert late['remaining_hp'] == pytest.approx((20., 0.))


def test_chizhang_only_matching_shield_counters_and_resets_on_next_charge():
    boss = Chizhang(hp_each=1000.)

    def damage(res):
        return np.full(2, 100. * res_multiplier(res['other']))

    out = chizhang_outcome([11., 27.], ['hydro', 'hydro'], damage, cleave=[1., 1.],
                           shield_windows=[(0., 15., 'electro'), (9., 15., 'cryo')], boss=boss, limit=28.)
    charged_hit = 100. * res_multiplier(.90)
    assert out['counters'] == (0, 1)
    assert out['remaining_hp'] == pytest.approx((1000. - 2 * charged_hit, 1000. - 50. - 90. - charged_hit))


def test_ancient_tree_threshold_root_and_vulnerability_duration():
    boss = AncientTree(hp=1000., ward_u=10.)
    raw = np.array([500., 0., 250., 0., 100., 100.])

    def damage(res):
        return raw * res_multiplier(res['other'])

    out = ancient_tree_outcome([1., 2., 3., 4., 5., 16.], damage, [6., 4., 0., 4., 0., 0.], boss=boss)
    assert out['initial_break'] == 2.
    assert out['root_at'] == 3.
    assert out['root_break'] == 4.
    assert out['damage'] == pytest.approx(225. + 120. + 90.)


def test_ancient_tree_timed_root_regenerates_if_player_stays_away():
    boss = AncientTree(hp=1000., ward_u=10.)

    def damage(res):
        return np.full(3, 100. * res_multiplier(res['geo']))

    times = [1., 35., 36.]
    units = [10., 4., 0.]
    near = ancient_tree_outcome(times, damage, units, boss=boss)
    far = ancient_tree_outcome(times, damage, units, boss=boss, near=False)
    assert near['root_at'] == far['root_at'] == 31.
    assert near['root_break'] == 35.
    assert near['damage'] == pytest.approx(110.)
    assert far['root_break'] is None
    assert far['damage'] == 0.


def test_stygian_kill_times_runs_all_registered_bosses():
    members = sorted([Member('Odette', 2), Member('Sandrone', 0), Member('Tsaritsa', 2), Member('Yae', 1)], key=lambda m: m.name)
    ctx = FightContext(members, default_plan(members), BASELINE)
    gear = initial_gear(ctx)
    ev = ctx.ev(gear)
    current = stygian.kill_times(ev, gear, limit=120.0)
    assert set(current) == set(stygian.CURRENT_BOSSES)
    out = stygian.kill_times(ev, gear, limit=120.0, older=True)
    assert set(out) == set(stygian.BOSSES)
    for name, row in out.items():
        assert 0.0 <= row['hp_share'] <= 1.0, name


def test_wolf_res_tables_break_time_and_evaluate():
    normal, broken = wolf.res_tables()
    assert normal['anemo'] == pytest.approx(0.50)
    assert broken['anemo'] == pytest.approx(-0.20)
    assert broken['other'] == pytest.approx(-0.60)

    # Cryo and Hydro swirls do NOT damage the shield; with 1U per Swirl, Pyro deals 2U and Electro 1U.
    unit = wolf.Wolf(swirl_u=1.0, shield_start_s=0.0)
    swirls = [(1.0, 'cryo'), (2.0, 'hydro')] * 30
    assert wolf.break_time(swirls, unit) is None
    swirls_pyro = [(float(i), 'pyro') for i in range(1, 13)]
    assert wolf.break_time(swirls_pyro, unit) == pytest.approx(12.0)
    swirls_elec = [(float(i), 'electro') for i in range(1, 25)]
    assert wolf.break_time(swirls_elec, unit) == pytest.approx(24.0)

    # No-break evaluation yields zero damage and kill=None.
    t = np.array([5.0, 15.0, 20.0])
    d_n = np.array([1_000.0, 1_000.0, 1_000.0])
    d_b = np.array([2_000.0, 2_000.0, 2_000.0])
    pa = np.array([True, False, True])
    no_br = wolf.evaluate(t, d_n, d_b, pa, [(1.0, 'cryo')], b=wolf.Wolf(hp=5_000.0))
    assert no_br['kill'] is None and no_br['share'] == 0.0 and no_br['converted'] == 0.0

    # Break at t=12 converts 60% of Pyro/Anemo pre-break damage (capped at 40% HP), then uses broken RES for 12 s.
    res = wolf.evaluate(t, d_n, d_b, pa, swirls_pyro, b=wolf.Wolf(hp=4_000.0, swirl_u=1.0, shield_start_s=0.0))
    assert res['break_s'] == pytest.approx(12.0)
    assert res['converted'] == pytest.approx(600.0)
    assert res['kill'] == pytest.approx(20.0)
    assert res['share'] == pytest.approx(1.0)


def test_wolf_defaults_follow_the_stygian_moe_guide():
    """12 s weak window, the shield goes up at 5 s, and nine Electro Swirls (or five Pyro) break it."""
    b = wolf.Wolf()
    assert b.break_res_s == pytest.approx(12.0)
    assert b.shield_start_s == pytest.approx(5.0)
    nine = [(6.0 + i, 'electro') for i in range(9)]
    assert wolf.break_time(nine) == pytest.approx(14.0)
    assert wolf.break_time(nine[:8]) is None
    # A Swirl before the shield goes up does not count.
    early = [(1.7, 'electro')] + nine[:8]
    assert wolf.break_time(early) is None
    pyro = [(10.0 + i, 'pyro') for i in range(5)]
    assert wolf.break_time(pyro) == pytest.approx(14.0)
    assert wolf.break_time(pyro[:4]) is None
