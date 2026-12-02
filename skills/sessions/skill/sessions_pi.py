"""pi (spec D1-D7, j240): Pi workers' command, its parser and verbs. Built: models (sessions_pi_models); the other
verbs print NOT_BUILT until their task lands. Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import argparse
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path

from sessions_pi_models import add_models_parser, run_models
from sessions_pi_state import state_dir

STUB_VERBS = ('run', 'status', 'stop', 'report', 'verdict', 'land', 'clean')
NOT_BUILT = 'pi {verb} is not built yet (j240): only pi models works so far.'


def add_pi_parser(commands: argparse._SubParsersAction) -> None:
    """`pi` and its verbs, on sessions.py's command parser."""
    pi = commands.add_parser('pi', help='Pi workers: models built; run, status, stop, report, verdict, land and clean '
                                        'not built yet')
    verbs = pi.add_subparsers(dest='pi_verb', required=True)
    for verb in STUB_VERBS:
        stub = verbs.add_parser(verb, help='not built yet')
        stub.add_argument('rest', nargs=argparse.REMAINDER, help=argparse.SUPPRESS)
    add_models_parser(verbs)


def run_pi(root: Path, env: Mapping[str, str], now: datetime, args: argparse.Namespace) -> int:
    """`pi <verb>`; {pi_state} from env (sessions_pi_state.state_dir). `root` is for the verbs still to come."""
    if args.pi_verb == 'models':
        return run_models(state_dir(env), env, args, now=now)
    print(NOT_BUILT.format(verb=args.pi_verb))
    return 1
