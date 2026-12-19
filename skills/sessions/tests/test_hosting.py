"""j780 T1: hosting signs, hosting.json (survey writes it, the brief refreshes it once a day), the coordinator brief's
platform lines, `decline platform` (spec 2026-12-05-platform-role-spec, Detector)."""
import json
import shutil
from datetime import timedelta
from types import SimpleNamespace

import pytest

import sessions
import sessions_hosting as hosting
import sessions_spaces
import sessions_store as store
from helpers import NOW, SID_A, START, alive, cli, coordinated, coordinator_file, git, me, project, write_record

needs_git = pytest.mark.skipif(shutil.which('git') is None, reason='git is not installed')

TEST_ONLY = 'on: push\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n      - run: pytest\n'
DEPLOY_JOB = 'on: push\njobs:\n  test:\n    runs-on: x\n  deploy-site:\n    needs: test\n    runs-on: x\n'
ENVIRONMENT = 'jobs:\n  ship:\n    environment: production\n    runs-on: x\n'
PYPI = 'jobs:\n  upload:\n    environment: pypi\n    runs-on: x\n'
RELEASE_MAP = 'jobs:\n  upload:\n    environment:\n      name: release\n      url: https://x\n'
PAGES = 'jobs:\n  pages:\n    environment:\n      name: github-pages\n    steps:\n      - uses: actions/deploy-pages@v4\n'
GITLAB_DEPLOY = 'stages: [test, deploy]\ntest:\n  script: pytest\ndeploy_prod:\n  script: ./ship\n'
GITLAB_TESTS = 'stages: [test]\nunit:\n  script: pytest\n'
DISPATCH = ('on:\n  workflow_dispatch:\n    inputs:\n      environment:\n        type: choice\njobs:\n  test:\n'
            '    runs-on: x\n    steps:\n      - uses: x/y@v1\n        with:\n          environment: test\n')
NPM_JOB = 'jobs:\n  deploy-npm:\n    runs-on: x\n'
COMMENTED = 'jobs:  # all jobs\n  deploy:  # the site\n    runs-on: x\n'


@pytest.mark.parametrize('files, texts, labels', [
    (['vercel.json', 'src/app.py'], {}, ['vercel']),
    (['infra/main.tf', 'deploy/Caddyfile', 'Procfile'], {}, ['caddy', 'procfile', 'terraform']),
    (['wrangler.jsonc', 'fly.toml'], {}, ['cloudflare-workers', 'fly']),
    (['examples/vercel.json', 'tests/fixtures/fly.toml', 'node_modules/x/netlify.toml'], {}, []),
    (['.github/workflows/ci.yml'], {'.github/workflows/ci.yml': TEST_ONLY}, []),
    (['.github/workflows/ci.yml'], {'.github/workflows/ci.yml': DEPLOY_JOB}, ['ci-deploy']),
    (['.github/workflows/ship.yaml'], {'.github/workflows/ship.yaml': ENVIRONMENT}, ['ci-deploy']),
    (['.github/workflows/up.yml'], {'.github/workflows/up.yml': PYPI}, []),
    (['.github/workflows/up.yml'], {'.github/workflows/up.yml': RELEASE_MAP}, []),
    (['.github/workflows/pages.yml'], {'.github/workflows/pages.yml': PAGES}, ['github-pages']),
    (['.gitlab-ci.yml'], {'.gitlab-ci.yml': GITLAB_DEPLOY}, ['ci-deploy']),
    (['.gitlab-ci.yml'], {'.gitlab-ci.yml': GITLAB_TESTS}, []),
    (['.github/workflows/ci.yml'], {'.github/workflows/ci.yml': DISPATCH}, []),  # input or step `with:`, no job key
    (['.github/workflows/up.yml'], {'.github/workflows/up.yml': NPM_JOB}, []),  # a package publish
    (['.github/workflows/ci.yml'], {'.github/workflows/ci.yml': COMMENTED}, ['ci-deploy']),
    (['.github/workflows/gone.yml'], {}, []),  # unreadable: no sign
    (['docs/ci.yml', 'README.md'], {'docs/ci.yml': DEPLOY_JOB}, []),  # not a workflow folder: never read
])
def test_signs(files, texts, labels):
    assert hosting.signs(files, texts.get) == labels


# -- the brief, read straight ----------------------------------------------------------------------------------------

NOBODY = SimpleNamespace(running=[], dormant=[], old=[])


def state(root):
    folder = project(root) / '.claude' / 'session-roles'
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def cache(root, repos, age=timedelta(hours=1)):
    path = state(root) / 'hosting.json'
    path.write_text(json.dumps({'at': sessions._stamp(NOW - age), 'repos': repos}), encoding='utf-8')
    return path


def hosted_repo(root):
    folder = project(root)
    git(folder, 'init', '-q')
    (folder / 'vercel.json').write_text('{}', encoding='utf-8')
    git(folder, 'add', 'vercel.json')
    return folder


class GitCalls:
    """sessions_spaces._survey_git, counted; `fail`: git answers nothing."""
    def __init__(self, monkeypatch, fail=False):
        self.calls = []
        self.fail = fail
        real = sessions_spaces._survey_git

        def survey_git(repo, *args, timeout=60, **given):
            self.calls.append((repo, args, timeout))
            return (None, 'git failed') if self.fail else real(repo, *args, timeout=timeout, **given)
        monkeypatch.setattr(sessions_spaces, '_survey_git', survey_git)


def brief(root):
    return hosting.brief_lines(project(root), NOBODY, NOW)


def no_owner(lines):
    return [line for line in lines if line.startswith('Hosting, no owner')]


def test_a_fresh_cache_answers_with_no_git(tmp_path, monkeypatch):
    calls = GitCalls(monkeypatch)
    cache(tmp_path, {'.': ['vercel'], 'site': []})
    assert len(no_owner(brief(tmp_path))) == 1
    assert calls.calls == []
    cache(tmp_path, {'.': [], 'site': []})
    assert brief(tmp_path) == []


@needs_git
def test_a_stale_cache_is_refreshed_once(tmp_path, monkeypatch):
    hosted_repo(tmp_path)
    calls = GitCalls(monkeypatch)
    path = cache(tmp_path, {'.': []}, age=timedelta(days=2))
    assert len(no_owner(brief(tmp_path))) == 1
    assert len(no_owner(brief(tmp_path))) == 1
    assert [(args, timeout) for _, args, timeout in calls.calls] == [(('ls-files',), hosting.BRIEF_GIT_SECONDS)]
    written = json.loads(path.read_text(encoding='utf-8'))
    assert written == {'at': sessions._stamp(NOW), 'repos': {'.': ['vercel']}}


@needs_git
def test_a_missing_cache_is_made_by_the_brief(tmp_path, monkeypatch):
    hosted_repo(tmp_path)
    state(tmp_path)
    assert len(no_owner(brief(tmp_path))) == 1
    assert (state(tmp_path) / 'hosting.json').is_file()


@needs_git
def test_a_failed_refresh_keeps_the_old_labels_and_waits_the_day(tmp_path, monkeypatch):
    hosted_repo(tmp_path)
    calls = GitCalls(monkeypatch, fail=True)
    path = cache(tmp_path, {'.': ['fly']}, age=timedelta(days=3))
    assert len(no_owner(brief(tmp_path))) == 1
    assert len(calls.calls) == 1
    assert json.loads(path.read_text(encoding='utf-8')) == {'at': sessions._stamp(NOW), 'repos': {'.': ['fly']}}
    brief(tmp_path)
    assert len(calls.calls) == 1


@pytest.mark.parametrize('how', ['write fails', 'no state folder'])
def test_an_unwritable_state_folder_is_silent_and_runs_no_git(tmp_path, monkeypatch, how):
    hosted_repo(tmp_path)
    calls = GitCalls(monkeypatch)
    if how == 'write fails':
        cache(tmp_path, {'.': ['vercel']}, age=timedelta(days=2))

        def refuse(*args, **kwargs):
            raise PermissionError('read-only')
        monkeypatch.setattr(hosting, 'write_atomic', refuse)
    assert brief(tmp_path) == []
    assert calls.calls == []


def estate(folder, text):
    record = folder / 'docs' / 'platform' / 'estate.md'
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(text, encoding='utf-8')


def checked(days_ago):
    return (NOW.astimezone().date() - timedelta(days=days_ago)).isoformat()


@pytest.mark.parametrize('text, due', [
    (f'# Acme estate\n\n- Interval: 90 days\n- Last checked: {checked(91)}\n', 'Acme estate'),
    (f'# Acme estate\n\nInterval: 90 days\nLast checked: {checked(30)}\n', None),
    (f'Interval: 30 days\nLast checked: {checked(30)}\n', 'ops'),  # no heading: the repo folder's name
    ('# Acme estate\n\nInterval: every quarter\n', 'unreadable'),
])
def test_the_due_line_comes_past_the_estate_interval(tmp_path, text, due):
    cache(tmp_path, {'.': [], 'ops': []})
    estate(project(tmp_path) / 'ops', text)
    lines = brief(tmp_path)
    if due is None:
        assert lines == []
    elif due == 'unreadable':
        assert len(lines) == 1 and lines[0].startswith('Platform check due:') and 'unreadable' in lines[0]
    else:
        assert len(lines) == 1 and lines[0].startswith(f'Platform check due: {due} ')


def test_the_due_line_and_the_no_owner_line_are_independent(tmp_path):
    cache(tmp_path, {'.': ['terraform']})
    estate(project(tmp_path), f'# Estate\nInterval: 90 days\nLast checked: {checked(200)}\n')
    lines = brief(tmp_path)
    assert len(lines) == 2 and lines[0].startswith('Hosting, no owner') and lines[1].startswith('Platform check due')


# -- through the board and the commands -------------------------------------------------------------------------------

def board_brief(root):
    """The brief board for SID_A (pid 100), the project's coordinator."""
    env = me(root, SID_A, 100)
    write_record(root, 100, SID_A)
    caller = sessions.find_caller(root, env)
    directory = sessions.build_directory(root, env, NOW, alive, caller=caller)
    files = sessions.load_session_files(caller.root)
    return sessions.format_board(root, caller, directory, files, NOW, alive, brief=True, env=env).splitlines()


def coordinator(root):
    coordinated(root)
    coordinator_file(root, SID_A, 100, START + 100)


def closed_session(root, name):
    conn = store.connect(project(root) / sessions.DATABASE)
    store.begin_write(conn)
    if store.version(conn) == 0:
        store.create(conn)
    conn.execute('INSERT INTO sessions (conversation_id, has_file, name) VALUES (?, 1, ?)',
                 ('0000000a-aaaa-4bbb-8ccc-dddddddddddd', name))
    store.commit(conn)
    conn.close()


def test_the_coordinator_brief_shows_the_line_until_a_platform_session_is_registered(tmp_path):
    coordinator(tmp_path)
    cache(tmp_path, {'.': ['vercel']})
    assert len(no_owner(board_brief(tmp_path))) == 1
    closed_session(tmp_path, 'Web Platform')
    assert no_owner(board_brief(tmp_path)) == []


def test_another_sessions_brief_has_no_hosting_line(tmp_path):
    coordinated(tmp_path)
    cache(tmp_path, {'.': ['vercel']})
    assert no_owner(board_brief(tmp_path)) == []


def test_decline_platform_works_on_any_agreement_and_silences_the_brief(tmp_path, capsys):
    coordinator(tmp_path)
    cache(tmp_path, {'.': ['vercel']})
    assert 'platform' not in (project(tmp_path) / '.claude' / 'rules' / 'sessions.md').read_text(encoding='utf-8')
    assert cli(tmp_path, 'decline', 'platform') == 0
    capsys.readouterr()
    cli(tmp_path, 'ready', '--json')
    assert json.loads(capsys.readouterr().out)['roles']['platform'] == 'declined'
    assert no_owner(board_brief(tmp_path)) == []


def test_decline_refusal_names_the_planned_roles(tmp_path, capsys):
    coordinated(tmp_path)
    assert cli(tmp_path, 'decline', 'sound') == 2
    assert all(role in capsys.readouterr().out for role in hosting.PLANNED_ROLES)


@needs_git
def test_survey_prints_the_signs_and_writes_the_cache(tmp_path, capsys):
    hosted_repo(tmp_path)
    state(tmp_path)
    assert sessions.run_survey(tmp_path, {'CLAUDE_CONFIG_DIR': str(tmp_path)}, 90) == 0
    assert '  hosting: vercel' in capsys.readouterr().out
    written = json.loads((state(tmp_path) / 'hosting.json').read_text(encoding='utf-8'))
    assert written['repos'] == {'.': ['vercel']}


@needs_git
def test_a_repository_the_project_ignores_gives_no_sign(tmp_path, capsys):
    # A third-party clone under the project's gitignored temp/ holds a vercel.json: no hosting line for it.
    folder = project(tmp_path)
    git(folder, 'init', '-q')
    (folder / '.gitignore').write_text('temp/\n', encoding='utf-8')
    clone = folder / 'temp' / 'clone'
    clone.mkdir(parents=True)
    git(clone, 'init', '-q')
    (clone / 'vercel.json').write_text('{}', encoding='utf-8')
    git(clone, 'add', 'vercel.json')
    state(tmp_path)
    assert sessions.run_survey(tmp_path, {'CLAUDE_CONFIG_DIR': str(tmp_path)}, 90) == 0
    assert 'hosting:' not in capsys.readouterr().out
    path = state(tmp_path) / 'hosting.json'
    assert json.loads(path.read_text(encoding='utf-8'))['repos'] == {'.': [], 'temp/clone': []}
    cache(tmp_path, {'temp/clone': ['vercel']}, age=timedelta(days=2))  # stale: the brief's refresh decides
    assert brief(tmp_path) == []
    assert json.loads(path.read_text(encoding='utf-8'))['repos']['temp/clone'] == []
