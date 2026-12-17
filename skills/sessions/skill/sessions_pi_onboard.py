"""`pi` onboarding verbs: scan, propose, apply; later tasks add theirs here. Part of sessions.py, one module per area
(j207)."""

from __future__ import annotations

import argparse
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path

APPLY_HELP = ('a proposal by its ID (pi propose wrote it): shows it whole, asks yes, runs its steps; your own terminal '
              'only. Not pi models apply FILE, which saves a JSON file of model entries')  # D24


def add_onboard_verbs(verbs: argparse._SubParsersAction) -> None:
    scan = verbs.add_parser('scan', help='read-only machine scan for local models (GPU, memory, disks, Pi, local '
                            'servers); writes {pi_state}/scan.json')
    scan.add_argument('--json', action='store_true', help='print scan.json instead of the summary')
    import sessions_pi_propose  # lazy: it imports the local setup parts
    sessions_pi_propose.add_propose_parser(verbs)
    smoking = verbs.add_parser('smoke', help='one request to a local model on this machine: does it make one add_numbers '
                               'tool call? Never starts a server')
    smoking.add_argument('name', metavar='NAME', help='a model on the list (pi models) that runs on a local server')
    applying = verbs.add_parser('apply', help=APPLY_HELP)
    applying.add_argument('id', metavar='ID', help='the 32-hex proposal id pi propose printed')
    applying.add_argument('--yes', action='store_true', help='no question; only from your own terminal (never for a '
                                                             'key, which is always typed)')


def run_onboard(root: Path, env: Mapping[str, str], now: datetime, state: Path, args: argparse.Namespace) -> int | None:
    """The verb's exit code; None: not an onboarding verb."""
    if args.pi_verb == 'scan':
        import sessions_pi_scan  # lazy: imports the runner and server parts
        return sessions_pi_scan.run_scan(env, now, args.json)
    if args.pi_verb == 'propose':
        import sessions_pi_propose
        return sessions_pi_propose.run_propose(root, env, now, args)
    if args.pi_verb == 'apply':
        import sessions_pi_apply
        return sessions_pi_apply.run_apply(root, env, now, args.id, args.yes)
    if args.pi_verb == 'smoke':
        import sessions_pi_smoke
        return sessions_pi_smoke.run_smoke(env, args.name)
    return None
