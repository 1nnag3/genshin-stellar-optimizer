"""Command-line entry point for account import, team checks, artifact fitting, searches, and tests."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _run(cmd):
    raise SystemExit(subprocess.call(cmd, cwd=ROOT))


def _strip_sep(args):
    return args[1:] if args[:1] == ['--'] else args


def _parse_member_spec(spec: str, account: dict, generic: bool):
    """Parse 'Sandrone' or 'Sandrone:2:1' (name[:cons[:sig]]) into [name, cons, signature]."""
    from . import planner as P

    parts = [part.strip() for part in spec.split(':')]
    name = parts[0]
    if name not in P.CHARACTERS:
        raise SystemExit(f'Unknown character {name!r}.')
    if len(parts) == 1:
        if generic:
            if name in P.GENERIC_FIXED:
                return [name, P.GENERIC_FIXED[name], False]
            if name in P.GENERIC_STANDARD:
                return [name, P.GENERIC_STANDARD[name], False]
            return [name, 1 if name == 'Yae' else 0, False]
        have = account.get(name)
        if not have:
            raise SystemExit(f'{name} is not in the imported account. Specify {name}:cons:sig or import a GOOD export.')
        return [name, int(have.get('cons', 0)), bool(have.get('signature', False))]
    cons = int(parts[1])
    sig = bool(int(parts[2])) if len(parts) > 2 else False
    return [name, cons, sig]


def _cmd_import(ns):
    from .owned import import_good

    summary = import_good(
        ns.export,
        replace_roster=not ns.keep_existing,
        save_equipped=not ns.no_equipped,
    )
    if ns.json:
        print(json.dumps(summary, indent=2))
        return
    print(f"Imported {summary['imported_characters']} characters ({summary['characters']} in roster), "
          f"{summary['weapons']} weapons, {summary['artifacts']:,} artifacts.")
    print(f"Account: {summary['account_file']}")
    print(f"Weapons: {summary['weapons_file']}")
    if summary['equipped_file']:
        print(f"Equipped snapshot: {summary['equipped_file']}")


def _cmd_check(ns):
    from dataclasses import asdict

    from . import diagnostics as D, equipped as EQ, equipped_score as ES, planner as P
    from .rotation import Member, standard_plan

    specs = [item.strip() for item in ns.team.split(',') if item.strip()]
    if len(specs) != 4:
        raise SystemExit('Provide exactly four comma-separated characters (e.g. Odette,Tsaritsa,Vesna,Vody).')

    if ns.mode == 'equipped':
        snapshot = Path(ns.export) if ns.export else EQ.available_export()
        if snapshot is None:
            raise SystemExit('No GOOD export found. Run `gdu import <export.json>` or pass --export.')
        export = json.loads(snapshot.read_text(encoding='utf-8-sig'))
        names = [spec.split(':', 1)[0] for spec in specs]
        plan = None
        if ns.standard:
            loadouts = {n: EQ.loadout(export, n) for n in names}
            members = sorted((Member(r.name, r.constellation, False) for r in loadouts.values()), key=lambda m: m.name)
            plan = standard_plan(members)
        scored = ES.score(export, names, plan=plan)
        build = scored.get('build')
        diag = D.rotation_diagnostics(build) if build else None
        payload = {
            'mode': 'equipped',
            'export': str(snapshot),
            'dps': scored['dps'],
            'builds': scored['builds'],
            'bosses': P.boss_times(build, older=True) if build and ns.all_bosses else scored['bosses'],
            'diagnostics': diag,
        }
        if ns.all_bosses and not build:
            payload['note'] = 'Older Stygian bosses are not available for preset standalone simulators in equipped mode.'
    else:
        generic = ns.mode == 'generic'
        account = P.load_account()
        members = [_parse_member_spec(spec, account, generic) for spec in specs]
        build, source = P.find_build_generic(members) if generic else P.find_build(members, ns.fight)
        if ns.standard:
            mem, _, gear = P._ctx_gear(build)
            plan = standard_plan(mem)
            sc = P.scenario_of(build)
            build = dict(build, plan=asdict(plan), dps=P.FightContext(mem, plan, sc).dps(gear))
            source = f'{source} (standard_plan)'
        diag = D.rotation_diagnostics(build)
        payload = {
            'mode': ns.mode,
            'fight': 'stygian' if generic else ns.fight,
            'source': source,
            'team': P.short_label(build['members']),
            'dps': build['dps'],
            'breakdown': P.breakdown(build),
            'bosses': P.boss_times(build, older=ns.all_bosses),
            'diagnostics': diag,
        }

    if ns.timing and build:
        report = P.timing_report(build, ns.boss)
        payload['timing'] = {
            'target': ns.boss or 'dummy',
            'reliable': report.reliable,
            'nominal_score': report.nominal.score,
            'mean_score': report.mean_score,
            'worst_score': report.worst_score,
            'samples': [
                {
                    'delay_frames': s.delay_frames,
                    'score': s.score,
                    'kill': s.kill,
                    'reliable': s.reliable,
                    'misses': list(s.misses),
                    'unreliable_favonius': [
                        {'character': w.character, 'time': w.time, 'probability': w.probability}
                        for w in s.unreliable_favonius
                    ],
                }
                for s in report.samples
            ],
        }

    if ns.json:
        print(json.dumps(payload, indent=2, default=str))
        return

    header = payload.get('team') or ', '.join(row['character'] for row in payload['builds'])
    print(f"{header} [{payload['mode']}]: {payload['dps']:,.0f} DPS")
    rows = payload.get('breakdown') or payload.get('builds', [])
    for row in rows:
        print(f"  {row['character']:12s} {row.get('weapon', ''):30s} {row.get('artifacts', row.get('sets', '')):28s} {row['dps']:9,.0f} DPS")
    print('Bosses (Stygian Dire):')
    for row in payload['bosses']:
        model = '-' if row['model'] is None else f"{row['model']:.1f}s"
        real = '-' if row['real'] is None else f"{row['real']:.1f}s"
        share = '-' if row['share'] is None else f"{row['share'] * 100:.0f}%"
        print(f"  {row['version']:5s} {row['boss']:34s} {row['verdict']:8s} model={model:7s} est={real:7s} hp={share}")
    if payload.get('note'):
        print(f"Note: {payload['note']}")
    if payload.get('diagnostics'):
        diag = payload['diagnostics']
        print(f"Missed Bursts: {diag['total_missed']}")
    if payload.get('timing'):
        t = payload['timing']
        print(f"Swap timing ({t['target']}): reliable={t['reliable']}, mean={t['mean_score']:,.0f}, worst={t['worst_score']:,.0f}")


def _cmd_upgrades(ns):
    from . import equipped as EQ, upgrades as U

    snapshot = Path(ns.export) if ns.export else EQ.available_export()
    if snapshot is None:
        raise SystemExit('No GOOD export found. Pass an export path or run `gdu import <export.json>`.')
    export = json.loads(snapshot.read_text(encoding='utf-8-sig'))
    team_names = [[n.strip() for n in team.split(',') if n.strip()] for team in ns.teams]
    states = U.team_states_from_equipped(team_names, export, standard=not ns.default_plan)
    level_rows = U.rank_leveling_candidates(states, export, top=ns.top, min_gain=ns.min_gain)
    payload = {
        'export': str(snapshot),
        'teams': [s.names for s in states],
        'leveling': level_rows,
    }
    if ns.talents:
        payload['talents'] = U.rank_talent_upgrades(states)
    if ns.elixirs > 0:
        payload['elixirs'] = U.rank_elixir_crafts(states, count=ns.elixirs)
    if ns.json:
        print(json.dumps(payload, indent=2))
        return
    print(f'Leveling candidates (top {len(level_rows)}):')
    for row in level_rows:
        print(f"  +{row['gain'] * 100:5.2f}%  {row['character']:10s} {row['description']}")
    if payload.get('talents'):
        print('Talent upgrades to 10/10/10:')
        for row in payload['talents']:
            print(f"  +{row['gain'] * 100:5.2f}%  {row['character']:10s} now={row['current_talents']}")
    if payload.get('elixirs'):
        print('Sanctifying Elixir priority:')
        for rnd in payload['elixirs']['rounds']:
            print(f"  Elixir {rnd['round']}: +{rnd['gain'] * 100:5.2f}%  {rnd['character']:10s} {rnd['description']}")


def _cmd_split(ns):
    from . import equipped as EQ, splits as SP

    snapshot = Path(ns.export) if ns.export else EQ.available_export()
    if snapshot is None:
        raise SystemExit('No GOOD export found. Pass --export or run `gdu import <export.json>`.')
    export = json.loads(snapshot.read_text(encoding='utf-8-sig'))
    specs = [SP.parse_team_spec(item) for item in ns.slots]
    locks = {}
    for spec in ns.lock:
        if '=' not in spec:
            raise SystemExit(f'Expected --lock Character=Weapon, got {spec!r}.')
        char, weapon = (part.strip() for part in spec.split('=', 1))
        locks[char] = weapon
    report = SP.evaluate_split(specs, export, fit=ns.fit, fixed_weapons=locks or None)
    if ns.json:
        print(json.dumps(report, indent=2))
        return
    status = 'ALL CLEAR' if report['all_clear'] else 'SHORT'
    bottleneck = '-' if report['bottleneck_est_s'] is None else f"{report['bottleneck_est_s']:.1f}s"
    print(f"Stygian split [{status}] bottleneck={bottleneck}:")
    for row in report['teams']:
        model = '-' if row['model_s'] is None else f"{row['model_s']:.1f}s"
        est = '-' if row['est_s'] is None else f"{row['est_s']:.1f}s"
        print(f"  {row['boss']:18s} {row['verdict']:7s} model={model:7s} est={est:7s} "
              f"hp={row['hp_share'] * 100:3.0f}%  {row['dps']:,.0f} DPS  [{row['team']}]")
        for move in row['moves']:
            print(f"      move {move['character']} {move['slot']}: {move['set']} {move['main']} +{move['level']} from {move['from_']}")


def _cmd_audit(ns):
    from . import audit as AU

    levels = list(ns.level or [])
    if ns.beta:
        levels.append('beta_datamine')
    if ns.assumed:
        levels.append('assumed')
    team = [n.strip() for n in ns.team.split(',') if n.strip()] if ns.team else None
    report = AU.audit_data(
        levels=levels or None,
        team=team,
        include_verified=ns.all,
        include_reference=ns.all,
    )
    if ns.json:
        print(json.dumps(report, indent=2))
        return
    counts = ', '.join(f'{k}={v}' for k, v in report['counts_by_level'].items())
    print(f"Data provenance audit ({report['total_tags']} tags: {counts})")
    if report['invalid_levels']:
        print(f"INVALID levels: {', '.join(report['invalid_levels'])}")
    print(f"Findings ({len(report['findings'])}):")
    for row in report['findings']:
        note = f" -- {row['note']}" if row['note'] else ''
        print(f"  [{row['confidence']:13s}] {row['file']}::{row['path']}{note}")


def main(argv=None):
    raw = list(sys.argv[1:] if argv is None else argv)
    ap = argparse.ArgumentParser(prog='gdu', description='Genshin Stellar-team simulator and optimizer CLI')
    sub = ap.add_subparsers(dest='cmd', required=True)

    t = sub.add_parser('test', help='Run fast unit tests (or the full suite with --all; extra arguments go to pytest)')
    t.add_argument('--all', action='store_true', help='Include slow integration/search tests')
    sub.add_parser('best', help='Forward all arguments to scripts/best_team_by_gold.py')
    sub.add_parser('team', help='Forward all arguments to scripts/team_check.py')
    sub.add_parser('fit', help='Forward all arguments to scripts/fit_artifacts.py')

    imp = sub.add_parser('import', help='Import a GOOD export into data/account/')
    imp.add_argument('export', type=Path, help='Path to Genshin Optimizer GOOD export (.json)')
    imp.add_argument('--keep-existing', action='store_true', help='Merge into existing roster instead of replacing it')
    imp.add_argument('--no-equipped', action='store_true', help='Skip saving equipped_good.json snapshot')
    imp.add_argument('--json', action='store_true', help='Print result as JSON')

    chk = sub.add_parser('check', help='Score a 4-character team, bosses, diagnostics, and optional swap timing')
    chk.add_argument('team', help='Four comma-separated characters (Name or Name:cons:sig)')
    chk.add_argument('--mode', choices=('account', 'generic', 'equipped'), default='account')
    chk.add_argument('--fight', choices=('stygian', 'full120', 'full60'), default='stygian')
    chk.add_argument('--export', type=Path, help='GOOD export path for --mode equipped')
    chk.add_argument('--standard', action='store_true', help='Score on rotation.standard_plan (Bursts when ready)')
    chk.add_argument('--timing', action='store_true', help='Also run gdu.robustness.verify_timing (0, 2, 4 frame swap delays)')
    chk.add_argument('--boss', default='', help='Boss key for --timing (default: dummy)')
    chk.add_argument('--all-bosses', action='store_true', help='Also score the older Stygian bosses, 5.7 to 7.2')
    chk.add_argument('--json', action='store_true', help='Print structured JSON output')

    upg = sub.add_parser('upgrades', help='Rank unlevelled artifacts, talents, and Sanctifying Elixir crafts')
    upg.add_argument('teams', nargs='+', help='One or more teams as Char1,Char2,Char3,Char4')
    upg.add_argument('--export', type=Path, help='GOOD export path (defaults to data/account/equipped_good.json)')
    upg.add_argument('--elixirs', type=int, default=0, help='Number of greedy Sanctifying Elixir crafts to evaluate')
    upg.add_argument('--talents', action='store_true', help='Also score raising each character to 10/10/10')
    upg.add_argument('--top', type=int, default=20, help='Maximum leveling candidates to report')
    upg.add_argument('--min-gain', type=float, default=0.0005, help='Minimum fractional team DPS gain to include')
    upg.add_argument('--default-plan', action='store_true', help='Use default_plan instead of standard_plan')
    upg.add_argument('--json', action='store_true', help='Print structured JSON output')

    spl = sub.add_parser('split', help='Evaluate or fit a disjoint multi-team Stygian Dire split (Stellar + gdu.teams)')
    spl.add_argument('slots', nargs='+', help='Team=Boss entries, e.g. Odette,Tsaritsa,Vesna,Vody=Shellspinner flins="Glacial Wolf"')
    spl.add_argument('--export', type=Path, help='GOOD export path (defaults to data/account/equipped_good.json)')
    spl.add_argument('--fit', action='store_true', help='Fit real GOOD pieces across all teams without sharing pieces')
    spl.add_argument('--lock', action='append', default=[], help='Pin a Stellar weapon as Character=Weapon (repeatable)')
    spl.add_argument('--json', action='store_true', help='Print structured JSON output')

    aud = sub.add_parser('audit', help='Audit data/unified/ confidence tags (beta, assumed, inferred, community)')
    aud.add_argument('--team', default='', help='Comma-separated characters to scope the audit to')
    aud.add_argument('--beta', action='store_true', help='Show beta_datamine entries')
    aud.add_argument('--assumed', action='store_true', help='Show assumed entries')
    aud.add_argument('--level', action='append', default=[], help='Filter by confidence level (repeatable)')
    aud.add_argument('--all', action='store_true', help='Include verified_live and reference entries')
    aud.add_argument('--json', action='store_true', help='Print structured JSON output')

    passthrough = {'best': 'best_team_by_gold.py', 'team': 'team_check.py', 'fit': 'fit_artifacts.py'}
    if raw and raw[0] in passthrough:
        _run([sys.executable, str(ROOT / 'scripts' / passthrough[raw[0]]), *_strip_sep(raw[1:])])
        return
    if raw and raw[0] == 'test' and raw[1:] not in (['-h'], ['--help']):
        rest = raw[1:]
        sep = rest.index('--') if '--' in rest else len(rest)
        head, tail = rest[:sep], rest[sep + 1:]
        run_all = '--all' in head
        extra = [a for a in head if a != '--all'] + tail
        cmd = [sys.executable, '-m', 'pytest', '-q']
        if not run_all:
            cmd += ['-m', 'not slow']
        cmd += extra
        _run(cmd)
        return

    ns = ap.parse_args(raw)
    if ns.cmd == 'test':
        cmd = [sys.executable, '-m', 'pytest', '-q']
        if not ns.all:
            cmd += ['-m', 'not slow']
        _run(cmd)
    elif ns.cmd == 'import':
        _cmd_import(ns)
    elif ns.cmd == 'check':
        _cmd_check(ns)
    elif ns.cmd == 'upgrades':
        _cmd_upgrades(ns)
    elif ns.cmd == 'split':
        _cmd_split(ns)
    elif ns.cmd == 'audit':
        _cmd_audit(ns)


if __name__ == '__main__':
    main()
