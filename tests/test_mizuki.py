"""Yumemizuki Mizuki (2026-11-24): kit hit counts, Anemo application, energy, buffs, team rules and one team score."""
from dataclasses import replace

import numpy as np

from gdu.constants import ANEMO, ELEMENT, STELLAR, SWIRL_REACTION
from gdu.data import character
from gdu.optimizer import FightContext, initial_gear
from gdu.rotation import BASELINE, Member, Simulator, mizuki_plan


def _sim(members, energy=None):
    ms = sorted(members, key=lambda m: m.name)
    return Simulator(ms, mizuki_plan(ms), BASELINE, energy).run()


def _first_dreamdrifter(tl):
    start, end, _ = next(s for s in tl.on_field if s[2] == 'Mizuki')
    rows = [i for i, l in enumerate(tl.labels) if l.startswith('Mizuki: Dreamdrifter') and start <= tl.arrays['t'][i] < end]
    return start, end, rows


def test_kit_data_is_labelled():
    c = character('Mizuki')
    assert ELEMENT['Mizuki'] == ANEMO and c['weapon_type'] == 'catalyst' and c['energy_cost'] == 60
    assert c['talents_lv10']['skill_dot'] == 0.8084 and c['skill']['stellar_swirl_bonus_per_100_em'] == 0.045
    assert c['confidence'] == 'meropide' and 'meropide' in c['source']
    assert 'note' in c['timings_assumed']


def test_dreamdrifter_without_cryo_is_seven_hits_four_applications():
    # No Cryo, Hydro or Electro: nothing to swirl, so no A1 extension (meropide: 7 hits, 4 applications in 5 s).
    tl = _sim([Member('Mizuki'), Member('Faruzan', 6)])
    start, end, rows = _first_dreamdrifter(tl)
    assert abs((end - start) - 5.) < 1e-6
    assert len(rows) == 7
    assert int(tl.arrays['applied'][rows].sum()) == 4


def test_dreamdrifter_with_cryo_extends_twice():
    # With Cryo to swirl, A1 extends Dreamdrifter twice to 10 s (meropide: 14 hits, 7 applications).
    tl = _sim([Member('Mizuki'), Member('Odette'), Member('CMC', 6), Member('Qiqi', 2)])
    start, end, rows = _first_dreamdrifter(tl)
    assert abs((end - start) - 10.) < 1e-6
    assert len(rows) == 14
    assert int(tl.arrays['applied'][rows].sum()) == 7
    a = tl.arrays
    mi = tl.names.index('Mizuki')
    triggers = (a['kind'] == SWIRL_REACTION) & (a['t'] >= start) & (a['t'] < end)
    assert triggers.sum() >= 3
    assert all('Mizuki' in c for c, k in zip(tl.contributors, triggers) if k)
    # The boosted hit in Radiance: Stellar Swirl adds direct Stellar Swirl damage that applies no element.
    extra = np.array([l == 'Mizuki: Radiance extra' for l in tl.labels])
    assert extra.any() and (a['kind'][extra] == STELLAR).all() and (a['reaction'][extra] == 1).all()
    assert a['applied'][extra].sum() == 0 and (a['owner'][extra] == mi).all()


def test_particles_capped_at_four_per_dreamdrifter():
    tl = _sim([Member('Mizuki'), Member('Odette'), Member('CMC', 6), Member('Qiqi', 2)])
    start, end, _ = _first_dreamdrifter(tl)
    made = [p for p in tl.particles if p[1] == 'Mizuki' and start <= p[0] < end + 2.]
    assert sum(p[2] for p in made) == 4.


def test_burst_makes_eight_snacks_and_c4_energy():
    ms = sorted([Member('Mizuki', 4), Member('Odette'), Member('CMC', 6), Member('Qiqi', 2)], key=lambda m: m.name)
    tl = Simulator(ms, mizuki_plan(ms), replace(BASELINE, start_full_energy=True),
                   {m.name: (1.6, None) for m in ms}).run()
    bursts = [x for x in tl.casts if x[0] == 'Mizuki' and x[1] == 'burst']
    assert bursts
    b = bursts[0][2]
    snacks = [t for t, l in zip(tl.arrays['t'], tl.labels) if l == 'Mizuki: Munen Shockwave' and b < t <= b + 16.]
    assert len(snacks) == 8
    c4 = tl.energy_by_source.get(('Mizuki', 'Mizuki C4'), 0.)
    assert 0 < c4 <= 5 * 4 * len(bursts)


def test_team_scores_and_buffs():
    ms = sorted([Member('Mizuki'), Member('Odette'), Member('CMC', 6), Member('Vody')], key=lambda m: m.name)
    ctx = FightContext(ms, mizuki_plan(ms), replace(BASELINE, free_beams=True))
    g = initial_gear(ctx)
    ev = ctx.ev(g)
    dps = ev.dps(g)
    assert 60_000 < dps < 250_000
    per = dict(zip(ev.tl.names, ev.character_damage(g).sum(axis=1)))
    assert per['Mizuki'] > 0.2 * sum(per.values())
    stats, _ = ev.stat_arrays(g)
    a = ev.tl.arrays
    dd = a['miz_dd'] == 1
    # Dreamdrifter: the 10% EM share and A4 raise her EM, and party Stellar Swirl damage gets her EM-scaled bonus.
    assert stats['Mizuki']['em'][dd].mean() > stats['Mizuki']['em'][~dd].mean()
    swirl = dd & (a['kind'] == SWIRL_REACTION)
    oi = ev.tl.names.index('Odette')
    assert (stats['Odette']['stellar'][swirl] > a['p_stellar'][oi][swirl]).all()


def test_account_rules(monkeypatch):
    from gdu import account
    owned = {**account.OWNED, 'Mizuki': (3, False)}
    monkeypatch.setattr(account, 'OWNED', owned)
    assert account.member_cost('Mizuki', 3, False) == 0
    assert account.member_cost('Mizuki', 3, True) == 1
    trios = account.compositions('Mizuki')
    assert trios and all(set(t) & account.STELLAR_SWIRL_ENABLERS for t in trios)
    assert account.has_protection(('Mizuki', 'Odette', 'CMC', 'Faruzan'))


def test_generic_gold():
    from gdu.characters import char_gold
    assert char_gold('Mizuki', 0, False) == 0 and char_gold('Mizuki', 0, True) == 1
