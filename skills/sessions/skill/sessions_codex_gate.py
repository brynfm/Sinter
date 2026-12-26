"""The Codex gate: which sessions.py forms a Codex chat may run. Most verbs were written for a Claude Code session or
the user's terminal and check no caller; the command guard reads shell text only, so the script asks here, once, before
any of them (sessions.py `_dispatch`, beside the Antigravity gate). `msg` verbs keep their own member checks,
the coordinator's verbs theirs (COORDINATOR_VERBS).
Part of sessions.py, one module per area."""

from __future__ import annotations

import argparse
from collections.abc import Callable, Collection, Mapping

CODEX_ENV = ('CODEX_THREAD_ID', 'CODEX_SESSION_ID')  # Codex sets both in its chats' shells
UNGATED = ('msg', 'resume', 'harnesses')  # resume, harnesses: read-only, run before the gates
_BY_PROCESS = frozenset({'walk'})
_BY_ANY = _BY_PROCESS | {'env'}
# The coordinator's commands by form -> the proofs that open each (sessions_msg_members.codex_how: `walk`, its own process
# seen; `env`, its thread id alone). sessions_coordinator_gate asks for them.
COORDINATOR_VERBS: Mapping[str, frozenset[str]] = {
    **dict.fromkeys(('day', 'plan', 'advance', 'grant', 'grants', 'queue', 'park', 'board', 'external show', 'role release coordinator',
                    'offer'), _BY_ANY),
    'external clear': _BY_PROCESS, 'external drop': _BY_PROCESS, 'push-main': _BY_PROCESS,
    'offer adding a role': _BY_PROCESS,  # no form of its own: `offer` asks for it once the role is read (CoordinatorCaller.may)
    'msg send --kind task': _BY_ANY}  # nor this one: `msg` asks its own checks (sessions_coordinator_gate.task_giver)
# The forms open with these arguments alone, by their names in the parser, as ROLE_FORMS; a form not named takes all
COORDINATOR_ARGUMENTS = {'board': {'brief'}, 'advance': set(), 'push-main': {'dry_run', 'no_good'},
                         'role release coordinator': {'role_verb', 'role', 'to', 'text', 'text_file'},
                         'offer': {'name', 'owns', 'why', 'role', 'not_yours', 'read', 'first', 'model', 'harness', 'withdraw'},
                         **dict.fromkeys(('external show', 'external clear', 'external drop'), {'action', 'name'})}
# `role VERB`, no other: the arguments it may be given, by their names in the parser
ROLE_FORMS = {'claim': {'role', 'dry_run'},
              'release': {'role', 'to', 'text_file', 'dry_run', 'confirm', 'unfinished'},
              'work': {'job', 'new', 'stage', 'current', 'done', 'note'}}
CODEX_VERBS = ('This runs in a Codex chat: from here sessions.py runs only `msg <verb>`, `role show`, `role claim ROLE '
               '[--dry-run]`, `role release ROLE [--to MEMBER] [--text-file FILE] [--dry-run] [--confirm LIST] '
               '[--unfinished]` (both for any role but coordinator), `role work [jN] [--new T] [--stage S | '
               '--current | --done] [--note N]`, `catch-up j<id> [--json]`, `jobs --all [--closed] [--since DATE]`, '
               '`inbox --external NAME`, `send --external NAME ...`, `external` (the list), `resume`, '
               '`harnesses` and `busy`, bare or with `--json`. The chat that holds the coordinator\'s seat also: '
               '`msg send --kind task --to CHAT|role:ROLE` (a Codex chat), `day`, `plan [add|drop]`, `advance`, '
               '`grant`, `grants`, `queue`, `park`, `board [--brief]`, `external show|clear|drop j<n>`, '
               '`push-main [--dry-run] [--no-good]`, '
               '`offer` (the open offers), `offer --name N --owns O --why W [--harness pi|codex] [--role R] [--model M] '
               '[--first F] [--not T] [--read P]`, `offer --withdraw oN`, '
               '`role release coordinator --to claude|codex|new-claude|new-codex|CHAT [--text T | --text-file FILE]`. '
               'Anything else belongs to a Claude Code session or the user.')


def codex_env(env: Mapping[str, str]) -> bool:
    """Either variable present, empty too: a stripped value is still a Codex chat's shell."""
    return any(name in env for name in CODEX_ENV)


def codex_caller(env: Mapping[str, str], markers: Callable[[], Collection[str]]) -> bool:
    """A Codex process above (`markers`: the gates' one ancestor walk), or its variables, which a Claude Code above
    cancels: a Claude session started from a Codex shell inherits them. Walk unreadable -> the variables alone."""
    above = set(markers())
    return bool(above & {'codex'}) or (codex_env(env) and not above & {'claude'})  # as `_terminal_only` reads them


def coordinator_form(args: argparse.Namespace) -> str | None:
    """The form of COORDINATOR_VERBS a call has; None: not one of them, or with an argument its form does not take."""
    command = getattr(args, 'command', None)
    path = [str(command)]
    form = f"{command} {getattr(args, 'action', None)}" if command == 'external' else str(command)
    if command == 'role' and getattr(args, 'to', None) is not None:  # without --to the verb would empty the seat
        path.append(str(getattr(args, 'role_verb', None)))
        form = f"{command} {path[1]} {getattr(args, 'role', None)}"
    if form not in COORDINATOR_VERBS:
        return None
    named = COORDINATOR_ARGUMENTS.get(form)
    return form if named is None or _others_at_default(args, named, *path) else None


def codex_allowed(args: argparse.Namespace) -> bool:
    """The forms CODEX_VERBS names: an Antigravity chat's without `ag`, plus `msg`, ROLE_FORMS and the reads, those of
    _reads_jobs among them. `busy --json` too: the test runner asks it, and a refusal there would read as a free machine."""
    command = getattr(args, 'command', None)
    if command in UNGATED or coordinator_form(args) is not None:
        return True
    if command == 'role':
        return _role_allowed(args)
    if command in ('catch-up', 'jobs'):
        return _reads_jobs(args)
    from sessions_directory import outside_allowed  # at call time: that module reads codex_env
    if command == 'busy':
        args = argparse.Namespace(**{**vars(args), 'json': False})
    return command != 'ag' and outside_allowed(args)


def _role_allowed(args: argparse.Namespace) -> bool:
    """`role show`, or a form of ROLE_FORMS."""
    verb = getattr(args, 'role_verb', None)
    if verb not in ROLE_FORMS:
        return verb == 'show'
    try:
        import role_fence  # at call time: this module loads with every command
    except Exception:
        return False
    if getattr(args, 'role', None) in role_fence.ROLE_POWERS:  # the seat moves by its own form (coordinator_form)
        return False
    return _others_at_default(args, {'role_verb'} | ROLE_FORMS[verb], 'role', verb)


def _reads_jobs(args: argparse.Namespace) -> bool:
    """The forms that read any chat's jobs. `jobs` without --all is a Claude chat's own list, with its triage and
    notes."""
    if args.command == 'catch-up':
        return getattr(args, 'handle', None) is not None and _others_at_default(args, {'handle', 'json'}, 'catch-up')
    return getattr(args, 'everyone', False) and _others_at_default(args, {'everyone', 'closed', 'since'}, 'jobs')


def _others_at_default(args: argparse.Namespace, named: Collection[str], *path: str) -> bool:
    """Whether every argument but `named`, one added later too, is at the default of the parser of the command `path`.
    Parser unreadable: no."""
    try:
        import sessions_parser  # at call time, as above
        parser = sessions_parser.build_parser(path[0])
        for word in path:
            parser = parser._verbs()[word]  # type: ignore[attr-defined]
    except Exception:
        return False
    return all(value == parser.get_default(name) for name, value in vars(args).items()
               if name != 'command' and name not in named)
