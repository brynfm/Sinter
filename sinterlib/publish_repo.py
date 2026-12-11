"""j277 Task 10 (spec D15; plan P4, P5): what `sinter.py publish --repo <project>` takes from a shared project, and its
config gate. The engine stays sinterlib/publish.py; this module reads the project: privacy.json `shared` (refused when
unset), the source ref resolved once to a full hash, the public identity, `owner_only`, `allow.emails`, the lists
(user list required: counts printed, never entries). Every unreadable list or config, unresolvable ref or missing
identity -> Refusal (fail closed). Config gate: privacy.json `shared`, `allow`, `owner_only` and the .gitattributes
publish-ignore lines changed since the last `Published-from:` -> refused unless `--config-changed`, which only the
user's own terminal passes (publish_checks._terminal_gate)."""
from __future__ import annotations

import json
import os
import re
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sinterlib import publish_checks as checks
from sinterlib.config import Refusal

AUDIT_REFUSED = "Refused: --audit reads Sinter's shared repo only; it takes no --repo."
NEEDS_REPO = "Refused: --config-changed goes with --repo (the config gate is a shared project's)."
GATED_KEYS = ('shared', 'allow', 'owner_only')  # spec D15: the keys that widen what leaves; others pass
SOURCE_REF = re.compile(r'[A-Za-z0-9._/-]+')  # a branch name as privacy share writes it, or a full ref name
IDENTITY_NAME = re.compile(r'[^<>\x00-\x1f]+')
IDENTITY_EMAIL = re.compile(r'[^<>\s@]+@[^<>\s@]+')
PUBLISHED_FROM = re.compile(rf'^{re.escape(checks.PUBLISHED_FROM)}([0-9a-f]{{40}})$', re.MULTILINE)
GATE_FIX = ('Each can widen what publishes: check it, then run publish again with --config-changed from your own '
            'terminal (a session hands it over with sessions.py ask --run "<command>").')


@dataclass(frozen=True)
class Project:
    """A shared project's publish inputs, read once."""
    root: Path  # the work tree's top level
    shown: str  # `--repo` as lines print it: `~/...` under home (D20: no home path)
    config: dict[str, Any]  # the work tree's privacy.json: the one publish reads
    source_ref: str
    source: str  # full hash of source_ref, resolved once: every later step takes it
    identity: str  # `Name <email>`: author and committer of each publish commit
    owner_only: tuple[str, ...]
    emails: tuple[str, ...]  # allow.emails (D11)
    config_changed: bool  # `--config-changed` given (the terminal gate ran before any network step)


def repo_path(text: str, env: Mapping[str, str]) -> Path:
    """`--repo` as given: a leading `~` = home (PowerShell passes it literally; privacy share prints it)."""
    if text != '~' and not text.startswith(('~/', '~' + chr(92))):
        return Path(text)
    keys = ('USERPROFILE', 'HOME') if sys.platform == 'win32' else ('HOME', 'USERPROFILE')
    home = next((Path(env[key]) for key in keys if env.get(key)), None) or Path.home()
    return home / text[2:] if len(text) > 2 else home


def home_shown(path: Path, env: Mapping[str, str]) -> str:
    """`path` with the home folder as `~` (env's, else Path.home)."""
    text = Path(path).as_posix()
    for home in [env.get('USERPROFILE', ''), env.get('HOME', ''), str(Path.home())]:
        home = home.replace(chr(92), '/').rstrip('/')
        if not home or re.fullmatch(r'[A-Za-z]:', home):
            continue  # a bare root or drive is no one's home
        held, prefix = (text.lower(), home.lower()) if os.name == 'nt' else (text, home)
        if held == prefix or held.startswith(prefix + '/'):
            return '~' + text[len(home):]
    return text


def open_project(given: Path, env: Mapping[str, str], *, config_changed: bool) -> Project:
    """The project at `given` (any folder in its work tree). Not shared (privacy.json absent, `shared` false) ->
    Refusal: run privacy share first."""
    if not Path(given).is_dir():
        raise Refusal(f'Refused: --repo {home_shown(given, env)}: no such folder.')
    root = Path(checks._decode(checks.run_git(Path(given), 'rev-parse', '--show-toplevel')).strip()).resolve()
    shown = home_shown(root, env)
    try:
        config = checks._skill_module('outside_hook_privacy').read_config(root)
    except Exception as error:  # ConfigUnreadable (the sibling's class): fail closed
        raise Refusal(f'Refused: {shown}/.claude/privacy.json cannot be read ({error.__class__.__name__}): fix '
                      'it first.') from error
    shared = (config or {}).get('shared')
    if not isinstance(shared, dict) or not shared.get('source_ref'):
        raise Refusal(f'Refused: {shown} is not shared: run privacy share first (sessions.py privacy share, in that '
                      'project).')
    source_ref = shared['source_ref']
    source = _source(root, source_ref)
    allow = config.get('allow', {}) if config else {}
    emails = allow.get('emails', []) if isinstance(allow, dict) else None
    owner_only = config.get('owner_only', []) if config else []
    if not _strings(emails) or not _strings(owner_only):
        raise Refusal('Refused: privacy.json allow.emails or owner_only is not a list of texts: fix it first.')
    return Project(root, shown, dict(config or {}), source_ref, source, _identity(config or {}), tuple(owner_only),
                   tuple(emails), config_changed)


def _strings(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _source(root: Path, source_ref: object) -> str:
    """shared.source_ref -> its commit's full hash: a branch name (refs/heads/<name>) or a full ref name; never an
    option, a revision expression or a short name git could read two ways."""
    if (not isinstance(source_ref, str) or not SOURCE_REF.fullmatch(source_ref) or source_ref.startswith('-')
            or '..' in source_ref):
        raise Refusal('Refused: privacy.json shared.source_ref is not a branch name: run privacy share again.')
    ref = source_ref if source_ref.startswith('refs/') else f'refs/heads/{source_ref}'
    out = checks.run_git(root, 'rev-parse', '--verify', '--quiet', f'{ref}^{{commit}}', ok=(0, 1))
    source = checks._decode(out).strip()
    if not checks.FULL_HASH.fullmatch(source):
        raise Refusal(f'Refused: privacy.json shared.source_ref {source_ref} is no branch here: check it out or run '
                      'privacy share again.')
    return source


def _identity(config: Mapping[str, Any]) -> str:
    value = config.get('identity')
    name = value.get('name') if isinstance(value, dict) else None
    email = value.get('email') if isinstance(value, dict) else None
    if not (isinstance(name, str) and isinstance(email, str) and IDENTITY_NAME.fullmatch(name)
            and name == name.strip() and IDENTITY_EMAIL.fullmatch(email)):
        raise Refusal('Refused: privacy.json identity is missing or not a plain name and address: publish commits '
                      'carry it (privacy on --name NAME sets it).')
    return f'{name} <{email}>'


def names_and_counts(project: Project, env: Mapping[str, str]) -> tuple[list[str], str]:
    """Every list entry (user, project, compat) and the counts line (spec D15: entries never printed). User list
    required (P4): missing, empty or unreadable -> Refusal naming the file."""
    scanner = checks._scanner()
    try:
        lists = scanner.load_lists(project.root, env, project.config, required=True)
    except scanner.ListsProblem as problem:
        raise Refusal(f'Refused: {home_shown(problem.path, env)}: {problem.fix}') from problem
    names = list(dict.fromkeys(entry.text for entry in [*lists.user, *lists.project, *lists.compat]))
    return names, f'Lists: user {len(lists.user)}, project {len(lists.project)}'


def identity_reasons(identity: str, names: Sequence[str], terms: Sequence[tuple[str, str]]) -> list[str]:
    """C5 for `--repo`: the public identity holds no listed name, run-time term or key (it rides every commit)."""
    scanner = checks._scanner()
    found = checks._findings(scanner, identity, checks._lists(list(names), list(terms), scanner))
    return [f'C5 identity: privacy.json identity holds a {kind}' for kind in dict.fromkeys(kind for _, kind in found)]


def published_from(repo: Path, tip: str) -> str | None:
    """The source hash a publish commit names; None when it names none."""
    raw = checks._decode(checks._raw_commit(repo, tip))
    found = PUBLISHED_FROM.search(raw.partition('\n\n')[2])
    return found.group(1) if found else None


def gate(project: Project, tip: str) -> list[str]:
    """Spec D15 config gate before a publish onto `tip`: no change -> []; a change -> Refusal, or with
    `--config-changed` (terminal gate passed) the line saying what passed."""
    since = published_from(project.root, tip)
    changes = config_changes(project.root, since, project.source) if since else [
        'the shared tip names no source: the whole config counts as changed']
    if not changes:
        return []
    if not project.config_changed:
        raise Refusal(f'Refused: the privacy config changed since the last publish (source {(since or "none")[:7]}): '
                      f'{"; ".join(changes)}. {GATE_FIX}')
    return [f'Config changed since the last publish (passed with --config-changed): {"; ".join(changes)}']


def config_changes(repo: Path, since: str, source: str | None = None) -> list[str]:
    """What changed since the last publish's source `since` in what decides what leaves: privacy.json `shared`,
    `allow`, `owner_only` (now = the work tree's file: the one publish reads) and the .gitattributes publish-ignore
    lines (now = `source`'s: the tree built; None = the work tree's). `since` missing here, or its privacy.json
    unreadable -> every key counts as changed (fail closed)."""
    found = checks.run_git(repo, 'rev-parse', '--verify', '--quiet', f'{checks._revision(since)}^{{commit}}', ok=(0, 1))
    if not checks._decode(found).strip():
        return [f'source {since[:7]} of the last publish is not in this repo: the whole config counts as changed']
    try:
        now_config = checks._skill_module('outside_hook_privacy').read_config(repo) or {}
    except Exception:  # ConfigUnreadable: open_project refused it already; a change in between counts as changed
        now_config = None
    then_config = _json_at(repo, since, '.claude/privacy.json')
    changed = [f'privacy.json {key}' for key in GATED_KEYS
               if then_config is None or now_config is None or then_config.get(key) != now_config.get(key)]
    then_lines = _ignore_lines(_blob_at(repo, since, '.gitattributes'))
    now_lines = _ignore_lines(_blob_at(repo, source, '.gitattributes') if source else _work_file(repo, '.gitattributes'))
    changed += [f'.gitattributes + {line}' for line in now_lines if line not in then_lines]
    changed += [f'.gitattributes - {line}' for line in then_lines if line not in now_lines]
    return changed


def _blob_at(repo: Path, commit: str, path: str) -> bytes | None:
    found = checks.run_git(repo, 'rev-parse', '--verify', '--quiet', f'{checks._revision(commit)}:{path}', ok=(0, 1))
    blob = checks._decode(found).strip()
    return checks.run_git(repo, 'cat-file', 'blob', blob) if checks.FULL_HASH.fullmatch(blob) else None


def _work_file(repo: Path, path: str) -> bytes | None:
    try:
        return (Path(repo) / path).read_bytes()
    except FileNotFoundError:
        return None
    except OSError as error:
        raise Refusal(f'cannot read {path}: {error.__class__.__name__}') from error


def _json_at(repo: Path, commit: str, path: str) -> dict[str, Any] | None:
    """The JSON object at `commit:path`; {} when absent; None when unreadable."""
    data = _blob_at(repo, commit, path)
    if data is None:
        return {}
    try:
        value = json.loads(data.decode('utf-8'))
    except (UnicodeDecodeError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def _ignore_lines(data: bytes | None) -> list[str]:
    """The .gitattributes lines naming publish-ignore in any form (`-`, `!`, `=`), comments out."""
    lines = checks._decode(data or b'').splitlines()
    return list(dict.fromkeys(line.strip() for line in lines
                              if checks.ATTRIBUTE in line and not line.lstrip().startswith('#')))
