"""Time Generic Shellspinner replays on identical 120 s cold starts. Print results only.

    python scripts/benchmark_shellspinner.py
    python scripts/benchmark_shellspinner.py --before src/gdu/stygian.py.bak_shellspinner_1220

The optional comparison imports a trusted local copy of the old boss module
(e.g. src/gdu/stygian.py at d2108e0). Both use the same fixed gear and timeline.
Timed work includes all damage calculations and the boss phases, excluding the
shared simulation. No gear or rotation search, account input or file output.
"""
import argparse
from dataclasses import replace
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path
from statistics import median
import sys
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

from gdu import stygian
from gdu.optimizer import FightContext, initial_gear
from gdu.rotation import BASELINE, Member, WHEN_AVAILABLE, default_plan, mizuki_plan
from gdu.unified_pipeline import lower_priority


def previous(path):
    """Import a second version alongside the current one so both share the same engine."""
    loader = SourceFileLoader('gdu._before', str(path))
    mod = module_from_spec(spec_from_loader(loader.name, loader))
    sys.modules[loader.name] = mod
    loader.exec_module(mod)
    return mod


def fixed_fight(carry):
    fourth = Member('Yae', 1) if carry == 'Sandrone' else Member('CMC', 6)
    members = [Member('Odette', 2), Member(carry, 0 if carry == 'Mizuki' else 2, True), Member('Vody', 2, True), fourth]
    members.sort(key=lambda m: m.name)
    plan = mizuki_plan(members) if carry == 'Mizuki' else default_plan(members)
    plan.q_every = {m.name: 0 if m == fourth else WHEN_AVAILABLE for m in members}
    ctx = FightContext(members, plan, replace(BASELINE, boss='Shellspinner'))
    gear = initial_gear(ctx)
    ev = ctx.ev(gear)
    if not ev.burst_factor():
        raise ValueError(f'{carry} no longer meets Burst requirements')
    return ev, gear


def benchmark(carry, models):
    ev, gear = fixed_fight(carry)
    timings = {name: [] for name in models}
    for name, model in models.items():
        result = model.shellspinner(ev, gear)
        share = result['damage'] / model.Shellspinner.hp
        outcome = f"{result['kill']:.2f} s" if result['kill'] is not None else f"{share:.1%} in 120 s"
        print(f"{carry} {name}: {outcome}, {result['cycles']} interruptions")
    for repeat in range(10):
        for name in (models if repeat % 2 else reversed(models)):
            start = perf_counter()
            for _ in range(10):
                models[name].shellspinner(ev, gear)
            timings[name].append((perf_counter() - start) / 10)
    for name, samples in timings.items():
        print(f'{carry} {name}: {1000 * median(samples):.3f} ms per boss replay')


if __name__ == '__main__':
    lower_priority()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--before', type=Path, help='Trusted local Python source for the previous boss model')
    args = parser.parse_args()
    models = {'before': previous(args.before)} if args.before else {}
    models['current'] = stygian
    for carry in ('Sandrone', 'Vesna', 'Mizuki'):
        benchmark(carry, models)
