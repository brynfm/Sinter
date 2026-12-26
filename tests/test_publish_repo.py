"""j277 Task 10 (spec D15; plan P4, P5): `sinter.py publish --repo <project>`. A shared project publishes a snapshot of
its `shared.source_ref` minus publish-ignore to its own shared repo, under its privacy.json identity, `main` only; a
change to the gated config keys needs `--config-changed` from the user's own terminal. Sinter's own publish reads the
user list too (P4). Repos and remotes under tmp only; names invented; the lists folder a temp one."""
from __future__ import annotations

import importlib
import json
import os
import shutil
import socket
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

import helpers
from sinterlib import pack, process, proven
from sinterlib import publish
from sinterlib import publish_checks as checks

ROOT = Path(__file__).resolve().parent.parent
NOW = datetime(2026, 11, 27, 9, 30, 15, tzinfo=timezone.utc)
LATER = datetime(2026, 11, 28, 10, 0, 0, tzinfo=timezone.utc)
ENV = {'USERNAME': 'plinthwick', 'COMPUTERNAME': 'grassmoor-box'}  # run-time terms: invented
HOST = 'fernwhistle-box'  # socket.gethostname() in every test: invented
PROJECT_ID = '0123456789abcdef' * 2
IDENTITY = {'name': 'Fernlight', 'email': 'fernlight@example.invalid'}
USER_NAME, PROJECT_NAME = 'Quillon', 'Moraine'  # invented list entries (plan Global Constraints)
PROJECT_FILES = {
    'README.md': 'project readme\n',
    'src/app.py': 'print("app")\n',
    'docs/notes.md': 'owner notes\n',
    '.gitattributes': '/docs/** publish-ignore\n',
}
EMAIL = 'pat.quill' + '@' + 'corpexample.org'  # an address on no public host and no reserved name


def git(repo, *args, stdin=None):
    done = subprocess.run(['git', *args], cwd=repo, input=stdin, capture_output=True)
    if done.returncode != 0:
        raise AssertionError(f'git {args}: {done.stderr.decode(errors="replace")}')
    return done.stdout.decode('utf-8').strip()


def write(base, files):
    for name, content in files.items():
        path = base / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding='utf-8', newline='\n')


def commit(repo, files=None, message='work'):
    write(repo, files or {})
    git(repo, 'add', '-A')
    git(repo, 'commit', '-q', '--allow-empty', '-m', message)
    return git(repo, 'rev-parse', 'HEAD')


def privacy_config(**changes):
    data = {'version': 1, 'mode': True, 'id': PROJECT_ID, 'identity': dict(IDENTITY), 'owner_only': ['docs/'],
            'shared': {'source_ref': 'main'}, 'allow': {'emails': [], 'binaries': [], 'paths': []}, 'private': []}
    data.update(changes)
    return data


def config_text(data):
    return json.dumps(data, indent=2) + '\n'


def bare(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    git(path.parent, 'init', '-q', '--bare', '-b', 'main', path.name)
    return path


def make_project(base, config=None, files=None):
    """A shared project (privacy share done): main holds the files and privacy.json; its own shared URL set."""
    root = base / 'proj'
    root.mkdir(parents=True)
    git(root, 'init', '-q', '-b', 'main')
    data = privacy_config() if config is None else config
    head = commit(root, {**PROJECT_FILES, **(files or {}), '.claude/privacy.json': config_text(data)}, 'one')
    shared = bare(base / 'remote' / 'shared.git')
    git(root, 'config', '--local', 'sinter.sharedUrl', str(shared))
    return SimpleNamespace(root=root, shared=shared, head=head, sinter=base / 'kit-folder')


@pytest.fixture(autouse=True)
def lists(tmp_path, monkeypatch):
    """Global git config a temp file; an invented host; the names lists in a temp folder (user, project)."""
    monkeypatch.setattr(socket, 'gethostname', lambda: HOST)
    gitconfig = tmp_path / 'gitconfig'
    gitconfig.write_text('[user]\n\tname = Fixture Author\n\temail = fixture@example.invalid\n'
                         '[init]\n\tdefaultBranch = main\n[core]\n\tautocrlf = false\n', encoding='utf-8')
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', str(gitconfig))
    monkeypatch.setenv('GIT_CONFIG_NOSYSTEM', '1')
    for name in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE'):
        monkeypatch.delenv(name, raising=False)
    folder = tmp_path / 'lists'
    monkeypatch.setattr(checks._scanner(), 'LISTS_DIR_OF', lambda env: folder)
    write(folder, {'private-names.txt': f'{USER_NAME}\n# a comment\n-an allowed phrase\n',
                   f'private-names/{PROJECT_ID}.txt': f'{PROJECT_NAME}\n'})
    return folder


@pytest.fixture(autouse=True)
def role_allowed(monkeypatch):
    """`sessions.py role check publish` faked, allowed (never a real run); other programs run as before."""
    real = process.run_bounded

    def runner(args, **kwargs):
        if list(args[2:5]) == ['role', 'check', 'publish']:
            return process.Ran(0, '', '')
        return real(args, **kwargs)
    monkeypatch.setattr(process, 'run_bounded', runner)


@pytest.fixture(autouse=True)
def no_process_list(monkeypatch):
    """--config-changed's terminal gate reads an empty process list (no harness above), never the machine's; a test sets
    its own rows. Here, not in conftest.py: a module conftest names picks every test of the folder when it changes."""
    folder = str(helpers.ROOT / 'skills' / 'sessions' / 'skill')  # last, as the publish loader puts it: one module object
    if folder not in sys.path:
        sys.path.append(folder)
    monkeypatch.setattr(importlib.import_module('sessions_directory'), '_process_rows', list)


@pytest.fixture
def project(tmp_path):
    return make_project(tmp_path)


def run_repo(p, *, apply=False, config_changed=False, env=ENV, audit=False, now=NOW, allow_binary=(), new_top=()):
    return publish.run(p.sinter, env, apply=apply, audit=audit, canary=False, allow_binary=list(allow_binary),
                       new_top=list(new_top), now=now, repo=p.root, config_changed=config_changed)


def first_publish(p, **options):
    """A first publish: the whole config counts as changed (D15 gate), so it goes with --config-changed."""
    return run_repo(p, config_changed=True, **options)


def heads(p):
    pairs = (line.split(chr(9)) for line in git(p.root, 'ls-remote', str(p.shared)).splitlines())
    return {ref: commit_id for commit_id, ref in pairs}


def network_calls(monkeypatch):
    calls = []
    real = process.run_bounded

    def spy(args, **kwargs):
        calls.append(list(args))
        return real(args, **kwargs)
    monkeypatch.setattr(process, 'run_bounded', spy)
    return calls


def pushes(calls):
    return [call for call in calls if 'push' in call]


def text_of(lines):
    return '\n'.join(lines)


def test_repo_publishes_source_ref_minus_publish_ignore(project):
    git(project.root, 'checkout', '-q', '-b', 'side')
    commit(project.root, {'side.txt': 'side work\n'})  # the work tree off the source branch: never published
    write(project.root, {'loose.txt': 'not committed\n'})
    code, lines = first_publish(project, apply=True)
    assert code == 0, lines
    listed = git(project.shared, 'ls-tree', '-r', '--name-only', 'refs/heads/main').splitlines()
    assert sorted(listed) == ['.gitattributes', 'README.md', 'src/app.py']  # privacy.json never ships (M7)


def test_repo_apply_role_check_reads_the_projects_own_seat(project, monkeypatch):
    """F2-I1: `--repo` checks the project's folder, not the kit's: `role check publish --project <project root>`."""
    checks_seen = []
    allowed = process.run_bounded

    def spy(args, **kwargs):
        if list(args[2:5]) == ['role', 'check', 'publish']:
            checks_seen.append(list(args[5:]))
        return allowed(args, **kwargs)
    monkeypatch.setattr(process, 'run_bounded', spy)
    code, lines = first_publish(project, apply=True)
    assert code == 0, lines
    assert checks_seen == [['--project', str(project.root)]]


def test_first_publish_needs_config_changed(project):
    """No shared tip = no baseline: the whole config counts as changed, so only the user's terminal passes it."""
    code, lines = run_repo(project, apply=True)
    shown = text_of(lines)
    assert code == 1 and 'first publish' in shown and '--config-changed' in shown, lines
    assert heads(project) == {}
    code, lines = first_publish(project, apply=True)
    assert code == 0, lines
    assert any(line.startswith('Config changed since the last publish') for line in lines), lines


def test_repo_skips_good_and_canary(project, monkeypatch):
    def never(*args, **kwargs):
        raise AssertionError('C4 provenance and N2 never run with --repo')
    monkeypatch.setattr(publish, 'provenance', never)
    monkeypatch.setattr(publish, '_refuse_checks_differ', never)
    assert git(project.root, 'for-each-ref', 'refs/heads/good') == ''
    code, lines = first_publish(project)  # canary False
    assert code == 0, lines
    assert not [line for line in lines if line.startswith('C4')], lines
    assert lines[-1].startswith('Apply: ')


def test_repo_pushes_main_only(project, monkeypatch):
    calls = network_calls(monkeypatch)
    code, lines = first_publish(project, apply=True)
    assert code == 0, lines
    new = heads(project)['refs/heads/main']
    assert pushes(calls) == [publish.push_args(str(project.shared), new)]
    assert not [part for part in pushes(calls)[0] if 'good' in part]
    assert set(heads(project)) == {'HEAD', 'refs/heads/main'}
    assert git(project.root, 'rev-parse', publish.SHARED_REF) == new  # the project's own copy of shared main
    assert publish.push_args('u', 'n')[-2:] == ['u', 'n:refs/heads/main']  # j214 D3: main alone on every path


def test_repo_identity_from_config(project):
    code, lines = first_publish(project, apply=True)
    assert code == 0, lines
    first = heads(project)['refs/heads/main']
    people = git(project.shared, 'log', '-1', '--format=%an <%ae>|%cn <%ce>', first)
    assert people == 'Fernlight <fernlight@example.invalid>|Fernlight <fernlight@example.invalid>'
    commit(project.root, {'src/more.py': 'x = 1\n'})
    code, lines = run_repo(project, apply=True, now=LATER)
    assert code == 0, lines
    assert {'C5 pass', 'C6 pass', 'C7 pass'} <= set(lines), lines
    raw = git(project.shared, 'cat-file', 'commit', first).encode('utf-8') + b'\n'
    assert checks.publish_identity_ok(project.root, raw, 'Fernlight <fernlight@example.invalid>')
    assert not checks.publish_identity_ok(project.root, raw)  # Sinter's identity: not this project's commit


def test_repo_published_from_source_hash(project):
    code, lines = first_publish(project, apply=True)
    assert code == 0, lines
    message = git(project.shared, 'log', '-1', '--format=%B', 'refs/heads/main')
    assert f'Published-from: {project.head}' in message
    assert any(f'from main {project.head[:7]}' in line for line in lines), lines


def test_repo_url_from_project_git_config(project, monkeypatch):
    project.sinter.mkdir()
    git(project.sinter, 'init', '-q', '-b', 'main')
    decoy = bare(project.sinter.parent / 'decoy' / 'shared.git')
    git(project.sinter, 'config', '--local', 'sinter.sharedUrl', str(decoy))  # Sinter's own key: never read
    git(project.root, 'config', '--local', '--unset', 'sinter.sharedUrl')
    assert run_repo(project, apply=True) == (1, ['Lists: user 1, project 1', publish.no_url(publish.SHARED_REPO)])
    git(project.root, 'config', '--local', 'sinter.sharedUrl', str(project.shared))
    code, lines = first_publish(project, apply=True)
    assert code == 0, lines
    assert 'refs/heads/main' in heads(project)
    assert git(decoy.parent, 'ls-remote', str(decoy)) == ''


@pytest.mark.parametrize('case', ['false', 'missing key', 'no source_ref', 'no privacy.json'])
def test_repo_shared_false_refused(tmp_path, case):
    data = privacy_config(shared={'false': False, 'no source_ref': {}}.get(case, False))
    if case == 'missing key':
        del data['shared']
    p = make_project(tmp_path, data)
    if case == 'no privacy.json':
        (p.root / '.claude' / 'privacy.json').unlink()
    code, lines = run_repo(p, apply=True)
    assert code == 1 and 'run privacy share first' in text_of(lines), lines
    assert heads(p) == {}


def test_repo_audit_refused(project):
    code, lines = run_repo(project, audit=True)
    assert code == 1 and "--audit reads Sinter's public repo only" in text_of(lines), lines


def test_config_changed_needs_repo(project):
    code, lines = publish.run(project.sinter, ENV, apply=False, audit=False, canary=True, allow_binary=[],
                              new_top=[], now=NOW, config_changed=True)
    assert code == 1 and '--config-changed goes with --repo' in text_of(lines), lines


def test_repo_unresolvable_source_ref_refused(tmp_path):
    p = make_project(tmp_path, privacy_config(shared={'source_ref': 'nosuch'}))
    code, lines = run_repo(p, apply=True)
    assert code == 1 and 'source_ref' in text_of(lines), lines
    assert heads(p) == {}


def test_repo_email_not_allowed_refused(project):
    commit(project.root, {'src/contact.md': f'write to {EMAIL} today\n'})
    code, lines = first_publish(project, apply=True)
    assert code == 1, lines
    assert any(line.startswith('C2 FAIL ') and 'src/contact.md:1' in line and 'email address' in line
               for line in lines), lines
    assert 'corpexample' not in text_of(lines)
    assert heads(project) == {}


def test_repo_email_in_utf16_without_bom_refused(project):
    """NUL-interleaved UTF-16 with no BOM: the address is found in a line's UTF-16 reading, binary allowed or not."""
    (project.root / 'src' / 'wide.txt').write_bytes(f'write to {EMAIL} today\n'.encode('utf-16-le'))
    commit(project.root)
    code, lines = first_publish(project, apply=True, allow_binary=['src/wide.txt'])
    assert code == 1, lines
    assert any(line.startswith('C2 FAIL ') and 'src/wide.txt:1' in line and 'email address' in line
               for line in lines), lines
    assert heads(project) == {}


def test_repo_email_in_allow_passes(tmp_path):
    data = privacy_config(allow={'emails': ['@corpexample.org'], 'binaries': [], 'paths': []})
    p = make_project(tmp_path, data, {'src/contact.md': f'write to {EMAIL} today\n'})
    code, lines = first_publish(p)
    assert code == 0 and 'C2 pass' in lines, lines


@pytest.mark.parametrize('entry', ['docs/', 'docs', '/docs/', 'docs/notes.md'])
def test_owner_only_unmarked_refused(tmp_path, entry):
    """An owner_only path whose publish-ignore line is missing from the source commit's .gitattributes: refused, the
    fix says to commit the lines on the source branch."""
    p = make_project(tmp_path, privacy_config(owner_only=[entry]), {'.gitattributes': '*.png binary\n'})
    code, lines = first_publish(p, apply=True)
    shown = text_of(lines)
    assert code == 1 and 'owner_only are not marked publish-ignore, first docs/notes.md' in shown, lines
    assert 'commit .gitattributes' in shown and 'run privacy share again' not in shown, lines
    assert heads(p) == {}


def test_owner_only_unmarked_refused_case_folded(project):
    """`Docs/x.md` under owner_only `docs/` where attributes match case by case (core.ignorecase false, as on Linux)."""
    git(project.root, 'config', '--local', 'core.ignorecase', 'false')
    blob = git(project.root, 'hash-object', '-w', '--stdin', stdin=b'owner page\n')
    git(project.root, 'update-index', '--add', '--cacheinfo', f'100644,{blob},Docs/x.md')
    git(project.root, 'commit', '-q', '-m', 'case')
    code, lines = first_publish(project, apply=True)
    assert code == 1 and 'not marked publish-ignore, first Docs/x.md' in text_of(lines), lines
    assert heads(project) == {}


@pytest.mark.parametrize('entry', ['notes/*.draft.md', 'doc?', 'docs/[ab].md'])
def test_owner_only_glob_refused(tmp_path, entry):  # final-b M6: compared literally, a glob would guard nothing
    p = make_project(tmp_path, privacy_config(owner_only=['docs/', entry]))
    code, lines = first_publish(p, apply=True)
    assert code == 1 and 'glob' in text_of(lines), lines
    assert heads(p) == {}


def test_owner_only_backslash_refused(tmp_path):
    p = make_project(tmp_path, privacy_config(owner_only=['docs' + chr(92)]))
    code, lines = first_publish(p, apply=True)
    assert code == 1 and 'backslash' in text_of(lines) and 'use /' in text_of(lines), lines
    assert heads(p) == {}


def test_no_root_gitattributes_worded_for_source(tmp_path):
    p = make_project(tmp_path, privacy_config(owner_only=[]))
    git(p.root, 'rm', '-q', '.gitattributes')
    git(p.root, 'commit', '-q', '-m', 'no attributes')
    code, lines = first_publish(p, apply=True)
    shown = text_of(lines)
    assert code == 1 and 'root .gitattributes missing from the source commit' in shown, lines
    assert 'good' not in shown, lines
    assert heads(p) == {}


def test_source_ref_named_after_listed_name_masked(tmp_path):
    p = make_project(tmp_path, privacy_config(shared={'source_ref': f'{USER_NAME}-work'}))
    code, lines = run_repo(p, apply=True)
    assert code == 1 and 'source_ref' in text_of(lines), lines
    assert USER_NAME.lower() not in text_of(lines).lower(), lines


def test_owner_only_change_refused_without_flag(project):
    assert first_publish(project, apply=True)[0] == 0
    first = heads(project)['refs/heads/main']
    commit(project.root, {'.claude/privacy.json': config_text(privacy_config(owner_only=['docs/', 'src/'])),
                          '.gitattributes': '/docs/** publish-ignore\n/src/** publish-ignore\n'})
    code, lines = run_repo(project, apply=True, now=LATER)
    shown = text_of(lines)
    assert code == 1 and 'owner_only' in shown and '--config-changed' in shown, lines
    assert '.gitattributes + /src/** publish-ignore' in shown
    assert heads(project)['refs/heads/main'] == first
    code, lines = run_repo(project, apply=True, now=LATER, config_changed=True)  # no session, no Claude above
    assert code == 0, lines
    assert heads(project)['refs/heads/main'] != first


def test_uncommitted_privacy_json_refused_then_gated(project):
    """A work-tree privacy.json that differs from the source commit's: refused until committed; once committed, the
    gate compares committed against committed and the widening needs --config-changed."""
    assert first_publish(project, apply=True)[0] == 0
    first = heads(project)['refs/heads/main']
    commit(project.root, {'src/contact.md': f'write to {EMAIL} today\n'})
    data = privacy_config(allow={'emails': ['@corpexample.org'], 'binaries': [], 'paths': []})
    write(project.root, {'.claude/privacy.json': config_text(data)})
    code, lines = run_repo(project, apply=True, now=LATER, config_changed=True)
    assert code == 1 and 'commit .claude/privacy.json on main first' in text_of(lines), lines
    commit(project.root)
    code, lines = run_repo(project, apply=True, now=LATER)
    assert code == 1 and 'privacy.json allow' in text_of(lines) and '--config-changed' in text_of(lines), lines
    assert heads(project)['refs/heads/main'] == first


def test_committed_config_not_changed_needs_no_flag(project):
    """Formatting alone (the committed copy re-indented) is no change: committed and work tree read the same."""
    assert first_publish(project, apply=True)[0] == 0
    commit(project.root, {'.claude/privacy.json': json.dumps(privacy_config()) + '\n', 'src/more.py': 'z = 3\n'})
    code, lines = run_repo(project, apply=True, now=LATER)
    assert code == 0, lines


@pytest.mark.parametrize('where, text', [
    ('notes/.gitattributes', '* keep\n'),
    ('.gitattributes', '[attr]keep -publish-ignore\n/docs/** publish-ignore\n/notes/** publish-ignore\nnotes/** keep\n'),
])
def test_gitattributes_macro_change_gated(tmp_path, where, text):
    """A macro defined in the root (`[attr]keep -publish-ignore`) unmarks paths with no publish-ignore word on the new
    line: the gate compares every .gitattributes file's full text, so the change still needs --config-changed."""
    root = '[attr]keep -publish-ignore\n/docs/** publish-ignore\n/notes/** publish-ignore\n'
    p = make_project(tmp_path, files={'.gitattributes': root, 'notes/a.md': 'held back\n'})
    assert first_publish(p, apply=True)[0] == 0
    first = heads(p)['refs/heads/main']
    commit(p.root, {where: text})
    code, lines = run_repo(p, apply=True, now=LATER, new_top=['notes'])  # notes/a.md would now publish
    shown = text_of(lines)
    added = '* keep' if where != '.gitattributes' else 'notes/** keep'
    assert code == 1 and f'{where} + {added}' in shown and '--config-changed' in shown, lines
    assert heads(p)['refs/heads/main'] == first


def test_private_change_passes(project):
    assert first_publish(project, apply=True)[0] == 0
    data = privacy_config(mode=False, private=[{'path': '/src/app.py', 'level': 'personal'}])
    commit(project.root, {'.claude/privacy.json': config_text(data), 'src/more.py': 'y = 2\n'})
    code, lines = run_repo(project, apply=True, now=LATER)
    assert code == 0, lines


def test_config_changed_refused_with_session_env(project):
    directory = checks._skill_module('sessions_directory')
    code, lines = run_repo(project, apply=True, config_changed=True, env={**ENV, 'CLAUDE_CODE_SESSION_ID': ''})
    assert code == 1 and directory.TERMINAL_ONLY in text_of(lines), lines
    assert heads(project) == {}


def test_config_changed_refused_with_claude_above(project, monkeypatch):
    directory = checks._skill_module('sessions_directory')
    strays = checks._skill_module('sessions_strays')
    me, parent = os.getpid(), os.getpid() + 7
    rows = [strays.Process(me, parent, 'python.exe', 1.0, None, 'python'),
            strays.Process(parent, 1, 'claude.exe', 50.0, None, 'claude')]
    monkeypatch.setattr(directory, '_process_rows', lambda: rows)
    code, lines = run_repo(project, apply=True, config_changed=True)
    assert code == 1 and directory.TERMINAL_ONLY in text_of(lines), lines
    assert heads(project) == {}


def test_counts_printed_no_entry(project):
    commit(project.root, {'src/names.md': f'{USER_NAME} and {PROJECT_NAME}\n'})
    code, lines = first_publish(project)
    assert code == 1, lines
    assert 'Lists: user 1, project 1' in lines, lines
    shown = text_of(lines).lower()
    assert USER_NAME.lower() not in shown and PROJECT_NAME.lower() not in shown
    assert any(line.startswith('C2 FAIL src/names.md:1') and 'private name' in line for line in lines), lines


@pytest.mark.parametrize('case', ['user list missing', 'user list empty', 'project list missing'])
def test_repo_without_user_list_refuses(project, lists, case):
    if case == 'user list missing':
        (lists / 'private-names.txt').unlink()
    elif case == 'user list empty':
        (lists / 'private-names.txt').write_text('# none\n', encoding='utf-8')
    else:
        (lists / 'private-names' / f'{PROJECT_ID}.txt').unlink()
    code, lines = run_repo(project, apply=True)
    assert code == 1 and 'list missing' in text_of(lines), lines
    assert heads(project) == {}


def test_repo_nothing_new_has_no_good_line(project):
    assert first_publish(project, apply=True)[0] == 0
    code, lines = run_repo(project, now=LATER)
    assert code == 0, lines
    assert any(line.startswith('Publish: nothing new') for line in lines), lines
    assert 'good' not in text_of(lines)


def test_apply_line_carries_repo(tmp_path, confine_roots):
    p = make_project(confine_roots.home / 'work')
    env = {**ENV, 'USERPROFILE': str(confine_roots.home), 'HOME': str(confine_roots.home)}
    code, lines = first_publish(p, env=env)
    assert code == 0, lines
    assert lines[-1].endswith('publish --repo ~/work/proj --apply --config-changed'), lines
    assert first_publish(p, env=env, apply=True)[0] == 0
    commit(p.root, {'src/more.py': 'w = 4\n'})
    code, lines = run_repo(p, env=env, now=LATER)
    assert code == 0, lines
    assert lines[-1].endswith('publish --repo ~/work/proj --apply'), lines


def test_cli_repo_tilde_expanded(tmp_path):
    world = helpers.World(tmp_path / 'cli')
    world.live_file('sinter/installed.json', json.dumps({'machine': 'home'}))
    p = make_project(world.home)
    code, out = world.run('publish', '--repo', '~/proj', '--config-changed')
    assert code == 0 and 'Publish plan: ' in out and 'publish --repo ~/proj --apply --config-changed' in out, out
    code, out = world.run('publish', '--repo', '~/proj', '--audit')
    assert code == 1 and "--audit reads Sinter's public repo only" in out, out
    assert heads(p) == {}


def make_kit(base):
    """Sinter's own repo, minimal: the real .gitattributes (read only), a compat list, good proven."""
    kit = base / 'kit'
    kit.mkdir(parents=True)
    git(kit, 'init', '-q', '-b', 'main')
    shutil.copyfile(ROOT / '.gitattributes', kit / '.gitattributes')
    write(kit, {'.gitignore': 'private-names.local.txt\n', 'README.md': f'kit readme by {USER_NAME}\n',
                'docs/plan.md': 'owner plan\n', 'docs/linux-team-sandbox.md': 'colleague doc\n',
                pack.PRIVATE_NAMES: 'frobmorten\n'})
    commit(kit, message='one')
    proved = f'{int(NOW.timestamp()) - 2 * proven.SOAK_SECONDS} +0000'  # j741 D2: a proof soaked at NOW
    subprocess.run(['git', 'update-ref', '-m', proven.PROVEN_REFLOG, 'refs/heads/good', 'HEAD'], cwd=kit, check=True,
                   capture_output=True, env={**os.environ, 'GIT_COMMITTER_DATE': proved})
    git(kit, 'config', '--local', 'sinter.sharedUrl', str(bare(base / 'remote' / 'shared.git')))
    return kit


def run_kit(kit):
    return publish.run(kit, ENV, apply=False, audit=False, canary=True, allow_binary=[], new_top=[], now=NOW)


def test_sinter_publish_reads_user_list_when_present(tmp_path, lists):
    kit = make_kit(tmp_path)
    code, lines = run_kit(kit)
    assert code == 1 and any(line.startswith('C2 FAIL README.md:1') and 'private name' in line
                             for line in lines), lines
    assert USER_NAME.lower() not in text_of(lines).lower()
    assert not [line for line in lines if line.startswith('Lists:')]  # counts: --repo only
    (lists / 'private-names.txt').unlink()
    code, lines = run_kit(kit)
    assert code == 0 and 'C2 pass' in lines, lines


def test_sinter_publish_unreadable_user_list_refused(tmp_path, lists):
    kit = make_kit(tmp_path)
    (lists / 'private-names.txt').unlink()
    (lists / 'private-names.txt').mkdir()  # present, not readable as a file (P15: fail closed)
    code, lines = run_kit(kit)
    assert code == 1 and 'unreadable' in text_of(lines), lines
