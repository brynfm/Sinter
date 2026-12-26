"""j205 D2/D3 (spec docs/2026-11-27-two-repos-spec.md): `sinter.py publish`. One snapshot commit of the canary-proven
`good` minus the publish-ignore paths, built by plumbing in the home repo; every check (sinterlib/publish_checks.py); a
plan; `--apply` pushes it by URL to the shared repo. Shared history is fast-forward only, so a leak is permanent:
nothing is pushed unless every check passed. Home index and work tree untouched; no force, no `+` refspec.
j741 D2 (O8): Sinter's own publish takes proven.soaked_good (proof older than proven.SOAK_SECONDS), only when it is a
strict descendant of the published tip's Published-from source; local good decides only N2. `--good-now d<N>`: local
good unsoaked on the coordinator's recorded `push-ok <sha> good-now`."""
from __future__ import annotations

import os
import re
import sys
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path

from sinterlib import pack, process, proven, publish_repo
from sinterlib import publish_checks as checks
from sinterlib.config import Refusal, config_dir
from sinterlib.old_names import NEW_STATE, OLD_SHARED_REF, OLD_SHARED_URL_KEY
from sinterlib.proven import PROVEN_REFLOG, is_proven_line

SHARED_REF = 'refs/sinter/shared/main'  # the home repo's copy of shared main; moved only by fetch or a done push
MAIN_REF = 'refs/heads/main'
GOOD_REF = 'refs/heads/good'
LS_REMOTE_SECONDS = 60
FETCH_SECONDS = 300
PUSH_SECONDS = 600
# The role check may wait on the owner's code: its window is role_console.ROLE_CONFIRM_SECONDS
# (skills/sessions/skill/role_console.py; publish imports no sessions code, so mirrored here and pinned equal by
# tests/test_publish.py). The bound = that window plus a margin for the walk, db reads and Python's start.
OWNER_CODE_SECONDS = 60  # = role_console.ROLE_CONFIRM_SECONDS
ROLE_CHECK_MARGIN_SECONDS = 30
ROLE_CHECK_SECONDS = OWNER_CODE_SECONDS + ROLE_CHECK_MARGIN_SECONDS
ROLE_LOG_PREFIX = 'publish-role-check-'  # j741 D1: a crashed role check's stderr, local only
OK_ID = re.compile(r'd[0-9]+')
NOTHING_SOAKED = 'Publish: nothing soaked yet{due}'
NOT_CANARY = 'C4 machine: not the canary (its machine list sets no "canary": true)'
NOT_NEWER = 'Publish: nothing to publish: {label} {good} is not newer than the published {source}'
TRACEBACK = 'Traceback (most recent call last):'
EXCEPTION_CLASS = re.compile(r'([A-Za-z_][\w.]*)(?=: |$)')  # the line after a traceback: `module.Class: message`
COLOUR = re.compile(r'\x1b\[[0-9;]*[A-Za-z]')  # 3.13 colours a traceback under FORCE_COLOR / PYTHON_COLORS
PUBLIC_REPO, SHARED_REPO = 'public repo', 'shared repo'  # what Sinter's path says; `--repo` keeps its words
GOOD_LEFT = 'Refused: the public repo has a good branch; it holds main only: delete it there. Nothing pushed.'
DEFAULT_BRANCH = "Set the default branch to main in the repository's settings."
NOTHING_PUSHED = 'Publish: nothing pushed (a check failed).'


def no_url(target: str) -> str:
    return f"Set the {target}'s URL first: git config --local sinter.sharedUrl <url>"


def _recreated(ref: str, target: str) -> str:
    return f'After the {target} is recreated: git update-ref -d {ref}'


NO_URL = no_url(PUBLIC_REPO)
RECREATED = _recreated(SHARED_REF, PUBLIC_REPO)
# The code that decides the push (N2): must equal good's copy, never a half-edited work tree's.
CHECK_FILES = ('sinterlib/publish.py', 'sinterlib/publish_checks.py', 'sinterlib/publish_media.py',
               'sinterlib/publish_repo.py', 'sinterlib/git_start.py', 'sinterlib/process.py', 'sinterlib/proven.py',
               'sinterlib/pack.py', 'skills/sessions/skill/prepush_scan.py', 'skills/sessions/skill/privacy_scan.py',
               'skills/sessions/skill/privacy_readings.py', 'skills/sessions/skill/privacy_terms.py',
               'skills/sessions/skill/privacy_text.py', 'skills/sessions/skill/outside_hook_privacy.py',
               'skills/sessions/skill/outside_hook_core.py', 'skills/sessions/skill/outside_hook_paths.py',
               'skills/sessions/skill/privacy_hooks.py',
               'skills/sessions/skill/privacy_hooks_install.py', 'skills/sessions/skill/privacy_commits.py',
               'skills/sessions/skill/privacy_config.py', 'skills/sessions/skill/privacy_metadata.py',
               'skills/sessions/skill/privacy_metadata_fields.py', 'skills/sessions/skill/privacy_metadata_image.py',
               'skills/sessions/skill/privacy_metadata_pdf.py', 'skills/sessions/skill/role_fence.py',
               'skills/sessions/skill/role_identity.py', 'skills/sessions/skill/role_console.py',
               'skills/sessions/skill/pid_namespace.py', 'skills/sessions/skill/push_range.py',
               'skills/sessions/skill/git_start.py',
               # j741 D2: what picks the published hash (soak) and checks --good-now's OK
               'sinterlib/proven.py', 'skills/sessions/skill/sessions_push_good.py',
               'skills/sessions/skill/sessions_push_main.py', 'skills/sessions/skill/sessions_land_worktree.py')
CAUSE_PREFIXES = ('!', 'error:', 'fatal:', 'remote:')
PLAIN_ARGUMENT = re.compile(r'[A-Za-z0-9_./:@%+=,-]+')


def run(sinter: Path, env: Mapping[str, str], *, apply: bool, audit: bool, canary: bool, allow_binary: list[str],
        new_top: list[str], now: datetime, repo: Path | None = None,
        config_changed: bool = False, good_now: str | None = None) -> tuple[int, list[str]]:
    """The one entry sinter.py calls: (exit code, lines). `repo`: a shared project's folder (spec D15), else Sinter's
    own publish."""
    target = PUBLIC_REPO if repo is None else SHARED_REPO
    if audit and repo is not None:
        return 1, [publish_repo.AUDIT_REFUSED]
    if config_changed and repo is None:
        return 1, [publish_repo.NEEDS_REPO]
    if audit and apply:
        return 1, [f'Refused: --audit only reads the {target}; it takes no --apply.']
    if good_now is not None and (repo is not None or audit or not OK_ID.fullmatch(good_now)):
        return 1, ["Refused: --good-now takes d<N> (the coordinator's decided id) and Sinter's own publish only."]
    if audit:
        return audit_shared(sinter, env)
    return publish(sinter, env, apply=apply, canary=canary, allow_binary=allow_binary, new_top=new_top, now=now,
                   repo=repo, config_changed=config_changed, target=target, good_now=good_now)


def publish(sinter: Path, env: Mapping[str, str], *, apply: bool, canary: bool, allow_binary: list[str],
            new_top: list[str], now: datetime, repo: Path | None = None,
            config_changed: bool = False, target: str, good_now: str | None = None) -> tuple[int, list[str]]:
    names: list[str] = []
    terms: list[tuple[str, str]] = []
    counts: list[str] = []  # how many names, first on every line set after they load
    try:
        now = _utc(now)
        root, config = (sinter, None) if repo is None else publish_repo.read_project(repo)
        if config is not None:  # lists before any refusal that can name the project's branch (D20: masked)
            names, line = publish_repo.names_and_counts(root, config, env)
            counts = [line]
        url = shared_url(root)
        if url is None:
            return 1, [*counts, no_url(target)]
        if config is None:
            lists = _names_lists(sinter, env)
            names, counts = _union(lists), [checks._scanner().loaded_line(*lists)]
        remotes = _remote_urls(root)
        terms = _terms(root, env, url, remotes, sinter_path=config is None)
        project = None if config is None else publish_repo.open_project(root, config, env,
                                                                        config_changed=config_changed)
        _refuse_remote_match(url, remotes, target)
        if config_changed:
            checks._terminal_gate()(env)  # P5: before any network step
        code, lines = _flow(root, url, names, terms, apply=apply, canary=canary, allow_binary=allow_binary,
                            new_top=new_top, now=now, project=project, target=target, checkout=sinter,
                            good_now=good_now)
        return code, [*counts, *lines]
    except Refusal as refusal:
        return 1, [*counts, *checks.mask_reasons([str(refusal)], names, terms)]


def _names_lists(sinter: Path, env: Mapping[str, str]) -> list[list[str]]:
    """Sinter's own publish (P4): the root compat list, then the user list, each when present (not required until D17);
    present but unreadable -> Refusal (P15)."""
    scanner = checks._scanner()
    try:
        text = scanner.read_list(scanner.LISTS_DIR_OF(env) / scanner.USER_LIST)
        own = scanner.read_list(pack.names_file(sinter))
    except scanner.ListsProblem as problem:
        raise Refusal(f'Refused: {publish_repo.home_shown(problem.path, env)}: {problem.fix}') from problem
    user = [entry.text for entry in scanner.parse_list(text or '', 'U')[0]]
    return [pack.names_in(own or ''), user]


def _union(lists: Sequence[Sequence[str]]) -> list[str]:
    return list(dict.fromkeys(name for each in lists for name in each))


def _names(sinter: Path, env: Mapping[str, str]) -> list[str]:
    return _union(_names_lists(sinter, env))


def _terms(sinter: Path, env: Mapping[str, str], url: str, remotes: Sequence[tuple[str, str]], *, sinter_path: bool
           ) -> list[tuple[str, str]]:
    generic = checks._scanner().GENERIC_TERMS  # leak nothing
    return [term for term in checks.run_time_terms(env, sinter, [url, *(value for _, value in remotes)],
                                                   sinter_path=sinter_path)
            if term[1].lower() not in generic]


def audit_shared(sinter: Path, env: Mapping[str, str]) -> tuple[int, list[str]]:
    """Recovery (spec D2): every commit of shared main against today's names, terms and keys, plus the ref rule
    (an empty shared repo has nothing to audit; `refs/pull/*` and the like fail). Read only: the one write is the
    fetch into SHARED_REF. One blob cache across commits: each unique blob is read and scanned once."""
    names: list[str] = []
    terms: list[tuple[str, str]] = []
    counts: list[str] = []
    try:
        url = shared_url(sinter)
        if url is None:
            return 1, [NO_URL]
        lists = _names_lists(sinter, env)
        names, counts = _union(lists), [checks._scanner().loaded_line(*lists)]
        terms = _terms(sinter, env, url, _remote_urls(sinter), sinter_path=True)
        pairs = _ls_remote(sinter, url, target=PUBLIC_REPO)
        tip = _fetch_shared(sinter, url, _heads(pairs), target=PUBLIC_REPO)
        if not any(ref != 'HEAD' for _, ref in pairs):
            return 0, [*counts, 'Audit: the public repo has no main: nothing to audit']
        lines = [f'Audit refs: FAIL {reason}' for reason in _ref_reasons(pairs)]
        failed = bool(lines)
        cache: dict[str, checks.BlobScan] = {}
        rebuilt = checks.rebuilt_commits(sinter, tip)  # computed once
        for commit in _shared_commits(sinter, tip):
            reasons, notes = _audit_commit(sinter, commit, names, terms, cache, rebuilt)
            failed = failed or bool(reasons)
            lines.append(f'Audit {commit}: ' + ('pass' if not reasons else f'FAIL {"; ".join(reasons)}'))
            lines += [f'Audit {commit}: note {note} (a reviewed j489 fixture blob)' for note in notes]
        return (1 if failed else 0), [*counts, *checks.mask_reasons(lines, names, terms)]
    except Refusal as refusal:
        return 1, [*counts, *checks.mask_reasons([str(refusal)], names, terms)]


def _ref_reasons(pairs: list[tuple[str, str]]) -> list[str]:
    """The public repo holds main only (HEAD is a pointer, not a ref of its own): any other ref, good
    included, is unexpected. Called when it lists some ref."""
    refs = {ref: commit for commit, ref in pairs if ref != 'HEAD'}
    reasons = [f'unexpected ref {ref}' for ref in refs if ref != MAIN_REF]
    if refs.get(MAIN_REF) is None:
        reasons.append(f'{MAIN_REF} is missing')
    return reasons


def _shared_commits(sinter: Path, tip: str | None) -> list[str]:
    """Every commit reachable from SHARED_REF, oldest first."""
    if tip is None:
        return []
    return checks.run_git(sinter, 'rev-list', '--reverse', tip).decode().split()


def _audit_commit(sinter: Path, commit: str, names: list[str], terms: list[tuple[str, str]],
                  cache: dict[str, checks.BlobScan], rebuilt: frozenset[str] = frozenset()
                  ) -> tuple[list[str], list[str]]:
    """(reasons, notes): C2, C3 over the commit's tree and message (binary rule off: bytes still scanned), C5: made
    by publish. A rebuilt commit: no C5; a key in a REBUILT_FIXTURE_BLOBS blob is a note."""
    raw = checks._raw_commit(sinter, commit).decode('utf-8', 'surrogateescape')
    message = raw.partition('\n\n')[2]
    source = re.search(rf'^{re.escape(checks.PUBLISHED_FROM)}([0-9a-f]{{40}})$', message, re.MULTILINE)
    o = checks.Outgoing(sinter, commit, source.group(1) if source else commit, None, frozenset(), message,
                        datetime.now(timezone.utc))
    notes: list[str] = []
    c2, c3 = checks.content_clean(o, names, terms, [], binary_rule=False, blob_findings=cache, notes=notes,
                                  note_blobs=checks.REBUILT_FIXTURE_BLOBS if commit in rebuilt else frozenset())
    if commit in rebuilt:
        c5 = [] if _rebuilt_shape_ok(raw) else ['C5 rebuilt commit: unexpected identity or header']
    else:
        c5 = [] if checks.is_publish_commit(sinter, commit) else [
            'C5 not made by publish (author, committer or Published-from line differs)']
    return [*c2, *c3, *c5], notes


def _rebuilt_shape_ok(raw: str) -> bool:
    """A rebuilt commit's headers are one tree, parents, one author, one committer; both people IDENTITY at
    any time zone. C2/C3 read only tree and message, so no other header may carry text."""
    head = raw.partition('\n\n')[0].split('\n')
    labels = [line.split(' ', 1)[0] for line in head]
    person = re.compile(re.escape(checks.IDENTITY) + r' [0-9]+ [+-][0-9]{4}')
    people = [line.split(' ', 1)[1] for line in head if line.startswith(('author ', 'committer '))]
    return (set(labels) <= {'tree', 'parent', 'author', 'committer'} and labels.count('tree') == 1
            and labels.count('author') == labels.count('committer') == 1 and all(map(person.fullmatch, people)))


def _flow(sinter: Path, url: str, names: list[str], terms: list[tuple[str, str]], *, apply: bool, canary: bool,
          allow_binary: list[str], new_top: list[str], now: datetime,
          project: publish_repo.Project | None = None, target: str = PUBLIC_REPO,
          checkout: Path, good_now: str | None = None) -> tuple[int, list[str]]:
    """Spec D3 1-8 after the URL checks, in `sinter` (the repo published). `project` (`--repo`, spec D15): its
    source hash for good, no C4 or N2 (the project's code decides nothing), its identity, its config gate, the email
    check, `main` alone pushed. `checkout`: the Sinter checkout whose role check (`publish` power) runs before the
    push. Sinter's own (j741 D2): `good` = the soaked good (or local good under `good_now`), read once; every later step
    takes it."""
    label, source_line = 'good', ''
    if project is None:
        local = _local_good(sinter)
        _refuse_checks_differ(sinter, local)  # N2: the deciding code is the proven code that runs here
        if good_now is None:
            soaked = proven.soaked_good(sinter, now)
            if soaked is None:
                machine = [] if canary else _check_lines('C4', [NOT_CANARY])  # a non-canary says why
                return 0, [NOTHING_SOAKED.format(due=proven.due_text(proven.next_due(sinter, now))), *machine]
            good, provenance_reasons = soaked, _placement_reasons(sinter, soaked, canary)
            label, source_line = 'soaked good', f'Source: soaked good {soaked}'
        else:
            refusal = good_now_refusal(checkout, good_now, local)
            if refusal is not None:
                raise Refusal(refusal)
            good, provenance_reasons = provenance(sinter, canary, local)
            source_line = f'Source: good {local}, unsoaked ({good_now})'
        c4 = checks.mask_reasons(provenance_reasons, names, terms)
    else:
        good, c4 = project.source, []
    identity = checks.IDENTITY if project is None else project.identity
    remote = _heads(_ls_remote(sinter, url, target=target))
    if project is None and GOOD_REF in remote:  # before fetch and C7
        raise Refusal(GOOD_LEFT)
    tip = _fetch_shared(sinter, url, remote, target=target)
    others = [ref for ref in remote if ref != 'HEAD']
    if tip is None and others:
        raise Refusal(f'Refused: the {target} is not empty ({others[0]}): a first publish needs an empty repo.')
    c7 = checks.tip_is_publish(sinter, tip, names=names, terms=terms, identity=identity, sinter_path=project is None)
    if c7:
        return 1, [*_check_lines('C7', c7), _recreated(shared_ref(sinter), target), NOTHING_PUSHED]
    stale = _not_newer(sinter, good, tip, label) if project is None and tip is not None else None
    if stale is not None:
        return (1, [stale, *_check_lines('C4', c4)]) if c4 else (0, [stale])
    tree, ignored = checks.build_tree(sinter, good, owner_only=None if project is None else project.owner_only)
    if tip is not None and tree == _resolve(sinter, f'{tip}^{{tree}}', 'tree'):
        lines = [f'Publish: nothing new ({target} at {tip})']
        return (1, lines + _check_lines('C4', c4)) if c4 else (0, lines)
    gated = [] if project is None else publish_repo.gate(project, tip)  # D15 (first publish: all counts as changed)
    message = checks.publish_message(now, good)
    new = _commit(sinter, tree, tip, message, now, identity)
    o = checks.Outgoing(sinter, new, good, tip, ignored, message, now, identity, sinter_path=project is None)
    lines, totals = _plan_lines(o, names, terms)
    lines += checks.mask_reasons(gated, names, terms)
    c2, c3 = checks.content_clean(o, names, terms, allow_binary, emails=None if project is None else project.emails,
                                  metadata=project is not None,
                                  allow_patterns=() if project is None else project.binaries)
    c5 = checks.identity_exact(o, names=names, terms=terms)
    results = [('C1', checks.tree_matches(o, names=names, terms=terms)),
               ('C1b', checks.top_level_known(o, new_top, names=names, terms=terms)), ('C2', c2), ('C3', c3),
               *([('C4', c4)] if project is None else []),
               ('C5', c5 if project is None else c5 + publish_repo.identity_reasons(identity, names, terms)),
               ('C6', checks.reach_only_publish(o, names=names, terms=terms)), ('C7', c7)]
    lines += [line for label, reasons in results for line in _check_lines(label, reasons)]
    reasons = [reason for _, found in results for reason in found]
    if reasons:
        return 1, [*lines, NOTHING_PUSHED]
    if not apply:
        planned = [f'{source_line} as of now (apply picks again)' if good_now is None else source_line]
        return 0, [*lines, *(planned if source_line else []),
                   _apply_line(sinter, allow_binary, new_top, project, good_now)]
    refusal = publish_role_refusal(checkout, sinter)
    if refusal is not None:
        raise Refusal(refusal)
    _push_if_clean(reasons, url, new, repo=sinter, target=target)
    lines += [source_line] if source_line else []
    added, changed, removed = totals  # pushed: permanent; from here a failure still names the publish (I2)
    done = (f'Publish: {new} from {"good" if project is None else project.source_ref} {good[:7]} ({added} added, '
            f'{changed} changed, {removed} removed). Check: pass')
    lines += [done] if project is None else checks.mask_reasons([done], names, terms)
    try:
        ref = shared_ref(sinter)
        try:
            checks.run_git(sinter, 'update-ref', '-m', 'sinter publish', ref, new, tip or '')
        except Refusal as refusal:
            raise Refusal(f'{ref} was not moved ({refusal}): the next publish fetches it.')
        if tip is None:
            lines += _confirm_first(sinter, url, new, target)
    except Refusal as refusal:
        after = f'Published {new}; the check after it failed: {str(refusal).removeprefix("Refused: ")}'
        return 1, [*lines, *checks.mask_reasons([after], names, terms)]
    return 0, lines


def provenance(sinter: Path, canary: bool, good: str | None = None) -> tuple[str, list[str]]:
    """C4 (spec D3 1) for local good (`--good-now`): its full hash, read once (or `good`, read by the caller), and the
    reasons it may not publish: newest reflog entry not the canary's proof at that hash, good not an ancestor of main,
    not the canary machine. No good -> Refusal."""
    good = good or _local_good(sinter)
    newest = checks.run_git(sinter, 'reflog', 'show', '-n', '1', '--format=%H%x00%gs', GOOD_REF, '--')
    entry, _, subject = newest.decode('utf-8', 'replace').strip().partition('\0')
    proof = [] if entry == good and is_proven_line(subject) else [
        f'C4 good {good}: newest reflog entry is not "{PROVEN_REFLOG}" at that hash']
    return good, _placement_reasons(sinter, good, canary, proof)


def _local_good(sinter: Path) -> str:
    good = _resolve(sinter, GOOD_REF)
    if good is None:
        raise Refusal(f'Refused: no {GOOD_REF} here: a clean install on the canary sets it (sinter.py install --apply).')
    return good


def _placement_reasons(sinter: Path, good: str, canary: bool, proof: list[str] | None = None) -> list[str]:
    """C4 for the hash published: the canary machine, `proof`'s reasons, an ancestor of main. A soaked good has its
    proven entry by choice (proven.soaked_good)."""
    reasons = [] if canary else [NOT_CANARY]
    reasons += proof or []
    bases = checks.run_git(sinter, 'merge-base', '--all', good, MAIN_REF, ok=(0, 1)).decode().split()
    if bases != [good]:
        reasons.append(f'C4 good {good}: not an ancestor of {MAIN_REF}')
    return reasons


def _not_newer(sinter: Path, good: str, tip: str, label: str) -> str | None:
    """j741 D2: `good` must be a strict descendant of the published tip's Published-from source, so an older soaked good
    never rolls the public repo back. Equal or older -> the nothing-to-publish line; diverged, an unknown source or the
    rebuilt tip (no source of its own) -> Refusal."""
    if tip == checks.REBUILT_TIP:
        raise Refusal(f'Refused: the published tip {tip} is the rebuilt tip (publish_checks.REBUILT_TIP): it names no '
                      'source to compare with. Nothing pushed.')
    message = checks._raw_commit(sinter, tip).decode('utf-8', 'surrogateescape').partition('\n\n')[2]
    sources = set(re.findall(rf'^{re.escape(checks.PUBLISHED_FROM)}([0-9a-f]{{40}})$', message, re.MULTILINE))
    if len(sources) != 1:
        raise Refusal(f'Refused: the published tip {tip} names no single {checks.PUBLISHED_FROM.strip()} source. '
                      'Nothing pushed.')
    source = sources.pop()
    try:
        older = _is_ancestor(sinter, good, source)
        newer = not older and _is_ancestor(sinter, source, good)
    except Refusal as refusal:
        raise Refusal(f'Refused: the published source {source} is unknown here ({refusal}). Nothing pushed.') from None
    if older:
        return NOT_NEWER.format(label=label, good=good, source=source)
    if not newer:
        raise Refusal(f'Refused: {label} {good} and the published source {source} have diverged (a public rollback is '
                      'never published). Nothing pushed.')
    return None


def _is_ancestor(sinter: Path, older: str, newer: str) -> bool:
    """`older` is `newer` or its ancestor; a missing object -> Refusal (run_git)."""
    return checks.run_git(sinter, 'merge-base', '--all', older, newer, ok=(0, 1)).decode().split() == [older]


def good_now_refusal(checkout: Path, ok: str, good: str) -> str | None:
    """`--good-now d<N>` (j741 D2): `sessions.py push-main --good-now d<N> --check-good <good>` from the Sinter checkout
    (ok_refusal: the coordinator's `push-ok <good> good-now`), as publish_role_refusal runs. Exit 0 -> None; exit 1 ->
    its line; anything else -> could-not-run (no traceback text: it may hold a path)."""
    script = checkout / 'skills' / 'sessions' / 'skill' / 'sessions.py'
    ran = process.run_bounded([sys.executable, str(script), 'push-main', '--good-now', ok, '--check-good', good],
                              timeout=ROLE_CHECK_SECONDS, cwd=checkout)
    if ran is None:
        return f'Publish refused: the --good-now check could not run within {ROLE_CHECK_SECONDS} s'
    if ran.code == 0:
        return None
    said = [line.strip() for line in ran.out.splitlines() if line.strip()]
    if ran.code == 1 and said:
        return f'Publish refused: {said[0]}'
    return f'Publish refused: the --good-now check could not run: exit {ran.code}'


def publish_role_refusal(sinter: Path, published: Path) -> str | None:
    """Role fence (spec D7): `sessions.py role check publish --project <published>` run from the Sinter checkout
    `sinter`, caller's own env (its identity); `published` = the repo being published (the caller's own record folder
    never picks the seat). Exit 0 -> None; exit 1 -> its one line; no run, timeout, other exit or exit 1 with no line -> could-not-run."""
    script = sinter / 'skills' / 'sessions' / 'skill' / 'sessions.py'
    ran = process.run_bounded([sys.executable, str(script), 'role', 'check', 'publish', '--project', str(published)],
                              timeout=ROLE_CHECK_SECONDS, cwd=sinter)
    if ran is None:
        return f'Publish refused: role check could not run: did not run or did not finish within {ROLE_CHECK_SECONDS} s'
    if ran.code == 0:
        return None
    if TRACEBACK in COLOUR.sub('', ran.err):  # first: a crash after a printed line still keeps its cause
        return f'Publish refused: role check could not run: {_crash_cause(ran.err)}'
    said = [line.strip() for line in ran.out.splitlines() if line.strip()]
    if ran.code == 1 and said:
        return said[0]
    shown = [line.strip() for line in (ran.err + '\n' + ran.out).splitlines() if line.strip()]
    return f'Publish refused: role check could not run: {shown[0] if shown else f"exit {ran.code}"}'


def _crash_cause(err: str) -> str:
    """j741 D1: a role check that crashed -> its exception class only (role_fence D20: the message may hold a path or
    a name) + where the whole stderr was saved (Claude config's sinter/logs, exclusive create; local only)."""
    lines = COLOUR.sub('', err).splitlines()
    last = max((index for index, line in enumerate(lines) if line.strip() == TRACEBACK), default=None)
    # None: the header only inside a line (an exception group's `+ Exception Group Traceback`): unknown, log kept
    after = '' if last is None else next(
        (line.rstrip() for line in lines[last + 1:] if line.strip() and not line[0].isspace()), '')
    found = EXCEPTION_CLASS.match(after)  # the exception line, never a later message, note or shutdown line
    kind = found.group(1) if found else 'unknown error'
    folder = config_dir(os.environ) / NEW_STATE / 'logs'
    if not folder.is_absolute():  # a relative CLAUDE_CONFIG_DIR would put private paths in the checkout
        return f'{kind} (traceback not saved)'
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    for attempt in range(10):
        name = f'{ROLE_LOG_PREFIX}{stamp}{f"-{attempt}" if attempt else ""}.log'
        try:
            folder.mkdir(parents=True, exist_ok=True)
            with open(folder / name, 'x', encoding='utf-8', newline='') as log:  # stderr keeps its own line ends
                log.write(err)
        except FileExistsError:
            continue
        except OSError:
            break
        return f'{kind} (traceback: sinter/logs/{name} in the Claude config folder)'
    return f'{kind} (traceback not saved)'


def push_args(url: str, new: str) -> list[str]:
    """The one push: by URL, atomic, one explicit refspec (main, never good); no force, no tags, no
    submodules, no signing."""
    return ['git', 'push', '--atomic', '--no-follow-tags', '--recurse-submodules=no', '--no-signed', url,
            f'{new}:{MAIN_REF}']


def _push_if_clean(reasons: list[str], url: str, new: str, *, repo: Path, target: str) -> None:
    """The only caller of the push: any reason -> Refusal, nothing run."""
    if reasons or not checks.FULL_HASH.fullmatch(new):
        raise Refusal(f'Refused: {len(reasons)} check reasons or no commit hash; nothing pushed.')
    ran = process.run_bounded(push_args(url, new), timeout=PUSH_SECONDS, env=_network_env(), cwd=repo)
    if ran is None:
        raise Refusal(f'Publish: git push did not run or did not finish within {PUSH_SECONDS} s; the {target} '
                      f'may or may not hold {new}: run publish again to see.')
    if ran.code != 0:
        raise Refusal(f'Publish: push failed, nothing published: {_first_line(ran.err, ran.code)}')


def _utc(now: datetime) -> datetime:
    if now.tzinfo is None or now.utcoffset() is None:
        raise Refusal('Refused: the publish time must be an aware time (datetime.now(timezone.utc)), not naive.')
    return now.astimezone(timezone.utc).replace(microsecond=0)


def shared_ref(sinter: Path) -> str:
    """The home repo's copy of shared main: SHARED_REF; an earlier product name's OLD_SHARED_REF while that one exists
    and the new does not (fetches and pushes keep moving it; deleting it starts the new)."""
    if _resolve(sinter, SHARED_REF) is None and _resolve(sinter, OLD_SHARED_REF) is not None:
        return OLD_SHARED_REF
    return SHARED_REF


def shared_url(sinter: Path) -> str | None:
    """The shared repo's URL: the scanner's key (git config --local), else, only while that key is unset, an earlier
    product name's OLD_SHARED_URL_KEY. None when the key read holds no value (blank = none, as before); Refusal for a
    value git would misread."""
    for key in dict.fromkeys((checks._prepush().SHARED_URL_KEY, OLD_SHARED_URL_KEY)):
        lines = checks.run_git(sinter, 'config', '--local', '--get-all', key, ok=(0, 1)).decode('utf-8').splitlines()
        if not lines:  # unset (a blank value still prints its line)
            continue
        values = [value.strip() for value in lines if value.strip()]
        return _checked_url(sinter, key, values) if values else None
    return None


def _checked_url(sinter: Path, key: str, values: list[str]) -> str:
    if len(values) > 1:
        raise Refusal(f'Refused: {key} is set {len(values)} times; keep one.')
    if values[0].startswith('-'):
        raise Refusal(f'Refused: {key} starts with "-": git would read it as an option.')
    if values[0] in checks.run_git(sinter, 'remote').decode('utf-8', 'replace').split():
        raise Refusal(f'Refused: {key} is "{values[0]}", the name of a remote here: set the URL itself.')
    return values[0]


def _remote_urls(sinter: Path) -> list[tuple[str, str]]:
    """(remote name, URL) for every remote's url and pushurl, as configured and as git rewrites them (insteadOf)."""
    listing = checks.run_git(sinter, 'config', '-z', '--get-regexp', r'^remote\..+\.(url|pushurl)$', ok=(0, 1))
    found: list[tuple[str, str]] = []
    for record in listing.decode('utf-8', 'replace').split('\0'):
        key, _, value = record.partition('\n')
        if key:
            found.append((key[len('remote.'):key.rfind('.')], value))
    for name in dict.fromkeys(name for name, _ in found):
        for push in ([], ['--push']):
            out = checks.run_git(sinter, 'remote', 'get-url', *push, '--all', '--', name, ok=(0, 2))
            found += [(name, line) for line in out.decode('utf-8', 'replace').splitlines() if line.strip()]
    return found


def _refuse_remote_match(url: str, remotes: Sequence[tuple[str, str]], target: str) -> None:
    normalise_url = checks._prepush().normalise_url
    wanted = normalise_url(url)
    for name, value in remotes:
        if normalise_url(value) == wanted:
            raise Refusal(f"Refused: remote {name} has the {target}'s URL: publish pushes by URL alone (spec D2); "
                          'remove that URL from the remote first.')


def _resolve(sinter: Path, revision: str, kind: str = 'commit') -> str | None:
    out = checks.run_git(sinter, 'rev-parse', '--verify', '--quiet', f'{revision}^{{{kind}}}', ok=(0, 1))
    return out.decode().strip() or None


def _network_env() -> dict[str, str]:
    """No prompt; no inherited variable pointing git at another repo, index or object store."""
    env = {key: value for key, value in os.environ.items() if key.upper() not in checks.DROPPED_VARIABLES}
    return {**env, **process.NO_PROMPT_ENV, 'GIT_NO_REPLACE_OBJECTS': '1',
            'GIT_GRAFT_FILE': os.path.abspath(__file__) + '/none'}


def _network(sinter: Path, args: list[str], timeout: int, what: str) -> process.Ran:
    ran = process.run_bounded(['git', *args], timeout=timeout, env=_network_env(), cwd=sinter)
    if ran is None:
        raise Refusal(f'Refused: git {what} did not run or did not finish within {timeout} s.')
    return ran


def _first_line(text: str, code: int) -> str:
    """The cause: first line starting `!`, `error:`, `fatal:`, `remote:` (git often leads with `To`/`From <url>`);
    else the first line."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return next((line for line in lines if line.startswith(CAUSE_PREFIXES)), lines[0] if lines else f'exit {code}')


def _refuse_checks_differ(sinter: Path, good: str) -> None:
    """N2: the work tree's check files equal good's (content, after git's filters); no optional index lock."""
    out = checks.run_git(sinter, 'diff', '--name-only', '--no-ext-diff', '--no-textconv', good, '--', *CHECK_FILES,
                         extra_env={'GIT_OPTIONAL_LOCKS': '0'})
    differ = out.decode('utf-8', 'replace').split()
    if differ:
        raise Refusal(f'Refused: the publish checks in this work tree differ from good ({", ".join(differ)}): '
                      'commit and install first, so the checks that run are the ones good holds.')


def _ls_remote(sinter: Path, url: str, *patterns: str, symref: bool = False, target: str) -> list[tuple[str, str]]:
    ran = _network(sinter, ['ls-remote', *(['--symref'] if symref else []), url, *patterns], LS_REMOTE_SECONDS, 'ls-remote')
    if ran.code != 0:
        raise Refusal(f'Refused: git ls-remote failed, so the {target} was not read (never taken for a first '
                      f'publish): {_first_line(ran.err, ran.code)}')
    pairs = [line.split('\t', 1) for line in ran.out.splitlines() if '\t' in line]
    return [(left, right) for left, right in pairs]


def _heads(pairs: list[tuple[str, str]]) -> dict[str, str]:
    return {ref: commit for commit, ref in pairs if checks.FULL_HASH.fullmatch(commit)}


def _fetch_shared(sinter: Path, url: str, remote: dict[str, str], *, target: str) -> str | None:
    """Shared main into SHARED_REF (fast-forward only); its hash, None on a first publish."""
    ref = shared_ref(sinter)
    local = _resolve(sinter, ref)
    seen = remote.get(MAIN_REF)
    if seen is None:
        if local is not None:
            raise Refusal(f'Refused: the {target} has no main, but {ref} is at {local}: is sinter.sharedUrl '
                          f'the repo published before? A new empty repo: git update-ref -d {ref} first.')
        return None
    ran = _network(sinter, ['-c', 'maintenance.auto=false', '-c', 'gc.auto=0', 'fetch', '--no-tags', '--no-prune',
                          '--no-recurse-submodules', url, f'{MAIN_REF}:{ref}'], FETCH_SECONDS, 'fetch')
    if ran.code != 0:
        raise Refusal(f"Refused: git fetch of the {target}'s main failed: {_first_line(ran.err, ran.code)}. "
                      f'{_recreated(ref, target)}')
    tip = _resolve(sinter, ref)
    if tip != seen:
        raise Refusal(f"Refused: the {target}'s main moved during publish ({seen} listed, {tip} fetched): run it "
                      'again.')
    return tip


def _commit(sinter: Path, tree: str, tip: str | None, message: str, now: datetime,
            identity: str = checks.IDENTITY) -> str:
    name, email = re.fullmatch(r'(.*) <(.*)>', identity).groups()
    stamp = f'{int(now.timestamp())} +0000'
    identity = {'GIT_AUTHOR_NAME': name, 'GIT_AUTHOR_EMAIL': email, 'GIT_AUTHOR_DATE': stamp,
                'GIT_COMMITTER_NAME': name, 'GIT_COMMITTER_EMAIL': email, 'GIT_COMMITTER_DATE': stamp}
    out = checks.run_git(sinter, 'commit-tree', tree, *(['-p', tip] if tip else []), '-F', '-',
                         stdin=message.encode('utf-8'), configs=('commit.gpgsign=false', 'i18n.commitEncoding=UTF-8'),
                         extra_env=identity)
    new = out.decode().strip()
    if not checks.FULL_HASH.fullmatch(new):
        raise Refusal(f'git commit-tree gave no commit id: {new[:80]!r}')
    return new


def _plan_lines(o: checks.Outgoing, names: list[str], terms: list[tuple[str, str]]
                ) -> tuple[list[str], tuple[int, int, int]]:
    """Header, path lines (masked), message line; and (added, changed, removed)."""
    if o.shared_tip is None:
        listing = checks.run_git(o.repo, 'ls-tree', '-r', '-z', '--name-only', '--full-tree', o.new)
        counts: dict[str, int] = {}
        for path in filter(None, listing.decode('utf-8', 'surrogateescape').split('\0')):
            counts[path.split('/', 1)[0]] = counts.get(path.split('/', 1)[0], 0) + 1
        totals = (sum(counts.values()), 0, 0)
        body = [f'  {entry}: {count} files' for entry, count in counts.items()]
    else:
        out = checks.run_git(o.repo, 'diff-tree', '-r', '-z', '--no-renames', '--ignore-submodules=none',
                             '--name-status', o.shared_tip, o.new)
        fields = out.decode('utf-8', 'surrogateescape').split('\0')
        fields = fields[:-1] if fields and fields[-1] == '' else fields
        if len(fields) % 2:
            raise Refusal('git diff-tree gave output not understood')
        groups: dict[str, list[str]] = {'added': [], 'changed': [], 'removed': []}
        for status, path in zip(fields[::2], fields[1::2]):
            kind = {'A': 'added', 'D': 'removed', 'M': 'changed', 'T': 'changed'}.get(status)
            if kind is None:
                raise Refusal(f'git diff-tree gave status {status!r}, not understood')
            groups[kind].append(path)
        totals = (len(groups['added']), len(groups['changed']), len(groups['removed']))
        body = [f'  {kind} {path}' for kind, paths in groups.items() for path in paths]
    head = (f'Publish plan: {totals[0]} added, {totals[1]} changed, {totals[2]} removed vs published '
            f'{o.shared_tip or "none"}')
    return [head, *checks.mask_reasons(body, names, terms), f'Message: {o.message.splitlines()[0]}'], totals


def _check_lines(label: str, reasons: list[str]) -> list[str]:
    if not reasons:
        return [f'{label} pass']
    return [f'{label} FAIL {reason[len(label) + 1:] if reason.startswith(label + " ") else reason}'
            for reason in reasons]


def _apply_line(sinter: Path, allow_binary: list[str], new_top: list[str],
                project: publish_repo.Project | None = None, good_now: str | None = None) -> str:
    """`sinter`: the Sinter folder; `project`: `--repo` as shown (`~/...`), and `--config-changed` when given."""
    def quoted(value: str) -> str:
        return value if PLAIN_ARGUMENT.fullmatch(value) else f'"{value}"'
    flags = [*(f'--allow-binary {quoted(path)}' for path in allow_binary),
             *(f'--new-top {quoted(name)}' for name in new_top)]
    home = project is not None and project.shown.startswith('~/') and PLAIN_ARGUMENT.fullmatch(project.shown[1:])
    repo = [] if project is None else [f'--repo {project.shown if home else quoted(project.shown)}']
    gate = ['--config-changed'] if project is not None and project.config_changed else []
    return ' '.join([f'Apply: python "{(Path(sinter).resolve() / "sinter.py").as_posix()}" publish', *repo,
                     '--apply', *flags, *gate, *([f'--good-now {good_now}'] if good_now else [])])


def _confirm_first(sinter: Path, url: str, new: str, target: str) -> list[str]:
    """First publish: main, the one ref pushed, is the new commit; the default-branch line when HEAD is not main."""
    found = _heads(_ls_remote(sinter, url, target=target))
    if found.get(MAIN_REF) != new:
        raise Refusal(f'the {target} does not show main at {new}: check it by hand.')
    symref = _ls_remote(sinter, url, 'HEAD', symref=True, target=target)
    return [] if (f'ref: {MAIN_REF}', 'HEAD') in symref else [DEFAULT_BRANCH]
