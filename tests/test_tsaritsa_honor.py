"""On-field Tsaritsa in Blessing of Honor. Expected values are worked out by hand from the beta talent text."""
from dataclasses import replace

import numpy as np
import pytest

from gdu.constants import STELLAR, TALENT
from gdu.damage import def_multiplier, stellar_hit, talent_hit
from gdu.data import frame
from gdu.evaluate import Gear, TeamEval
from gdu.optimizer import FightContext, normalize_gear, plan_from_key, plan_key
from gdu.rotation import BASELINE, Member, Plan, Simulator, honor_plan, simulate

NO_REACTION = [Member("Diona", 6), Member("Odette", 2), Member("Qiqi", 2), Member("Tsaritsa", 0)]
STEPS = frame("tsaritsa", "honor_na_s")
DOOM = sum(frame("tsaritsa", "doom_s"))
HOLD = frame("tsaritsa", "hold_s")
EVERNIGHT = frame("tsaritsa", "evernight_s")


def plan(members=NO_REACTION, pre=0, tail=0, burst=1):
    q = {m.name: 0 for m in members}
    q["Tsaritsa"] = burst
    return Plan(order=["Tsaritsa"], ca_beams=[], q_every=q, tsaritsa_mode="honor", honor_pre=pre, honor_tail=tail)


def rows(tl, text):
    return [i for i, label in enumerate(tl.labels) if text in label]


def first_turn(tl):
    return next(x for x in tl.on_field if x[2] == "Tsaritsa")


class Radiant(Simulator):
    """Holds Radiance on, so one test can check the Radiance branch without a reaction team."""

    def radiance(self, t):
        return True


def test_string_without_radiance_is_all_cryo():
    tl = simulate(NO_REACTION, plan(tail=5, burst=0))
    for key, count, mv in ((1, 1, 1.129), (2, 2, .591), (3, 1, 1.435), (4, 3, .53), (5, 3, .638)):
        found = rows(tl, f"Tsaritsa: Honor N{key}")
        first = found[:count]
        assert all(tl.arrays["kind"][i] == TALENT and tl.arrays["mv_atk"][i] == pytest.approx(mv) for i in first)
    assert not rows(tl, "Stellar")


def test_string_in_radiance_replaces_only_the_last_instance():
    tl = Radiant(NO_REACTION, plan(tail=5, burst=0)).run()
    expected = {1: (0, .7801), 2: (1, .8174), 3: (0, .9922), 4: (2, 1.134), 5: (2, 1.3837)}   # V4 beta (2026-11-23)
    start = first_turn(tl)[0]
    for key, (ordinary, stellar) in expected.items():
        window = sum(STEPS[:key - 1]) + start + HOLD
        talent = [i for i in rows(tl, f"Honor N{key}") if "Stellar" not in tl.labels[i] and window - 1e-6 <= tl.arrays["t"][i] < window + .2]
        star = [i for i in rows(tl, f"Honor N{key} Stellar") if window - 1e-6 <= tl.arrays["t"][i] < window + .2]
        assert len(talent) == ordinary and len(star) == 1
        assert tl.arrays["kind"][star[0]] == STELLAR and tl.arrays["mv_atk"][star[0]] == pytest.approx(stellar)


def test_add_reading_keeps_every_cryo_instance():
    sc = replace(BASELINE, honor_na_stellar="add")
    tl = Radiant(NO_REACTION, plan(tail=1, burst=0), sc).run()
    start = first_turn(tl)[0]
    near = [i for i in rows(tl, "Honor N1") if tl.arrays["t"][i] < start + HOLD + .2]
    assert sorted(round(tl.arrays["mv_atk"][i], 3) for i in near) == [.78, 1.129]


def test_turn_length_without_seal_reduction():
    sc = replace(BASELINE, honor_seal_per_na=0.)
    tl = simulate(NO_REACTION, plan(), sc)
    start, end, _ = first_turn(tl)
    # Hold, then the Burst. The Seal runs 14s from the Burst, then NAs stop at the first one past it, then Doom.
    t, i = start + HOLD + EVERNIGHT, 0
    while t < start + HOLD + 14.:
        t += STEPS[i]
        i = (i + 1) % 5
    assert end == pytest.approx(t + DOOM)


def test_normal_attacks_shorten_the_seal():
    sc = replace(BASELINE, honor_seal_per_na=.5)
    tl = simulate(NO_REACTION, plan(), sc)
    start, end, _ = first_turn(tl)
    seal, t, i = start + HOLD + 14., start + HOLD + EVERNIGHT, 0
    while t < seal:
        t += STEPS[i]
        i = (i + 1) % 5
        seal -= .5
    assert end == pytest.approx(t + DOOM)
    assert end - start < 14. + DOOM + HOLD


def test_doom_stages_hit_once_per_burst_with_listed_multipliers():
    tl = simulate(NO_REACTION, plan())
    bursts = sum(1 for n, a, t in tl.casts if n == "Tsaritsa" and a == "burst")
    assert len(rows(tl, "Doom slash")) >= 5 * (bursts - 1)
    for label, mv in (("Doom 1", 1.2024), ("Doom 2", 2.004), ("Doom 3", 2.806)):   # V4 beta (2026-11-23); Doom 3 unchanged
        found = rows(tl, f"Tsaritsa: {label}")
        assert bursts - 1 <= len(found) <= bursts
        assert all(tl.arrays["kind"][i] == STELLAR and tl.arrays["mv_atk"][i] == pytest.approx(mv) for i in found)
    slash = rows(tl, "Doom slash")[0]
    assert tl.arrays["mv_atk"][slash] == pytest.approx(.481) and tl.arrays["kind"][slash] == TALENT


def test_burst_counts_as_stellar_without_radiance():
    tl = simulate(NO_REACTION, plan())
    i = rows(tl, "The Evernight")[0]
    assert tl.arrays["kind"][i] == STELLAR and tl.arrays["mv_atk"][i] == pytest.approx(5.611)
    assert tl.arrays["p_react"][0][i] == 1.0


def test_burst_freezes_the_blessing():
    # Two NAs spend 0.9 + 0.92s of the 15s. Doom then resumes the remaining time, and the tail cannot outrun it.
    sc = replace(BASELINE, honor_seal_per_na=1.)
    tl = simulate(NO_REACTION, plan(pre=2, tail=100), sc)
    start, end, _ = first_turn(tl)
    burst = start + HOLD + STEPS[0] + STEPS[1]
    doom_end = max(tl.arrays["t"][i] for i in rows(tl, "Doom 3") if tl.arrays["t"][i] < end) - .3 + frame("tsaritsa", "doom_s")[2]
    remaining = start + 15. - burst
    assert end <= doom_end + remaining + 1e-6
    assert end >= doom_end + remaining - max(STEPS)


def test_no_tail_past_the_blessing_without_a_burst():
    tl = simulate(NO_REACTION, plan(tail=100, burst=0))
    start, end, _ = first_turn(tl)
    assert 15. - max(STEPS) <= end - start <= 15.


def test_c2_multiplies_na_burst_and_doom_for_fifteen_seconds_only():
    members = [Member("Diona", 6), Member("Odette", 2), Member("Qiqi", 2), Member("Tsaritsa", 2)]
    sc = replace(BASELINE, honor_seal_per_na=0.)
    tl = simulate(members, plan(members, pre=2), sc)
    start = first_turn(tl)[0]
    a = tl.arrays
    burst = rows(tl, "The Evernight")[0]
    assert a["mult"][burst] == pytest.approx(1.25)
    assert a["mult"][rows(tl, "Hold Skill")[0]] == pytest.approx(1.0)
    nas = [i for i in rows(tl, "Honor N") if start < a["t"][i] < start + 14.5]
    assert all(a["mult"][i] == pytest.approx(1.25) for i in nas)
    # This Burst comes late enough that the Seal, and so Doom, ends after C2's fifteen seconds.
    doom = [i for i in rows(tl, "Tsaritsa: Doom 1") if a["t"][i] < start + 30.]
    assert a["t"][doom[0]] > start + 15. and a["mult"][doom[0]] == pytest.approx(1.0)


def test_c0_has_no_honor_multiplier():
    tl = simulate(NO_REACTION, plan(pre=2))
    assert tl.arrays["mult"][rows(tl, "The Evernight")[0]] == pytest.approx(1.0)


@pytest.mark.parametrize("cons,self_atk,ally_cd,ally_atk", [(0, 0.0, 0.0, 0.0), (1, .60, .12, .15)])
def test_seal_moves_accolades_to_tsaritsa(cons, self_atk, ally_cd, ally_atk):
    members = [Member("Diona", 6), Member("Odette", 2), Member("Qiqi", 2), Member("Tsaritsa", cons)]
    tl = simulate(members, plan(members), replace(BASELINE, honor_seal_per_na=0.))
    a = tl.arrays
    i = rows(tl, "Honor N")[0]
    me, ally = tl.names.index("Tsaritsa"), tl.names.index("Qiqi")
    assert a["p_cd"][me][i] == pytest.approx(.48)
    assert a["p_atk"][me][i] == pytest.approx(self_atk)
    assert a["p_cd"][ally][i] == pytest.approx(ally_cd)
    assert a["p_atk"][ally][i] == pytest.approx(ally_atk)
    # Before the Burst lands, she has one ordinary share.
    hold = rows(tl, "Hold Skill")[0]
    assert a["p_cd"][me][hold] == pytest.approx(.12)


def test_accolade_share_can_be_switched_off():
    members = [Member("Diona", 6), Member("Odette", 2), Member("Qiqi", 2), Member("Tsaritsa", 1)]
    tl = simulate(members, plan(members), replace(BASELINE, honor_accolade_share=False))
    i = rows(tl, "Honor N")[0]
    assert tl.arrays["p_cd"][tl.names.index("Tsaritsa")][i] == pytest.approx(.12)


def test_share_lasts_eight_seconds_past_the_seal():
    members = [Member("Diona", 6), Member("Odette", 2), Member("Qiqi", 2), Member("Tsaritsa", 0)]
    sim = Simulator(members, plan(members, tail=100), replace(BASELINE, honor_seal_per_na=.5))
    sim.run()
    t = sim.ts_honor_until
    sim.ts_accolade_until = t + 100
    assert sim.snapshot("Tsaritsa", t + 7.9, 0)["cd"] == pytest.approx(.48)
    assert sim.snapshot("Tsaritsa", t + 8.1, 0)["cd"] == pytest.approx(.12)


def test_no_burst_without_energy_means_no_seal():
    profile = {m.name: (1.0, None) for m in NO_REACTION}
    tl = simulate(NO_REACTION, plan(tail=100), BASELINE, profile)
    start, end, _ = first_turn(tl)
    assert not rows(tl, "Doom")[:1] or tl.arrays["t"][rows(tl, "Doom")[0]] > end
    assert end - start <= 15.


def test_swirl_radiance_uses_swirl_multipliers():
    sim = Simulator(NO_REACTION, plan())
    sim.swirl_until = 1e9
    for key, value in (("evernight_sc", 8.417), ("doom_1", 1.8036), ("doom_3", 4.208), ("honor_sc_1", 1.1701), ("honor_sc_5", 2.0755)):   # V4 beta (2026-11-23)
        assert sim.mv("Tsaritsa", key) == pytest.approx(value)


def test_constellations_raise_the_right_talents():
    def mv(cons, key):
        members = [Member("Diona", 6), Member("Odette", 2), Member("Qiqi", 2), Member("Tsaritsa", cons)]
        return Simulator(members, plan(members)).mv("Tsaritsa", key)
    assert mv(5, "honor_1") / mv(0, "honor_1") == pytest.approx(2.125 / 1.8)
    assert mv(5, "hold") / mv(0, "hold") == pytest.approx(2.125 / 1.8)
    assert mv(3, "honor_1") == mv(0, "honor_1")
    assert mv(3, "evernight_sc") / mv(0, "evernight_sc") == pytest.approx(2.125 / 1.8)


def test_c6_now_runs():
    # C6 Honor is modelled since 2026-11-16 (test_tsaritsa_c6_honor.py checks its effects).
    members = [Member("Diona", 6), Member("Odette", 2), Member("Qiqi", 2), Member("Tsaritsa", 6)]
    tl = simulate(members, plan(members))
    assert any(l.endswith("C6 Doom") for l in tl.labels)


def test_sealed_allies_can_be_stopped_as_a_scenario():
    members = [Member("Danica", 0), Member("Odette", 2), Member("Tsaritsa", 0), Member("Yae", 1)]
    p = replace(honor_plan(members), honor_pre=0, honor_tail=0)
    sim = Simulator(members, p, replace(BASELINE, honor_seal_stops_allies=True))
    tl = sim.run()
    a = tl.arrays
    me = tl.names.index("Tsaritsa")
    start, end = sim.ts_honor_from, sim.ts_honor_until
    assert not ((a["t"] >= start) & (a["t"] <= end) & (a["owner"] != me)).any()


def test_plan_key_round_trips_honor_fields():
    p = plan(pre=3, tail=7)
    q = plan_from_key(plan_key(p))
    assert (q.tsaritsa_mode, q.honor_pre, q.honor_tail) == ("honor", 3, 7)


def test_love_plan_ignores_honor_fields():
    members = [Member("Danica", 0), Member("Odette", 2), Member("Sandrone", 2, True), Member("Tsaritsa", 0)]
    base = Plan(order=["Odette", "Danica", "Tsaritsa", "Sandrone"], ca_beams=[6, 6], q_every={n.name: 1 for n in members})
    a = simulate(members, base).arrays
    b = simulate(members, replace(base, honor_pre=4, honor_tail=9)).arrays
    assert np.array_equal(a["t"], b["t"]) and np.array_equal(a["mv_atk"], b["mv_atk"])


def test_damage_matches_the_formulas_by_hand():
    gear = [normalize_gear(Gear(w, "ATK2", "atk_pct", "atk_pct", "cr", {"cd": 10, "cr": 10})) for w in ("Favonius Warbow", "Favonius Sword", "Favonius Sword", "Sacrificial Bow")]
    tl = simulate(NO_REACTION, plan())
    ev = TeamEval(tl, BASELINE)
    stats, base = ev.stat_arrays(gear)
    damage = ev.character_damage(gear)
    me = tl.names.index("Tsaritsa")
    x = stats["Tsaritsa"]
    a = tl.arrays
    i = rows(tl, "The Evernight")[0]
    jubilee = ev.jubilee(stats, False)[i]
    res = BASELINE.enemy_res - a["p_res"][me][i]
    expected = stellar_hit(5.611 * x["atk"][i], 1., 1., jubilee, x["em"][i], x["stellar"][i], x["cr"][i], x["cd"][i] + x["stellar_cd"][i], res, a["p_elevation"][me][i])
    assert damage[me, i] == pytest.approx(float(expected), rel=1e-9)
    j = rows(tl, "Honor N1")[0]
    expected = talent_hit(1.129 * x["atk"][j], 1., base["Tsaritsa"]["elemental"] + x["talent"][j] + x["common"][j], x["cr"][j], x["cd"][j], BASELINE.enemy_res - a["p_res"][me][j], def_multiplier(90, 100))
    assert damage[me, j] == pytest.approx(float(expected), rel=1e-9)


def test_thundering_pulse_and_hamayumi_only_raise_normal_attack_talent_hits():
    from gdu.weapons import weapon_effects
    tl = simulate(NO_REACTION, plan(tail=5), replace(BASELINE, account=True))
    me = tl.names.index("Tsaritsa")
    a = tl.arrays
    na = (a["kind"] == TALENT) & (a["group"] == 0) & (a["owner"] == me)
    pulse = weapon_effects(tl, me, "Tsaritsa", "Thundering Pulse", True)["talent"]
    hama = weapon_effects(tl, me, "Tsaritsa", "Hamayumi", True)["talent"]
    assert (hama[na] == pytest.approx(.32)) and (hama[~na] == 0).all()
    assert set(np.round(pulse[na], 2)) <= {.24, .40} and (pulse[~na] == 0).all()
    i = rows(tl, "Honor N1")[0]
    assert pulse[i] == pytest.approx(.40)


def test_ctx_scores_honor_teams_with_real_energy():
    members = sorted([Member("Danica", 0), Member("Odette", 2), Member("Tsaritsa", 0), Member("Yae", 1)], key=lambda m: m.name)
    p = honor_plan(members)
    from gdu.optimizer import initial_gear
    ctx = FightContext(members, p, BASELINE)
    assert ctx.dps(initial_gear(ctx)) > 0
