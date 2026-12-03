"""Weapon passives, artifact sets, live energy, fight rules and regression checks."""
from __future__ import annotations

import numpy as np
import pytest

from gdo.artifacts import budget, roll_value, set_effects, starspark_mask, team_set_effects
from gdo.characters import Allocation
from gdo.data import artifacts
from gdo.energy import burst_summary, energy_sources
from gdo.evaluate import Gear, TeamEval, base_stats, optimize_rolls
from gdo.optimizer import FightContext, initial_gear, scenario_best, search_gear, stage_a, stage_b
from gdo.pipeline import _summary
from gdo.rotation import BASELINE, Member, Plan, Scenario, Simulator, default_plan, simulate
from gdo.scenarios import SCENARIOS
from gdo.weapons import weapon_effects

TEAM = [Member("Sandrone", 0, True), Member("Odette", 2), Member("Yae", 1), Member("Alyosha", 6)]
T_TEAM = [Member("Sandrone", 0), Member("Tsaritsa", 2), Member("Odette", 2), Member("Alyosha", 6)]


def profile(team, er=2.0, weapons=None):
    weapons = weapons or {}
    return {m.name: (er, weapons.get(m.name)) for m in team}


def gear_for(tl, weapons=None, sets=None):
    weapons = weapons or {}
    sets = sets or {}
    defaults = {"Sandrone": "Wolf's Gravestone", "Odette": "Aquila Favonia", "Yae": "The Widsith", "Alyosha": "Favonius Lance", "Tsaritsa": "Skyward Harp", "Danica": "Favonius Greatsword", "Mitya": "The Widsith"}
    return [Gear(weapons.get(n, defaults[n]), sets.get(n, "DDS")) for n in tl.names]


# ------------------------------------------------------------------ weapon passives
def test_teaspoon_stellar_bonus_stops_when_ca_ends():
    tl = simulate(TEAM)
    idx = tl.names.index("Sandrone")
    fx = weapon_effects(tl, idx, "Sandrone", "A Teaspoon of Transcendence")
    own = tl.arrays["owner"] == idx
    assert fx["stellar"][own].max() == pytest.approx(0.48)
    assert fx["stellar"][~own].max() == 0.0


def test_silverdawn_buff_only_affects_wielder():
    tl = simulate(T_TEAM)
    idx = tl.names.index("Tsaritsa")
    fx = weapon_effects(tl, idx, "Tsaritsa", "Silverdawn")
    own = tl.arrays["owner"] == idx
    assert fx["atk"][own].max() == pytest.approx(0.40)
    assert fx["atk"][~own].max() == 0.0
    assert fx["stellar_cd"][own].max() == pytest.approx(0.40)


def test_kagura_stacks_cap_at_three():
    tl = simulate(TEAM)
    idx = tl.names.index("Yae")
    fx = weapon_effects(tl, idx, "Yae", "Kagura's Verity")
    assert fx["sc_only_stellar"].max() == pytest.approx(0.36)


def test_blade_of_atonement_needs_self_trigger():
    tl = simulate(TEAM)
    idx = tl.names.index("Sandrone")
    triggers = tl.triggers.get("Sandrone", [])
    fx = weapon_effects(tl, idx, "Sandrone", "Blade of Atonement")
    own = tl.arrays["owner"] == idx
    if not triggers:
        assert fx["atk"][own].max() == 0.0
    else:
        assert fx["atk"][own].max() == pytest.approx(0.32)


def test_tidal_shadow_requires_healer():
    with_healer = simulate(TEAM)
    i = with_healer.names.index("Sandrone")
    assert weapon_effects(with_healer, i, "Sandrone", "Tidal Shadow")["atk"].max() == pytest.approx(0.48)
    no_healer = simulate([Member("Sandrone"), Member("Odette", 2), Member("Yae", 1), Member("Danica", 0)])
    j = no_healer.names.index("Sandrone")
    assert weapon_effects(no_healer, j, "Sandrone", "Tidal Shadow")["atk"].max() == 0.0


# ------------------------------------------------------------------ artifact sets and stats
def test_heart_of_the_furnace_does_not_stack():
    tl = simulate(TEAM)
    one = gear_for(tl, sets={"Odette": "HotF"})
    two = gear_for(tl, sets={"Odette": "HotF", "Yae": "HotF"})
    assert team_set_effects(tl, one)["stellar"].max() == pytest.approx(0.50)
    assert team_set_effects(tl, two)["stellar"].max() == pytest.approx(0.50)


def test_dds_applies_only_to_wearer():
    tl = simulate(TEAM)
    i = tl.names.index("Sandrone")
    fx = set_effects(tl, i, "Sandrone", "DDS")
    own = tl.arrays["owner"] == i
    assert fx["sc_only_stellar"][own].max() == pytest.approx(0.40)
    assert fx["sc_only_stellar"][~own].max() == 0.0


def test_starspark_only_for_cryo_wearer():
    tl = simulate(TEAM)
    yae = tl.names.index("Yae")
    assert set_effects(tl, yae, "Yae", "Starspark")["cr"].max() == 0.0
    san = tl.names.index("Sandrone")
    assert set_effects(tl, san, "Sandrone", "Starspark")["cr"].max() == pytest.approx(0.40)


def test_starspark_has_uptime():
    tl = simulate(TEAM)
    assert starspark_mask(tl, "Sandrone", artifacts()["sets"]["Starspark"]["piece4"]).any()


def test_stats_add_up():
    tl = simulate(TEAM)
    g = Gear("A Teaspoon of Transcendence", "DDS", rolls={"cd": 10})
    s = base_stats("Sandrone", g, tl)
    assert s["base"] == 342 + 674
    assert s["cd"] == pytest.approx(0.5 + 0.441 + 12 * roll_value("cd"))
    assert s["cr"] == pytest.approx(0.05 + 0.192 + 0.311 + 2 * roll_value("cr"))
    assert s["atk_pct"] == pytest.approx(0.28 + 0.18 + 0.466 * 2 + 2 * roll_value("atk_pct"))


def test_roll_budget_respected():
    tl = simulate(TEAM)
    ev = TeamEval(tl)
    gear = gear_for(tl)
    optimize_rolls(ev, gear)
    b = budget("high")
    for g in gear:
        assert sum(g.rolls.values()) <= b["liquid"]
        assert all(v <= b["max_per_type"] for v in g.rolls.values())


def test_weak_budget_gives_less_damage():
    tl = simulate(TEAM)
    high = TeamEval(tl, roll_budget="high")
    weak = TeamEval(tl, roll_budget="weak")
    assert weak.dps(optimize_rolls(weak, gear_for(tl))) < high.dps(optimize_rolls(high, gear_for(tl)))


# ------------------------------------------------------------------ Stygian fight rules
def test_no_burst_before_any_energy_exists():
    # Everyone starts at 0 energy, so nobody can Burst in the first moments of the fight.
    tl = simulate(T_TEAM, energy_profile=profile(T_TEAM, er=3.0))
    first = min(t for t, _ in tl.energy_requests)
    assert first > 5.0


def test_unlimited_mode_is_only_when_no_profile_is_given():
    assert Simulator(T_TEAM, default_plan(T_TEAM)).energy is None
    sim = Simulator(T_TEAM, default_plan(T_TEAM), BASELINE, profile(T_TEAM))
    assert all(v == 0.0 for v in sim.energy.values())


def test_energy_sources_are_all_from_the_team():
    # No enemy particles: every source must be a party member, a weapon or a constellation.
    tl = simulate(TEAM, energy_profile=profile(TEAM, er=1.5, weapons={"Alyosha": "Favonius Lance"}))
    allowed = {"Sandrone", "Odette", "Yae", "Alyosha", "Favonius (Alyosha)", "Alyosha C1", "electro_resonance"}
    assert {source for (_, source) in tl.energy_by_source} <= allowed


def test_more_er_never_means_fewer_bursts_for_a_character():
    low = burst_summary(simulate(TEAM, energy_profile=profile(TEAM, er=1.1)))["Alyosha"]["cast"]
    high = burst_summary(simulate(TEAM, energy_profile=profile(TEAM, er=3.0)))["Alyosha"]["cast"]
    assert high > low


def test_short_energy_while_on_cooldown_never_rewinds_time():
    # Regression: waiting for a cooldown and then lacking energy stepped back in time.
    # Short rotations with low ER, across every plan variant of this team, exercise that path.
    from gdo.optimizer import plan_refinements, plan_variants
    for plan in plan_variants(T_TEAM):
        for variant in [plan] + plan_refinements(T_TEAM, plan):
            for er in (1.0, 1.3, 1.6):
                assert len(simulate(T_TEAM, variant, BASELINE, profile(T_TEAM, er=er)).labels) > 0


def test_energy_is_capped_at_burst_cost():
    sim = Simulator(TEAM, default_plan(TEAM), BASELINE, profile(TEAM, er=9.0))
    tl = sim.run()
    assert all(v <= sim.cfg[n]["energy_cost"] + 1e-9 for n, v in sim.energy.items())
    assert tl.energy_wasted["Sandrone"] > 0


def test_er_does_not_scale_flat_energy():
    sim = Simulator(TEAM, default_plan(TEAM), BASELINE, profile(TEAM, er=2.0))
    sim.gain_energy("Alyosha", 15.0, "flat test", False)
    assert sim.energy["Alyosha"] == pytest.approx(15.0)
    sim.gain_energy("Alyosha", 3.0, "particle test", True)
    assert sim.energy["Alyosha"] == pytest.approx(21.0)


def test_damage_after_the_fight_window_does_not_count():
    tl = simulate(TEAM, energy_profile=profile(TEAM))
    ev = TeamEval(tl)
    damage = ev.damage(gear_for(tl))
    assert tl.arrays["t"].max() > 120.0 or tl.t_end >= 120.0
    assert damage[tl.arrays["t"] >= 120.0].sum() == 0.0
    assert ev.dps(gear_for(tl)) == pytest.approx(damage.sum() / 120.0)


def test_solo_alyosha_lacks_electro_until_first_burst():
    # Only his Press Skill applies Electro before his first Burst, so early beams can lose Stellar form.
    team = [Member("Sandrone", 0, True), Member("Tsaritsa", 2), Member("Odette", 2), Member("Alyosha", 6)]
    tl = simulate(team, energy_profile=profile(team, er=2.0, weapons={"Alyosha": "Favonius Lance"}))
    first_q = min(t for t, n in tl.energy_requests if n == "Alyosha")
    assert first_q > 15.0
    alyosha = tl.names.index("Alyosha")
    a = tl.arrays
    before = (a["owner"] == alyosha) & (a["t"] < first_q)
    assert before.sum() >= 1
    assert set(tl.labels[before]) == {"Alyosha: Press Skill"}


def test_yae_supplies_electro_without_any_burst():
    team = [Member("Sandrone"), Member("Tsaritsa", 2), Member("Odette", 2), Member("Yae", 1)]
    tl = simulate(team, energy_profile=profile(team, er=1.0))
    trigger = min(t for v in tl.triggers.values() for t in v)
    assert trigger < 5.0
    labels = tl.labels[tl.arrays["steady"] == 1]
    assert sum(l == "Sandrone: Condensed beam" for l in labels) > sum(l == "Sandrone: Condensed beam (no Radiance)" for l in labels)


def test_tsaritsa_without_burst_is_not_sealed():
    plan = default_plan(T_TEAM)
    plan.q_every["Tsaritsa"] = 0
    no_q = simulate(T_TEAM, plan, BASELINE, profile(T_TEAM, er=3.0))
    with_q = simulate(T_TEAM, default_plan(T_TEAM), BASELINE, profile(T_TEAM, er=3.0))
    assert no_q.avg_rotation < with_q.avg_rotation


def test_sandrone_never_bursts_when_plan_says_so():
    plan = default_plan(TEAM)
    plan.q_every["Sandrone"] = 0
    tl = simulate(TEAM, plan, BASELINE, profile(TEAM, er=3.0))
    assert burst_summary(tl)["Sandrone"]["cast"] == 0


def test_favonius_gives_energy_only_when_held():
    fav = simulate(TEAM, energy_profile=profile(TEAM, weapons={"Alyosha": "Favonius Lance"}))
    assert any("Favonius" in s for _, s in fav.energy_by_source)
    none = simulate(TEAM, energy_profile=profile(TEAM))
    assert not any("Favonius" in s for _, s in none.energy_by_source)


def test_frostbreath_gives_flat_energy_to_others_only():
    tl = simulate(TEAM, energy_profile=profile(TEAM, weapons={"Alyosha": "Frostbreath"}))
    recipients = {n for _, n, _, source in tl.flat_energy if source == "Frostbreath"}
    assert recipients
    assert "Alyosha" not in recipients


def test_context_rescores_when_er_changes():
    ctx = FightContext(TEAM, default_plan(TEAM), BASELINE, "high")
    gear = initial_gear(ctx)
    i = ctx.names.index("Alyosha")
    gear[i].rolls = {"er": 0}
    low = ctx.ev(gear)
    gear[i].rolls = {"er": 12}
    high = ctx.ev(gear)
    assert low is not high
    assert burst_summary(high.tl)["Alyosha"]["cast"] >= burst_summary(low.tl)["Alyosha"]["cast"]


# ------------------------------------------------------------------ regressions
def test_toast_interpretations_differ():
    team = [Member("Sandrone"), Member("Danica", 2), Member("Odette", 0), Member("Yae", 1)]
    trigger = simulate(team, scenario=Scenario(toast="on_trigger"))
    hit = simulate(team, scenario=Scenario(toast="on_stellar_hit"))
    assert trigger.arrays["toast"][trigger.arrays["kind"] == 1].max() == 0.0
    assert hit.arrays["toast"][hit.arrays["kind"] == 1].max() > 0.0


def test_mitya_replaces_prism_instant_buff():
    team = [Member("Sandrone"), Member("Tsaritsa"), Member("Mitya"), Member("Odette")]
    assert Simulator(team, default_plan(team)).pole.instant_on_prism is False
    assert Simulator(T_TEAM, default_plan(T_TEAM)).pole.instant_on_prism is True


def test_tsaritsa_seal_forces_minimum_rotation():
    # The Seal lasts 20 s from Burst, so she cannot return sooner.
    assert simulate(T_TEAM).avg_rotation >= 20.0


def test_beacon_generation_never_exceeds_published_rate():
    # Regression: hits dated in the future once spawned duplicate Beacon generators and inflated
    # Mitya's damage several times over. Beacons come one per 1.5 s, plus 3 from Burst and 1 at C1.
    for cons in (0, 1, 2):
        team = [Member("Sandrone"), Member("Tsaritsa", 2), Member("Odette"), Member("Mitya", cons)]
        tl = simulate(team)
        rotations = sum(1 for s in tl.cycle_starts if s < tl.fight)
        limit = tl.fight / 1.5 + 4 * rotations
        consumed = int(sum(l == "Mitya: Beacon consumption" for l in tl.labels[tl.arrays["steady"] == 1]))
        assert consumed <= limit, f"C{cons}: {consumed} consumed, limit {limit}"


def test_event_time_never_runs_backward():
    # The simulator asserts this on every hit. These teams exercise every kit.
    for team in ([Member("Sandrone", 6), Member("Danica", 6), Member("Mitya", 6), Member("Tsaritsa", 6)],
                 [Member("Sandrone", 4), Member("Odette", 6), Member("Yae", 1), Member("Alyosha", 6)]):
        assert len(simulate(team, energy_profile=profile(team)).labels) > 0


def test_seal_wait_keeps_a_character_on_field():
    tl = simulate(T_TEAM)
    segments = sorted(tl.on_field)
    for (_, end, _), (start, _, _) in zip(segments, segments[1:]):
        assert start == pytest.approx(end)


def test_search_never_lowers_dps():
    ctx = FightContext(T_TEAM, default_plan(T_TEAM), BASELINE, "high")
    gear = initial_gear(ctx)
    before = ctx.dps(gear)
    search_gear(ctx, gear, sweeps=1)
    assert ctx.dps(gear) >= before - 1e-6


@pytest.mark.slow
def test_stage_b_is_at_least_as_good_as_stage_a():
    alloc = Allocation((("Sandrone", 0, True), ("Tsaritsa", 2, False), ("Odette", 2, False), ("Alyosha", 6, False)))
    assert stage_b(alloc).dps >= stage_a(alloc).dps - 1e-6


def test_scenario_seed_keeps_the_plan_and_runs():
    alloc = Allocation((("Sandrone", 0, True), ("Tsaritsa", 2, False), ("Odette", 2, False), ("Alyosha", 6, False)))
    seed = _summary(stage_a(alloc), alloc)
    scenario, budget_name, _ = SCENARIOS["timing_slow"]
    result = scenario_best(alloc, scenario, budget_name, seed)
    assert result.dps > 0
    assert list(result.plan.order) == seed["order"]


def test_regression_reproducible():
    alloc = Allocation((("Sandrone", 2, True), ("Odette", 2, False), ("Yae", 1, False), ("Alyosha", 6, False)))
    assert stage_a(alloc).dps == pytest.approx(stage_a(alloc).dps)
