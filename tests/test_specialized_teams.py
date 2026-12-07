"""Regression checks for the Team Calculator's non-Stellar rotations and inputs."""
from dataclasses import replace
from itertools import combinations
from pathlib import Path
import sys

import pytest

from gdu.owned import norm
from gdu.teams import TEAMS, build_from_good, default_builds, optimize, simulate
from gdu.teams.stygian import dire_estimates


@pytest.mark.parametrize('key,reaction', [
    ('flins', 'Lunar-Charged'), ('nefer', 'Lunar-Bloom'), ('zibai', 'Lunar-Crystallize'),
    ('mavuika', 'Melt'), ('skirk', 'Frozen'), ('neuvillette', 'Frozen'),
])
def test_default_team_replays_rotation(key, reaction):
    result = simulate(key, seconds=45., full_energy=True)
    assert result.reactions[reaction] > 0 and result.dps > 0.
    assert len(result.rotations) >= 2
    assert all(amount > 0. for amount in result.damage_by_character.values())
    assert all(0. <= hit.t < result.duration for hit in result.hits)
    assert list(result.hits) == sorted(result.hits, key=lambda hit: hit.t)
    assert sum(result.damage_by_character.values()) == pytest.approx(sum(hit.amount for hit in result.hits))


def test_requested_neuvillette_support_pool_and_beams():
    for supports in combinations(TEAMS['neuvillette'].support_pool, 3):
        result = simulate('neuvillette', default_builds('neuvillette', supports), seconds=30., full_energy=True)
        assert set(result.damage_by_character) == {'Neuvillette', *supports}
        beam = next(a.t for a in result.actions if a.label.startswith('CA'))
        assert sum(h.label == 'Equitable Judgment' and beam <= h.t < beam + 4.1 for h in result.hits) == 8
        assert all(amount > 0. for amount in result.damage_by_character.values())
    with pytest.raises(ValueError):
        default_builds('neuvillette', ('Furina', 'Vody', 'Vody'))


def test_skirk_alternate_support_and_talent_scaling():
    builds = default_builds('skirk', ('Shenhe',))
    result = simulate('skirk', builds, seconds=30., full_energy=True)
    lower = (replace(builds[0], talents=(10, 1, 10)), *builds[1:])
    assert sum(h.owner == 'Shenhe' for h in result.hits) > 0
    assert result.damage_by_character['Skirk'] > simulate('skirk', lower, seconds=30., full_energy=True).damage_by_character['Skirk']
    assert any(a.owner == 'Skirk' and 'All Shall Wither' in a.label for a in result.actions)


def test_mavuika_actually_melts_burst_and_can_switch_combo():
    options = dict(seconds=20., full_energy=True)
    canceled = simulate('mavuika', combo='Jump cancel', **options)
    spun = simulate('mavuika', combo='Continuous spins', **options)
    cold = simulate('mavuika', combo='Jump cancel', seconds=20.)
    assert any(h.label == 'Sunfell Slice' and h.reaction == 'Melt' for h in canceled.hits)
    assert any(h.label == 'Sunfell Slice' and h.reaction == 'Melt' for h in cold.hits)
    assert any('Jump cancel' in a.label for a in canceled.actions)
    assert sum(h.label == 'Flamestrider finisher' for h in spun.hits) == 1
    assert canceled.dps != spun.dps


def test_flins_energy_and_zibai_skill_charges():
    full = simulate('flins', seconds=20., full_energy=True)
    bursts = [event for event in full.energy if event['character'] == 'Flins' and event['event'] == 'burst']
    assert len(bursts) == 2 and all(event['amount'] == -30. for event in bursts)
    _, *supports = default_builds('zibai')
    carry = replace(default_builds('zibai')[0], cons=1)
    assert carry.level_multiplier('skill') == 1.
    assert replace(carry, cons=3).level_multiplier('skill') > 1.
    c0 = simulate('zibai', seconds=21., full_energy=True)
    c1 = simulate('zibai', (carry, *supports), seconds=21., full_energy=True)
    assert sum(h.label == 'Spirit Steed’s Stride · lunar hit' for h in c0.hits) == 4
    assert sum(h.label == 'Spirit Steed’s Stride · lunar hit' for h in c1.hits) == 5


def test_good_vody_key_and_real_artifacts_feed_build():
    export = {
        'format': 'GOOD',
        'version': 3,
        'characters': [{'key': 'Vodyanitsa', 'level': 90, 'ascension': 6, 'constellation': 2,
                        'talent': {'auto': 4, 'skill': 9, 'burst': 8}}],
        'weapons': [{'key': 'HymnOfTheMaelstrom', 'level': 90, 'ascension': 6, 'refinement': 2,
                     'location': 'Vodyanitsa'}],
        'artifacts': [{'setKey': 'TenacityOfTheMillelith', 'slotKey': 'flower', 'level': 20, 'rarity': 5,
                       'mainStatKey': 'hp', 'location': 'Vodyanitsa', 'substats': [
                           {'key': 'critRate_', 'value': 10.}]}],
    }
    from gdu.teams.gear import stat_inputs
    build = build_from_good(export, 'Vody')
    assert build.cons == 2 and build.refinement == 2 and build.talents == (4, 9, 8)
    assert norm(build.weapon) == 'hymnofthemaelstrom'
    assert build.exact == {'hp_flat': 4780., 'cr': .10}
    assert stat_inputs(build)['cr'] == pytest.approx(.15)
    result = simulate('skirk', (*default_builds('skirk')[:3], build), seconds=30., full_energy=True)
    assert result.damage_by_character['Vody'] > 0.


def test_artifact_search_keeps_selected_weapons_and_improves_or_ties():
    builds = default_builds('mavuika')
    settings = dict(seconds=18., full_energy=True)
    before = simulate('mavuika', builds, **settings)
    proposed, combo, best = optimize('mavuika', builds, **settings)
    assert best.dps >= before.dps and combo in TEAMS['mavuika'].combos
    assert [b.weapon for b in proposed] == [b.weapon for b in builds]
    assert simulate('mavuika', proposed, combo=combo, **settings).dps == pytest.approx(best.dps)


def test_specialized_archetypes_render_and_neuvillette_picks_any_three():
    from streamlit.testing.v1 import AppTest

    app = Path(__file__).resolve().parents[1] / 'app'
    if str(app) not in sys.path:
        sys.path.insert(0, str(app))
    at = AppTest.from_file(str(app / 'Home.py'), default_timeout=30)
    at.run().switch_page('pages/1_Team_Calculator.py').run()
    for key in TEAMS:
        at.selectbox(key='_calculator_archetype').set_value(key).run()
        assert not at.exception and at.metric[0].label == 'Dummy DPS'
        bosses = next(tab for tab in at.tabs if tab.label == 'Bosses')
        assert set(bosses.dataframe[0].value['Boss']) == {
            'Rulers of the Chizhang Mountains', 'Calamity-Spawned Ancient Tree',
        }
    at.multiselect(key='_neuvillette_supports').set_value(['Vody', 'Kazuha', 'Xilonen']).run()
    assert not at.exception and at.metric[0].label == 'Dummy DPS'
    at.multiselect(key='_neuvillette_supports').set_value(['Kazuha']).run()
    assert not at.exception and any('three supports' in message.value for message in at.info)


def test_dire_encounters_use_specialized_shields_and_geo_application():
    mavuika = dire_estimates(simulate('mavuika'))
    pyro_counter, cryo_counter = mavuika['Chizhang']['counters']
    assert pyro_counter == 0 and cryo_counter > 0

    flins = dire_estimates(simulate('flins'))
    assert flins['Chizhang']['counters'] == (0, 0)
    assert flins['Ancient Tree']['initial_break'] is None

    tree = dire_estimates(simulate('zibai'))['Ancient Tree']
    assert 0. < tree['initial_break'] < tree['root_at'] < tree['root_break'] < 120.
    assert 0. < tree['share'] <= 1.


def test_weapon_stats_and_empty_slot_label():
    app = Path(__file__).resolve().parents[1] / 'app'
    if str(app) not in sys.path:
        sys.path.insert(0, str(app))
    import specialized_teams
    from gdu.teams.gear import weapon_info

    assert specialized_teams.stat_label('—') == 'Empty'
    assert weapon_info("Prospector's Shovel") == ('polearm', 510, 'atk_pct', .413)
    assert weapon_info('Blackmarrow Lantern') == ('catalyst', 454, 'em', 221)


def test_mavuika_melt_sustain_and_c2_talent_independence():
    res = simulate('mavuika', combo='Jump cancel', seconds=120., full_energy=True)
    missed = [e for e in res.energy if e['event'] == 'missed_burst']
    ca_melts = sum(1 for h in res.hits if h.owner == 'Mavuika' and h.group == 'charged' and h.reaction == 'Melt')
    assert not missed
    assert ca_melts >= 12
    builds = default_builds('mavuika')
    c0_lv1 = (replace(builds[0], cons=0, talents=(1, 1, 1)), *builds[1:])
    c2_lv1 = (replace(builds[0], cons=2, talents=(1, 1, 1)), *builds[1:])
    c0_lv10 = (replace(builds[0], cons=0, talents=(10, 10, 10)), *builds[1:])
    c2_lv10 = (replace(builds[0], cons=2, talents=(10, 10, 10)), *builds[1:])
    burst_lv1_c0 = next(h.amount for h in simulate('mavuika', c0_lv1, seconds=10., full_energy=True).hits if h.label == 'Sunfell Slice')
    burst_lv1_c2 = next(h.amount for h in simulate('mavuika', c2_lv1, seconds=10., full_energy=True).hits if h.label == 'Sunfell Slice')
    burst_lv10_c0 = next(h.amount for h in simulate('mavuika', c0_lv10, seconds=10., full_energy=True).hits if h.label == 'Sunfell Slice')
    burst_lv10_c2 = next(h.amount for h in simulate('mavuika', c2_lv10, seconds=10., full_energy=True).hits if h.label == 'Sunfell Slice')
    # C2 adds +200 Base ATK plus a fixed 120% ATK Sunfell Slice bonus, so C2's relative gain is larger at Lv1 than Lv10.
    assert burst_lv1_c2 / burst_lv1_c0 > burst_lv10_c2 / burst_lv10_c0


def test_lunar_nefer_c1_nilou_gleam_and_columbina_c1_elevation():
    from gdu.teams.lunar import LunarCombat

    base = default_builds('nefer')
    c1 = (replace(base[0], cons=1), *base[1:])
    r0 = simulate('nefer', base, seconds=45., full_energy=True)
    r1 = simulate('nefer', c1, seconds=45., full_energy=True)
    assert r1.dps / r0.dps > 1.12
    low_hp_nilou = tuple(replace(b, mains=('er', 'hydro', 'cr')) if b.name == 'Nilou' else b for b in base)
    r_low = simulate('nefer', low_hp_nilou, seconds=45., full_energy=True)
    assert r0.damage_by_character['Nefer'] > r_low.damage_by_character['Nefer']
    flins_c0 = default_builds('flins')
    flins_c1 = tuple(replace(b, cons=1) if b.name == 'Columbina' else b for b in flins_c0)
    f0 = LunarCombat(flins_c0, 20., True, False, .10, kind='charged')
    f1 = LunarCombat(flins_c1, 20., True, False, .10, kind='charged')
    v0 = f0.lunar_value('Flins', f0.stats('Flins'), 1000.)[0]
    v1 = f1.lunar_value('Flins', f1.stats('Flins'), 1000.)[0]
    assert v1 / v0 == pytest.approx(1.015)


def test_vody_burst_song_factor_calamity_and_elegy():
    from gdu.teams.standard import StandardCombat

    builds = default_builds('skirk')
    with_song = StandardCombat(builds, 20., True, False, .10)
    with_song.cooldown['Vody', 'skill'] = 99.
    with_song.buff('Vody: Song', {}, 16.)
    with_song.vody()
    with_song.step(1.)
    without_song = StandardCombat(builds, 20., True, False, .10)
    without_song.cooldown['Vody', 'skill'] = 99.
    without_song.vody()
    without_song.step(1.)
    hit_song = next(h.before_resistance for h in with_song.hits if h.owner == 'Vody' and h.label == 'Tide')
    hit_plain = next(h.before_resistance for h in without_song.hits if h.owner == 'Vody' and h.label == 'Tide')
    assert hit_song / hit_plain == pytest.approx(1.864)
    cq_builds = tuple(replace(b, weapon='Calamity Queller', refinement=1) if b.name == 'Escoffier' else b for b in builds)
    cq = StandardCombat(cq_builds, 20., True, False, .10)
    before_atk = cq.stats('Escoffier')['atk_pct']
    cq.swap('Escoffier')
    cq.cast('Escoffier', 'skill', 15., 'E')
    assert cq.stats('Escoffier')['atk_pct'] == pytest.approx(before_atk + .032)
    zibai = default_builds('zibai')
    elegy = tuple(replace(b, weapon='Elegy for the End', refinement=1) if b.name == 'Linnea' else b for b in zibai)
    assert simulate('zibai', elegy, seconds=45., full_energy=True).dps > 0.


def test_support_and_four_star_constellation_coverage():
    def with_cons(builds, name, cons):
        return tuple(replace(b, cons=cons) if b.name == name else b for b in builds)

    # Xilonen C2 buffs Pyro ATK in Mavuika Melt and Hydro HP in Neuvillette.
    mav = default_builds('mavuika')
    assert simulate('mavuika', with_cons(mav, 'Xilonen', 2), seconds=45., full_energy=True).dps > (
        simulate('mavuika', mav, seconds=45., full_energy=True).dps * 1.08)
    neuv_xil = default_builds('neuvillette', ('Furina', 'Kazuha', 'Xilonen'))
    assert simulate('neuvillette', with_cons(neuv_xil, 'Xilonen', 2), seconds=45., full_energy=True).dps > (
        simulate('neuvillette', neuv_xil, seconds=45., full_energy=True).dps * 1.08)
    # Ineffa C2 triggers Punishment Edict Lunar-Charged hit after Burst.
    flins = default_builds('flins')
    ineffa_c1 = simulate('flins', with_cons(flins, 'Ineffa', 1), seconds=45., full_energy=True)
    ineffa_c2 = simulate('flins', with_cons(flins, 'Ineffa', 2), seconds=45., full_energy=True)
    assert any(h.label == 'Punishment Edict' and h.reaction == 'Lunar-Charged' for h in ineffa_c2.hits)
    assert ineffa_c2.dps > ineffa_c1.dps
    # Nilou C2 shreds Hydro RES for Columbina in addition to Dendro RES.
    nefer = default_builds('nefer')
    nilou_c1 = simulate('nefer', with_cons(nefer, 'Nilou', 1), seconds=45., full_energy=True)
    nilou_c2 = simulate('nefer', with_cons(nefer, 'Nilou', 2), seconds=45., full_energy=True)
    assert nilou_c2.damage_by_character['Columbina'] > nilou_c1.damage_by_character['Columbina']
    # Shenhe C1 casts an extra tap Skill; Kazuha C1 resets Skill after Burst.
    skirk_sh = default_builds('skirk', ('Shenhe',))
    sh_c1 = simulate('skirk', with_cons(skirk_sh, 'Shenhe', 1), seconds=45., full_energy=True)
    assert any(h.label == 'Spring Spirit Summoning · tap' for h in sh_c1.hits)
    assert sh_c1.dps > simulate('skirk', skirk_sh, seconds=45., full_energy=True).dps
    kaz_c0 = simulate('neuvillette', neuv_xil, seconds=45., full_energy=True)
    kaz_c1 = simulate('neuvillette', with_cons(neuv_xil, 'Kazuha', 1), seconds=45., full_energy=True)
    assert sum(h.label == 'Chihayaburu' for h in kaz_c1.hits) > sum(h.label == 'Chihayaburu' for h in kaz_c0.hits)
    assert kaz_c1.dps > kaz_c0.dps
    # Illuga C1 refunds 12 Energy on Geo reaction; Sucrose C6 boosts absorbed-element talent hits.
    zibai = default_builds('zibai')
    illuga_c1 = simulate('zibai', with_cons(zibai, 'Illuga', 1), seconds=45., full_energy=False)
    assert any(e['character'] == 'Illuga' and e['source'] == 'Illuga C1' and e['amount'] == 12. for e in illuga_c1.energy)
    assert simulate('flins', with_cons(flins, 'Sucrose', 6), seconds=45., full_energy=True).dps > (
        simulate('flins', with_cons(flins, 'Sucrose', 5), seconds=45., full_energy=True).dps)


def test_higher_carry_constellations_scale_upward():
    def with_cons(builds, name, cons):
        return tuple(replace(b, cons=cons) if b.name == name else b for b in builds)

    mav = default_builds('mavuika')
    assert simulate('mavuika', with_cons(mav, 'Mavuika', 4), seconds=45., full_energy=True).dps > (
        simulate('mavuika', with_cons(mav, 'Mavuika', 3), seconds=45., full_energy=True).dps)
    skirk = default_builds('skirk')
    assert simulate('skirk', with_cons(skirk, 'Skirk', 4), seconds=45., full_energy=True).dps > (
        simulate('skirk', with_cons(skirk, 'Skirk', 3), seconds=45., full_energy=True).dps)
    neuv = default_builds('neuvillette')
    c5 = simulate('neuvillette', with_cons(neuv, 'Neuvillette', 5), seconds=120., full_energy=True)
    c6 = simulate('neuvillette', with_cons(neuv, 'Neuvillette', 6), seconds=120., full_energy=True)
    assert c6.dps > c5.dps
    assert any(h.label.endswith('C6 current') for h in c6.hits)
    beam_windows = [a.t for a in c6.actions if a.label.startswith('CA')] + [c6.duration]
    assert any(sum(h.label == 'Equitable Judgment' and start <= h.t < end for h in c6.hits) > 8
               for start, end in zip(beam_windows, beam_windows[1:]))
