"""Check fixed-build timing reports from in-memory Generic calculator builds. Writes no files."""
from dataclasses import asdict
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
import engine as E
from gdu import optimizer as opt
from gdu.rotation import Member, WHEN_AVAILABLE, default_plan


def test_calculator_replays_selected_build_and_boss_without_equipment_changes():
    members = [Member('Alyosha', 6), Member('Odette', 2), Member('Sandrone', 0, True), Member('Yae', 1)]
    plan = default_plan(members)
    plan.q_every = dict(Alyosha=WHEN_AVAILABLE, Odette=0, Sandrone=WHEN_AVAILABLE, Yae=0)
    ctx = opt.FightContext(members, plan, E.GENERIC)
    gear = opt.initial_gear(ctx)
    build = dict(members=[[m.name, m.cons, m.signature] for m in members], mode='generic',
                 plan=asdict(plan), gear=[asdict(g) for g in gear])
    dummy = E.timing_report(build)
    assert dummy.nominal.score == pytest.approx(ctx.ev(gear).dps(gear))
    assert dummy.worst_score > 0.
    assert not dummy.reliable
    boss = E.timing_report(build, 'Guardian')
    assert boss.nominal.kill == pytest.approx(E.boss_time(build, 'Guardian')[0])
    assert boss.worst_score == 0.
    assert build['gear'] == [asdict(g) for g in gear]
