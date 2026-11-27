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
