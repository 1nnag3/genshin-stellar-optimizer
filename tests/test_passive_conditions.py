"""Passive conditions from the 7.3 beta text (Gachabase v7.2.54) and the live weapon text:
- Torrents of Spring is enhanced only by Stellar-Conduct hits made while its Electro-hit effect is active;
- Sunny Morning Sleep-In's +120 EM needs a Swirl (ordinary or Stellar), not a Stellar-Conduct trigger;
- Epochal Advent's Starsparks come from Normal Attacks, Skills and Bursts, not Charged Attacks."""
import copy

import numpy as np

from gdu.artifacts import starspark_mask
from gdu.data import artifacts
from gdu.rotation import BASELINE, Member, Simulator, mizuki_plan, simulate
from gdu.weapons import torrents_enhanced, weapon_effects

SANDRONE_TEAM = [Member('Sandrone', 2, True), Member('Odette', 2), Member('Yae', 1), Member('Vody', 2, True)]


def test_torrents_enhancement_needs_the_electro_effect():
    t = np.arange(0., 60., .5)
    # No Electro hit: Stellar-Conduct hits alone never enhance it.
    assert not torrents_enhanced(t, [], [1., 2.], 15.).any()
    # A Stellar-Conduct hit before the Electro hit doesn't count; one during the effect does, until the effect ends.
    mask = torrents_enhanced(t, [10.], [5., 12.], 15.)
    assert not mask[t < 12.].any()
    assert mask[(t >= 12.) & (t <= 25.)].all()
    assert not mask[t > 25.].any()


def test_torrents_on_a_cryo_wielder_gives_no_enhanced_bonus():
    tl = simulate(SANDRONE_TEAM)
    i = tl.names.index('Sandrone')
    out = weapon_effects(tl, i, 'Sandrone', 'Torrents of Spring')
    assert out['stellar'].max() == 0.
    assert out['atk'].max() == 0.


def test_sunny_morning_swirl_em_ignores_stellar_conduct_triggers():
    tl = simulate([Member('Mitya', 2), Member('Odette', 2), Member('Sandrone', 2, True), Member('Vody', 2, True)])
    i = tl.names.index('Mitya')
    assert tl.triggers.get('Mitya'), 'Mitya should trigger Stellar-Conduct in this team'
    assert not tl.swirl_triggers.get('Mitya')
    plain = weapon_effects(tl, i, 'Mitya', 'Sunny Morning Sleep-In')['em']
    # The same fight with Mitya's triggers counted as Swirls would add EM, so the path really reads Swirls only.
    tl.swirl_triggers['Mitya'] = list(tl.triggers['Mitya'])
    swirled = weapon_effects(tl, i, 'Mitya', 'Sunny Morning Sleep-In')['em']
    assert swirled.sum() > plain.sum()


def test_stellar_swirl_triggers_are_recorded_as_swirls():
    ms = sorted([Member('Mizuki'), Member('Odette'), Member('CMC', 6), Member('Qiqi', 2)], key=lambda m: m.name)
    tl = Simulator(ms, mizuki_plan(ms), BASELINE, None).run()
    assert tl.swirl_triggers.get('Mizuki')


def test_epochal_advent_ignores_charged_attacks():
    tl = simulate(SANDRONE_TEAM)
    p4 = artifacts()['sets']['Starspark']['piece4']
    assert p4['spark_on_normal_attack']
    no_na = copy.deepcopy(p4)
    no_na['spark_on_normal_attack'] = False
    # Every Sandrone Normal Attack group hit is a Charged Attack, so Normal Attacks add nothing to her uptime.
    assert (starspark_mask(tl, 'Sandrone', p4) == starspark_mask(tl, 'Sandrone', no_na)).all()
