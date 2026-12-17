"""Migrate, part 2 (spec M3 save, M4 steps, M7 record): `migrate --apply` saves first, runs STEPS in order with a done
mark each, copies state (old folders never written but by the bulk moves), translates records and settings, moves the
plugins and the Antigravity plugin, renames session names, writes end.json. A crash anywhere = a half run: apply again
refuses naming `migrate --rollback <stamp>`. Homes from old_home only (assert_old() first); seams from part 1."""
from __future__ import annotations

import json
import os
import shutil
from datetime import datetime
from pathlib import Path

import pytest

from helpers import installer_kwargs, load_installer
from old_home import (
    BACKUP_STAMP, FABLE_SHARE, HANDOFF_ID, LLAMA_BUILD, LLAMA_BYTES, LLAMA_MODEL, PLUGIN_OPTIONS, SESSION_ROLE, TEST_SLUG,
    TEST_SLUG_EXTRA, TOKENS_DB, WAL_ONLY_ROW, _meta_names, _session_named, _sessions_db)
from test_migrate_apply import OUTSIDE_PID, STAMP, _edit_record, _home, _write_json, seams  # noqa: F401 (autouse)
from sinterlib import config, migrate, migrate_plan, migrate_plugins, migrate_quiet, migrate_store
from sinterlib import plan as planning
from sinterlib.migrate_plan import NOTHING_OLD, REHEARSAL_LINE, ROLLBACK_FILE, STEPS, USED_STAMP_FILES
from sinterlib.migrate_quiet import Proc
from sinterlib.migrate_store import (
    CRASH_INSTALLED, CRASH_MARKER, CRASH_NEW_DIR, INSTALLED_FILE, RECORD_FILE, SAVED_DIR, BulkList, CreatedList, NewDirs,
    Record, read_end, read_saved)
from sinterlib.old_names import (
    MIGRATED_MARK, MIGRATION_DIR, NEW_AG_PLUGIN, NEW_BEFORE_FIELD, NEW_ENV_PREFIX, NEW_HANDOFF_ALLOW, NEW_INSTALLER,
    NEW_MARKETPLACE, NEW_RECORD_KEY, NEW_SESSION_PREFIX, NEW_STATE, OLD_AG_PLUGIN, OLD_BEFORE_FIELD, OLD_ENV_PREFIX,
    OLD_HANDOFF_ALLOW, OLD_MARKETPLACE, OLD_RECORD_ID, OLD_RECORD_KEY, OLD_SESSION_PREFIX, OLD_STATE)

NOW = datetime(2026, 12, 6, 12, 0, 0)
STOP_LINE = 'stopped at {step}: run `migrate --rollback {stamp}`, then start over'


class Crash(BaseException):
    """The process dying at a crash point: no `except Exception` in migrate catches it."""


class CrashPoints:
    """migrate_store.CRASH_POINT (every migrate crash point goes through it): `seen` = each (step, when) in order;
    `armed` raises Crash there once; `observe(step, when)` runs at each point first."""

    def __init__(self) -> None:
        self.seen: list[tuple[str, str]] = []
        self.armed: tuple[str, str] | None = None
        self.observe = None

    def __call__(self, step: str, when: str) -> None:
        self.seen.append((step, when))
        if self.observe is not None:
            self.observe(step, when)
        if (step, when) == self.armed:
            self.armed = None
            raise Crash(f'{step} {when}')


@pytest.fixture(autouse=True)
def crash(monkeypatch):
    points = CrashPoints()
    monkeypatch.setattr(migrate_store, 'CRASH_POINT', points)
    return points


def _apply(built, checkout, stamp=STAMP, moved_from=None, rehearse=None) -> int:
    return migrate.migrate_apply(built.env, checkout, NOW, stamp, moved_from, rehearse)


def _stamp_dir(built, stamp=STAMP) -> Path:
    return built.claude / MIGRATION_DIR / stamp


def _tree(root: Path) -> dict[str, tuple[bytes, int] | None]:
    """Every path under `root`: a file's bytes and mtime, a folder as None."""
    return {str(path): (path.read_bytes(), path.stat().st_mtime_ns) if path.is_file() else None
            for path in sorted(root.rglob('*'))}


def _relative_files(root: Path) -> set[str]:
    return {path.relative_to(root).as_posix() for path in root.rglob('*') if path.is_file()}


def _old_folders(built) -> list[Path]:
    return [built.claude / OLD_STATE, built.gemini / OLD_STATE, built.local / OLD_STATE]


def _bulk(built) -> set[tuple[Path, Path]]:
    """BULK_PATHS on this home: <claude> tests/; local pi/work and every folder under llama/."""
    claude, local = built.claude, built.local
    pairs = [(claude, Path('tests')), (local, Path('pi', 'work')), (local, Path('llama', LLAMA_BUILD)),
             (local, Path('llama', 'models'))]
    return {(parent / OLD_STATE / rest, parent / NEW_STATE / rest) for parent, rest in pairs}


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding='utf-8'))


# --- the run ---

def test_apply_copies_state_old_untouched(tmp_path, capsys):
    built, checkout = _home(tmp_path)
    olds = _old_folders(built)
    before = {old: _tree(old) for old in olds}
    assert _apply(built, checkout) == 0
    stamp_dir = _stamp_dir(built)
    assert CreatedList(stamp_dir).paths()
    for old in olds:
        assert (old.parent / NEW_STATE / MIGRATED_MARK).read_text(encoding='utf-8') == STAMP
    moves = set(BulkList(stamp_dir).moves())
    assert moves == _bulk(built)
    for old_path, new_path in moves:
        assert not old_path.exists() and new_path.is_dir()
    gone = [str(old_path) for old_path, _ in moves]
    for old in olds:
        kept = {key: value for key, value in before[old].items()
                if not any(key == path or key.startswith(path + os.sep) for path in gone)}
        assert _tree(old) == kept, old
    assert (built.claude / NEW_STATE / 'tests' / TEST_SLUG / 'record.jsonl').is_file()
    assert (built.local / NEW_STATE / 'llama' / 'models' / LLAMA_MODEL).read_bytes() == LLAMA_BYTES
    handoff = Path('handoffs', HANDOFF_ID, 'handoff.md')
    old_file, new_file = built.claude / OLD_STATE / handoff, built.claude / NEW_STATE / handoff
    assert (new_file.read_bytes(), new_file.stat().st_mtime_ns) == (old_file.read_bytes(), old_file.stat().st_mtime_ns)
    assert NewDirs(stamp_dir).paths() == [old.parent / NEW_STATE for old in olds]
    record = Record(stamp_dir)
    assert [step for step in STEPS if record.done(step)] == list(STEPS) and not record.half_run()
    assert read_end(stamp_dir).hashes
    assert _read(stamp_dir / migrate.PENDING_FILE) == {'harnesses': [config.CLAUDE, config.ANTIGRAVITY]}
    out = capsys.readouterr().out
    installer = checkout / NEW_INSTALLER
    assert f'python "{installer}" install --apply' in out
    assert f'python "{installer}" install --harness {config.ANTIGRAVITY} --apply' in out


def test_record_lists_old_dirs_before_copy(tmp_path, crash):
    """C-3: each old folder is in record.json before its new folder is listed, so before any byte is copied."""
    built, checkout = _home(tmp_path)
    stamp_dir = _stamp_dir(built)
    checked: list[Path] = []

    def observe(step: str, when: str) -> None:
        if (step, when) == (CRASH_NEW_DIR, 'after'):
            new = NewDirs(stamp_dir).paths()[-1]
            assert not new.exists() and new.parent / OLD_STATE in Record(stamp_dir).old_dirs
            checked.append(new)

    crash.observe = observe
    assert _apply(built, checkout) == 0
    olds = _old_folders(built)
    assert checked == [old.parent / NEW_STATE for old in olds] and Record(stamp_dir).old_dirs == olds


def test_notice_not_copied_old_keeps_it(tmp_path):
    built, checkout = _home(tmp_path)
    notice = built.claude / OLD_STATE / 'notice'
    before = _tree(notice)
    assert before and _apply(built, checkout) == 0
    assert (built.claude / NEW_STATE / MIGRATED_MARK).is_file()  # the copy ran: no vacuous pass on a no-op apply
    assert not (built.claude / NEW_STATE / 'notice').exists() and _tree(notice) == before


def test_existing_new_tests_merged_newer_kept(tmp_path):
    built, checkout = _home(tmp_path)
    old_tests, new_tests = built.claude / OLD_STATE / 'tests', built.claude / NEW_STATE / 'tests'
    old_time = (old_tests / TEST_SLUG / 'record.jsonl').stat().st_mtime
    newer, older, only_new = (new_tests / slug / 'record.jsonl' for slug in (TEST_SLUG, TEST_SLUG_EXTRA, 'c--dev-newonly'))
    for path, text in ((newer, 'new, newer\n'), (older, 'new, older\n'), (only_new, 'only here\n')):
        path.parent.mkdir(parents=True)
        path.write_text(text, encoding='utf-8')
    os.utime(newer, (old_time + 100, old_time + 100))
    os.utime(older, (old_time - 100, old_time - 100))
    extra = (old_tests / TEST_SLUG_EXTRA / 'record.jsonl').read_bytes()
    assert _apply(built, checkout) == 0
    assert newer.read_text(encoding='utf-8') == 'new, newer\n' and older.read_bytes() == extra
    assert only_new.read_text(encoding='utf-8') == 'only here\n'
    stamp_dir = _stamp_dir(built)
    assert all(new != new_tests for _, new in BulkList(stamp_dir).moves())  # a merge is no bulk.json entry (M-11)
    assert built.claude / NEW_STATE not in NewDirs(stamp_dir).paths()
    created = CreatedList(stamp_dir).paths()
    assert built.claude / NEW_STATE / MIGRATED_MARK in created and new_tests not in created


def test_record_translated_ids_only_where_moved(tmp_path):
    built, checkout = _home(tmp_path)
    old, new = OLD_STATE + '/', NEW_STATE + '/'
    files = {OLD_RECORD_ID: 'a', f'{old}handoffs/{HANDOFF_ID}/handoff.md': 'b', f'{old}notice/notice.py': 'c',
             f'{old}gone.txt': 'd', 'skills/x/SKILL.md': 'e', f'{old}tests/{TEST_SLUG}/record.jsonl': 'f'}
    share, unset = OLD_ENV_PREFIX + 'FABLE_SHARE', OLD_ENV_PREFIX + 'UNSET'
    settings = {f'env.{share}': {'path': ['env', share], 'hook': False, 'value': '40'},
                f'env.{unset}': {'path': ['env', unset], 'hook': False, 'value': 'x'},
                'permissions.allow': {'path': ['permissions', 'allow'], 'hook': False,
                                      'value': [OLD_HANDOFF_ALLOW, 'Read(x)']}}
    _edit_record(built.claude, files=files, settings=settings, **{OLD_RECORD_KEY: 'C:/Dev/OldName'})
    _edit_record(built.gemini, files={f'{old}{INSTALLED_FILE}': 'g'})
    old_bytes = {parent: (parent / OLD_STATE / INSTALLED_FILE).read_bytes() for parent in (built.claude, built.gemini)}
    machine = (built.claude / OLD_STATE / 'machine.json').read_bytes()
    assert _apply(built, checkout) == 0
    before, after = json.loads(old_bytes[built.claude]), _read(built.claude / NEW_STATE / INSTALLED_FILE)
    renames = {OLD_RECORD_KEY: NEW_RECORD_KEY, OLD_BEFORE_FIELD: NEW_BEFORE_FIELD}
    assert list(after) == [renames.get(key, key) for key in before]
    assert after[NEW_RECORD_KEY] == checkout.as_posix() and after[NEW_BEFORE_FIELD] == BACKUP_STAMP
    assert list(after['files'].items()) == [
        (f'{new}{INSTALLED_FILE}', 'a'), (f'{new}handoffs/{HANDOFF_ID}/handoff.md', 'b'), (f'{old}notice/notice.py', 'c'),
        (f'{old}gone.txt', 'd'), ('skills/x/SKILL.md', 'e'), (f'{new}tests/{TEST_SLUG}/record.jsonl', 'f')]
    new_share = NEW_ENV_PREFIX + 'FABLE_SHARE'
    assert after['settings'] == {  # M4.4: the recorded value kept (an edit stays an edit); unmoved ids stay
        f'env.{new_share}': {'path': ['env', new_share], 'hook': False, 'value': '40'},
        f'env.{unset}': settings[f'env.{unset}'],
        'permissions.allow': {'path': ['permissions', 'allow'], 'hook': False, 'value': [NEW_HANDOFF_ALLOW, 'Read(x)']}}
    assert _read(built.claude / 'settings.json')['env'] == {new_share: FABLE_SHARE}  # the live key carries live value
    gemini = _read(built.gemini / NEW_STATE / INSTALLED_FILE)
    assert gemini['files'] == {f'{old}{INSTALLED_FILE}': 'g'} and OLD_RECORD_KEY not in gemini
    assert gemini[NEW_RECORD_KEY] == checkout.as_posix()
    assert (built.claude / NEW_STATE / 'machine.json').read_bytes() == machine  # M4.3: machine.json as it is
    assert {parent: (parent / OLD_STATE / INSTALLED_FILE).read_bytes() for parent in old_bytes} == old_bytes


def test_record_plugin_ids_follow_the_moved_plugins_values_kept():
    # A mod shipped off after migrate (screen-share parked) found no record for <mod>@<new> and read as a machine edit.
    old, new = f'screen-share@{OLD_MARKETPLACE}', f'screen-share@{NEW_MARKETPLACE}'
    kept, moved_then_taken = f'guard@{OLD_MARKETPLACE}', f'coordinator@{NEW_MARKETPLACE}'

    def entry(path, value):
        return {'path': path, 'hook': False, 'value': value}

    settings = {f'enabledPlugins.{old}': entry(['enabledPlugins', old], True),
                f'pluginConfigs.{old}.options': entry(['pluginConfigs', old, 'options'], {'a': 1}),
                f'enabledPlugins.{kept}': entry(['enabledPlugins', kept], True),
                f'enabledPlugins.coordinator@{OLD_MARKETPLACE}': entry(['enabledPlugins', f'coordinator@{OLD_MARKETPLACE}'], True),
                f'enabledPlugins.{moved_then_taken}': entry(['enabledPlugins', moved_then_taken], False),
                'env.X': entry(['env', 'X'], '1')}
    assert migrate.translate_record_plugins(settings, ['screen-share', 'coordinator']) == {
        f'enabledPlugins.{new}': entry(['enabledPlugins', new], True),  # the recorded value: an edit stays an edit
        f'pluginConfigs.{new}.options': entry(['pluginConfigs', new, 'options'], {'a': 1}),
        f'enabledPlugins.{kept}': entry(['enabledPlugins', kept], True),  # not moved by the plugin step
        f'enabledPlugins.{moved_then_taken}': entry(['enabledPlugins', moved_then_taken], False),  # new id wins
        'env.X': entry(['env', 'X'], '1')}
    live = {'enabledPlugins': {old: True, kept: False}, 'env': {'X': '1'}}
    assert migrate.move_plugin_keys(live, ['screen-share']) == {'enabledPlugins': {new: True, kept: False},
                                                                'env': {'X': '1'}}
    # as the CLI leaves it: installed, then disabled unless the old value was true (absent or not a bool -> false)
    odd = {'enabledPlugins': {old: 'yes', kept: False}}
    assert migrate.move_plugin_keys(odd, ['screen-share', 'coordinator']) == {
        'enabledPlugins': {new: False, kept: False, f'coordinator@{NEW_MARKETPLACE}': False}}


def test_settings_env_and_allow_renamed_values_kept(tmp_path):
    built, checkout = _home(tmp_path, accounts=('work',))
    path = built.claude / 'settings.json'
    data = _read(path)
    data['env'] = {OLD_ENV_PREFIX + 'FABLE_SHARE': '30', 'OTHER': '1', NEW_ENV_PREFIX + 'KEEP': 'new wins',
                   OLD_ENV_PREFIX + 'KEEP': 'old'}
    data['permissions']['allow'] = ['Read(a)', OLD_HANDOFF_ALLOW, 'Read(b)']
    _write_json(path, data)
    local = _write_json(built.claude / 'settings.local.json', {
        'env': {OLD_ENV_PREFIX + 'LOCAL': 'v'}, 'permissions': {'allow': [OLD_HANDOFF_ALLOW, NEW_HANDOFF_ALLOW]}})
    assert _apply(built, checkout) == 0
    after = _read(path)
    assert list(after['env'].items()) == [(NEW_ENV_PREFIX + 'FABLE_SHARE', '30'), ('OTHER', '1'),
                                          (NEW_ENV_PREFIX + 'KEEP', 'new wins')]
    assert after['permissions']['allow'] == ['Read(a)', NEW_HANDOFF_ALLOW, 'Read(b)']
    assert _read(local) == {'env': {NEW_ENV_PREFIX + 'LOCAL': 'v'}, 'permissions': {'allow': [NEW_HANDOFF_ALLOW]}}
    account = _read(built.account_dirs[0] / 'settings.json')
    assert account['env'] == {NEW_ENV_PREFIX + 'FABLE_SHARE': FABLE_SHARE}
    assert account['permissions']['allow'] == [NEW_HANDOFF_ALLOW]


def test_antigravity_copied_then_old_removed(tmp_path):
    built, checkout = _home(tmp_path)
    plugins, data = built.gemini / 'config' / 'plugins', built.gemini / 'antigravity' / 'plugin_data'
    old_plugin, old_data = plugins / OLD_AG_PLUGIN, data / OLD_AG_PLUGIN
    before = {path: path.read_bytes() for folder in (old_plugin, old_data) for path in folder.rglob('*') if path.is_file()}
    manifest = _read(old_plugin / 'plugin.json')
    assert _apply(built, checkout) == 0
    new_plugin, new_data = plugins / NEW_AG_PLUGIN, data / NEW_AG_PLUGIN
    assert not old_plugin.exists() and not old_data.exists()
    rewritten = _read(new_plugin / 'plugin.json')
    assert rewritten == {**manifest, 'name': NEW_AG_PLUGIN} and list(rewritten) == list(manifest)
    assert (new_plugin / 'hooks.json').read_bytes() == before[old_plugin / 'hooks.json']
    assert (new_data / 'state.json').read_bytes() == before[old_data / 'state.json']
    stamp_dir = _stamp_dir(built)
    created = CreatedList(stamp_dir).paths()
    assert new_plugin in created and new_data in created
    saved = read_saved(stamp_dir)
    for path, content in before.items():
        entry = saved.files[str(path)]
        assert entry.present and (stamp_dir / SAVED_DIR / entry.copy).read_bytes() == content


def test_antigravity_file_not_saved_stops_before_any_change(tmp_path, crash, capsys):
    built, checkout = _home(tmp_path)
    old_plugin = built.gemini / 'config' / 'plugins' / OLD_AG_PLUGIN
    late = old_plugin / 'late.json'

    def observe(step: str, when: str) -> None:
        if (step, when) == ('antigravity', 'before'):
            late.write_text('{}', encoding='utf-8')

    crash.observe = observe
    assert _apply(built, checkout) == 2
    out = capsys.readouterr().out
    assert str(late) in out and STOP_LINE.format(step='antigravity', stamp=STAMP) in out
    assert old_plugin.is_dir() and not (old_plugin.parent / NEW_AG_PLUGIN).exists()


def _judge_manifest(live: bytes, recorded: str):
    """Install's own judgement of the Antigravity manifest, against a post-rename manifest it would write."""
    want = (json.dumps({**json.loads(live), 'name': NEW_AG_PLUGIN, 'displayName': 'New'}, indent=2) + '\n').encode()
    return planning._judge(migrate.AG_MANIFEST, live, want, recorded, lambda a, b: a == b, planning.sha)


@pytest.mark.parametrize('edited', [False, True])
def test_antigravity_record_hash_follows_manifest_rename(tmp_path, edited):
    built, checkout = _home(tmp_path)
    manifest = built.gemini / 'config' / 'plugins' / OLD_AG_PLUGIN / migrate.AG_MANIFEST
    recorded = planning.sha(manifest.read_bytes())  # what the old install wrote and recorded
    _edit_record(built.gemini, files={migrate.AG_MANIFEST: recorded, 'hooks.json': 'h'})
    if edited:
        _write_json(manifest, {**_read(manifest), 'description': 'mine'})
    old_record = (built.gemini / OLD_STATE / INSTALLED_FILE).read_bytes()
    assert _apply(built, checkout) == 0
    live = (built.gemini / 'config' / 'plugins' / NEW_AG_PLUGIN / migrate.AG_MANIFEST).read_bytes()
    files = _read(built.gemini / NEW_STATE / INSTALLED_FILE)['files']
    assert files['hooks.json'] == 'h' and list(files) == [migrate.AG_MANIFEST, 'hooks.json']
    if edited:  # an edit stays an edit
        assert files[migrate.AG_MANIFEST] == recorded
        assert _judge_manifest(live, files[migrate.AG_MANIFEST]).action == planning.EDITED
    else:
        assert files[migrate.AG_MANIFEST] == planning.sha(live)
        assert _judge_manifest(live, files[migrate.AG_MANIFEST]).action == planning.REPLACE
    assert (built.gemini / OLD_STATE / INSTALLED_FILE).read_bytes() == old_record  # old folders never written


def test_step_error_stops_with_rollback_line(tmp_path, monkeypatch, capsys):
    built, checkout = _home(tmp_path)

    def fail(*args, **kwargs):
        raise OSError('disk gone')

    monkeypatch.setattr(migrate.shutil, 'copytree', fail)
    assert _apply(built, checkout) == 2
    out = capsys.readouterr().out
    assert 'antigravity: disk gone' in out and STOP_LINE.format(step='antigravity', stamp=STAMP) in out
    record = Record(_stamp_dir(built))
    assert record.done('plugins') and not record.done('antigravity') and record.half_run()


def test_busy_token_store_stops_the_state_step(tmp_path, monkeypatch, capsys):
    """tokens.db holds a WAL-only row (old_home): a backup that fails busy stops the run, never a byte copy (I4)."""
    built, checkout = _home(tmp_path)
    real = migrate_store._copy_sqlite

    def busy(source, target):
        if source.name == TOKENS_DB:
            raise migrate_store.sqlite3.OperationalError('database is locked')
        real(source, target)

    monkeypatch.setattr(migrate_store, '_copy_sqlite', busy)
    assert _apply(built, checkout) == 2
    out = capsys.readouterr().out
    assert f'{TOKENS_DB}: SQLite could not copy it (database is locked)' in out
    assert STOP_LINE.format(step='state', stamp=STAMP) in out
    assert not (built.claude / NEW_STATE / TOKENS_DB).exists() and Record(_stamp_dir(built)).half_run()


@pytest.mark.parametrize('error', [migrate_store.sqlite3.Error('odd store'), TypeError('odd escape'),
                                   RuntimeError('anything else')])
def test_unexpected_error_in_a_step_stops_with_rollback_line(tmp_path, monkeypatch, capsys, error):
    """Any error past record.json = a half run: the stop line and exit 2, never a traceback's exit 1 (N1)."""
    built, checkout = _home(tmp_path)

    def fail(run):
        raise error

    monkeypatch.setitem(migrate.STEP_ACTS, 'record', fail)
    assert _apply(built, checkout) == 2
    out = capsys.readouterr().out
    assert f'record: {type(error).__name__}: {error}' in out and STOP_LINE.format(step='record', stamp=STAMP) in out
    record = Record(_stamp_dir(built))
    assert record.done('state') and not record.done('record') and record.half_run()


def test_unexpected_error_saving_copies_stops_with_rollback_line(tmp_path, monkeypatch, capsys):
    built, checkout = _home(tmp_path)

    def fail(stamp_dir, sources):
        raise migrate_store.sqlite3.DatabaseError('saved copy unreadable')

    monkeypatch.setattr(migrate, 'save_copies', fail)
    assert _apply(built, checkout) == 2
    out = capsys.readouterr().out
    assert 'saved: DatabaseError: saved copy unreadable' in out and STOP_LINE.format(step='saved', stamp=STAMP) in out
    assert Record(_stamp_dir(built)).half_run()


@pytest.mark.parametrize('text', ['{"env": ', '["a list, not an object"]'])
def test_unreadable_settings_stops_the_settings_step(tmp_path, capsys, text):
    """A settings.json migrate cannot read may hold old names: the run stops, never a silent skip (N2)."""
    built, checkout = _home(tmp_path)
    path = built.claude / 'settings.json'
    path.write_text(text, encoding='utf-8')
    assert _apply(built, checkout) == 2
    out = capsys.readouterr().out
    assert f'settings: {path}: not a JSON object migrate can read' in out
    assert STOP_LINE.format(step='settings', stamp=STAMP) in out
    assert path.read_text(encoding='utf-8') == text and Record(_stamp_dir(built)).half_run()


def test_empty_settings_file_skipped(tmp_path):
    built, checkout = _home(tmp_path)
    local = built.claude / 'settings.local.json'
    local.write_text('  \n', encoding='utf-8')  # nothing in it to rename
    assert _apply(built, checkout) == 0
    assert local.read_text(encoding='utf-8') == '  \n'


@pytest.mark.parametrize('case', ['two_projects', 'no_match'])
def test_names_step_calls_sessions_verb_per_project(tmp_path, seams, case):
    built, checkout = _home(tmp_path)
    second = built.projects / 'proj2'
    if case == 'two_projects':
        _sessions_db(second)
    else:
        shutil.rmtree(built.project / '.claude')
    assert _apply(built, checkout) == 0
    calls = seams.sessions.calls
    assert all(args[args.index('--projects-folder') + 1] == built.projects.as_posix() for args, _ in calls)
    names = Record(_stamp_dir(built)).names
    if case == 'no_match':
        assert ['--apply' in args for args, _ in calls] == [False] and names == {}
        return
    assert ['--apply' in args for args, _ in calls] == [False, True]
    for project in (built.project, second):
        assert _session_named(project, NEW_SESSION_PREFIX + SESSION_ROLE)
        assert not _session_named(project, OLD_SESSION_PREFIX + SESSION_ROLE)
    assert names == {OLD_SESSION_PREFIX + SESSION_ROLE: NEW_SESSION_PREFIX + SESSION_ROLE}


NAMES_APPLY_REPLIES = {  # carry 4 at apply: a refusal (2), a failure (3), a result's error (exit 0): each stops
    'refused': ((2, json.dumps({'error': 'a database is newer'})), 'refused before any write'),
    'failed': ((3, json.dumps([{'db': 'p/sessions.db', 'counts': {}, 'renamed': [], 'skipped': [],
                                'error': 'disk I/O error'}])), 'failed during apply'),
    'result_error': ((0, json.dumps([{'db': 'p/sessions.db', 'counts': {}, 'renamed': [], 'skipped': [],
                                      'error': 'a name collision'}])), 'a name collision'),
}


@pytest.mark.parametrize('case', sorted(NAMES_APPLY_REPLIES))
def test_names_apply_failure_stops_for_rollback(tmp_path, seams, monkeypatch, capsys, case):
    built, checkout = _home(tmp_path)
    reply, expected = NAMES_APPLY_REPLIES[case]
    monkeypatch.setattr(migrate_plan, 'RUN_SESSIONS',
                        lambda args, env: reply if '--apply' in args else seams.sessions(args, env))
    assert _apply(built, checkout) == 2
    out = capsys.readouterr().out
    assert expected in out and STOP_LINE.format(step='names', stamp=STAMP) in out
    record = Record(_stamp_dir(built))
    assert record.done('antigravity') and not record.done('names') and record.half_run()


# --- refusals and no-ops at apply (S M7, I-6, I-8) ---

HALF_RUN_POINTS = [*((step, when) for step in STEPS for when in ('before', 'after') if (step, when) != ('end', 'after')),
                   *((step, when) for step in migrate_plugins.CRASH_STEPS for when in ('before', 'after'))]


@pytest.mark.parametrize('point', HALF_RUN_POINTS, ids=[f'{step}-{when}' for step, when in HALF_RUN_POINTS])
def test_apply_on_half_run_refuses_naming_rollback(tmp_path, seams, crash, capsys, point):
    built, checkout = _home(tmp_path, plugins={'coordinator': True, 'guard': False})  # guard off: disable runs
    crash.armed = point
    with pytest.raises(Crash):
        _apply(built, checkout)
    assert point in crash.seen and Record(_stamp_dir(built)).half_run()
    capsys.readouterr()
    seams.sessions.forbidden = True
    before = _tree(tmp_path)
    assert _apply(built, checkout, stamp=None) == 1
    assert f'migrate --rollback {STAMP}' in capsys.readouterr().out
    assert _tree(tmp_path) == before


@pytest.mark.parametrize('name', USED_STAMP_FILES)
def test_apply_refuses_used_stamp(tmp_path, capsys, name):
    built, checkout = _home(tmp_path)
    data = {RECORD_FILE: {'done': list(STEPS)}, ROLLBACK_FILE: {'finished': '2026-12-06T12:00:00'}}.get(name, {})
    _write_json(_stamp_dir(built) / name, data)
    before = _tree(tmp_path)
    assert _apply(built, checkout) == 1
    out = capsys.readouterr().out
    assert f'stamp {STAMP} is used' in out and f'--stamp {STAMP}' not in out
    assert _tree(tmp_path) == before


def test_second_apply_after_end_is_no_op(tmp_path, seams, capsys):
    built, checkout = _home(tmp_path)
    assert _apply(built, checkout) == 0
    capsys.readouterr()
    seams.sessions.forbidden = True
    before = _tree(tmp_path)
    assert _apply(built, checkout, stamp=None) == 0
    assert capsys.readouterr().out.splitlines() == [NOTHING_OLD]
    assert _tree(tmp_path) == before and all(old.is_dir() for old in _old_folders(built))


@pytest.mark.parametrize('case', ['migrated', 'empty'])
def test_idempotent_no_op_when_nothing_old(tmp_path, seams, capsys, case):
    if case == 'migrated':
        built, checkout = _home(tmp_path)
        for parent in (built.claude, built.gemini):
            (parent / NEW_STATE).mkdir()
            (parent / NEW_STATE / MIGRATED_MARK).write_text(STAMP, encoding='utf-8')
        env = built.env
    else:
        env = {'USERPROFILE': str(tmp_path / 'home'), 'HOME': str(tmp_path / 'home'),
               'LOCALAPPDATA': str(tmp_path / 'local'), 'APPDATA': str(tmp_path / 'appdata')}
        checkout = tmp_path / 'checkout'
    seams.sessions.forbidden = True
    seams.procs.append(Proc(OUTSIDE_PID, 1, 'Code.exe', 'Code.exe', None))  # no-op: no quiet check needed
    before = _tree(tmp_path)
    assert migrate.migrate_apply(env, checkout, NOW, None, None) == 0
    assert capsys.readouterr().out.splitlines() == [NOTHING_OLD] and _tree(tmp_path) == before


def test_uninstall_then_install_after_migrate(tmp_path, seams, capsys):
    """I-6: an uninstall after migrate deletes the new records only; the marker keeps it from reading as an old install
    (install then plans a fresh install: T13), and migrate stays a no-op."""
    built, checkout = _home(tmp_path)
    assert _apply(built, checkout) == 0
    for parent in (built.claude, built.gemini):
        (parent / NEW_STATE / INSTALLED_FILE).unlink()
    assert migrate.old_install(built.env) == []
    capsys.readouterr()
    seams.sessions.forbidden = True
    assert _apply(built, checkout, stamp=None) == 0
    assert capsys.readouterr().out.splitlines() == [NOTHING_OLD]


def test_apply_checks_quiet_again_before_first_write(tmp_path, seams, monkeypatch, capsys):
    built, checkout = _home(tmp_path)
    own = seams.procs[0]
    lists = [[own], [own, Proc(OUTSIDE_PID, 1, 'Code.exe', 'Code.exe', None)]]
    monkeypatch.setattr(migrate_quiet, 'LIST_PROCESSES', lambda: lists.pop(0))
    before = _tree(tmp_path)
    assert _apply(built, checkout) == 1
    assert f'pid {OUTSIDE_PID}' in capsys.readouterr().out and lists == [] and _tree(tmp_path) == before


@pytest.mark.parametrize('prefix', [OLD_ENV_PREFIX, NEW_ENV_PREFIX])
def test_apply_quiet_check_reads_pi_state_override(tmp_path, capsys, prefix):
    """carry 6 at apply: an open run in the overridden Pi state folder refuses before any write."""
    built, checkout = _home(tmp_path / 'machine')
    built.env[prefix + 'PI_STATE'] = str(tmp_path / 'pistate')
    _write_json(tmp_path / 'pistate' / 'runs' / 'r9.json', {'state': 'running'})
    before = _tree(tmp_path)
    assert _apply(built, checkout) == 1
    assert 'r9' in capsys.readouterr().out and _tree(tmp_path) == before


@pytest.mark.parametrize('where', ['inside', 'outside'])
def test_rehearse_apply_runs_inside_dir_refuses_outside(tmp_path, seams, capsys, where):
    folder = tmp_path / 'dir'
    built, checkout = _home(folder)
    if where == 'outside':
        shutil.copytree(built.projects, tmp_path / 'outside')
        _edit_record(built.claude, projects_folder=(tmp_path / 'outside').as_posix())
        seams.sessions.forbidden = True
    before = _tree(tmp_path)
    code = _apply(built, checkout, rehearse=folder)
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == REHEARSAL_LINE.format(dir=folder.resolve())
    if where == 'outside':
        assert code == 1 and any('projects_folder' in line for line in lines) and _tree(tmp_path) == before
    else:
        assert code == 0 and Record(_stamp_dir(built)).done('end')


# --- carries ---

@pytest.mark.parametrize('point', [CRASH_INSTALLED, CRASH_MARKER])
def test_new_record_only_after_every_other_file(tmp_path, crash, point):
    """carry 2: the new installed.json lands after every other file and the bulk; the marker after it."""
    built, checkout = _home(tmp_path)
    old, new = built.claude / OLD_STATE, built.claude / NEW_STATE
    want = {name for name in _relative_files(old) if not name.startswith('notice/') and not name.endswith('-wal')}
    crash.armed = (point, 'before')
    with pytest.raises(Crash):
        _apply(built, checkout)
    got = _relative_files(new)
    assert MIGRATED_MARK not in got
    assert got == (want - {INSTALLED_FILE} if point == CRASH_INSTALLED else want)


@pytest.mark.parametrize('where', ['default', 'elsewhere'])
def test_markers_in_every_resolver_parent(tmp_path, where):
    """carry 3: a marker in each parent the state resolver is called with that held an old folder, and nowhere else."""
    built, checkout = _home(tmp_path, accounts=('work',))
    account = built.account_dirs[0]
    _write_json(account / OLD_STATE / 'handoffs' / 'h.json', {})
    parents = [built.claude, account, built.gemini, built.local]
    if where == 'elsewhere':
        elsewhere = tmp_path / 'elsewhere' / '.claude'
        shutil.copytree(built.claude, elsewhere)
        built.env['CLAUDE_CONFIG_DIR'] = str(elsewhere)
        parents.append(elsewhere)
    assert _apply(built, checkout) == 0
    marks = sorted(tmp_path.rglob(MIGRATED_MARK))
    assert all(mark.parent.name == NEW_STATE for mark in marks)
    assert sorted(str(mark.parent.parent) for mark in marks) == sorted(str(parent) for parent in parents)


def test_apply_children_get_validated_env_not_os_environ(tmp_path, seams, monkeypatch):
    """carry 7: `migrate --apply` from the installer: the names verb and every claude call get the env main was given."""
    built, checkout = _home(tmp_path, accounts=('work',))
    monkeypatch.setenv(OLD_ENV_PREFIX + 'ACCOUNTS', 'from the process')
    monkeypatch.setenv('CLAUDE_PID', '1')
    installer = load_installer()
    assert installer.main(['migrate', '--apply', '--stamp', STAMP], env=built.env, **installer_kwargs(checkout)) == 0
    assert [env for _, env in seams.sessions.calls] == [built.env, built.env]
    assert ['--apply' in args for args, _ in seams.sessions.calls] == [False, True]
    assert {env['CLAUDE_CONFIG_DIR'] for _, env, _ in seams.claude.calls} == {str(built.claude),
                                                                               str(built.account_dirs[0])}
    assert all(env == {**built.env, 'CLAUDE_CONFIG_DIR': env['CLAUDE_CONFIG_DIR']} for _, env, _ in seams.claude.calls)
    assert Record(_stamp_dir(built)).done('end')


# --- M5 checks after apply ---

def test_m5_after_apply_no_old_tokens_in_settings(tmp_path, seams):
    built, checkout = _home(tmp_path, plugins={'coordinator': True, 'guard': False}, accounts=('work',))
    assert _apply(built, checkout) == 0
    for claude in (built.claude, *built.account_dirs):
        for name in ('settings.json', 'settings.local.json'):
            if (claude / name).exists():
                text = (claude / name).read_text(encoding='utf-8')
                assert [token for token in (OLD_MARKETPLACE, OLD_ENV_PREFIX, f'/{OLD_STATE}/') if token in text] == []
        assert OLD_MARKETPLACE not in (claude / 'plugins' / 'known_marketplaces.json').read_text(encoding='utf-8')
        settings = _read(claude / 'settings.json')
        assert {key: value['options'] for key, value in settings['pluginConfigs'].items()} == {
            f'{name}@{NEW_MARKETPLACE}': PLUGIN_OPTIONS[name] for name in ('coordinator', 'guard')}
        assert settings['enabledPlugins'] == {f'coordinator@{NEW_MARKETPLACE}': True, f'guard@{NEW_MARKETPLACE}': False}


def test_tokens_db_opens_and_handoff_count_equal(tmp_path):
    built, checkout = _home(tmp_path)
    old, new = built.claude / OLD_STATE, built.claude / NEW_STATE
    assert _apply(built, checkout) == 0
    assert not (new / (TOKENS_DB + '-wal')).exists()
    assert {'checkpointed', WAL_ONLY_ROW[0]} <= set(_meta_names(new / TOKENS_DB))
    handoffs = [sorted(path.name for path in (state / 'handoffs').iterdir()) for state in (old, new)]
    assert handoffs[0] == handoffs[1] == [HANDOFF_ID]


# --- the command line ---

@pytest.mark.parametrize('value', ['', ' '])
def test_apply_refuses_empty_rehearse(tmp_path, seams, capsys, value):
    """T9a review I2: `--rehearse ""` is given, not absent: refused, never a real run."""
    built, checkout = _home(tmp_path)
    seams.sessions.forbidden = True
    before = _tree(tmp_path)
    assert load_installer().main(['migrate', '--apply', '--stamp', STAMP, '--rehearse', value], env=built.env,
                                 **installer_kwargs(checkout)) == 1
    assert '--rehearse needs a folder' in capsys.readouterr().out and _tree(tmp_path) == before


def test_moved_from_without_apply_refused(tmp_path, seams, capsys):
    built, checkout = _home(tmp_path)
    seams.sessions.forbidden = True
    before = _tree(tmp_path)
    assert load_installer().main(['migrate', '--moved-from', 'C:/Dev/OldName'], env=built.env,
                                 **installer_kwargs(checkout)) == 1
    assert '--apply' in capsys.readouterr().out and _tree(tmp_path) == before
