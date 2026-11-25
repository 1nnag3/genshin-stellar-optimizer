"""Danica as a support (Defense Maid). The on-field Battle Maid carry was removed on 2026-11-24 (user: not a useful team)."""
import sys
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from gdu.account import MITYA_POOL, SANDRONE_POOL, TSARITSA_POOL, compositions
from gdu.rotation import Member, Simulator, default_plan


def team(c=0, others=('Sandrone', 'Odette', 'Yae')):
    cons = {'Odette': 2, 'Tsaritsa': 2, 'Yae': 1, 'Sandrone': 0, 'Qiqi': 2}
    return sorted([Member('Danica', c)] + [Member(n, cons.get(n, 0)) for n in others], key=lambda m: m.name)


def test_danica_is_a_support_not_a_carry():
    with pytest.raises(KeyError):
        compositions('Danica')
    assert all('Danica' in p for p in (SANDRONE_POOL, TSARITSA_POOL, MITYA_POOL))
    import gdu.rotation as R
    assert not hasattr(R, 'danica_plan')


def test_defense_maid_has_no_on_field_attacks():
    m = team()
    s = Simulator(m, default_plan(m))
    tl = s.run()
    assert not any('On-Field E2' in l or 'Anchor N' in l for l in tl.labels)
    assert any('Entry Skill E2' in l for l in tl.labels)


def test_c2_party_stack_is_80_percent_with_no_bonus_stack():
    # V3 beta C2: 10 stacks, +80% of Danica's ATK each, and the old extra stack per 6 used is gone.
    members = team(2)
    s = Simulator(members, default_plan(members))
    s.toast = {n: 10 for n in s.names}
    other = next(n for n in s.names if n != 'Danica')
    for _ in range(6):
        row = {'t': 1.}
        s.consume_toast(other, row)
        assert row['toast'] == pytest.approx(.8)
    assert s.toast[other] == 4 and all(s.toast[n] == 10 for n in s.names if n != other)
