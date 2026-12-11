"""`privacy scan`, `history`, `share` (j277 T7; spec D8 (2), D16, D18, D20) and the file helpers `privacy on` shares.

scan = the gate: the tracked tree (index blobs: paths, D10/D11 path rules, names, terms, keys), the commits in the
range (`--since REF`: REF..HEAD; default: the commits no remote has; `--full`: every ref's history) through
privacy_commits.scan_commits (messages, identities with the accepted real pair, added lines), local branch and tag
names, and with mode on the hooks (D8 (1)). history = the same over every ref's history, read only: counts by kind
and list entry; each finding only into `temp/` (D16). share = the history report, then `shared`, the project list,
owner-only paths as `publish-ignore` (D18). Output masked (D20); exit 0 clean, 1 findings, 2 failure (fail closed).
Part of sessions.py, one module per area (j207)."""
from __future__ import annotations

import os
import re
import tempfile
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import privacy_hooks
import privacy_scan
from outside_hook_privacy import CONFIG, ConfigUnreadable, read_config
from privacy_commits import GITLINK_MODE, WARNING_KINDS, Scope, git, objects, path_kinds, run_git, scan_commits, \
    scope_of
from privacy_config import new_config, real_identity, write_config
from privacy_hooks import LEGEND
from privacy_scan import Finding, ListsProblem, load_lists, scan_text, shown
from sessions_base import Refusal

BATCH = 256  # blobs read per `cat-file --batch`: bounds memory on a large tree
TEMP = 'temp'  # D10 machine-only folder: the only place `history --out` writes
DEFAULT_OWNER_ONLY = 'docs/'  # D10: owner-only when the repo has it and privacy.json names none
NEED_NAME = ('privacy.json is created with a public identity: give --name NAME, the name this repo\'s commits carry '
             '(a public one, never your own).')
NAME_HINT = "needs --name NAME: the public name this repo's commits carry, never your own"  # plan lines (M5)
NO_REMOTE = ('  no remote here: every commit on every branch is scanned (fail closed); old findings: sessions.py privacy '
             'history reports them, --since REF scans only after REF')
# = sinterlib/publish_repo.py SOURCE_REF and BRANCH_REFUSED (a test pins them): share writes only what publish takes
BRANCH_NAME = re.compile(r'[A-Za-z0-9._/-]+')
BRANCH_REFUSED = ('the branch to share is not a name publish takes (letters, digits and . _ / - only; no leading -, '
                  'no ..): rename it (git branch -m <new name>), then run privacy share again.')
SHARE_RULE = ('Invite colleagues to that new shared repo only. Never make this repo public, invite people to it, or push '
              'it to a remote others read.')


# -- files (privacy on, share) -------------------------------------------------------------------------------------

def missing_lines(path: Path, lines: Sequence[str]) -> list[str]:
    """`lines` the file at `path` does not hold yet (compared stripped); all of them when there is no file."""
    try:
        held = {line.strip() for line in path.read_bytes().decode('utf-8-sig', 'replace').splitlines()}
    except FileNotFoundError:
        held = set()
    return [line for line in lines if line not in held]


def add_lines(path: Path, lines: Sequence[str]) -> None:
    """Append `lines` in the file's own line ending: whole new bytes computed first, temp file beside, replace."""
    if not lines:
        return
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        data = b''
    ending = b'\r\n' if b'\r\n' in data else b'\n'
    if data and not data.endswith((b'\n', b'\r')):
        data += ending
    data += b''.join(line.encode('utf-8') + ending for line in lines)
    handle, temp_name = tempfile.mkstemp(dir=path.parent, prefix=f'.{path.name}.', suffix='.tmp')
    try:
        with os.fdopen(handle, 'wb') as temp:
            temp.write(data)
        os.replace(temp_name, path)
    except BaseException:
        Path(temp_name).unlink(missing_ok=True)
        raise


def home_shown(path: Path | str, env: Mapping[str, str]) -> str:
    """`path` with the home folder as `~`: D3 shows list and repo paths, D20 prints no home path (a run-time term)."""
    text = Path(path).as_posix()
    for key in ('USERPROFILE', 'HOME'):
        home = env.get(key, '').replace(chr(92), '/').rstrip('/')
        if not home or re.fullmatch(r'[A-Za-z]:', home):
            continue  # a bare root or drive is no one's home
        held, prefix = (text.lower(), home.lower()) if os.name == 'nt' else (text, home)
        if held == prefix or held.startswith(prefix + '/'):
            return '~' + text[len(home):]
    return text


def project_list_path(env: Mapping[str, str], config: Mapping[str, Any]) -> Path:
    return privacy_scan.LISTS_DIR_OF(env) / privacy_scan.PROJECT_LISTS / f"{config['id']}.txt"


def create_empty(path: Path) -> bool:
    """The project list, created empty (D3: the user fills it); False when it is there already."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        path.open('xb').close()
    except FileExistsError:
        return False
    return True


def completed(config: dict[str, Any] | None, name: str | None) -> dict[str, Any]:
    """`config` with P8 defaults for missing keys; `name` given: the public identity from it. Neither -> Refusal."""
    has_identity = isinstance((config or {}).get('identity'), dict)
    if not name and not has_identity:
        raise Refusal(NEED_NAME)
    fresh = new_config(name or 'project')
    data = dict(config or {})
    if not isinstance(data.get('id'), str) or not privacy_scan.PROJECT_ID.fullmatch(data['id']):
        data['id'] = fresh['id']
    if name:
        data['identity'] = fresh['identity']
    for key, value in fresh.items():
        data.setdefault(key, value)
    return data


def config_or_refusal(top: Path) -> dict[str, Any] | None:
    try:
        return read_config(top)
    except ConfigUnreadable as error:
        raise Refusal(f'{CONFIG} cannot be read ({error}): fix or remove it, then run again.') from None


# -- scan, history -------------------------------------------------------------------------------------------------

def _has_refs(top: Path, prefix: str) -> bool:
    return bool(git(top, 'for-each-ref', '--count=1', '--format=%(refname)', prefix).strip())


def has_remote(top: Path) -> bool:
    """Any remote-tracking ref: without one `--not --remotes` excludes nothing (every commit is scanned)."""
    return _has_refs(top, 'refs/remotes')


def commits_of(top: Path, since: str | None, full: bool) -> list[str]:
    """full: every ref's history; since: REF..HEAD; default: HEAD's and every local branch's commits no remote has
    (HEAD too: a detached HEAD's commits are on no branch, X1 N1)."""
    if full:
        return git(top, 'rev-list', '--all').decode('ascii').split()
    if since is not None:
        if run_git(top, 'rev-parse', '--verify', '-q', 'HEAD^{commit}').returncode != 0:
            return []  # no commit yet
        return git(top, 'rev-list', f'{since}..HEAD').decode('ascii').split()
    head = run_git(top, 'rev-parse', '--verify', '-q', 'HEAD^{commit}').returncode == 0
    if not head and not _has_refs(top, 'refs/heads'):
        return []  # no commit yet
    return git(top, 'rev-list', *(['HEAD'] if head else []), '--branches', '--not', '--remotes').decode('ascii').split()


def tree_findings(top: Path, scope: Scope) -> tuple[int, list[Finding]]:
    """(tracked files read, findings): each index entry's path rules and content, as the pre-commit hook reads them."""
    entries: dict[str, str] = {}
    for entry in git(top, 'ls-files', '-s', '-z').decode('utf-8', 'surrogateescape').split('\0'):
        info, _, path = entry.partition('\t')
        parts = info.split(' ')
        if len(parts) == 3 and path and parts[0] != GITLINK_MODE:
            entries.setdefault(path, parts[1])
    found: list[Finding] = []
    listed = list(entries.items())
    for start in range(0, len(listed), BATCH):
        chunk = listed[start:start + BATCH]
        blobs = objects(top, [sha for _, sha in chunk])
        for path, sha in chunk:
            where = scope.mask(path)
            found += [Finding(where, 0, kind, None) for kind in path_kinds(path, scope)]
            found += [replace(finding, path=where) for finding in scan_text(path, blobs[sha], scope.matcher, scope.terms)]
    return len(listed), found


def ref_findings(top: Path, scope: Scope) -> tuple[int, list[Finding]]:
    """Local branch and tag names (what a push sends)."""
    refs = [ref for ref in git(top, 'for-each-ref', '--format=%(refname)', 'refs/heads', 'refs/tags')
            .decode('utf-8', 'surrogateescape').splitlines() if ref]
    found = [replace(finding, path=f'{finding.path} (ref name)')
             for ref in refs for finding in scan_text(ref, b'', scope.matcher, scope.terms)]
    return len(refs), found


def _print_findings(found: list[Finding]) -> int:
    """Warnings, then blocking findings; their count."""
    for finding in dict.fromkeys(finding for finding in found if finding.kind in WARNING_KINDS):
        print(f'  warning: {shown(finding)}')
    blocking = list(dict.fromkeys(finding for finding in found if finding.kind not in WARNING_KINDS))
    for finding in blocking:
        print(f'  {shown(finding)}')
    return len(blocking)


def _failed(verb: str, error: Exception, scope: Scope | None, env: Mapping[str, str]) -> int:
    """No scope to mask with (D20, final-b M4): a list problem as its path from home and its fix, else the type."""
    text = ' '.join(str(error).split()) or type(error).__name__
    if scope is None:
        text = (f'{home_shown(error.path, env)}: {error.fix}' if isinstance(error, ListsProblem)
                else type(error).__name__)
    print(f'privacy {verb}: the check could not run: {scope.mask(text) if scope else text}')
    return 2


def run_scan(top: Path, env: Mapping[str, str], since: str | None, full: bool) -> int:
    if since is not None and since.startswith('-'):
        raise Refusal(f'--since takes a commit or ref name, not an option (got {since}).')
    scope = None
    try:
        scope = scope_of(top, env)
        hooks_ok, hooks_line = privacy_hooks.hooks_active(top) if scope.mode else (True, '')
        files, found = tree_findings(top, scope)
        commits = commits_of(top, since, full)
        remote = full or since is not None or has_remote(top)
        found += scan_commits(top, commits, real_identity(top), scope=scope)
        refs, named = ref_findings(top, scope)
        found += named
    except Exception as error:  # fail closed: the gate fails when the scan cannot run
        return _failed('scan', error, scope, env)
    span = 'whole history' if full else f'since {scope.mask(since)}' if since else \
        'not on any remote' if remote else 'no remote: every branch'
    print(f'privacy scan: {files} tracked files, {len(commits)} commits ({span}), {refs} ref names')
    if not remote:
        print(NO_REMOTE)
    blocking = _print_findings(found)
    if not hooks_ok:
        print(f'  hooks: {scope.mask(hooks_line)}')
    elif not scope.mode:
        print('  hooks: not checked (privacy mode off)')
    if blocking or not hooks_ok:
        print(f'privacy scan: gate failed ({blocking} finding(s){", hooks inactive" if not hooks_ok else ""}; {LEGEND})')
        return 1
    print('privacy scan: clean')
    return 0


def _out_path(top: Path, out: str) -> Path:
    """`--out` under the repo's temp/ (D10 machine-only), never a tracked place (D16)."""
    target = (top / out).resolve()
    folder = (top / TEMP).resolve()
    if target == folder or not target.is_relative_to(folder):
        raise Refusal(f'--out goes under {TEMP}/ in this repo (gitignored, never tracked): got {out}.')
    return target


def history_report(top: Path, env: Mapping[str, str], out: str | None = None) -> int:
    """D16: read only; counts by kind and list entry on stdout, each finding only into `out` (under temp/)."""
    target = _out_path(top, out) if out is not None else None
    scope = None
    try:
        scope = scope_of(top, env)
        names = load_lists(top, env, None, required=False).user
        commits = commits_of(top, None, full=True)
        found = scan_commits(top, commits, real_identity(top), scope=scope)
        refs, named = ref_findings(top, scope)
        found += named
    except Exception as error:
        return _failed('history', error, scope, env)
    print(f'privacy history: {len(commits)} commits, {refs} ref names read (read only: nothing changed)')
    if not names:
        print('  names not checked: your names list is missing or empty (sessions.py privacy on shows its path)')
    counts = Counter((finding.kind, finding.entry or '') for finding in dict.fromkeys(found))
    for (kind, entry), count in sorted(counts.items()):
        print(f'  {kind}{" " + entry if entry else ""}: {count}')
    blocking = [finding for finding in dict.fromkeys(found) if finding.kind not in WARNING_KINDS]
    if target is not None:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(''.join(f'{shown(finding)}\n' for finding in dict.fromkeys(found)), encoding='utf-8')
        print(f'  each finding: {TEMP}/{target.relative_to((top / TEMP).resolve()).as_posix()} ({LEGEND})')
        if run_git(top, 'check-ignore', '-q', '--', str(target)).returncode != 0:
            print(f'  {TEMP}/ is not gitignored here (privacy on adds it): never commit that file')
    elif found:
        print(f'  each finding: run again with --out {TEMP}/privacy-history.txt')
    print('  Old findings block only a push to a new remote. Rewriting history is your call; Sinter never offers it.')
    return 1 if blocking else 0


# -- share (D18) ---------------------------------------------------------------------------------------------------

def _publish_ignore(top: Path, entry: str) -> str:
    """A folder (trailing `/`, or a folder in the work tree) -> `/<folder>/**`: a gitattributes pattern naming a
    folder never applies to the files inside, and publish reads the attribute per file."""
    bare = entry.strip().strip('/')
    folder = entry.strip().endswith('/') or (top / bare).is_dir()
    return f'/{bare}/** publish-ignore' if folder else f'/{bare} publish-ignore'


def run_share(top: Path, env: Mapping[str, str], apply: bool, name: str | None) -> int:
    config = config_or_refusal(top)
    done = run_git(top, 'symbolic-ref', '-q', '--short', 'HEAD')
    branch = done.stdout.decode('utf-8', 'surrogateescape').strip()
    if done.returncode != 0 or not branch:
        raise Refusal('HEAD is not on a branch: check out the branch to share, then run again.')
    if not BRANCH_NAME.fullmatch(branch) or branch.startswith('-') or '..' in branch:
        raise Refusal(BRANCH_REFUSED)
    if apply:
        config = completed(config, name)  # refuses before anything is written
    history_report(top, env)
    owner_only = list((config or {}).get('owner_only') or ([DEFAULT_OWNER_ONLY] if (top / 'docs').is_dir() else []))
    attributes = missing_lines(top / '.gitattributes', [_publish_ignore(top, entry) for entry in owner_only])
    make_empty = not (top / '.gitattributes').exists() and not attributes  # publish needs the root file (final-b M5)
    kept = (config or {}).get('shared')
    shared = kept if isinstance(kept, dict) and kept.get('source_ref') else {'source_ref': branch}
    show = _share_masker(top, env, [branch, str(shared.get('source_ref', '')), *owner_only, *attributes])
    print(f'privacy share{"" if apply else ": plan (nothing written; run again with --apply to do it)"}:')
    print(show(f'  {CONFIG}: shared from {shared.get("source_ref", branch)}; owner-only: '
               f'{", ".join(owner_only) or "none"}'))
    held = 'create it empty (nothing owner-only)' if make_empty else 'holds the publish-ignore lines'
    print(show(f'  .gitattributes: {"add " + ", ".join(attributes) if attributes else held}'))
    if not apply:
        if config is None and not name:
            print(f'  {NAME_HINT} (with --apply)')
        listed = project_list_path(env, config) if config and config.get('id') else None
        print(f'  project list: {home_shown(listed, env) + " (created empty if missing)" if listed else "created empty"}')
    else:
        assert config is not None
        config['shared'] = shared
        config['owner_only'] = owner_only
        write_config(top, config)
        add_lines(top / '.gitattributes', attributes)
        if make_empty:
            create_empty(top / '.gitattributes')
        listed = project_list_path(env, config)
        made = create_empty(listed)
        print(f'  project list: {home_shown(listed, env)} ({"created empty: " if made else ""}you fill it: clients, code '
              f'names, colleagues; Claude never reads or writes it)')
    if attributes or make_empty:
        print(show(f'  commit .gitattributes on {branch}: publish reads the source commit'))
    print(show(f'{"Then" if apply else "After --apply"}, from the Sinter folder: python sinter.py publish --repo '
               f'{home_shown(top, env)} (into a new shared repo). {SHARE_RULE}'))
    return 0


def _share_masker(top: Path, env: Mapping[str, str], values: Sequence[str]) -> Any:
    """D20 (final-b M4, X1 N2): names and run-time terms as ***; the lists unreadable -> `values` and the repo's own
    folder name hidden instead, and the repo's path (its parent folders too: final-d N3) as `<repo>`."""
    try:
        scope = scope_of(top, env)
        return scope.mask
    except Exception:  # fail closed: say less
        hidden = sorted({value for value in (*values, top.name) if value}, key=len, reverse=True)
        repo_forms = sorted({home_shown(top, env), Path(top).as_posix(), str(top)}, key=len, reverse=True)
        def hide(text: str) -> str:
            for form in repo_forms:
                text = text.replace(form, '<repo>')
            for value in hidden:
                text = text.replace(value, '***')
            return text
        return hide
