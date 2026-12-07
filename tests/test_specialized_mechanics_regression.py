"""Check live particle, buff and gauge rules in specialized team rotations."""
from dataclasses import replace

import pytest

from gdu.teams import default_builds, simulate
from gdu.teams.gear import stat_inputs
from gdu.teams.standard import StandardCombat


def test_skirk_stance_hits_generate_cryo_particles():
    builds = default_builds('skirk')
    result = simulate('skirk', builds, seconds=60.)
    particles = [e for e in result.energy if e['source'] == 'Skirk' and e['character'] == 'Escoffier']
    escoffier = next(build for build in builds if build.name == 'Escoffier')
    assert len(particles) == 3
    assert [e['t'] for e in particles] == pytest.approx([
        .85 + next(h.t for h in result.hits if h.owner == 'Skirk' and h.t >= start)
        for start in result.rotations
    ])
    assert [e['amount'] for e in particles] == pytest.approx([4 * 3 * .6 * stat_inputs(escoffier)['er']] * 3)


@pytest.mark.parametrize('constellation, count', [(0, 5), (2, 8)])
def test_vody_particles_are_generated_only_by_horn_hits(constellation, count):
    builds = default_builds('skirk')
    vody = replace(builds[-1], cons=constellation)
    fight = StandardCombat((*builds[:-1], vody), 27.)
    fight.vody(burst=False)
    fight.step(27.)
    horns = [h.t for h in fight.hits if h.label == 'Song horn']
    particles = [e for e in fight.energy.events if e['source'] == 'Vody' and e['character'] == 'Vody']
    assert horns == pytest.approx([3.2 + 3 * i for i in range(count)])
    assert [e['t'] for e in particles] == pytest.approx([t + .85 for t in horns])
    assert [e['amount'] for e in particles] == pytest.approx([3 * stat_inputs(vody)['er']] * count)


def test_escoffier_c1_and_c2_use_cast_windows():
    skirk, furina, escoffier, vody = default_builds('skirk')
    fight = StandardCombat((skirk, furina, replace(escoffier, cons=2), vody), 30., full_energy=True)
    fight.escoffier(burst=False)
    assert fight.talent_effects('Escoffier', 'skill', 'cryo', fight.stats('Escoffier'))[3] == 0.

    fight.swap('Skirk')
    stats = fight.stats('Skirk')
    cold_dish = 2.4 * fight.stats('Escoffier')['atk']
    for _ in range(5):
        _, cd, _, flat, _ = fight.talent_effects('Skirk', 'normal', 'cryo', stats)
        assert cd == pytest.approx(stats['cd'] + .60)
        assert flat == pytest.approx(cold_dish)
    assert fight.talent_effects('Skirk', 'normal', 'cryo', stats)[3] == 0.

    fight.step(16. - fight.t)
    assert fight.live('Escoffier: Seasoning')
    _, cd, _, flat, _ = fight.talent_effects('Skirk', 'normal', 'cryo', fight.stats('Skirk'))
    assert cd == pytest.approx(fight.stats('Skirk')['cd'])
    assert flat == 0.

    fight.escoffier(skill=False)
    assert fight.live('Escoffier: Pre-Dinner Dance')
    assert not fight.live('Escoffier: Freshly-Prepped Delicacy')


def test_escoffier_rehab_healing_per_tick(monkeypatch):
    fight = StandardCombat(default_builds('skirk'), 20.)
    fight.swap('Skirk')
    heals = []
    monkeypatch.setattr(fight, 'heal', lambda target, amount, source: heals.append((target, amount, source)))
    fight.escoffier_heal(initial=False)
    target, amount, source = heals[0]
    assert (target, source) == ('Skirk', 'Escoffier')
    assert amount == pytest.approx(1.3824 * fight.stats('Escoffier')['atk'])


@pytest.mark.parametrize('pet, cost', [('Usher', .024), ('Chevalmarin', .016), ('Crabaletta', .036)])
def test_furina_salon_members_have_their_own_hp_cost(pet, cost):
    fight = StandardCombat(default_builds('skirk'), 20.)
    fight.salon(pet, .1)
    assert list(fight.hp.values()) == pytest.approx([1 - cost] * 4)


def test_neuvillette_skill_and_burst_gauges():
    fight = StandardCombat(default_builds('neuvillette'), 20., full_energy=True)
    fight.swap('Neuvillette')
    fight.neuv_skill()
    fight.neuv_burst()
    assert [h.applied for h in fight.hits] == [1., 1., 0., 0.]


def test_neuvillette_c4_accepts_on_field_overheal_and_respects_cooldown():
    neuvillette, *supports = default_builds('neuvillette')
    fight = StandardCombat((replace(neuvillette, cons=4), *supports), 20.)
    n = 'Neuvillette'
    fight.swap(n)
    fight.heal(n, 1.)
    assert len(fight.droplets()) == 1 and fight.hp[n] == 1.
    fight.heal(n, 1.)
    assert len(fight.droplets()) == 1

    fight.swap('Furina')
    fight.step(4.)
    fight.heal(n, 1.)
    assert len(fight.droplets()) == 1
    fight.swap(n)
    assert fight.absorb_droplets(1) == 1
    assert len(fight.droplets()) == 1

    fight.new_droplets(12)
    assert len(fight.droplets()) == 12


def test_citlali_consumes_blades_on_consecutive_hits():
    mavuika, bennett, xilonen, citlali = default_builds('mavuika')
    fight = StandardCombat((mavuika, bennett, xilonen, replace(citlali, cons=1)), 20.)
    fight.citlali()
    fight.swap('Mavuika')
    blade = 2 * fight.stats('Citlali')['em']
    for _ in range(2):
        _, _, _, flat, _ = fight.talent_effects('Mavuika', 'charged', 'pyro', fight.stats('Mavuika'))
        assert flat == pytest.approx(blade)
        fight.step(.5)
    assert fight.state['stellar blades'] == 8


def test_mavuika_c2_base_atk_scales_signature_buff():
    mavuika, *supports = default_builds('mavuika')
    build = replace(mavuika, cons=2, weapon='A Thousand Blazing Suns', refinement=1)
    fight = StandardCombat((build, *supports), 20.)
    fight.buff('Nightsoul', {}, 8., 'Mavuika')
    before = fight.stats('Mavuika')
    assert before['base_atk'] == pytest.approx(stat_inputs(build)['base_atk'] + 200)
    fight.buff('Scorching Brilliance', {}, 6., 'Mavuika')
    after = fight.stats('Mavuika')
    assert after['atk'] - before['atk'] == pytest.approx(before['base_atk'] * .28 * 1.75)
