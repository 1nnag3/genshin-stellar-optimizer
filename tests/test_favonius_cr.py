"""Compare live Favonius rolls with damage snapshots in synthetic fights. No file I/O."""
from dataclasses import replace

import pytest

from gdu.constants import CRYO, ELEMENT, NEUTRAL, STELLAR, TALENT
from gdu.evaluate import Gear, TeamEval
from gdu.optimizer import FightContext
from gdu.rotation import BASELINE, Member, Plan, Simulator


@pytest.mark.parametrize('key,sheet,later,pickup,passes', [
    ('NO', .23, .38, 1.49, False),
    ('BS', .18, .53, 1.41, True),
])
def test_first_paw_applies_cryo_for_later_hits_only(key, sheet, later, pickup, passes):
    members = [Member('Alyosha', 6), Member('Diona', 6), Member('Odette', 2), Member('Tsaritsa', 2, True)]
    plan = Plan(['Diona', 'Alyosha', 'Odette', 'Tsaritsa'], [],
                dict(Alyosha=0, Diona=0, Odette=0, Tsaritsa=1), tsaritsa_mode='honor', honor_pre=2, honor_tail=10)
    ctx = FightContext(members, plan, replace(BASELINE, require_bursts=True, fight_seconds=20.))
    gear = [Gear('Staff of Homa', 'HotF'), Gear('Favonius Warbow', key, artifact_stats={'cr': sheet - .05}),
            Gear('Primordial Jade Cutter', 'NO'), Gear('Silverdawn', 'DDS')]
    ev = ctx.ev(gear)
    assert not ev.counted_misses()
    tl = ev.tl
    rates = [sheet] + [later] * 4
    assert [h.chance for h in tl.favonius_hits] == pytest.approx(rates)
    stats, _ = ev.stat_arrays(gear)
    assert stats['Diona']['cr'][tl.labels == 'Diona: Hold Icy Paw'][:5] == pytest.approx(rates)
    assert [p[0] for p in tl.particles if p[1] == 'Favonius (Diona)'] == pytest.approx([pickup])
    window, = ev.favonius_windows()
    assert window.character == 'Tsaritsa'
    assert window.probability == pytest.approx(1. - (1. - sheet) * (1. - later) ** 4)
    assert (ev.dps(gear) > 0.) is passes


def _fight(name, weapon, key):
    ctx = FightContext([Member(name)], Plan([name], []), replace(BASELINE, freezeable=True, fight_seconds=20.))
    gear = [Gear(weapon, key, artifact_stats={})]
    sim = Simulator(ctx.members, ctx.plan, ctx.scenario, dict(ctx.profile_key(gear)))
    sim.onfield_segments = sim.tl.on_field = [(0., float('inf'), name)]
    return sim, gear


def _check_rates(sim, gear, expected):
    sim.drive(17.)
    name, = sim.names
    sim.tl.on_field = [(0., 17., name)]
    sim.tl.finalize()
    stats, _ = TeamEval(sim.tl).stat_arrays(gear)
    assert [h.chance for h in sim.tl.favonius_hits] == pytest.approx(expected)
    assert stats[name]['cr'] == pytest.approx(expected)


@pytest.mark.parametrize('key,name,weapon,rates', [
    ('DDS', 'Diona', 'Favonius Warbow', [.05, .21, .21, .05]),
    ('OC', 'Mavuika', 'Favonius Greatsword', [.05, .45, .45, .05]),
    ('BS', 'Diona', 'Favonius Warbow', [.05, .25, .05, .05]),
    ('MH', 'Wriothesley', 'Favonius Codex', [.05, .17, .17, .05]),
    ('SP', 'Sucrose', 'Favonius Codex', [.05, .21, .21, .05]),
    ('RW', 'Sucrose', 'Favonius Codex', [.05, .25, .25, .05]),
    ('RW', 'Diona', 'Favonius Warbow', [.05] * 4),
])
def test_set_windows_match_damage_on_activation_and_expiration(key, name, weapon, rates):
    sim, gear = _fight(name, weapon, key)
    sim.tl.triggers[name] = [0.]  # A generic trigger alone does not activate Scarlet Proof.
    sim.add_hit(0., name, 'First', TALENT, ELEMENT[name], 'none')
    sim.pole.trigger(1.)
    sim.tl.nightsoul_consume[name] = [1.]
    sim.tl.freeze_times = [1.]
    sim.tl.swirl_events = [dict(t=1., event='trigger', owner=name)]
    sim.add_hit(1., name, 'Skill', TALENT, ELEMENT[name], 'skill')
    # Wriothesley records the HP change immediately after the attack, at the same instant.
    sim.push(1., sim.hp_change, name, 1.)
    for t in (5., 14.):
        sim.add_hit(t, name, 'Later', TALENT, ELEMENT[name], 'none')
    _check_rates(sim, gear, rates)


def test_starspark_needs_a_spark_and_cryo_damage():
    sim, gear = _fight('Diona', 'Favonius Warbow', 'Starspark')
    sim.add_hit(0., 'Diona', 'Charged Attack', TALENT, CRYO, 'na')
    sim.cast('Diona', 'skill', 1.)
    sim.add_hit(1., 'Diona', 'Skill', TALENT, CRYO, 'skill')
    sim.add_hit(2., 'Diona', 'Physical', TALENT, NEUTRAL, 'skill')
    sim.add_hit(2.5, 'Diona', 'Stellar', STELLAR, CRYO, 'skill')
    sim.add_hit(3., 'Diona', 'Drained', STELLAR, CRYO, 'skill')
    sim.add_hit(5., 'Diona', 'Normal', TALENT, CRYO, 'na')
    _check_rates(sim, gear, [.05, .25, .05, .45, .05, .25])


def test_c6_mizuki_em_changes_favonius_timeline_and_stellar_cr():
    from gdu.constants import ANEMO
    from gdu.evaluate import base_stats

    ctx = FightContext([Member('Mizuki', 6)], Plan(['Mizuki'], [], dict(Mizuki=0), carry_mode='Mizuki'),
                       replace(BASELINE, fight_seconds=10.))
    g = Gear('Favonius Codex', 'SP', artifact_stats={})
    base = base_stats('Mizuki', g, ctx.holder)
    high = replace(g, artifact_stats={'em': 800. - base['em']})
    assert ctx.ev([g]).tl is not ctx.ev([high]).tl
    sim = Simulator(ctx.members, ctx.plan, ctx.scenario, dict(ctx.profile_key([high])))
    sim.onfield_segments = sim.tl.on_field = [(0., float('inf'), 'Mizuki')]
    sim.miz_dd_start, sim.miz_dd_until = 0., 5.
    sim.add_hit(1., 'Mizuki', 'Skill', TALENT, ANEMO, 'skill')
    sim.add_hit(2., 'Mizuki', 'Radiance extra', STELLAR, ANEMO, 'skill')
    _check_rates(sim, [high], [base['cr'] + .12, base['cr'] + .22])


def test_yanfei_charged_cr_and_dependent_eye_cannot_double_count_one_crit():
    from gdu.constants import PYRO

    ctx = FightContext([Member('Yanfei', 6)], Plan(['Yanfei'], []), replace(BASELINE, fight_seconds=20.))
    gear = [Gear('Favonius Codex', 'NO', artifact_stats={})]
    sim = Simulator(ctx.members, ctx.plan, ctx.scenario, dict(ctx.profile_key(gear)))
    sim.onfield_segments = sim.tl.on_field = [(0., float('inf'), 'Yanfei')]
    for t in (1., 11.):
        sim.add_hit(t, 'Yanfei', 'Charged Attack (4 seals)', TALENT, PYRO, 'na',
                    extra={'attack_type': 'charged', 'yanfei_c6_cr': .12})
        sim.add_hit(t + .1, 'Yanfei', 'Blazing Eye', TALENT, PYRO, 'na', extra={'attack_type': 'charged'})
    sim.drive(17.)
    assert [h.chance for h in sim.tl.favonius_hits] == pytest.approx([.17, .37])
