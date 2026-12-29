"""Rules of the 7.4 beta 2 Stellar boss, on hand-made timelines."""
from dataclasses import replace

import numpy as np
import pytest

from gdu.stygian_74 import UndyingDerivative, derivative_outcome

BOSS = UndyingDerivative()
TIMES = np.arange(0., 120., .5)


def outcome(share_per_second, *, shield_share=None, field=False, **kwargs):
    """Deal a steady share of the boss's HP per second, optionally a different one into the shield."""
    shield_share = share_per_second if shield_share is None else shield_share
    shield_share *= 1.0001  # Keeps exact layer breaks clear of floating-point rounding.

    def damage(res):
        share = shield_share if res['other'] > BOSS.other_res else share_per_second
        return np.full(len(TIMES), share * .5 * BOSS.hp)

    return derivative_outcome(TIMES, damage, np.full(len(TIMES), field), **kwargs)


def lost(result):
    return result['damage'] / BOSS.hp


def test_shield_adds_res_and_there_is_no_weakened_state():
    seen = []

    def damage(res):
        seen.append(res)
        return np.zeros(len(TIMES))

    derivative_outcome(TIMES, damage, np.zeros(len(TIMES), dtype=bool))
    assert [r['other'] for r in seen] == pytest.approx([.10, .60])
    assert [r['pyro'] for r in seen] == pytest.approx([.50, 1.00])


def test_unbroken_shields_pay_nine_percent_and_the_finisher_returns_it():
    result = outcome(0.)
    assert result['log'] == ('finisher_heal@50.0', 'finisher_heal@115.0')
    assert lost(result) == pytest.approx(0.)
    assert lost(outcome(0., limit=40.)) == pytest.approx(.09)


def test_radiance_removes_two_layers_for_one_percent_each():
    assert lost(outcome(0., field=True, limit=40.)) == pytest.approx(.11)
    # 2% per second into the shield breaks a 4% layer every 2 s: nine layers take 18 s, seven take 14 s.
    plain = outcome(0., shield_share=.02, limit=30.)
    radiant = outcome(0., shield_share=.02, field=True, limit=30.)
    assert plain['log'] == ('break@5.0-25.0',)
    assert radiant['log'] == ('break@5.0-21.0',)
    # Both paid 9% and lost 1% for each of the nine layers.
    assert lost(plain) == pytest.approx(.18)
    assert lost(radiant) == pytest.approx(.18)


def test_second_shield_comes_twenty_seconds_after_the_first_and_there_is_no_third():
    result = outcome(0., shield_share=.02)
    assert result['log'] == ('break@5.0-25.0', 'break@45.0-65.0')


def test_last_layer_must_break_before_the_finisher():
    # 4% layers at .8% per second take 5 s each, so the last one outlives the 4 s finisher.
    slow = outcome(0., shield_share=.008, boss=replace(BOSS, layers=2), limit=30.)
    assert slow['log'] == ('finisher_heal@16.0',)
    assert lost(slow) == pytest.approx(0.)
    fast = outcome(0., shield_share=.02, boss=replace(BOSS, layers=2), limit=30.)
    assert fast['log'] == ('break@5.0-11.0',)


def test_boss_hits_heal_less_under_radiance_and_never_past_the_hp_before_the_shield():
    assert lost(outcome(0., hits_taken=1, limit=40.)) == pytest.approx(.09 - .03)
    assert lost(outcome(0., hits_taken=1, field=True, limit=40.)) == pytest.approx(.11 - .01)
    assert lost(outcome(0., hits_taken=9, limit=45.)) == pytest.approx(0.)


def test_a_boss_too_low_to_pay_puts_up_fewer_layers():
    # One hit leaves 5% HP: one layer, no payment, then the 1% break and a last 4% hit.
    times = np.array([1., 8., 9.])

    def damage(res):
        return np.array([.95, .04, .04]) * BOSS.hp

    result = derivative_outcome(times, damage, np.zeros(3, dtype=bool))
    assert result['log'] == ('break@5.0-8.0',)
    assert lost(result) == pytest.approx(.95 + .01 + .04) and result['kill'] == 9.
