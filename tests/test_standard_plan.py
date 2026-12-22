"""Check the one simple rotation used to compare gear, teams and pulls. No files are read or written."""
import pytest

from gdu.rotation import WHEN_AVAILABLE, Member, Plan, burst_when_ready, standard_plan

TEAMS = [(('Danica', 'Qiqi', 'Sandrone', 'Yae'), 'Sandrone'), (('Alyosha', 'Diona', 'Odette', 'Tsaritsa'), 'Tsaritsa'),
         (('CMC', 'Mitya', 'Odette', 'Valeriy'), 'Mitya'), (('CMC', 'Qiqi', 'Vesna', 'Vody'), 'Vesna')]


@pytest.mark.parametrize('names, carry', TEAMS)
def test_standard_plan_puts_the_carry_last_and_never_requires_a_burst(names, carry):
    plan = standard_plan([Member(n, 6 if n in ('CMC', 'Alyosha', 'Valeriy', 'Diona') else 2) for n in names])
    assert plan.order[-1] == carry
    assert set(plan.q_every) == set(names)
    assert set(plan.q_every.values()) <= {0, WHEN_AVAILABLE}


def test_burst_when_ready_covers_names_without_a_cadence_and_keeps_skips():
    plan = Plan(['Odette', 'Yae', 'Sandrone'], [4, 4], {'Odette': 2, 'Yae': 0})
    ready = burst_when_ready(plan)
    assert ready.q_every == {'Odette': WHEN_AVAILABLE, 'Yae': 0, 'Sandrone': WHEN_AVAILABLE}
    assert ready.ca_beams == [4, 4] and plan.q_every == {'Odette': 2, 'Yae': 0}
