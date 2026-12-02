"""Command-line entry point for launching the app, tests, and core optimizer tools."""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _run(cmd):
    raise SystemExit(subprocess.call(cmd, cwd=ROOT))


def _strip_sep(args):
    return args[1:] if args[:1] == ['--'] else args


def main(argv=None):
    raw = list(sys.argv[1:] if argv is None else argv)
    ap = argparse.ArgumentParser(prog='gdu', description='Genshin Stellar-team optimizer CLI')
    sub = ap.add_subparsers(dest='cmd', required=True)

    sub.add_parser('app', help='Start the Streamlit planner UI (extra arguments go to streamlit run)')
    t = sub.add_parser('test', help='Run fast unit tests (or the full suite with --all; extra arguments go to pytest)')
    t.add_argument('--all', action='store_true', help='Include slow integration/search tests')
    sub.add_parser('best', help='Forward all arguments to scripts/best_team_by_gold.py')
    sub.add_parser('team', help='Forward all arguments to scripts/team_check.py')

    if raw and raw[0] in ('best', 'team'):
        script = 'best_team_by_gold.py' if raw[0] == 'best' else 'team_check.py'
        _run([sys.executable, str(ROOT / 'scripts' / script), *_strip_sep(raw[1:])])
        return
    if raw and raw[0] == 'app' and raw[1:] not in (['-h'], ['--help']):
        _run([sys.executable, '-m', 'streamlit', 'run', str(ROOT / 'app' / 'Home.py'), *_strip_sep(raw[1:])])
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
    if ns.cmd == 'app':
        _run([sys.executable, '-m', 'streamlit', 'run', str(ROOT / 'app' / 'Home.py')])
    elif ns.cmd == 'test':
        cmd = [sys.executable, '-m', 'pytest', '-q']
        if not ns.all:
            cmd += ['-m', 'not slow']
        _run(cmd)


if __name__ == '__main__':
    main()
