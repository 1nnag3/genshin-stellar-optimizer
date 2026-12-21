"""Check Favonius reliability repairs on in-memory Generic teams. No file I/O."""
from copy import deepcopy
from dataclasses import replace

from gdu import optimizer as opt
from gdu.artifacts import budget
from gdu.rotation import BASELINE, Member, Plan, default_plan


def team(*, er=0, threshold=.9):
    members = [Member('Alyosha', 6), Member('Diona', 6), Member('Odette', 2), Member('Tsaritsa', 2, True)]
    plan = Plan(['Odette', 'Alyosha', 'Diona', 'Tsaritsa'], [],
                dict(Alyosha=0, Diona=0, Odette=0, Tsaritsa=1), tsaritsa_mode='honor', honor_pre=2, honor_tail=10)
    ctx = opt.FightContext(members, plan, replace(BASELINE, require_bursts=True, min_fav_probability=threshold))
    gear = opt.initial_gear(ctx)
    for g, w in zip(gear, ['Staff of Homa', 'The Stringless', 'Favonius Sword', 'Silverdawn']):
        g.weapon = w
        g.rolls = {}
        opt.quick_rolls(g)
    gear[2] = replace(gear[2], artifact_set='NO', circlet='cd', rolls={'cr': 1, 'cd': 10, 'atk_pct': 9})
    gear[3].rolls = {'er': er}
    opt.quick_rolls(gear[3])
    return ctx, gear


def test_fits_holder_cr_without_spending_recipient_er_or_changing_plan():
    ctx, gear = team()
    gear[2].rolls = {'cd': 10, 'atk_pct': 10}
    original = deepcopy(gear)
    before = ctx.ev(gear)
    assert not before.counted_misses()
    assert before.unreliable_favonius()[0].holders == ('Odette',)
    assert before.dps(gear) == 0.

    fitted, ev = ctx.fitted_eval(gear)
    assert gear == original
    assert opt.plan_key(ctx.plan) == ctx.plan_key
    # The opening hit applies Cryo. Only the later hits get resonance.
    assert fitted[2].rolls['cr'] == 3
    fewer = deepcopy(fitted)
    fewer[2].rolls['cr'] -= 1
    fewer[2].rolls['cd'] += 1
    assert ctx.ev(fewer).unreliable_favonius()[0].time == ev.favonius_windows()[0].time
    assert fitted[3] == original[3]
    assert not ev.counted_misses()
    assert not ev.unreliable_favonius()
    assert ev.favonius_windows()[0].probability >= .9
    assert ev.dps(fitted) > 0.
    for g in fitted:
        assert sum(g.rolls.values()) == budget()['liquid']
        assert max(g.rolls.values()) <= budget()['max_per_type']


def test_rebalance_refunds_independent_er_and_pays_bursts_at_reliable_cr():
    ctx, gear = team(er=2)
    before = ctx.ev(gear)
    assert not before.favonius_windows()
    fitted = opt._rebalance(ctx, gear)
    after = ctx.ev(fitted)
    assert after.tl.er_profile['Tsaritsa'] < before.tl.er_profile['Tsaritsa']
    assert fitted[2].rolls['cr'] > gear[2].rolls['cr']
    assert after.favonius_windows()[0].character == 'Tsaritsa'
    assert not after.unreliable_favonius()
    assert after.dps(fitted) >= before.dps(gear) > 0.


def test_er_route_can_win_on_damage_and_survive_a_refund(monkeypatch):
    ctx, gear = team()
    # Isolate ranking from changing damage coefficients while using real
    # timelines for both the CR and ER proposals.
    def objective(ev, team):
        if not ev.burst_factor():
            return 0.
        return 100. - team[2].rolls.get('cr', 0)

    monkeypatch.setattr(opt.TeamEval, 'dps', objective)
    fitted = opt._rebalance(ctx, gear)
    ev = ctx.ev(fitted)
    assert fitted[2] == gear[2]
    assert fitted[3].rolls['er'] == 2
    assert not ev.favonius_windows()
    assert ev.dps(fitted) == 99.


def test_repair_spends_recipient_er_when_holder_is_fixed_and_protects_paid_build():
    ctx, gear = team()
    gear[2] = replace(gear[2], artifact_stats={'cr': .099})
    window = ctx.ev(gear).unreliable_favonius()[0]
    fitted, ev = ctx.fitted_eval(gear)
    assert fitted[2] is gear[2]
    assert ev.tl.er_profile['Tsaritsa'] >= window.er_without_fav
    assert not ev.favonius_windows()
    assert ev.dps(fitted) > 0.
    assert ctx.ev(opt._rebalance(ctx, fitted)).burst_factor() == 1.


def test_fixed_artifacts_cannot_be_repaired_and_zero_threshold_disables_fitting():
    ctx, gear = team()
    gear[2] = replace(gear[2], artifact_stats={'cr': .099})
    gear[3] = replace(gear[3], artifact_stats={'er': .11})
    original = deepcopy(gear)
    assert ctx.ev(gear).unreliable_favonius()
    assert ctx.dps(gear) == 0.
    assert opt.fit_er(ctx, gear) == original

    ctx, gear = team(threshold=0.)
    assert ctx.ev(gear).favonius_windows()[0].probability < .9
    fitted, ev = ctx.fitted_eval(gear)
    assert fitted == gear
    assert ev.dps(fitted) > 0.


def test_single_hit_below_threshold_and_unreachable_er_stay_invalid():
    members = [Member('Alyosha', 6), Member('Odette', 2), Member('Sandrone', 0), Member('Yae', 1)]
    ctx = opt.FightContext(members, default_plan(members), replace(BASELINE, require_bursts=True, free_beams=True))
    gear = opt.initial_gear(ctx)
    for g in gear:
        g.rolls.pop('er', None)
        if g.sands == 'er':
            g.sands = 'atk_pct'
    fitted, ev = ctx.fitted_eval(gear)
    assert not ev.counted_misses()
    window = ev.unreliable_favonius()[0]
    assert window.character == 'Sandrone'
    assert window.er_without_fav > ctx.er_cap(fitted)['Sandrone']
    assert ev.dps(fitted) == 0.
