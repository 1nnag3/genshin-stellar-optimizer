"""Command-line entry point for launching the app, tests, and core optimizer tools."""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _run(cmd):
    raise SystemExit(subprocess.call(cmd, cwd=ROOT))


def main(argv=None):
    ap = argparse.ArgumentParser(prog='gdu', description='Genshin Stellar-team optimizer CLI')
    sub = ap.add_subparsers(dest='cmd', required=True)

    sub.add_parser('app', help='Start the Streamlit planner UI')

    t = sub.add_parser('test', help='Run fast unit tests (or the full suite with --all)')
    t.add_argument('--all', action='store_true', help='Include slow integration/search tests')
    t.add_argument('extra', nargs=argparse.REMAINDER, help='Extra arguments passed to pytest')

    b = sub.add_parser('best', help='Forward to scripts/best_team_by_gold.py')
    b.add_argument('args', nargs=argparse.REMAINDER)

    tm = sub.add_parser('team', help='Forward to scripts/team_check.py')
    tm.add_argument('args', nargs=argparse.REMAINDER)

    ns = ap.parse_args(argv)
    if ns.cmd == 'app':
        _run([sys.executable, '-m', 'streamlit', 'run', str(ROOT / 'app' / 'Home.py')])
    elif ns.cmd == 'test':
        cmd = [sys.executable, '-m', 'pytest', '-q']
        if not ns.all:
            cmd += ['-m', 'not slow']
        cmd += ns.extra
        _run(cmd)
    elif ns.cmd == 'best':
        _run([sys.executable, str(ROOT / 'scripts' / 'best_team_by_gold.py'), *ns.args])
    elif ns.cmd == 'team':
        _run([sys.executable, str(ROOT / 'scripts' / 'team_check.py'), *ns.args])


if __name__ == '__main__':
    main()
