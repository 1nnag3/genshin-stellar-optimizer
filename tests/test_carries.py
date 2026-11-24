"""On-field Wriothesley, Cyno and Cryo Traveler (kits/carries.py)."""
import numpy as np

from gdu.optimizer import plan_from_key, plan_key
from gdu.rotation import Member, STELLAR, carry_plan, simulate


def team(carry, extra):
    return [Member(carry, 6 if carry == 'CMC' else 0, False)] + [Member(n, c, False) for n, c in extra]


def run(carry, extra, **kw):
    ms = team(carry, extra)
    plan = carry_plan(ms, carry)
    for k, v in kw.items():
        setattr(plan, k, v)
    return simulate(ms, plan)


SUPPORTS = [('Tsaritsa', 2), ('Odette', 2), ('Danica', 0)]


def labels(tl, carry):
    i = tl.names.index(carry)
    return [str(l) for l, o in zip(tl.labels, tl.arrays['owner']) if int(o) == i]


def test_plan_key_keeps_carry_fields():
    p = carry_plan(team('Cyno', SUPPORTS), 'Cyno')
    p.carry_field_s = 9.
    p.cyno_wait_endseer = False
    q = plan_from_key(plan_key(p))
    assert (q.carry_mode, q.carry_field_s, q.cyno_wait_endseer) == ('Cyno', 9., False)


def test_wriothesley_converts_strikes_only_in_field():
    tl = run('Wriothesley', SUPPORTS)
    a = tl.arrays
    i = tl.names.index('Wriothesley')
    own = a['owner'] == i
    stellar = own & (a['kind'] == STELLAR)
    assert stellar.sum() > 10
    assert np.all(a['in_field'][stellar] == 1)
    names = set(labels(tl, 'Wriothesley'))
    assert 'Wriothesley: Luster: Vaulting Fist' in names
    assert tl.hp_changes['Wriothesley']


def test_wriothesley_hp_stays_in_range():
    ms = team('Wriothesley', SUPPORTS)
    from gdu.rotation import Simulator
    sim = Simulator(ms, carry_plan(ms, 'Wriothesley'))
    lows = []
    orig = sim.wr_change_hp
    def spy(t, d):
        out = orig(t, d)
        lows.append(sim.wr_hp)
        return out
    sim.wr_change_hp = spy
    sim.run()
    assert min(lows) > .45 and max(lows) <= 1.0


def test_cyno_starsame_bolts_in_field():
    tl = run('Cyno', [('Tsaritsa', 2), ('Yae', 1), ('Danica', 0)])
    names = labels(tl, 'Cyno')
    assert any('Starsame' in n for n in names)
    assert any('Mortuary Rite' in n for n in names)


def test_cmc_field_fires_crystals_and_flat_bonus():
    tl = run('CMC', SUPPORTS)
    names = labels(tl, 'CMC')
    assert names.count('CMC: Ice crystal (coordinated)') > 20
    a = tl.arrays
    i = tl.names.index('CMC')
    n1 = (a['owner'] == i) & np.array([str(l) == 'CMC: N1' for l in tl.labels])
    assert np.allclose(a['mv_atk'][n1], .879 + .8)


def test_silver_light_em_from_skill_uses():
    from gdu.weapons import weapon_effects, weapons_for
    assert 'Silver Light' in weapons_for('Odette', False) and 'New Bough' in weapons_for('Odette', False)
    ms = [Member('Sandrone', 0, False), Member('Odette', 2, False), Member('Tsaritsa', 2, False), Member('Danica', 0, False)]
    from gdu.rotation import default_plan
    tl = simulate(ms, default_plan(ms))
    fx = weapon_effects(tl, tl.names.index('Odette'), 'Odette', 'Silver Light', True)
    assert fx['em'].max() == 208 and fx['em'].min() >= 0


def test_banner_four_stars_in_generic_at_r1():
    # Generic mode includes weapon-banner four-stars at R1 (user, 2026-11-23); the switch still turns them off.
    import gdu.weapons as W
    from gdu.weapons import weapons_for, refinement, weapon_data, breezeborne_mask
    assert 'Breezeborne Refrain' in weapons_for('Tsaritsa', False) and refinement(weapon_data('New Bough')) == 1
    W.BANNER_4STAR_R1 = False
    try:
        assert 'Breezeborne Refrain' not in weapons_for('Tsaritsa', False)
    finally:
        W.BANNER_4STAR_R1 = True
    ms = [Member('Sandrone', 0, False), Member('Odette', 2, False), Member('Tsaritsa', 2, False), Member('Danica', 0, False)]
    from gdu.rotation import default_plan
    tl = simulate(ms, default_plan(ms))
    mask = breezeborne_mask(tl, tl.names.index('Tsaritsa'), weapon_data('Breezeborne Refrain')['effect'])
    assert 0 < mask.mean() < 1
