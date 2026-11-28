"""Escoffier (2026-11-25): kit data, hits, particles, the A4 Hydro/Cryo RES shred and team rules."""
import numpy as np

from gdu.account import PROTECTORS, compositions
from gdu.constants import CRYO, ELECTRO, ELEMENT
from gdu.data import character
from gdu.rotation import BASELINE, Member, Simulator, mitya_plan


def _sim(members):
    ms = sorted(members, key=lambda m: m.name)
    return Simulator(ms, mitya_plan(ms), BASELINE).run()


TEAM = [Member('Escoffier', 0, False), Member('Mitya', 2, False), Member('Odette', 2, False), Member('Yae', 1, False)]


def test_kit_data_is_labelled():
    c = character('Escoffier')
    assert ELEMENT['Escoffier'] == CRYO and c['weapon_type'] == 'polearm' and c['energy_cost'] == 60
    assert c['talents_lv10'] == {'skill': 0.9072, 'parfait': 2.16, 'burst': 10.6704}
    assert c['passives']['a4_shred_by_hydro_cryo_count'] == [0.0, 0.05, 0.1, 0.15, 0.55]
    assert 'meropide' in c['source'] and 'assumed' in c['parfait_interval_note'] and c['timings']['confidence'].startswith('assumed')


def test_hits_and_particles():
    tl = _sim(TEAM)
    labels = {l for l in tl.labels if l.startswith('Escoffier')}
    assert labels == {'Escoffier: Skill', 'Escoffier: Frosty Parfait', 'Escoffier: Burst'}
    skills = sum(1 for n, a, _ in tl.casts if n == 'Escoffier' and a == 'skill')
    particles = [p for p in tl.particles if p[1] == 'Escoffier']
    assert skills >= 4 and len(particles) == skills and all(p[2] == 4.0 for p in particles)


def test_a4_shred_counts_hydro_and_cryo_members(monkeypatch):
    tl = _sim(TEAM)
    passives = character('Escoffier')['passives']
    monkeypatch.setitem(passives, 'a4_shred_by_hydro_cryo_count', [0.0] * 5)
    off = _sim(TEAM)
    el = np.asarray(tl.arrays['element'])
    gain = np.asarray(tl.arrays['res']) - np.asarray(off.arrays['res'])
    esc = np.array([l.startswith('Escoffier') for l in tl.labels])
    after = np.asarray(tl.arrays['t']) > np.asarray(tl.arrays['t'])[esc].min() + 1e-6
    # Two Cryo members (Escoffier, Odette): +10% on Cryo hits once her first Skill has hit, nothing on Electro.
    assert np.allclose(gain[(el == CRYO) & after], 0.10)
    assert np.allclose(gain[el == ELECTRO], 0.0)


def test_team_rules():
    assert 'Escoffier' in PROTECTORS
    for carry in ('Sandrone', 'Tsaritsa', 'Mitya'):
        assert any('Escoffier' in c for c in compositions(carry))


def test_c2_cold_dish_stacks():
    """C2: each Skill tap gives 5 stacks for 15 s, used only by the on-field character's own Cryo talent hits (not
    Escoffier's, not Stellar reaction DMG); C0 uses none."""
    from gdu.constants import GROUP, TALENT
    from gdu.rotation import default_plan
    team = sorted([Member('Escoffier', 2, False), Member('Odette', 2, False), Member('Sandrone', 0, False), Member('Yae', 1, False)],
                  key=lambda m: m.name)
    tl = Simulator(team, default_plan(team), BASELINE).run()
    a = tl.arrays
    used = np.flatnonzero(a['esc_c2'] > 0)
    assert len(used) > 0 and np.allclose(a['esc_c2'][used], character('Escoffier')['constellations']['c2_atk_ratio'])
    esc = tl.names.index('Escoffier')
    assert all(a['owner'][i] != esc and a['owner'][i] == a['active_owner'][i] for i in used)
    assert all(a['kind'][i] == TALENT and a['element'][i] == CRYO and a['group'][i] in (GROUP['na'], GROUP['skill'], GROUP['burst'])
               for i in used)
    taps = sorted(t for n, k, t in tl.casts if n == 'Escoffier' and k == 'skill')
    for start in taps:
        window = [i for i in used if start <= a['t'][i] < start + 15.]
        assert len(window) <= 5
    team0 = [Member(m.name, 0, False) if m.name == 'Escoffier' else m for m in team]
    assert not (Simulator(team0, default_plan(team0), BASELINE).run().arrays['esc_c2'] > 0).any()


def test_symphonist_of_scents_healing_buff():
    from gdu.characters import char_gold
    from gdu.evaluate import Gear
    from gdu.optimizer import FightContext, initial_gear
    from gdu.rotation import default_plan

    assert character('Escoffier')['signature'] == 'Symphonist of Scents'
    assert char_gold('Escoffier', 0, True) == 2

    team = sorted([Member('Escoffier', 0, True), Member('Odette', 2, False), Member('Sandrone', 0, False), Member('Yae', 1, False)],
                  key=lambda m: m.name)
    ctx = FightContext(team, default_plan(team), BASELINE)
    ei = ctx.names.index('Escoffier')
    si = ctx.names.index('Sandrone')
    gear_fav = initial_gear(ctx)
    gear_fav[ei] = Gear('Favonius Lance', gear_fav[ei].artifact_set, gear_fav[ei].sands, gear_fav[ei].goblet, gear_fav[ei].circlet, dict(gear_fav[ei].rolls))
    gear_sym = list(gear_fav)
    gear_sym[ei] = Gear('Symphonist of Scents', gear_fav[ei].artifact_set, gear_fav[ei].sands, gear_fav[ei].goblet, gear_fav[ei].circlet, dict(gear_fav[ei].rolls))

    ev = ctx.ev(gear_sym)
    tl = ev.tl
    a = tl.arrays
    t = a['t']
    out_fav, _ = ev.stat_arrays(gear_fav)
    out_sym, _ = ev.stat_arrays(gear_sym)
    burst_hit = min(x for x in [c + character('Escoffier')['timings']['burst_hit_s'] for n, act, c in tl.casts if n == 'Escoffier' and act == 'burst'])

    before_off = (t < burst_hit) & (a['active_owner'] != ei)
    assert np.allclose((out_sym['Escoffier']['atk_pct'] - out_fav['Escoffier']['atk_pct'])[before_off], 0.24)
    assert np.allclose((out_sym['Sandrone']['atk_pct'] - out_fav['Sandrone']['atk_pct'])[t < burst_hit], 0.0)

    healed_active = (t >= burst_hit) & (t <= burst_hit + 12.0) & (a['active_owner'] == si)
    assert healed_active.any()
    assert np.allclose((out_sym['Escoffier']['atk_pct'] - out_fav['Escoffier']['atk_pct'])[healed_active], 0.56)
    assert np.allclose((out_sym['Sandrone']['atk_pct'] - out_fav['Sandrone']['atk_pct'])[healed_active], 0.32)
