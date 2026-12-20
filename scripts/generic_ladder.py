"""Generic ladder: the best team per carry (Sandrone, Vesna, on-field Tsaritsa, on-field Mitya, Mizuki) at every gold level from
1 to 12, from scratch (Generic mode). Runs scripts/best_team_by_gold.py once per gold level, then collects the results
into app/data/generic_ladder.json. That file is local (git-ignored), a sanity check of the model across gold levels;
the app's Best Teams page shows it only where it has been built.

Each level reuses earlier results as seeds, so re-running is mostly re-refining. Levels whose result files already exist
are skipped unless --redo. Writes results/unified/best_team_by_gold/targets_<carry>_ladder_<g>g.json and
app/data/generic_ladder.json. Search-limited: a longer --minutes can find a little more.

    python scripts/generic_ladder.py                       # 1-12 gold, all five carries, up to 6 minutes per carry and level
    python scripts/generic_ladder.py --gold 9-12 --minutes 10
    python scripts/generic_ladder.py --collect             # only rebuild app/data/generic_ladder.json from the result files
    python scripts/generic_ladder.py --update --redo --minutes 3   # after a model change: re-refine the earlier winners only
"""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from gdu.data import write_json_atomic

RESULTS = ROOT / 'results/unified/best_team_by_gold'
OUT = ROOT / 'app/data/generic_ladder.json'
CARRIES = ('Sandrone', 'Vesna', 'Tsaritsa', 'Mitya', 'Mizuki')


def result_file(carry, gold):
    return RESULTS / f'targets_{carry}_ladder_{gold}g.json'


def golds(text):
    lo, _, hi = text.partition('-')
    return list(range(int(lo), int(hi or lo) + 1))


def collect(carries=CARRIES, levels=range(1, 13)):
    """The best build and the next four teams per carry and gold level, from the ladder result files.

    Carries not in `carries` keep their entries from the existing ladder file, so a run for one carry doesn't drop the others."""
    rows = {}
    if OUT.exists():
        old = json.loads(OUT.read_text(encoding='utf-8')).get('carries', {})
        rows = {c: v for c, v in old.items() if c not in carries}
    for carry in carries:
        for g in levels:
            f = result_file(carry, g)
            if not f.exists():
                continue
            d = json.loads(f.read_text(encoding='utf-8'))
            top = sorted(d.values(), key=lambda r: -r['dps'])[:5]
            if not top:
                continue
            best = top[0]
            rows.setdefault(carry, {})[str(g)] = dict(
                dps=best['dps'], members=best['members'], gear=best['gear'], plan=best['plan'],
                runners_up=[dict(dps=r['dps'], members=r['members']) for r in top[1:]])
    rows = {c: rows[c] for c in sorted(rows, key=lambda c: CARRIES.index(c) if c in CARRIES else len(CARRIES))}
    data = dict(built=time.strftime('%Y-%m-%d %H:%M'), mode='generic',
                rules='Generic mode (scripts/carry_ladder.py, gdu.account): gold from scratch, talents 10, Stygian fight '
                      '(120 s from 0 Energy), every team protected, on-field Tsaritsa up to C6.',
                carries=rows)
    write_json_atomic(OUT, data)
    return data


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--gold', default='1-12')
    p.add_argument('--carries', default=','.join(CARRIES))
    p.add_argument('--minutes', type=float, default=6.)
    p.add_argument('--redo', action='store_true')
    p.add_argument('--collect', action='store_true')
    p.add_argument('--update', action='store_true',
                   help='after a model change: skip the screen and re-refine the earlier best builds and their one-gold upgrades '
                        '(much faster; run a full search now and then to catch new teams)')
    p.add_argument('--patience', type=int, default=None, help='restarts in a row without a 0.1%% gain before stopping (default 24)')
    a = p.parse_args()
    carries = a.carries.split(',')
    if not a.collect:
        for g in golds(a.gold):
            todo = [c for c in carries if a.redo or not result_file(c, g).exists()]
            if not todo:
                print(f'{g} gold: already done', flush=True)
                continue
            t0 = time.time()
            cmd = [sys.executable, '-u', '-W', 'ignore', str(ROOT / 'scripts/best_team_by_gold.py'), '--carries', ','.join(todo),
                   '--gold', str(g), '--minutes', str(a.minutes), '--suffix', f'_ladder_{g}g', '--tsaritsa-c6',
                   '--patience', str(a.patience or 24)] + (['--update'] if a.update else [])
            print(f'{g} gold: {", ".join(todo)}', flush=True)
            subprocess.run(cmd, cwd=ROOT, check=True)
            collect(carries)
            print(f'{g} gold done in {time.time() - t0:.0f}s', flush=True)
    data = collect(carries)
    print('Gold  ' + ''.join(f'{c:>12s}' for c in carries))
    for g in range(1, 13):
        print(f'{g:>4}  ' + ''.join(f"{data['carries'].get(c, {}).get(str(g), {}).get('dps', 0):>12,.0f}" for c in carries))
