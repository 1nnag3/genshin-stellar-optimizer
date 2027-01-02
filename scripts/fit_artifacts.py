"""Fit the real artifacts in a GOOD export to one or more teams, on one standard rotation each (Account mode).

    python scripts/fit_artifacts.py export.json Danica,Qiqi,Sandrone,Yae Odette,Tsaritsa,Vesna,Vody --reserve Flins,Ineffa

For each team a theory build on optimizer.standard_rotation picks weapons and artifact sets, using only sets with real pieces.
Real pieces are then fitted to all teams together, each piece once, favoring the weakest team. The weapons and sets worn
now compete with the theory picks (gdu.translation.optimise_from_theory).

--full runs the joint search on the real pieces of one team instead: slower, sometimes better, on the same rotation.

Constellations, talents and weapon refinements come from the imported account (see AGENTS.md). GDU_ACCOUNT_FILE and
GDU_WEAPONS_FILE point to other account files. Prints the builds and the pieces to move. Writes nothing unless --out
names a JSON file.
"""
import argparse
import json
import sys
import time
from collections import Counter
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from gdu import equipped, inventory, owned, translation
from gdu.account import weapon_copies_available
from gdu.data import weapons as weapon_table
from gdu.optimizer import standard_rotation
from gdu.rotation import BASELINE, Member
from gdu.unified_pipeline import lower_priority
from gdu.weapons import account_weapons


def split(text):
    return [name.strip() for name in text.split(',') if name.strip()]


def team_members(names):
    """Owned constellations and signatures for these characters."""
    roster = owned.characters()
    missing = [n for n in names if n not in roster]
    if missing:
        raise SystemExit(f'Not in the imported account: {", ".join(missing)}. Known names: {", ".join(sorted(roster))}')
    if len(names) != 4 or len(set(names)) != 4:
        raise SystemExit(f'A team needs four different characters: {", ".join(names)}')
    return sorted((Member(n, *roster[n]) for n in names), key=lambda m: m.name)


def locations(name):
    """GOOD locations that mean this character. Exports list the Traveler's gear without an element."""
    return {inventory.location_key(name)} | ({'traveler'} if name == 'CMC' else set())


def worn_weapons(export):
    """GOOD location -> model weapon name, for weapons the engine knows."""
    table = weapon_table()
    names = {equipped.norm(w['name']): w['name'] for w in table['alternatives']}
    names.update({equipped.norm(w): w for w in table['signature_weapons']})
    return {equipped.norm(w.get('location') or ''): names[equipped.norm(w['key'])]
            for w in export.get('weapons', []) if w.get('location') and equipped.norm(w['key']) in names}


def joint(members, export, held, scenario):
    """The slower search over weapons, sets and pieces together for one team."""
    now = [held.get(m.name) for m in members]
    seed = now if all(now) else None
    return inventory.optimise_joint(members, standard_rotation(members, scenario), scenario, export, weapons=seed, fixed_rotation=True)


def show(members, result, held):
    """Print one team's build and what to move."""
    print(f"\n{', '.join(m.name for m in members)}: {result['dps']:,.0f} DPS, worn now {result['start_dps']:,.0f}")
    print(f"  Rotation: {' > '.join(result['plan'].order)}, Bursts when ready")
    for m, gear in zip(members, result['gear']):
        rows = [p for p in result['pieces'] if p['character'] == m.name]
        sets = ', '.join(f'{n} {key}' for key, n in Counter(p['set'] for p in rows).most_common())
        change = '' if held.get(m.name) == gear.weapon else f' (now {held.get(m.name, "another weapon")})'
        print(f'  {m.name}: {gear.weapon}{change} | {sets}')
        for p in rows:
            if p['move']:
                print(f"      move {p['slot']}: {p['set']} {p['main']} +{p['level']} from {p['from_']}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('export', type=Path, help='GOOD export (.json)')
    parser.add_argument('teams', nargs='+', help='four comma-separated characters per team')
    parser.add_argument('--reserve', default='', help='comma-separated characters whose worn gear stays off limits')
    parser.add_argument('--lock', action='append', default=[], help='pin a weapon as Character=Weapon (repeatable)')
    parser.add_argument('--full', action='store_true', help='joint search on real pieces, one team only')
    parser.add_argument('--out', type=Path, help='also write the results to this JSON file')
    args = parser.parse_args(argv)
    lower_priority()
    export = json.loads(args.export.read_text(encoding='utf-8-sig'))
    equipped.validate_good(export)
    for i, piece in enumerate(export['artifacts']):
        piece['id'] = str(piece['id']) if piece.get('id') is not None else f'artifact_{i}'
    teams = [team_members(split(t)) for t in args.teams]
    names = [m.name for team in teams for m in team]
    reserved = split(args.reserve)
    if len(set(names)) != len(names) or set(names) & set(reserved):
        raise SystemExit('A character can be on only one team, and not reserved too.')
    if args.full and len(teams) != 1:
        raise SystemExit('--full fits one team at a time. Use --reserve for the others.')
    locks = {}
    for spec in args.lock:
        if '=' not in spec:
            raise SystemExit(f'Expected --lock Character=Weapon, got {spec!r}.')
        char, weapon = (part.strip() for part in spec.split('=', 1))
        locks[char] = weapon
    if args.full and locks:
        raise SystemExit('--lock is supported only with the default theory-first fit (not --full).')
    worn = worn_weapons(export)
    off_limits = set().union(*(locations(n) for n in reserved))
    used = Counter(worn[key] for key in off_limits if key in worn)
    banned = tuple(w for w, n in used.items() if n >= weapon_copies_available(w))
    scenario = replace(BASELINE, account=True, free_beams=True, banned_weapons=banned)
    held = {}
    for m in (m for team in teams for m in team):
        weapon = next((worn[key] for key in locations(m.name) if key in worn), None)
        if weapon in account_weapons(m.name, m.signature, scenario):
            held[m.name] = weapon
    stock = {part: [row for row in export.get(part, []) if equipped.norm(row.get('location') or '') not in off_limits]
             for part in ('artifacts', 'weapons')}
    start = time.time()
    if args.full:
        results = [joint(teams[0], stock, held, scenario)]
    else:
        plans = [(team, standard_rotation(team, scenario)) for team in teams]
        extra = {'fixed_weapons': locks} if locks else {}
        results = translation.optimise_from_theory(plans, scenario, stock, worn_weapons=held, **extra)
    for team, result in zip(teams, results):
        show(team, result, held)
    print(f'\n{time.time() - start:.0f} s')
    if args.out:
        saved = [dict(members=[[m.name, m.cons, m.signature] for m in team], dps=r['dps'], start_dps=r['start_dps'],
                      plan=r['plan'].__dict__, gear=[g.__dict__ for g in r['gear']], pieces=r['pieces'])
                 for team, r in zip(teams, results)]
        args.out.write_text(json.dumps(saved, indent=1), encoding='utf-8')


if __name__ == '__main__':
    main()
