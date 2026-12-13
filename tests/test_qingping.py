"""White Stone triggers, Capture bonuses and live Enlightenment ER in the shared engine."""
from dataclasses import replace

import pytest

from gdu.constants import CRYO, ELECTRO, TALENT
from gdu.optimizer import rotation_er
from gdu.rotation import BASELINE, Member, Plan, Simulator
from gdu.unified_reporting import conditional_er


def _sim(cons=0, *, energy=False, enlightened=False):
    members = [Member('Qingping', cons), Member('Sandrone'), Member('Yae'),
               Member('Pingmo' if enlightened else 'Qiqi')]
    plan = Plan(order=[member.name for member in members], ca_beams=[])
    profile = {member.name: (1., None) for member in members} if energy else None
    sim = Simulator(members, plan, replace(BASELINE, fight_seconds=60.), profile)
    sim.onfield_segments = [(0., 60., 'Qingping')]
    return sim


def _hit(sim, t, name, element):
    sim.push(t, sim.add_hit, t, name, 'Test hit', TALENT, element, 'skill', 1.)
    sim.drive(t)


def _captures(sim):
    return [row for row in sim.tl.rows if row['label'] == 'Qingping: Capture']


def test_capture_uses_separate_active_and_off_field_stone_cooldowns():
    sim = _sim()
    sim.qingping_skill()
    _hit(sim, .2, 'Yae', ELECTRO)
    _hit(sim, .5, 'Qiqi', CRYO)
    _hit(sim, 1.2, 'Qiqi', CRYO)
    assert not _captures(sim)

    _hit(sim, 1.5, 'Qingping', CRYO)
    assert [hit['t'] for hit in _captures(sim)] == [1.5]
    assert _captures(sim)[0]['mv_atk'] == pytest.approx(2.16 + 4.032)
    assert sim.qingping_whites == 0  # Capture does not count itself as an off-field trigger.

    sim.qingping_a4_ready = True
    sim.push(2., sim.qingping_burst)
    sim.drive(2.)
    assert _captures(sim)[1]['mv_atk'] == pytest.approx(2.16 + 4.44)
    sim.qingping_drop_stones(4)
    assert _captures(sim)[2]['mv_atk'] == pytest.approx(2.16)


def test_c1_reset_replaces_board_and_c4_refund_is_flat():
    sim = _sim(4, energy=True)
    sim.qingping_skill()
    assert sim.qingping_board_until == 21.
    sim.drive(6.)
    assert sim.qingping_a1_drops == 3  # Skill hit plus C1 at 3 and 6 seconds.
    assert [event[0] for event in sim.tl.flat_energy if event[3] == 'Qingping C4'] == [0., 6.]
    sim.push(7., sim.qingping_skill)
    sim.drive(10.)
    assert sim.qingping_board_until == 28.
    assert sim.qingping_a1_drops == 2  # The previous board's 9-second event was invalidated.


def test_c6_accord_cap_and_grand_accord_share_reach_live_energy():
    sim = _sim(6, energy=True, enlightened=True)
    sim.qingping_skill()
    sim.qingping_drop_stones(18)
    assert sim.qingping_foresight('Qingping', 0.) == pytest.approx(.36)
    assert sim.qingping_foresight('Pingmo', 0.) == 0.
    sim.grand_accord_until = 30.
    assert sim.qingping_foresight('Pingmo', 0.) == pytest.approx(.27)
    assert sim.qingping_foresight('Yae', 0.) == 0.
    assert sim.qingping_foresight('Qingping', 21.) == 0.
    assert sim.qingping_c2_damage('Qingping', 0.) == pytest.approx(.75)
    sim.gain_energy('Pingmo', 3., 'Test particle', True)
    sim.gain_energy('Pingmo', 2., 'Test refund', False)
    assert sim.ledger.events[-2]['amount'] == pytest.approx(3. * 1.27)
    assert sim.ledger.events[-1]['amount'] == pytest.approx(2.)


def test_temporary_er_is_separate_from_built_er_in_fitting_and_reports():
    sim = _sim(6, energy=True, enlightened=True)
    sim.qingping_skill()
    sim.qingping_drop_stones(18)
    sim.grand_accord_until = 30.
    sim.gain_energy('Pingmo', 40., 'Test particle', True)
    assert not sim.ledger.spend(0., 'Pingmo')
    sim.tl.energy_events = sim.ledger.events
    needed = (55. - 40. * .27) / 40.
    assert rotation_er(sim.tl, 'Pingmo', 1., [(0., 'Pingmo')]) == pytest.approx(needed)

    sim.ledger.events.clear()
    sim.ledger.state['Pingmo'] = 0.
    sim.er['Pingmo'] = 1.20
    sim.ledger.er['Pingmo'] = 1.20
    sim.gain_energy('Pingmo', 40., 'Test particle', True)
    assert sim.ledger.spend(0., 'Pingmo')
    assert conditional_er(sim.tl, 'Pingmo', 1.20) == pytest.approx(needed)


def test_qingping_end_to_end_team_eval_and_accord_share():
    from gdu.evaluate import Gear, TeamEval
    from gdu.rotation import carry_plan, simulate

    members = [Member('Qingping', 6), Member('Hu Tao', 0), Member('Pingmo', 0), Member('Yelan', 0)]
    tl = simulate(members, carry_plan(members, 'Hu Tao'), replace(BASELINE, fight_seconds=25., start_full_energy=True))
    assert any(label == 'Qingping: Capture' for label in tl.labels)
    by_name = {
        'Hu Tao': Gear('Staff of Homa', 'ATK2', 'hp_pct', 'elemental'),
        'Pingmo': Gear('Favonius Lance', 'EoSF'),
        'Qingping': Gear('Favonius Codex', 'GD'),
        'Yelan': Gear('Favonius Warbow', 'EoSF', 'hp_pct', 'elemental'),
    }
    gear = [by_name[n] for n in tl.names]
    dmg = TeamEval(tl).character_damage(gear)
    assert dmg[tl.names.index('Qingping')].sum() > 0.
