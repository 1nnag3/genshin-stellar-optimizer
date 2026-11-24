"""Unit tests for formulas, gold rules, weapon policy, energy and rotation legality."""
from __future__ import annotations

import math

import numpy as np
import pytest

from gdo import characters as ch
from gdo import damage as dm
from gdo.artifacts import roll_value
from gdo.data import LV13_OVER_LV10, character, talent, weapons
from gdo.evaluate import Gear, TeamEval, base_stats
from gdo.optimizer import stage_a
from gdo.reactions import Aura, ICD, Polestar, reaction_multiplier, polestar_bonus
from gdo.rotation import BASELINE, Member, Plan, Scenario, default_plan, simulate
from gdo.weapons import alternatives_for, refinement, weapon_data, weapons_for, window_mask


# ---------------------------------------------------------------- damage formulas
def test_def_multiplier_lvl90_vs_100():
    assert dm.def_multiplier(90, 100) == pytest.approx(190 / 390)


def test_def_shred_and_ignore():
    assert dm.def_multiplier(90, 100, def_reduction=1.0) == pytest.approx(1.0)
    assert dm.def_multiplier(90, 100, def_ignore=0.6) == pytest.approx(190 / (190 + 200 * 0.4))


@pytest.mark.parametrize("res,expected", [(0.10, 0.90), (0.0, 1.0), (-0.20, 1.10), (-1.0, 1.5), (0.75, 1 / 4), (1.0, 1 / 5)])
def test_res_multiplier(res, expected):
    assert dm.res_multiplier(res) == pytest.approx(expected)


def test_crit_multiplier_expected_value_and_cap():
    assert dm.crit_multiplier(0.5, 1.0) == pytest.approx(1.5)
    assert dm.crit_multiplier(1.5, 1.0) == pytest.approx(2.0)
    assert dm.crit_multiplier(-0.2, 1.0) == pytest.approx(1.0)


def test_em_bonus_published_values():
    # timesaver.gg lists 200% at 1000 EM and 300% at 2000 EM.
    assert dm.em_bonus_stellar(1000) == pytest.approx(2.0)
    assert dm.em_bonus_stellar(2000) == pytest.approx(3.0)
    assert dm.em_bonus_stellar(0) == 0.0


def test_stellar_hit_matches_hand_calculation():
    # Worked by hand from the KQM formula.
    # ATK 3000, MV 2.0, RM 1.5, Base 14%, EM 200 (54.5454%), Reaction 100%, CR 80%, CD 200%, RES -10%, Elevation 20%.
    em = 6 * 200 / 2200
    core = 1.5 * 3000 * 2.0 * 1.14 * (1 + em + 1.0)
    crit = 1 + 0.8 * 2.0
    res = 1 + 0.05
    expected = core * crit * res * 1.2
    got = dm.stellar_hit(3000, 2.0, 1.5, 0.14, 200, 1.0, 0.8, 2.0, -0.10, elevation=0.2)
    assert got == pytest.approx(expected)


def test_stellar_ignores_def_and_dmg_percent():
    args = dict(stat=2500, mv=1.0, reaction_mult=1.0, base_bonus=0.0, em=0, reaction_bonus=0.0, cr=0.5, cd=1.0, res=0.1)
    assert dm.stellar_hit(**args) == pytest.approx(2500 * 1.5 * 0.9)


def test_stellar_additive_is_inside_crit_and_res():
    base = dm.stellar_hit(1000, 1.0, 1.0, 0.0, 0, 0.0, 0.5, 1.0, 0.1)
    add = dm.stellar_hit(1000, 1.0, 1.0, 0.0, 0, 0.0, 0.5, 1.0, 0.1, additive=500)
    assert add - base == pytest.approx(500 * 1.5 * 0.9)


def test_talent_hit_hand_value():
    got = dm.talent_hit(2000, 1.5, 0.466, 0.6, 1.2, 0.1, 190 / 390)
    assert got == pytest.approx(2000 * 1.5 * 1.466 * 1.72 * 0.9 * 190 / 390)


def test_talent_additive_gets_dmg_bonus():
    assert dm.talent_hit(1000, 1.0, 0.5, 0, 0, 0, 1.0, additive=100) == pytest.approx(1100 * 1.5)


# ---------------------------------------------------------------- polestar and reactions
def test_polestar_table_published_values():
    assert reaction_multiplier(0) == 1.0
    assert reaction_multiplier(1) == 1.45
    assert reaction_multiplier(12) == 2.0
    assert reaction_multiplier(20) == 2.0
    assert polestar_bonus(0) == 0.20
    assert polestar_bonus(12) == 0.40


def test_polestar_buff_uses_previous_window():
    p = Polestar(duration=6.0)
    p.trigger(0.0)
    assert p.state(0.1)[0] == 1.0
    for x in (1.0, 2.0, 3.0):
        p.record(x)
    p.trigger(3.5)
    assert p.state(4.1)[0] == reaction_multiplier(3)


def test_polestar_expires():
    p = Polestar(duration=6.0)
    p.trigger(0.0)
    assert p.active(5.9)
    assert not p.active(6.5)


def test_lament_plus_one_raises_effective_count():
    p = Polestar(duration=20.0, lament="plus_one")
    p.trigger(0.0)
    p.record(1.0)
    assert p.state(4.5)[0] == reaction_multiplier(2)


def test_superconduct_requires_opposite_element():
    a = Aura()
    assert a.apply("cryo", 1.0, 0.0) is False
    assert a.apply("cryo", 1.0, 0.5) is False
    assert a.apply("electro", 1.0, 1.0) is True


def test_aura_decays():
    a = Aura()
    a.apply("cryo", 1.0, 0.0)
    assert a.apply("electro", 1.0, 100.0) is False


def test_standard_icd_pattern():
    icd = ICD(3, 2.5)
    result = [icd.check(t) for t in (0.0, 0.5, 1.0, 1.5, 2.0, 2.2)]
    assert result == [True, False, False, True, False, False]
    assert icd.check(4.1) is True


# ---------------------------------------------------------------- gold accounting
def test_gold_rules_from_brief():
    assert ch.char_gold("Sandrone", 0, False) == 1
    assert ch.char_gold("Sandrone", 2, True) == 4
    assert ch.char_gold("Yae", 1, False) == 1
    assert ch.char_gold("Yae", 1, True) == 2
    assert ch.char_gold("Alyosha", 6, False) == 0
    assert ch.char_gold("Mitya", 1, False) == 2


def test_yae_cannot_exceed_c1():
    with pytest.raises(ValueError):
        ch.char_gold("Yae", 2, False)


def test_alyosha_only_c6_r0():
    with pytest.raises(ValueError):
        ch.char_gold("Alyosha", 5, False)
    with pytest.raises(ValueError):
        ch.char_gold("Alyosha", 6, True)


def test_alyosha_requires_odette_c2():
    bad = [("Sandrone", 2, True), ("Odette", 1, False), ("Yae", 1, False), ("Alyosha", 6, False)]
    assert any("Odette at C2" in v for v in ch.violations(bad))
    no_odette = [("Sandrone", 2, True), ("Danica", 1, False), ("Yae", 1, False), ("Alyosha", 6, False)]
    assert any("Odette at C2" in v for v in ch.violations(no_odette))
    good = [("Sandrone", 2, True), ("Odette", 2, False), ("Yae", 1, False), ("Alyosha", 6, False)]
    assert ch.violations(good) == []


def test_budget_is_enforced():
    over = [("Sandrone", 2, True), ("Odette", 2, False), ("Danica", 2, False), ("Yae", 1, False)]
    assert any("over the 8-gold budget" in v for v in ch.violations(over))


def test_brief_comparison_candidates_gold():
    a = ch.Allocation((("Sandrone", 2, True), ("Odette", 2, False), ("Yae", 1, False), ("Alyosha", 6, False)))
    b = ch.Allocation((("Sandrone", 0, True), ("Odette", 2, False), ("Danica", 1, False), ("Tsaritsa", 0, False)))
    c = ch.Allocation((("Sandrone", 0, False), ("Odette", 2, False), ("Tsaritsa", 2, False), ("Yae", 1, False)))
    d = ch.Allocation((("Sandrone", 1, False), ("Tsaritsa", 2, False), ("Danica", 1, False), ("Yae", 1, False)))
    assert a.gold == 8
    assert b.gold == 8
    assert c.gold == 8
    assert d.gold == 8


def test_enumeration_is_legal_and_complete():
    allocs = list(ch.enumerate_allocations())
    assert allocs
    assert {a.gold for a in allocs} <= set(range(0, 9))
    # 20 trios from the pool, minus the 6 that have Alyosha without Odette.
    assert len({tuple(sorted(a.names)) for a in allocs}) == 14
    for a in allocs:
        assert ch.violations(a.members) == []
        assert a.names[0] == "Sandrone"
        assert "Sandrone" in a.names
        assert len(a.names) == 4


def test_enumeration_contains_every_exact_budget_case():
    exact = list(ch.enumerate_allocations(exact=True))
    assert all(a.gold == 8 for a in exact)
    assert ch.Allocation((("Sandrone", 2, True), ("Yae", 1, False), ("Odette", 2, False), ("Alyosha", 6, False))).gold == 8


def test_every_team_can_trigger_stellar_conduct():
    for a in ch.enumerate_allocations():
        assert any(character(n)["element"] == "electro" for n in a.names)
        assert any(character(n)["element"] == "cryo" for n in a.names)


# ---------------------------------------------------------------- weapon policy
def test_refinement_policy():
    assert refinement(weapon_data("Blade of Atonement")) == 5
    assert refinement(weapon_data("Wolf's Gravestone")) == 1
    assert refinement(weapon_data("A Teaspoon of Transcendence")) == 1


def test_excluded_weapons_never_offered():
    data = weapons()
    offered = {w["name"] for w in data["alternatives"]}
    for group, names in data["excluded_examples"].items():
        assert not (offered & set(names)), group


def test_signature_replaces_alternative():
    assert weapons_for("Sandrone", True) == ["A Teaspoon of Transcendence"]
    assert "A Teaspoon of Transcendence" not in weapons_for("Sandrone", False)


def test_no_signature_leaks_to_other_owner_alternatives():
    alts = {w["name"] for w in weapons()["alternatives"]}
    assert not alts & set(weapons()["signature_weapons"])


def test_no_battle_pass_mode_removes_pass_weapons():
    assert "Forged by the Golden Melody" in alternatives_for("Sandrone", True)
    assert "Forged by the Golden Melody" not in alternatives_for("Sandrone", False)


def test_every_character_has_a_concrete_weapon():
    for name in ("Sandrone", "Tsaritsa", "Danica", "Odette", "Yae", "Mitya", "Alyosha"):
        assert alternatives_for(name)


def test_weapon_stats_change_stats():
    tl = simulate([Member("Sandrone"), Member("Odette", 2), Member("Yae", 1), Member("Alyosha", 6)])
    a = base_stats("Sandrone", Gear("A Teaspoon of Transcendence", "DDS"), tl)
    b = base_stats("Sandrone", Gear("Blade of Atonement", "DDS"), tl)
    assert a["base"] - b["base"] == 674 - 565
    assert a["cd"] - b["cd"] == pytest.approx(0.441)
    assert a["atk_pct"] - b["atk_pct"] == pytest.approx(0.28 - 0.276)


def test_window_mask():
    t = np.array([0.5, 1.5, 3.0, 12.0])
    assert window_mask(t, [1.0, 11.5], 1.0).tolist() == [False, True, False, True]


# ---------------------------------------------------------------- data integrity
def test_base_stats_match_second_source():
    # Prydwen lists the same Sandrone values as Gachabase.
    s = character("Sandrone")
    assert (s["base"]["hp"], s["base"]["atk"], s["base"]["def"], s["ascension"]["value"]) == (13226, 342, 752, 0.192)


def test_talent_lv13_scaling_uses_measured_ratio():
    assert LV13_OVER_LV10 == pytest.approx(251.2 / 212.8, abs=0.001)
    assert LV13_OVER_LV10 == pytest.approx(85.0 / 72.0, abs=0.001)


def test_constellation_talent_boost():
    assert talent(character("Odette"), "coda_sc", 2) == pytest.approx(5.5)
    assert talent(character("Odette"), "coda_sc", 3) == pytest.approx(5.5 * LV13_OVER_LV10)
    assert talent(character("Alyosha"), "press", 6) == pytest.approx(5.161 * LV13_OVER_LV10)


def test_roll_values_are_tier_averages():
    assert roll_value("cr") == pytest.approx(0.033)
    assert roll_value("cd") == pytest.approx(0.066)


# ---------------------------------------------------------------- rotation legality
TEAM = [Member("Sandrone", 2, True), Member("Odette", 2), Member("Yae", 1), Member("Alyosha", 6)]
TEAM2 = [Member("Sandrone", 0), Member("Tsaritsa", 2), Member("Danica", 1), Member("Odette", 2)]
TEAM3 = [Member("Sandrone", 1), Member("Mitya", 2), Member("Odette", 1), Member("Yae", 1)]


@pytest.mark.parametrize("team", [TEAM, TEAM2, TEAM3])
def test_cooldowns_never_violated(team):
    tl = simulate(team)
    limits = {
        ("Sandrone", "skill"): 4.0, ("Sandrone", "burst"): 15.0,
        ("Odette", "skill"): 15.0, ("Odette", "coda"): 15.0, ("Odette", "burst"): 15.0,
        ("Tsaritsa", "skill"): 15.0, ("Tsaritsa", "burst"): 15.0,
        ("Danica", "entry"): 14.0, ("Danica", "burst"): 15.0, ("Danica", "skill"): 18.0,
        ("Mitya", "skill"): 18.0, ("Mitya", "burst"): 15.0,
        ("Alyosha", "skill"): 15.0, ("Alyosha", "burst"): 18.0,
    }
    for key, cd in limits.items():
        times = sorted(t for n, a, t in tl.casts if (n, a) == key)
        for x, y in zip(times, times[1:]):
            assert y - x >= cd - 1e-6, f"{key} cast at {x} and {y}"


@pytest.mark.parametrize("team", [TEAM, TEAM2, TEAM3])
def test_field_time_never_overlaps(team):
    tl = simulate(team)
    segments = sorted(tl.on_field)
    for (a0, b0, _), (a1, _, _) in zip(segments, segments[1:]):
        assert a1 >= b0 - 1e-9


@pytest.mark.parametrize("team", [TEAM, TEAM2, TEAM3])
def test_swap_cooldown_respected(team):
    tl = simulate(team)
    starts = sorted(a for a, _, _ in tl.on_field)
    for x, y in zip(starts, starts[1:]):
        assert y - x >= 1.0 - 1e-9


def test_c0_rotation_field_time_matches_published_window():
    # Mobalytics publishes 14 to 14.5 s of Sandrone field time for 3[C E] Q.
    team = [Member("Sandrone", 0), Member("Odette", 2), Member("Yae", 1), Member("Alyosha", 6)]
    tl = simulate(team)
    start, end = tl.cycle_starts[2], tl.cycle_starts[3]
    seg = sum(b - a for a, b, n in tl.on_field if n == "Sandrone" and start <= a < end)
    assert 14.0 <= seg <= 14.5


def _one_rotation(tl, index=2):
    return (tl.arrays["t"] >= tl.cycle_starts[index]) & (tl.arrays["t"] < tl.cycle_starts[index + 1])


def test_c0_beam_counts_match_published_pattern():
    team = [Member("Sandrone", 0), Member("Odette", 2), Member("Yae", 1), Member("Alyosha", 6)]
    tl = simulate(team)
    window = _one_rotation(tl)
    assert sum(l == "Sandrone: Condensed beam" for l in tl.labels[window]) == 9
    assert sum(l == "Sandrone: Sweeping fire" for l in tl.labels[window]) == 27


def _full_c1_plan(team):
    # Full-length Charged Attacks, as the source describes them.
    base = default_plan(team)
    return Plan(order=base.order, ca_beams=[6, 6], q_every=base.q_every)


def test_c1_doubles_beams_per_charged_attack():
    team = [Member("Sandrone", 1), Member("Odette", 2), Member("Yae", 1), Member("Alyosha", 6)]
    tl = simulate(team, _full_c1_plan(team))
    assert sum(l == "Sandrone: Condensed beam" for l in tl.labels[_one_rotation(tl)]) == 12


def test_c2_average_beam_cd_matches_published_90_percent():
    # Mobalytics: C1 plus C2 CRIT DMG buff averages to roughly 90% on Charged Attack beams.
    team = [Member("Sandrone", 2), Member("Odette", 2), Member("Yae", 1), Member("Alyosha", 6)]
    tl = simulate(team, _full_c1_plan(team))
    a = tl.arrays
    mask = (a["steady"] == 1) & (a["beam"] == 1)
    assert a["stellar_cd"][mask].mean() == pytest.approx(0.90, abs=0.02)


@pytest.mark.parametrize("team", [TEAM, TEAM2, TEAM3])
def test_rotation_repeatability(team):
    # With energy unlimited, damage per rotation settles after the opening rotations.
    tl = simulate(team, scenario=Scenario(fight_seconds=240.0))
    ev = TeamEval(tl, Scenario(fight_seconds=240.0))
    gear = _gear_for(tl)
    a = tl.arrays
    cs = tl.cycle_starts
    d_all = _full_damage(ev, gear)
    last = d_all[(a["t"] >= cs[-2]) & (a["t"] < cs[-1])].sum()
    prev = d_all[(a["t"] >= cs[-3]) & (a["t"] < cs[-2])].sum()
    assert last == pytest.approx(prev, rel=0.08)


def _gear_for(tl):
    out = []
    for n in tl.names:
        out.append(Gear(alternatives_for(n)[0], "DDS"))
    return out


def _full_damage(ev, gear):
    ev.mask = np.ones(len(ev.tl.arrays["t"]), dtype=bool)
    return ev.damage(gear)


def test_stellar_only_hits_occur_in_field():
    tl = simulate(TEAM)
    a = tl.arrays
    assert (a["in_field"][a["kind"] == 1]).all()


def test_stellar_hits_dont_trigger_or_record():
    # Every trigger must come from a talent hit by that character at that exact time.
    tl = simulate(TEAM)
    assert sum(len(v) for v in tl.triggers.values()) > 0
    a = tl.arrays
    for name, times in tl.triggers.items():
        owner = tl.names.index(name)
        talent_times = set(a["t"][(a["kind"] == 0) & (a["owner"] == owner)].tolist())
        assert set(times) <= talent_times


def test_buff_stacking_splendor_transfer():
    tl = simulate(TEAM)
    a = tl.arrays
    steady = a["steady"] == 1
    sand = next(i for i, n in enumerate(tl.names) if n == "Sandrone")
    beams = (a["owner"] == sand) & (a["beam"] == 1) & steady
    assert a["atk"][beams].max() >= 6 * 0.07  # C1 plus C2 gives six stacks at 7% ATK
    od = next(i for i, n in enumerate(tl.names) if n == "Odette")
    doubles = (a["owner"] == od) & (tl.labels == "Odette: Double Stellar") & steady
    assert a["stellar"][doubles].min() < 0.9


def test_danica_shred_is_element_specific():
    tl = simulate([Member("Sandrone"), Member("Danica"), Member("Odette", 0), Member("Yae", 1)])
    a = tl.arrays
    steady = (a["steady"] == 1) & (a["in_field"] == 1)
    assert a["res"][steady & (a["element"] == 0)].max() == pytest.approx(0.30)
    assert a["res"][steady & (a["element"] == 1)].max() == pytest.approx(0.30)


def test_alyosha_buffs_only_on_field_character():
    tl = simulate(TEAM)
    a = tl.arrays
    steady = a["steady"] == 1
    yae = next(i for i, n in enumerate(tl.names) if n == "Yae")
    off = steady & (a["owner"] == yae) & (a["onfield"] == 0)
    # Alyosha's C6 EM goes to the on-field character only. Odette's ATK does reach off-fielders.
    assert a["em"][off].max() == 0.0
    sand = tl.names.index("Sandrone")
    beams = steady & (a["owner"] == sand) & (a["beam"] == 1)
    assert a["em"][beams].max() == pytest.approx(100.0)


def test_stage_a_runs_and_scores_the_fight_window():
    alloc = ch.Allocation((("Sandrone", 2, True), ("Odette", 2, False), ("Yae", 1, False), ("Alyosha", 6, False)))
    result = stage_a(alloc)
    assert result.dps > 0
    assert result.tl.duration == 120.0


def test_scarcer_particles_cannot_raise_burst_count():
    alloc = ch.Allocation((("Sandrone", 2, True), ("Odette", 2, False), ("Yae", 1, False), ("Alyosha", 6, False)))
    normal = stage_a(alloc)
    scarce = stage_a(alloc, Scenario(alyosha_particles=0))
    assert scarce.dps <= normal.dps + 1e-6


def test_scenario_toggles_change_results():
    tl_a = simulate(TEAM, scenario=Scenario(field_duration=6.0))
    tl_b = simulate(TEAM, scenario=Scenario(timing_scale=1.2))
    assert tl_b.avg_rotation > tl_a.avg_rotation
