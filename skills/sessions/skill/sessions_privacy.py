"""`privacy` (j277 T7; spec D3, D6, D8, D10, D13, D16, D18, D20, D24): privacy mode for the git repo this command
runs in (its top level). `on` / `off` show a plan; `--apply` does it. `on`: privacy.json (mode true, project id,
public identity), D10 gitignore lines, the local git identity, the hooks (privacy_hooks), the empty project list,
the privacy and private-paths blocks in the project's instruction file (AGENTS.md or CLAUDE.md). `off`: mode false,
our hooks and the privacy block out (the private-paths block too when no mark holds); lists, gitignore lines and
identity kept; an autonomous project keeps its pre-push. `check`: the `privacy:` line `sessions.py check` shows. `scan`, `history`, `share`: sessions_privacy_report; `mark`, `unmark`:
sessions_privacy_mark. No verb prints a listed name, identity value or run-time term (D20); list paths are shown
where the user must edit them (D3).
Part of sessions.py, one module per area (j207)."""
from __future__ import annotations

import argparse
import os
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

import privacy_hooks
import privacy_scan
import sessions_privacy_mark as marks  # a cycle: it reads this module's attributes at call time
import git_start
import sessions_privacy_report as report
import sessions_store as store
from outside_hook_privacy import CONFIG, ConfigUnreadable, read_config
from privacy_commits import MACHINE_ONLY, MACHINE_ONLY_EXCEPTIONS, GitFailed, mode_of, run_git
from privacy_config import identity_ok, identity_refused, set_identity, write_config
from privacy_hooks_install import ASKED
from privacy_scan import GENERIC_TERMS, ListsMissing, ListsProblem, Matcher, load_lists, mask_path, matcher_of, \
    run_time_terms, term_forms
from instruction_files import section_read
from sessions_base import Refusal
from sessions_claude_md import HEADING, block_problem, both_refusals, file_label, project_file, project_state, \
    remove_section, section_hash, skipped_text, write_section, _written_hash
from sessions_files import _reading, _writing
from sessions_mode import AUTONOMOUS, read_mode
from sessions_own_folder import is_linked, refuse_outside
from sessions_own_store import refuse_foreign_store

PRIVACY_HEADING = '## Privacy mode'
# D24: `on`, `mark` write it; `off` keeps it while a mark holds (final-b M3); `unmark` of the last mark (mode off)
# drops it
PRIVATE_HEADING = '## Private paths'
PRIVACY_KEY = 'sectionWritten:privacy'  # settings keys: each block's hash as written (sessions_claude_md N3)
PRIVATE_KEY = 'sectionWritten:private'
BLOCKS = 'blocks'  # privacy.json key: {privacy: hash, private: hash} when the repo has no sessions database (M2)
BLOCK_OF_KEY = {PRIVACY_KEY: 'privacy', PRIVATE_KEY: 'private'}
PRIVACY_BLOCK = Path(__file__).with_name('privacy-block.md')
PRIVATE_BLOCK = Path(__file__).with_name('private-block.md')
GITIGNORE_LINES = (*MACHINE_ONLY, *(f'!{name}' for name in MACHINE_ONLY_EXCEPTIONS))  # D10
ON_FIX = 'sessions.py privacy on --apply'
NOT_GIT = 'privacy works in a git repository: none here (git rev-parse --show-toplevel found none, or git is missing).'
PUBLIC_NAME = '--name holds a listed name or a run-time term (user, host, home, git identity): give a public name.'
USER_LIST_HELP = 'one name a line: your own names, family, employer, accounts, machine names'
UNMASKED = 'not shown: a names list or this machine\'s git config cannot be read, so it cannot be masked'
GONE = (f'privacy: {CONFIG} is gone while the privacy hooks or block remain, so commits are no longer checked; fix: '
        f'restore it (git checkout -- {CONFIG}) or sessions.py privacy off --apply')


def privacy_block_text() -> str:
    return PRIVACY_BLOCK.read_text(encoding='utf-8')


def private_block_text() -> str:
    return PRIVATE_BLOCK.read_text(encoding='utf-8')


def add_privacy_parser(commands: argparse._SubParsersAction) -> None:
    """`privacy` and its verbs, on sessions.py's command parser."""
    privacy = commands.add_parser('privacy', help='privacy mode for this git repo: on, off, check, scan, history, share, '
                                                  'mark, unmark, confirm, lower, guard-paths, rules set')
    verbs = privacy.add_subparsers(dest='privacy_verb', required=True)
    on = verbs.add_parser('on', help='plan privacy mode here; --apply turns it on')
    on.add_argument('--apply', action='store_true')
    on.add_argument('--name', help="the public name this repo's commits carry (needed the first time)")
    off = verbs.add_parser('off', help='plan turning it off; --apply removes our hooks and the block, keeps the lists')
    off.add_argument('--apply', action='store_true')
    verbs.add_parser('check', help="the privacy line of sessions.py check")
    scan = verbs.add_parser('scan', help='the gate: tracked tree, new commits, ref names, hooks')
    span = scan.add_mutually_exclusive_group()
    span.add_argument('--since', metavar='REF', help='commits after REF (default: the commits no remote has)')
    span.add_argument('--full', action='store_true', help='every ref\'s whole history')
    history = verbs.add_parser('history', help='read-only report of the whole history: counts by kind')
    history.add_argument('--out', metavar='temp/FILE', help='each finding into this file under temp/')
    share = verbs.add_parser('share', help='plan sharing through a new shared repo; --apply prepares it')
    share.add_argument('--apply', action='store_true')
    share.add_argument('--name', help='the public identity, when privacy.json does not exist yet')
    marks.add_mark_parsers(verbs)
    import sessions_trust_floor  # a cycle (j325 T9): it imports this module
    sessions_trust_floor.add_floor_parsers(verbs)
    import sessions_trust_cli  # j325 T11 (F7): it imports sessions_trust_floor
    sessions_trust_cli.add_rules_parser(verbs)


def run_privacy(root: Path, env: Mapping[str, str], now: datetime, args: argparse.Namespace) -> int:
    """One verb on the repo the command runs in. `root` (the Claude config) and `now` are unused: lists come from
    `env` (privacy_scan.LISTS_DIR_OF). `confirm`, `lower`, `guard-paths`: sessions_trust_floor (j325 T9)."""
    verb = args.privacy_verb
    if verb in ('confirm', 'lower', 'guard-paths'):
        import sessions_trust_floor
        return sessions_trust_floor.run_privacy_floor(root, env, now, args)
    if verb == 'rules':  # j325 T11 (F7)
        import sessions_trust_cli
        return sessions_trust_cli.run_rules(root, env, now, args)
    if verb in ('mark', 'unmark'):  # unmark checks the terminal before anything else
        return (marks.run_mark if verb == 'mark' else marks.run_unmark)(root, env, args)
    top = repo_top(Path.cwd())
    if verb in ('on', 'off', 'share'):
        refuse_foreign_store(Path.cwd())
        for name in (CONFIG, '.gitignore', '.gitattributes'):
            refuse_outside(top, top / name, replaced=True)
    if verb == 'on':
        _refuse_linked_config(top)
        return _on(top, env, args.apply, args.name)
    if verb == 'off':
        return _off(top, env, args.apply)
    if verb == 'check':
        lines = check_lines(top, env)
        for ok, line in lines or [(True, 'privacy: not on in this repo (no .claude/privacy.json)')]:
            print(('ok    ' if ok else 'FAIL  ') + line)
        return 0 if all(ok for ok, _ in lines) else 1
    if verb == 'scan':
        return report.run_scan(top, env, args.since, args.full)
    if verb == 'history':
        return report.history_report(top, env, args.out)
    return report.run_share(top, env, args.apply, args.name)


def repo_top(folder: Path) -> Path:
    try:
        done = run_git(folder, 'rev-parse', '--show-toplevel')
    except GitFailed:
        raise Refusal(NOT_GIT) from None
    top = done.stdout.decode('utf-8', 'surrogateescape').strip()
    if done.returncode != 0 or not top:
        raise Refusal(NOT_GIT)
    return Path(top)


def _terms(top: Path, env: Mapping[str, str]) -> tuple[tuple[str, str], ...]:
    return tuple((kind, value) for kind, value in run_time_terms(env, top, [], owner_terms=False)
                 if value.strip().lower() not in GENERIC_TERMS)


def _masker(top: Path, env: Mapping[str, str]) -> Callable[[str], str] | None:
    """Text -> names and run-time terms as `***`; None when the terms or lists cannot be read (callers say less)."""
    try:
        terms = matcher_of([form for forms in term_forms(_terms(top, env)).values() for form in forms])
        lists = load_lists(top, env, None, required=False)
    except Exception:
        return None
    names = privacy_scan.matcher(lists)
    return lambda text: mask_path(mask_path(text, names), terms)


def _shown(top: Path, line: str, masker: Callable[[str], str] | None) -> str:
    """A hook line: `/` separators, paths under the repo relative, then masked (D20)."""
    line = line.replace(os.sep, '/').replace(f'{top.as_posix()}/', '')
    return masker(line) if masker else line


def _hook_lines(top: Path, said: list[str], masker: Callable[[str], str] | None) -> list[str]:
    """Hook lines as shown; no masker -> one generic line (no path, no hook text: D20 fails closed)."""
    if masker is not None:
        return [_shown(top, line, masker) for line in said]
    changed = sum(line.endswith(privacy_hooks.CHANGED) for line in said)
    return [f'{len(said)} line(s) {UNMASKED}' + (f'; {changed} changed under me, run again' if changed else '')] \
        if said else []


# -- check line (D8 (1)) -------------------------------------------------------------------------------------------

def _identity_set(top: Path) -> bool:
    """Local user.name/user.email = privacy.json identity, or the accepted real pair (D6)."""
    try:
        values = [run_git(top, 'config', '--local', '--get', key) for key in ('user.name', 'user.email')]
        if any(done.returncode != 0 for done in values):
            return False
        name, email = (done.stdout.decode('utf-8', 'surrogateescape').strip() for done in values)
        return identity_ok(top, f'{name} <{email}>')
    except Exception:
        return False


def check_lines(project: Path, env: Mapping[str, str] | None = None) -> list[tuple[bool, str]]:
    """The `privacy:` line, then the `private:` lines (sessions_privacy_mark); none outside a git repo."""
    try:
        top = repo_top(project)
    except Refusal:
        return []
    return _mode_lines(top, os.environ if env is None else env) + marks.mark_check_lines(top)


def _mode_lines(top: Path, env: Mapping[str, str]) -> list[tuple[bool, str]]:
    """`privacy: hooks active, identity set, lists user N + project N`, or one fail line with each fix; none when the
    repo has no privacy.json. Never an identity value, list path or run-time term (D20)."""
    try:
        config = read_config(top)
        if config is None:
            return _leftover(top)
        if not mode_of(config):
            return [(True, 'privacy: off (sessions.py privacy on turns it on)')]
    except ConfigUnreadable:
        return [(False, f'privacy: {CONFIG} unreadable: the hooks refuse every commit until it is fixed (fix the file, '
                        f'then {ON_FIX})')]
    problems = []
    active, said = privacy_hooks.hooks_active(top)
    if not active:
        masker = _masker(top, env)
        problems.append(_shown(top, said, masker) if masker else f'hooks inactive; fix: {ON_FIX}')
    if not _identity_set(top):
        problems.append(f'identity not set; fix: {ON_FIX}')
    try:
        lists = load_lists(top, env, config, required=True)
    except ListsProblem as problem:
        lists = None
        state = 'missing or empty' if isinstance(problem, ListsMissing) else 'unreadable'
        problems.append(f'a names list is {state}, names not checked; fix: create or repair it (sessions.py privacy '
                        f'on shows its path)')
    block = block_problem(top, PRIVACY_HEADING, 'the privacy block')
    if block is not None:
        problems.append(f'{block}; fix: {ON_FIX}')
    if problems or lists is None:
        return [(False, 'privacy: ' + '; '.join(problems))]  # lists None only with a problem said
    return [(True, f'privacy: hooks active, identity set, lists user {len(lists.user)} + project {len(lists.project)}')]


def _leftover(top: Path) -> list[tuple[bool, str]]:
    """No privacy.json: a FAIL line when our commit hooks or the privacy block remain (D8: removed config said)."""
    try:
        hooks = any(privacy_hooks.hook_state(top, name) == 'ours' for name in ('pre-commit', 'commit-msg'))
    except Exception:  # git cannot say where hooks live: the block decides
        hooks = False
    return [(False, GONE)] if hooks or section_read(top, PRIVACY_HEADING) else []


# -- on / off ------------------------------------------------------------------------------------------------------

def _list_state(path: Path) -> str:
    try:
        text = privacy_scan.read_list(path)
    except ListsProblem:
        return 'unreadable: make it a UTF-8 text file'
    if text is None:
        return 'missing'
    count = len(privacy_scan.parse_list(text, 'U')[0])
    return f'{count} name(s)' if count else 'empty'


def _block_hash(top: Path, key: str) -> str | None:
    """A block's hash as written: the sessions database's key, else privacy.json `blocks`."""
    stored = _written_hash(top, key)
    if stored is not None:
        return stored
    try:
        blocks = (read_config(top) or {}).get(BLOCKS)
    except ConfigUnreadable:
        return None
    value = blocks.get(BLOCK_OF_KEY[key]) if isinstance(blocks, dict) else None
    return value if isinstance(value, str) else None


def _store_hashes(top: Path, values: Mapping[str, str]) -> None:
    """Each written block's hash: in the project's sessions database when it has one (none is made for it: it could
    get committed), else in privacy.json `blocks`."""
    if not values:
        return
    with _reading(top) as conn:
        has_database = conn is not None
    if has_database:
        with _writing(top) as conn:
            for key, value in values.items():
                store.set_setting(conn, key, value)
        return
    config = read_config(top)
    if config is None:
        return
    kept = config.get(BLOCKS)
    blocks: dict[str, Any] = kept if isinstance(kept, dict) else {}
    config[BLOCKS] = {**blocks, **{BLOCK_OF_KEY[key]: value for key, value in values.items()}}
    write_config(top, config)


def _block_lines(top: Path, headings: tuple[str, ...]) -> list[str]:
    """The plan's words for the blocks, one line per file they live in."""
    held: dict[str, list[str]] = {}
    for heading in headings:
        held.setdefault(file_label(top, heading), []).append(heading)
    return [f'  {name}: the {" and ".join(named)} block' + ('s' if len(named) > 1 else '') for name, named in held.items()]


def _write_blocks(top: Path) -> bool:
    """The privacy and private-paths blocks into the instruction file each lives in (project_file); False when one
    was edited by hand (kept) or both files hold it (refused, neither written)."""
    stored, complete = {}, True
    for heading, key, text in ((PRIVACY_HEADING, PRIVACY_KEY, privacy_block_text()),
                               (PRIVATE_HEADING, PRIVATE_KEY, private_block_text())):
        try:
            path = project_file(top, heading)
        except Refusal as refusal:  # both files came to hold it since the check: neither written
            complete = False
            print(f'  {refusal}')
            continue
        result = write_section(path, text, written=_block_hash(top, key), heading=heading)
        if result == 'refused-edited':
            complete = False
            print(f'  {path.name} {heading}: edited by hand, kept; remove it by hand to have it written again')
        else:
            stored[key] = section_hash(text)
            print(f'  {path.name} {heading}: {result}')
            skipped = skipped_text(top, heading, f'the {heading} block')
            if skipped is not None:
                complete = False
                print(f'  {skipped}; fix: {ON_FIX}')
    _store_hashes(top, stored)
    return complete


def _refuse_linked_config(top: Path) -> None:
    common = git_start.text(top, 'rev-parse', '--git-common-dir')
    if common is not None and is_linked(top / common / 'config'):
        raise Refusal("the config in this project's git folder is a link, so git would write the identity elsewhere. "
                      'Put a real file there with the contents copied into it, then again.')


def _on(top: Path, env: Mapping[str, str], apply: bool, name: str | None) -> int:
    config = report.config_or_refusal(top)
    if name is not None:
        try:
            lists = load_lists(top, env, {}, required=False)
            refused = identity_refused(name, Matcher(lists.user, lists.allowed_phrases), _terms(top, env))
        except Exception as error:  # a list or git config that cannot be read: the name cannot be checked
            raise Refusal(f'--name could not be checked: {error}') from None
        if refused:
            raise Refusal(PUBLIC_NAME)
    try:
        data = report.completed(config, name)
    except Refusal:
        if apply:
            raise
        data = None  # the plan says --name is needed
    masker = _masker(top, env)
    try:
        changes = privacy_hooks.install_plan(top)
    except privacy_hooks.HooksRefused as refused:
        why = _shown(top, str(refused), masker) if masker else f'details {UNMASKED}'
        raise Refusal(f'the privacy hooks cannot be installed here: {why}') from None
    ignore = report.missing_lines(top / '.gitignore', GITIGNORE_LINES)
    user_path = privacy_scan.LISTS_DIR_OF(env) / privacy_scan.USER_LIST
    both = both_refusals(top, (PRIVACY_HEADING, PRIVATE_HEADING))
    if both and apply:  # before any write: a block in both files is never picked for
        raise Refusal('; '.join(both))
    if not apply:
        print('privacy on: plan (nothing written; run again with --apply to do it):')
        what = 'create it' if config is None else 'mode on' + (', public identity from --name' if name else '')
        print(f'  {CONFIG}: {what}' + ('' if data else f' ({report.NAME_HINT})'))
        print(f'  .gitignore: {"add " + ", ".join(ignore) if ignore else "holds the machine-only lines"}')
        print('  git identity: this repo\'s local user.name and user.email = the privacy.json identity')
        for change in changes:
            print(f'  hooks: {change.kind} {_shown(top, change.path.as_posix(), masker) if masker else change.path.name}')
            if change.kind in ASKED:
                print(_shown(top, privacy_hooks.diff_text(change), masker) if masker else f'  (the diff is {UNMASKED})')
        if not changes:
            print('  hooks: installed already')
        for line in _block_lines(top, (PRIVACY_HEADING, PRIVATE_HEADING)):
            print(line)
        for line in both:
            print(f'  refused: {line}')
        print(f'  user list: {report.home_shown(user_path, env)} ({_list_state(user_path)}; you fill it, '
              f'{USER_LIST_HELP})')
        listed = report.project_list_path(env, data) if data and config else None
        shown = f'{report.home_shown(listed, env)} ({_list_state(listed)})' if listed else 'created empty'
        print(f'  project list: {shown}')
        return 1 if both else 0
    assert data is not None
    # Hooks first (M6): a hook changed under the plan or a failed write leaves mode off, nothing else written.
    failed = False
    try:
        said = privacy_hooks.apply_changes(changes, lambda change: True)  # --apply = yes to the plan it showed
    except OSError as error:  # type only: its text holds the path
        said, failed = [f'a hook could not be written ({type(error).__name__})'], True
    print('privacy on: hooks')
    for line in _hook_lines(top, said, masker):
        print(f'  hooks: {line}')
    if failed or any(line.endswith(privacy_hooks.CHANGED) for line in said):
        print(f'  nothing else written ({CONFIG} mode not on): run {ON_FIX} again')
        return 1
    data['mode'] = True
    write_config(top, data)
    report.add_lines(top / '.gitignore', ignore)
    set_identity(top)
    print(f'  {CONFIG} mode on; .gitignore {"+ " + ", ".join(ignore) if ignore else "unchanged"}; git identity set')
    complete = _write_blocks(top)
    listed = report.project_list_path(env, data)
    made = report.create_empty(listed)
    state = _list_state(user_path)
    print(f'  user list: {report.home_shown(user_path, env)} ({state}; you fill it, {USER_LIST_HELP}'
          + ('; until then every commit is refused)' if state in ('missing', 'empty') else ')'))
    print(f'  project list: {report.home_shown(listed, env)} ({"created empty; " if made else ""}you fill it: clients, '
          f'code names, colleagues)')
    print('Claude never reads or writes either list.')
    return 0 if complete else 1


def _autonomous(top: Path) -> bool:
    """The autonomous section in an instruction file (both: present), or the switch on: its pre-push scan stays
    (sessions_claude_md)."""
    return project_state(top, '', heading=HEADING) != 'missing' or read_mode(top) == AUTONOMOUS


def _off(top: Path, env: Mapping[str, str], apply: bool) -> int:
    config = report.config_or_refusal(top)
    keep_push = _autonomous(top)
    names = tuple(name for name in privacy_hooks.HOOKS if not (keep_push and name == 'pre-push'))
    masker = _masker(top, env)
    marked = bool(config and isinstance(config.get('private'), list) and config['private'])
    kept = (f'kept: the names lists, {CONFIG} (mode off), the .gitignore lines ({", ".join(GITIGNORE_LINES)}), '
            + (f'the {PRIVATE_HEADING} block (a mark holds), ' if marked else '') + 'the local git identity'
            + ('; the pre-push scan (this autonomous project relies on it)' if keep_push else ''))
    blocks = [(PRIVACY_HEADING, PRIVACY_KEY, privacy_block_text())] + (
        [] if marked else [(PRIVATE_HEADING, PRIVATE_KEY, private_block_text())])  # final-b M3: no mark, no block
    both = both_refusals(top, tuple(heading for heading, _, _ in blocks))
    if both and apply:  # before any write: privacy stays on while a block is in both files
        raise Refusal('; '.join(both))
    if not apply:
        print('privacy off: plan (nothing written; run again with --apply to do it):')
        print(f'  {CONFIG}: mode off' if config else f'  {CONFIG}: none')
        print(f'  hooks: our {", ".join(names)} removed (a foreign hook keeps its own lines)')
        for line in _block_lines(top, tuple(heading for heading, _, _ in blocks)):
            print(f'{line} removed')
        for line in both:
            print(f'  refused: {line}')
        print(f'  {kept}')
        return 1 if both else 0
    complete = True
    if config is not None and config.get('mode') is not False:
        config['mode'] = False
        write_config(top, config)
    try:
        said = privacy_hooks.uninstall(top, hooks=names)
    except privacy_hooks.HooksRefused as refused:
        said, complete = [str(refused)], False
    print('privacy off:' + ('' if config is None else f' {CONFIG} mode off'))
    complete = complete and not any(line.endswith(privacy_hooks.CHANGED) for line in said)
    for line in _hook_lines(top, said, masker):
        print(f'  hooks: {line}')
    for heading, key, text in blocks:
        try:
            path = project_file(top, heading)
        except Refusal as refusal:  # both files came to hold it since the check: both kept
            complete = False
            print(f'  {refusal}')
            continue
        removed = remove_section(path, text, written=_block_hash(top, key), heading=heading)
        if removed == 'edited-kept':
            complete = False
            print(f'  {path.name} {heading}: edited by hand, kept; remove it yourself')
        else:
            print(f'  {path.name} {heading}: {removed}')
    print(f'  {kept}')
    return 0 if complete else 1
