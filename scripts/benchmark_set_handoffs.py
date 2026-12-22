"""Benchmark inventory set handoffs on synthetic Account-mode teams. Print results only.

python scripts/benchmark_set_handoffs.py
python scripts/benchmark_set_handoffs.py --good data/account/equipped_good.json

The optional GOOD file supplies only artifact stock. Team, refinements, talents
and weapons remain synthetic. Both arms run the same inventory search budget
and a 120s zero-Energy fight. Compare fixed rotation and weapons to isolate the
cost of coordinating artifacts. Use --rotations to include rotation trials.
"""
import argparse
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
import json
from pathlib import Path
from statistics import median
import sys
from time import perf_counter, process_time
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

from gdu import owned

# The engine populates legacy weapon snapshots at import. Keep those isolated
# from local account files too, before installing each worker's synthetic data.
with patch.object(owned, 'weapons', lambda: {}):
    from gdu import inventory as inv, optimizer
    from gdu.rotation import BASELINE, Member, WHEN_AVAILABLE, default_plan
    from gdu.unified_pipeline import lower_priority


def synthetic_stock(members, reverse):
    """Simulated five-star gear. No pieces are free before a coordinated move."""
    sets = ['TenacityOfTheMillelith', 'DisenchantmentInDeepShadow', 'HeartOfTheFurnace', 'GoldenTroupe']
    if reverse:
        sets[0], sets[2] = sets[2], sets[0]
    pieces = []
    for m, key in zip(members, sets):
        hp = key == 'TenacityOfTheMillelith'
        mains = ('hp', 'atk', 'hp_', 'hp_', 'hp_') if hp else ('hp', 'atk', 'atk_', 'atk_', 'critRate_')
        for slot, main in zip(inv.SLOTS, mains):
            subs = [dict(key='critDMG_', value=12.4), dict(key='enerRech_', value=5.2)]
            pieces.append(dict(id=key + slot, slotKey=slot, mainStatKey=main, rarity=5, level=20,
                               substats=subs, location=inv.location_key(m.name), setKey=key))
    return {'artifacts': pieces}


def run(job):
    args, index, repetition = job
    members = [Member('Odette', 2), Member('Sandrone', 2, True), Member('Vody', 2, True), Member('Yae', 1)]
    weapons = ['The Flute', 'A Teaspoon of Transcendence', 'Hymn of the Maelstrom', 'The Widsith']
    refs = dict(zip(weapons, [5, 1, 1, 5]))
    copies = dict.fromkeys(weapons, 1)
    if args.good:
        stock = json.loads(args.good.read_text(encoding='utf-8-sig'))
    else:
        stock = synthetic_stock(members, index >= 2)
    scenario = replace(BASELINE, account=True, boss='Guardian' if index % 2 else '')
    plan = replace(default_plan(members), q_every=dict(Odette=WHEN_AVAILABLE, Sandrone=WHEN_AVAILABLE,
                                                     Vody=WHEN_AVAILABLE, Yae=0))
    if index >= 2 and args.good:
        plan = replace(plan, q_every={m.name: 0 for m in members})
    output = {}
    with patch.multiple(owned, talents=lambda: {}, weapons=lambda: refs, weapon_copies=lambda: copies,
                        copies_at_refinement=lambda: copies, characters=lambda: {}):
        for enabled in ([True, False] if repetition % 2 else [False, True]):
            optimizer._timeline.cache_clear()
            started = perf_counter()
            cpu = process_time()
            result = inv.optimise_joint(members, plan, scenario, stock, weapons, fixed_weapons=True,
                                        fixed_rotation=not args.rotations, set_handoffs=enabled)
            output[enabled] = result['dps'], perf_counter() - started, process_time() - cpu, result['evaluations']
    return index, output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--good', type=Path)
    parser.add_argument('--rotations', action='store_true')
    parser.add_argument('--repeats', type=int, default=4)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error('--repeats must be positive')
    jobs = [(args, index, repeat) for repeat in range(args.repeats) for index in range(4)]
    with ProcessPoolExecutor(max_workers=8, initializer=lower_priority) as pool:
        results = list(pool.map(run, jobs))
    print('Account mode, median seconds, score in DPS (boss HP / kill time on clears)')
    print('Handoffs   Score       Wall        CPU   Evals')
    for index in range(4):
        rows = [row for i, row in results if i == index]
        arm = ['flex', 'no bursts'] if args.good else ['misplaced', 'reversed']
        print(arm[index // 2], 'Guardian' if index % 2 else 'dummy')
        for enabled in (False, True):
            scores, times, cpus, evaluations = zip(*(r[enabled] for r in rows))
            print(f'  {str(enabled):5} {median(scores):10.2f} {median(times):7.3f}s {median(cpus):8.3f}s '
                  f'{median(evaluations):6.0f}')


if __name__ == '__main__':
    main()
