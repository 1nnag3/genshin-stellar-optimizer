"""Rank each carry's non-signature weapons, artifact sets and main stats on the engine, for the search's starting gear.

Reads the refined Generic builds in data/account/generic_ladder.json (every carry, 1-12 gold). For each build it swaps the
carry's gear and scores the fight, everything else unchanged (team, plan, the other three characters' gear):
1. weapon: every weapon of the carry's type in data/unified/weapons/weapons.json, other characters' signatures included
   (an account can own them) and the carry's own signature left out, substats re-spread with optimizer.quick_rolls;
2. artifact set: every set for the carry's element (optimizer.SETS_BY_ELEMENT), on the best weapon;
3. main stats: every sands / goblet / circlet in carry_ladder.stat_options, on the best weapon and set.
Missed Bursts are not disallowed (require_bursts off), so a weapon's Energy shows up as Bursts cast or missed.
Scores are relative to the best option on the same build, averaged over builds. Generic refinements (four-stars R5,
standard five-stars R1) apply, so on an account the order is a starting point, not a verdict.

Writes data/unified/mechanics/carry_start_gear.json (the old one is kept as *.bak_<time>), which carry_ladder.start_gear
reads: the carry starts the screen with the first listed weapon the account owns and has a copy free for, and with the
listed set and main stats. Prints the tables.

    python scripts/rank_carry_weapons.py
    python scripts/rank_carry_weapons.py --carries Tsaritsa,Sandrone
"""
import argparse
import copy
import json
import shutil
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'scripts'), str(ROOT / 'src')]
import carry_ladder as L
from gdu.constants import ELEMENT
from gdu.evaluate import Gear
from gdu.optimizer import FightContext, SETS_BY_ELEMENT, normalize_gear, quick_rolls
from gdu.rotation import Plan
from gdu.unified_pipeline import lower_priority
from gdu.data import character
from gdu.weapons import _weapons, signature_of

LADDER = ROOT / 'data/account/generic_ladder.json'
OUT = ROOT / 'data/unified/mechanics/carry_start_gear.json'
SC = replace(L.SC, require_bursts=False)


def setup(carry, rec):
    """Members (sorted like carry_ladder.team_of), plan, gear and the carry's index for one ladder build."""
    ms = L.team_of([tuple(x) for x in rec['members']])
    names = [tuple(x)[0] for x in rec['members']]
    gear = [normalize_gear(Gear(**rec['gear'][names.index(m.name)])) for m in ms]
    i = [m.name for m in ms].index(carry)
    return ms, Plan(**rec['plan']), gear, i


def score(ms, plan, gear, i, **change):
    trial = list(gear)
    g = replace(copy.deepcopy(gear[i]), **change)
    quick_rolls(g, name=ms[i].name)
    trial[i] = normalize_gear(g)
    return FightContext(ms, plan, SC).dps(trial)


def candidates(carry):
    """Every weapon of the carry's type, except the carry's own signature."""
    table = _weapons()
    wtype = character(carry)['weapon_type']
    out = [w['name'] for w in table['alternatives'] if w['type'] == wtype]
    out += [w for w, d in table['signature_weapons'].items() if d['type'] == wtype and w not in out]
    return [w for w in out if w != signature_of(carry)]


def rank_build(job):
    """Relative scores of every weapon, then set, then main-stat choice on one build."""
    lower_priority()
    carry, level, rec = job
    ms, plan, gear, i = setup(carry, rec)
    weapons = candidates(carry)
    w_score = {w: score(ms, plan, gear, i, weapon=w) for w in weapons}
    best_w = max(w_score, key=w_score.get)
    sets = SETS_BY_ELEMENT[ELEMENT[carry]]
    s_score = {s: score(ms, plan, gear, i, weapon=best_w, artifact_set=s) for s in sets}
    best_s = max(s_score, key=s_score.get)
    m_score = {}
    for sands in L.stat_options(carry, 'sands'):
        for goblet in L.stat_options(carry, 'goblet'):
            for circlet in L.stat_options(carry, 'circlet'):
                m_score[(sands, goblet, circlet)] = score(ms, plan, gear, i, weapon=best_w, artifact_set=best_s,
                                                         sands=sands, goblet=goblet, circlet=circlet)

    def rel(d):
        top = max(d.values())
        return {k: v / top for k, v in d.items()}

    return carry, level, rel(w_score), rel(s_score), {'/'.join(k): v for k, v in rel(m_score).items()}


def mean(rows, key):
    out = {}
    for r in rows:
        for k, v in r[key].items():
            out.setdefault(k, []).append(v)
    return sorted(((k, sum(v) / len(v)) for k, v in out.items()), key=lambda kv: -kv[1])


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--carries', default='Sandrone,Vesna,Tsaritsa,Mitya,Mizuki')
    a = p.parse_args()
    carries = a.carries.split(',')
    ladder = json.loads(LADDER.read_text(encoding='utf-8'))['carries']
    jobs = [(c, lv, rec) for c in carries for lv, rec in ladder[c].items()]
    with ProcessPoolExecutor(8) as ex:
        rows = list(ex.map(rank_build, jobs))
    data = json.loads(OUT.read_text(encoding='utf-8')) if OUT.exists() else {}
    if OUT.exists():
        shutil.copy(OUT, OUT.with_name(OUT.name + '.bak_' + time.strftime('%Y%m%d_%H%M%S')))
    for c in carries:
        rs = [{'w': w, 's': s, 'm': m} for cc, _, w, s, m in rows if cc == c]
        weapons = mean(rs, 'w')
        sets = mean(rs, 's')
        mains = mean(rs, 'm')
        sands, goblet, circlet = mains[0][0].split('/')
        data[c] = {
            'weapons': [w for w, _ in weapons],
            'weapon_scores': {w: round(v, 4) for w, v in weapons},
            'artifact_set': sets[0][0],
            'set_scores': {s: round(v, 4) for s, v in sets},
            'sands': sands,
            'goblet': goblet,
            'circlet': circlet,
            'source': f'scripts/rank_carry_weapons.py on the {len(rs)} refined builds in data/account/generic_ladder.json '
                      f'(built {json.loads(LADDER.read_text(encoding="utf-8"))["built"]}), {time.strftime("%Y-%m-%d")}',
            'confidence': 'inferred',
            'confidence_note': 'model_ranking',
        }
        print(f'\n{c} ({len(rs)} builds)')
        print('  weapons: ' + ', '.join(f'{w} {v:.3f}' for w, v in weapons))
        print('  sets:    ' + ', '.join(f'{s} {v:.3f}' for s, v in sets[:5]))
        print('  mains:   ' + ', '.join(f'{m} {v:.3f}' for m, v in mains[:5]))
    data['_note'] = ('Starting gear for each carry in the team search screen (carry_ladder.start_gear): the first weapon in '
                     '"weapons" that the account owns with a copy free, plus the set and main stats. Scores are dps relative '
                     'to the best option on the same build, averaged over builds. Signature weapons are left out: a team '
                     'that buys the signature starts with it. Written by scripts/rank_carry_weapons.py.')
    OUT.write_text(json.dumps(data, indent=1) + '\n', encoding='utf-8')
    print(f'\nWrote {OUT.relative_to(ROOT)}')


if __name__ == '__main__':
    main()
