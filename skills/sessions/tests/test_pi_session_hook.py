"""Pi sessions plan T7 (spec D5, D6): the shared hook core's database read and the write fence a bound Pi session's
`write` and `edit` pass through; the core loaded under `python -I` by guard_pi.py and pi_session_hook.py. Part A:
the core. Temp roots only: every tree, Claude config, Pi agent and {pi_state} folder lies below tmp_path."""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

import outside_hook_core as core
import sessions
import sessions_ag
import sessions_base
import sessions_go
import sessions_outside
import sessions_outside_rows
import sessions_store
from helpers import NOW, SID_A, store
from outside_cases import AG_CASE, harness  # noqa: F401 -- the fixture
from test_ag_verbs import CHAT_A, DAY, GRANTED, ROLE, STAMP, ag_grant, ag_job, board, joined, opened  # noqa: F401

SKILL = Path(__file__).resolve().parents[1] / 'skill'
CORE_FILE = SKILL / 'outside_hook_core.py'
GUARD_FILE = SKILL / 'pi' / 'guard_pi.py'
HOOK_FILE = SKILL / 'pi' / 'pi_session_hook.py'
AG_HOOK_FILE = Path(__file__).resolve().parents[3] / 'harness' / 'antigravity' / 'ag_hook.py'
BACKSLASH = chr(92)  # built, never typed: the write layer can halve typed backslashes
VERBATIM = BACKSLASH * 2 + '?' + BACKSLASH
WINDOWS = os.name == 'nt'
FLAGS = sessions_base.NO_WINDOW if WINDOWS else 0
ROW = core.row_id('fence-session', core.PI_PREFIX)
windows_only = pytest.mark.skipif(not WINDOWS, reason='Windows path form')


def load_ag_hook():
    spec = importlib.util.spec_from_file_location('ag_hook_for_core_db', AG_HOOK_FILE)
    hook = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hook)
    return hook


def session_id(folder: Path, row: str) -> int:
    with sessions._reading(folder) as conn:
        return conn.execute('SELECT id FROM sessions WHERE conversation_id = ?', (row,)).fetchone()[0]


# -- the database read (spec D5: mode=ro, schema equality, one read transaction, short timeout) ----------------------

def test_db_read_only(harness, joined, tmp_path):
    """Both harnesses' bindings read through a read-only snapshot: no write possible, the file untouched, no journal
    left; a writer holding the database -> nothing read, within the timeout; a missing file is never made."""
    db, row, prefix = joined / core.DATABASE, harness.row(CHAT_A), harness.harness.name_prefix
    before = (db.read_bytes(), db.stat().st_mtime_ns)
    bound = core.binding(db, row, prefix)
    assert bound == core.Binding(harness.name(ROLE), session_id(joined, row))
    other = core.AG_HARNESS if prefix == core.PI_HARNESS else core.PI_HARNESS
    assert core.binding(db, row, other) is None  # the other harness's name: not this row's binding
    with core.snapshot(db) as conn:
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("UPDATE sessions SET name = 'x'")
        assert core.pending_in(conn, bound, row, NOW)[0] == (f'briefing:{bound.name}', 'briefing')
    assert (db.read_bytes(), db.stat().st_mtime_ns) == before
    assert [path.name for path in db.parent.iterdir() if path.name.startswith(db.name)] == [db.name]
    writer = sqlite3.connect(db, isolation_level=None)
    try:
        writer.execute('BEGIN EXCLUSIVE')
        started = time.monotonic()
        assert core.binding(db, row, prefix) is None
        assert time.monotonic() - started < 1.0  # the hook's budget
    finally:
        writer.execute('ROLLBACK')
        writer.close()
    assert core.binding(db, row, prefix) == bound
    missing = tmp_path / 'missing.db'
    assert core.binding(missing, row, prefix) is None and not missing.exists()


def test_schema_mismatch_silent(harness, joined, capsys):
    """Another schema version -> no binding, Unreadable from the snapshot, nothing printed."""
    db, row = joined / core.DATABASE, harness.row(CHAT_A)
    conn = sqlite3.connect(db)
    try:
        conn.execute(f'PRAGMA user_version = {core.SCHEMA_EXPECTED + 1}')
        conn.commit()
    finally:
        conn.close()
    capsys.readouterr()
    assert core.binding(db, row, harness.harness.name_prefix) is None
    with pytest.raises(core.Unreadable):
        with core.snapshot(db):
            pass
    assert capsys.readouterr() == ('', '')


@pytest.mark.parametrize('harness', [AG_CASE], ids=['antigravity'], indirect=True)
def test_core_db_parity_with_ag_hook(harness, joined, tmp_path):
    """Ruling R1: ag_hook keeps its own database read until j361; the core's equals it over the same database, state by
    state: unbound, joined, messages and jobs, a grant, a paused day, a closed day, a spent grant, a damaged record."""
    hook = load_ag_hook()
    for name in ('SCHEMA_EXPECTED', 'DB_TIMEOUT_S', 'DATABASE', '_VISIBLE_JOB'):
        assert getattr(core, name) == getattr(hook, name), name
    assert core.SCHEMA_EXPECTED == sessions_store.SCHEMA_VERSION and core.DATABASE == sessions_base.DATABASE
    assert core.SESSION_ID.pattern == hook.SESSION_ID.pattern == sessions_base.SESSION_ID.pattern
    assert core.GRANTED_JOB.pattern == hook.GRANTED_JOB.pattern == sessions_go.GRANTED_JOB.pattern
    assert core.AG_HARNESS == hook.HARNESS == sessions_outside.AG.name_prefix
    assert core.PI_HARNESS == sessions_outside_rows.PI_HARNESS == sessions_outside.PI.name_prefix
    db, row = joined / core.DATABASE, harness.row(CHAT_A)

    def both(now=NOW):
        mine, theirs = core.binding(db, row, core.AG_HARNESS), hook.binding(db, row, core.DB_TIMEOUT_S)
        assert mine is not None and tuple(mine) == tuple(theirs)
        with core.snapshot(db) as conn:
            keys = core.pending_in(conn, mine, row, now)
            assert keys == hook._pending_in(conn, theirs, row, now)
        return keys

    stranger = harness.row('another-chat')
    assert core.binding(db, stranger, core.AG_HARNESS) is None and hook.binding(db, stranger, 0.3) is None
    assert both() == [(f'briefing:{harness.name(ROLE)}', 'briefing')]
    with sessions._writing(joined) as conn:
        message = store.post_outbox(conn, harness.name(ROLE), SID_A, 'guns', 'Use the blue palette.', STAMP)
    first, second = ag_job(harness, joined, 'Map the hull'), ag_job(harness, joined, 'Paint the hull')
    keys = both()
    assert {(f'message:{message}', 'new'), (f'job:{first}', 'new'), (f'job:{second}', 'new')} <= set(keys)
    grants = {row: ag_grant(harness, 1, f'j{second}')}
    opened(tmp_path, grants=grants)
    assert both()[-1] == (f'grant:{GRANTED}:j{second}', 'work')
    opened(tmp_path, grants=grants, day={**DAY, 'pausedUntil': '2026-10-07T00:00:00Z', 'pauseReason': 'usage'})
    assert all(kind != 'work' for _, kind in both())
    assert both(NOW + timedelta(days=2))[-1][1] == 'work'  # the pause lapsed
    opened(tmp_path, grants=grants, day={**DAY, 'closed': '2026-10-06T21:00:00Z'})
    assert all(kind != 'work' for _, kind in both())
    opened(tmp_path, grants=grants)
    session = session_id(joined, row)
    with sessions._writing(joined) as conn:
        position = conn.execute('SELECT COALESCE(MAX(position), 0) + 1 FROM starts WHERE session = ?',
                                (session,)).fetchone()[0]
        conn.execute('INSERT INTO starts (session, position, day, task, at, started_by, grant_stamp) '
                     "VALUES (?, ?, ?, ?, ?, 'grant', ?)", (session, position, DAY['id'], 'Paint the hull', STAMP,
                                                            GRANTED))
    keys = both()
    assert all(kind != 'work' for _, kind in keys) and (f'job:{second}', 'new') not in keys
    with sessions._writing(joined) as conn:
        conn.execute("UPDATE coordinator SET data = '{not json' WHERE only = 1")
    assert all(kind != 'work' for _, kind in both())


# -- the write fence (spec D6, owner decision Q4: write and edit only; bash and powershell not judged) ----------------

@pytest.fixture
def fence(tmp_path):
    """A main tree with the row's tree under .claude/worktrees, protected names in the tree, the row's scratch folder
    under a temp folder, and the three deny roots as their own temp folders."""
    main = tmp_path / 'main'
    tree = main / '.claude' / 'worktrees' / 'pi-builder'
    (tree / 'src').mkdir(parents=True)
    (tree / 'src' / 'a.py').write_text('x = 1\n', encoding='utf-8')
    for folder in ('.claude', '.git', '.pi', '.agents', '.gemini'):
        (tree / folder).mkdir()
    for name in ('CLAUDE.md', 'AGENTS.md'):
        (tree / name).write_text('x\n', encoding='utf-8')
    (main / 'src').mkdir()
    (main / 'src' / 'x.py').write_text('x = 1\n', encoding='utf-8')
    temp = tmp_path / 'temp'
    scratch = temp / core.SCRATCH_FOLDER / ROW
    scratch.mkdir(parents=True)
    home = tmp_path / 'home'
    env = {'HOME': str(home), 'USERPROFILE': str(home), 'CLAUDE_CONFIG_DIR': str(tmp_path / 'config'),
           'PI_CODING_AGENT_DIR': str(tmp_path / 'agent'), 'SINTER_PI_STATE': str(tmp_path / 'pi-state')}
    for name in ('CLAUDE_CONFIG_DIR', 'PI_CODING_AGENT_DIR', 'SINTER_PI_STATE'):
        Path(env[name]).mkdir()
    return SimpleNamespace(main=main, tree=tree, scratch=scratch, temp=temp, env=env, roots=core.write_deny_roots(env))


def judge(fence, raw, cwd=None, roots=None):
    return core.judge_write(raw, str(fence.tree if cwd is None else cwd), str(fence.tree), str(fence.scratch),
                            fence.roots if roots is None else roots, core.PI_PROTECTED)


def denied(answer) -> str:
    allowed, reason = answer
    assert allowed is False and isinstance(reason, str) and reason.startswith(core.WRITE_REFUSED), answer
    return reason


def real(path) -> str:
    return os.path.realpath(path)


def short_name(path: Path) -> str | None:
    """8.3 alias of an existing path; None when the volume makes none (short names disabled)."""
    if not WINDOWS:
        return None
    import ctypes
    buffer = ctypes.create_unicode_buffer(32768)
    size = getattr(ctypes, 'windll').kernel32.GetShortPathNameW(str(path), buffer, len(buffer))
    short = buffer.value if size else ''
    return short if short and short.casefold() != str(path).casefold() else None


def junction(link: Path, target: Path) -> None:
    subprocess.run(['cmd', '/c', 'mklink', '/J', str(link), str(target)], capture_output=True, check=True)


def test_deny_names_are_the_pi_protected_set():
    """The deny set's source: sessions_ag.PROTECTED plus .pi/ and AGENTS.md (the Pi harness's protected set)."""
    assert core.AG_PROTECTED == sessions_ag.PROTECTED == sessions_outside.AG.protected
    assert core.PI_PROTECTED == sessions_ag.PROTECTED + ('.pi/', 'AGENTS.md') == sessions_outside.PI.protected


def test_main_tree_write_blocked(fence):
    up = os.path.join('..', '..', '..')
    for raw in (str(fence.main / 'src' / 'x.py'), str(fence.main / '.claude' / 'x'), str(fence.main / 'new.txt'),
                os.path.join(up, 'src', 'x.py'), os.path.join(up, '.claude', 'x')):
        reason = denied(judge(fence, raw))
        assert 'write in ' in reason and fence.tree.name in reason, reason


def test_own_tree_write_allowed_and_resolved(fence):
    expected = (True, real(fence.tree / 'src' / 'a.py'))
    assert judge(fence, 'src/a.py') == expected
    assert judge(fence, os.path.join('.', 'src', '..', 'src', 'a.py')) == expected
    assert judge(fence, str(fence.tree / 'src' / 'a.py')) == expected
    assert judge(fence, 'a.py', cwd=fence.tree / 'src') == expected  # relative to the session's folder
    assert judge(fence, os.path.join('new', 'deeper', 'f.py')) == (True, real(fence.tree / 'new' / 'deeper' / 'f.py'))
    assert judge(fence, '.github/workflows/x.yml')[0] is True  # a name that only starts like a protected one
    if WINDOWS:
        for raw in ('src/a.py::$DATA', 'src/a.py.', 'src/a.py. . ', VERBATIM + str(fence.tree / 'src' / 'a.py')):
            assert judge(fence, raw) == expected, raw


@pytest.mark.parametrize('raw', ['.claude/settings.json', 'sub/.claude/x', '.CLAUDE/x', 'CLAUDE.md', 'claude.MD',
                                 'docs/CLAUDE.md', '.agents/x', '.git/config', '.git', '.gemini/x', '.pi/extensions/x.ts',
                                 '.PI/x', 'AGENTS.md', 'deep/er/AGENTS.md', 'src/../.claude/x'])
def test_tree_internal_dotclaude_blocked(fence, raw):
    reason = denied(judge(fence, raw))
    assert 'protected' in reason and '.claude/' in reason, reason


def test_claude_config_and_pi_dirs_blocked(fence):
    env = fence.env
    assert fence.roots == (Path(env['CLAUDE_CONFIG_DIR']), Path(env['PI_CODING_AGENT_DIR']),
                           Path(env['SINTER_PI_STATE']))
    wake = core.wake_file(core.row_id('other', core.PI_PREFIX), Path(env['SINTER_PI_STATE']))
    for raw in (os.path.join(env['CLAUDE_CONFIG_DIR'], 'hooks', 'x.py'), str(wake),
                os.path.join(env['PI_CODING_AGENT_DIR'], 'extensions', 'sinter-session', 'index.ts'),
                '~/.claude/hooks/x.py'):
        denied(judge(fence, raw))
    # under an allowed root too: the Pi agent folder in the tree, the Claude config folder in the scratch folder
    inside = {**env, 'PI_CODING_AGENT_DIR': str(fence.tree / 'agent'), 'CLAUDE_CONFIG_DIR': str(fence.scratch / 'cfg')}
    roots = core.write_deny_roots(inside)
    reason = denied(judge(fence, os.path.join('agent', 'extensions', 'x.ts'), roots=roots))
    assert 'which a Pi session on the board never writes' in reason, reason  # the deny-root rule, not another
    denied(judge(fence, str(fence.scratch / 'cfg' / 'settings.json'), roots=roots))
    denied(judge(fence, 'agent', roots=roots))  # the root itself
    assert judge(fence, 'src/a.py', roots=roots)[0] is True  # the rest of the tree stays writable
    assert judge(fence, 'agentx/a.py', roots=roots)[0] is True  # a sibling that only starts like the root
    # the defaults: <home>/.claude and <home>/.pi/agent
    home = Path(env['HOME'])
    plain = {'HOME': str(home), 'USERPROFILE': str(home), 'SINTER_PI_STATE': env['SINTER_PI_STATE']}
    assert core.write_deny_roots(plain) == (home / '.claude', home / '.pi' / 'agent', Path(env['SINTER_PI_STATE']))


def test_junction_to_claude_blocked(fence):
    """A junction (Windows) and a symlink in the tree pointing at the Claude config folder or the main tree: judged
    where they lead. The symlink half skips without the privilege to make one [m15]."""
    config = Path(fence.env['CLAUDE_CONFIG_DIR'])
    (config / 'hooks').mkdir()
    if WINDOWS:
        for name, target in (('link', config), ('main-link', fence.main)):
            junction(fence.tree / name, target)
        try:
            for raw in ('link/hooks/x.py', 'link/new.txt', 'link::$DATA/new.txt', 'link. /hooks/x.py',
                        'main-link/src/x.py'):
                denied(judge(fence, raw))
        finally:
            os.rmdir(fence.tree / 'link')  # removes the junction only
            os.rmdir(fence.tree / 'main-link')
    link = fence.tree / 'symlink'
    try:
        os.symlink(config, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip('no privilege to make a symlink here')
    try:
        denied(judge(fence, 'symlink/hooks/x.py'))
        denied(judge(fence, 'symlink/new.txt'))
    finally:
        os.rmdir(link) if WINDOWS else link.unlink()


PROTECTED_FORMS = ('{}.', '{} ', '{}. . ', '{}::$DATA', '{}:stream', '{}:$I30:$INDEX_ALLOCATION')
PI_REWRITTEN = ['@src/a.py', '@C:' + BACKSLASH + 'x', '~/x', '~' + BACKSLASH + 'x', '~', 'file:///C:/x',
                'FILE:///C:/x', 'a' + chr(0xA0) + 'b.txt', 'a' + chr(0x3000) + 'b.txt', 'a' + chr(7) + 'b',
                'a' + chr(0x200B) + 'b']
DEVICE_NAMES = ['NUL', 'con.txt', 'src/COM1', 'lpt9.log', 'CONOUT$', 'COM' + chr(0xB9)]


@pytest.mark.parametrize('name', ['.claude', 'CLAUDE.md', '.git', '.pi', 'AGENTS.md'])
def test_windows_forms_denied(fence, name):
    """test_pi_guard.py's alias forms, for the protected names: trailing dots and spaces, streams (cut on every platform:
    fail closed), the verbatim prefix, 8.3 names, device names, and the raw forms Pi rewrites."""
    tail = '/x' if name.startswith('.') else ''
    for form in PROTECTED_FORMS:
        denied(judge(fence, form.format(name) + tail))
    stem = name.lstrip('.').split('.')[0].upper()[:6] + '~1'
    denied(judge(fence, stem + '/x'))
    for raw in PI_REWRITTEN:
        denied(judge(fence, raw))
    if not WINDOWS:
        return
    denied(judge(fence, VERBATIM + str(fence.tree / name) + (BACKSLASH + 'x' if tail else '')))
    denied(judge(fence, VERBATIM + str(fence.main / 'src' / 'x.py')))
    denied(judge(fence, '/c/x'))  # Pi reads it as C:/x
    for raw in DEVICE_NAMES:
        denied(judge(fence, raw))
    short = short_name(fence.tree / name)
    if short is not None:
        denied(judge(fence, os.path.basename(short) + tail))


def share_form(fence, form: str) -> str:
    """Another drive or share, built from the tree's own path; network forms name localhost or a made-up host."""
    drive, rest = os.path.splitdrive(str(fence.tree))
    other = 'Q:' if drive.upper() != 'Q:' else 'R:'
    admin = 'localhost' + BACKSLASH + drive[0] + '$' + rest + BACKSLASH + 'src' + BACKSLASH + 'a.py'
    return {'unc host': BACKSLASH * 2 + 'host' + BACKSLASH + 'share' + BACKSLASH + 'x',
            'unc admin share': BACKSLASH * 2 + admin,
            'verbatim unc': VERBATIM + 'UNC' + BACKSLASH + admin,
            'device': BACKSLASH * 2 + '.' + BACKSLASH + str(fence.tree / 'src' / 'a.py'),
            'forward device': '//./' + str(fence.tree / 'src' / 'a.py').replace(BACKSLASH, '/'),
            'other drive relative': other + 'x.py',
            'other drive absolute': other + BACKSLASH + 'x.py'}[form]


def no_network_realpath(monkeypatch) -> list[str]:
    """realpath refuses (and records) any UNC or device path: resolving one would open a connection to the named host
    with the user's credentials. The judge must refuse these before resolving."""
    original, touched = os.path.realpath, list[str]()

    def guarded(path, *args, **kwargs):
        text = os.fspath(path)
        if text[:2] in (BACKSLASH * 2, '//'):
            touched.append(text)
            raise AssertionError(f'realpath reached {text}')
        return original(path, *args, **kwargs)

    monkeypatch.setattr(os.path, 'realpath', guarded)
    return touched


@windows_only
@pytest.mark.parametrize('form', ['unc host', 'unc admin share', 'verbatim unc', 'device', 'forward device',
                                  'other drive relative', 'other drive absolute'])
def test_other_drive_or_share_denied_before_resolving(fence, monkeypatch, form):
    """Windows (review I1): a path on another drive or share is refused with its reason before realpath touches it."""
    touched = no_network_realpath(monkeypatch)
    raw = share_form(fence, form)
    reason = denied(judge(fence, raw))
    assert f'{raw} is on another drive or share: write in {real(fence.tree)}' in reason, reason
    assert touched == []


@windows_only
def test_drive_name_inside_path_denied_and_own_drive_relative_allowed(fence, monkeypatch):
    """`src/c:x`: a one-letter name before ':' reads as a drive, refused by name; `C:src/a.py` on the tree's own drive
    joins the session folder and stays writable."""
    touched = no_network_realpath(monkeypatch)
    for raw in ('src/c:x', 'src/Q:x', 'src' + BACKSLASH + 'c:'):
        reason = denied(judge(fence, raw))
        assert 'reads as a drive on Windows' in reason, (raw, reason)
    drive = os.path.splitdrive(str(fence.tree))[0]
    for given in (drive.upper(), drive.lower()):
        assert judge(fence, given + 'src' + BACKSLASH + 'a.py') == (True, real(fence.tree / 'src' / 'a.py')), given
    assert touched == []


@windows_only
def test_tree_on_a_subst_drive_stays_writable(fence, monkeypatch):
    """Review M1: a tree given on a subst (or mapped) drive settles to its target on another drive or a share. The
    given drive stays writable; what is written is still judged against the settled tree."""
    drive = os.path.splitdrive(str(fence.tree))[0]
    given = ('X:' if drive.upper() != 'X:' else 'Y:') + BACKSLASH + 'proj'
    original_realpath, original_isdir = os.path.realpath, os.path.isdir

    def through_subst(path):
        text = os.fspath(path)
        return str(fence.tree) + text[len(given):] if text[:len(given)].upper() == given.upper() else text

    monkeypatch.setattr(os.path, 'realpath', lambda path, *args, **kwargs: original_realpath(through_subst(path)))
    monkeypatch.setattr(os.path, 'isdir', lambda path: original_isdir(through_subst(path)))

    def judge_given(raw):
        return core.judge_write(raw, given, given, str(fence.scratch), fence.roots, core.PI_PROTECTED)

    assert judge_given('src/a.py') == (True, real(fence.tree / 'src' / 'a.py'))
    assert judge_given(given + BACKSLASH + 'new.txt') == (True, real(fence.tree / 'new.txt'))
    assert judge_given(str(fence.scratch / 'notes.txt')) == (True, real(fence.scratch / 'notes.txt'))
    assert 'protected path' in denied(judge_given('.claude/x'))
    assert 'outside your tree' in denied(judge_given(str(fence.main / 'src' / 'x.py')))
    other = 'Q:' if drive.upper() != 'Q:' else 'R:'
    assert 'on another drive or share' in denied(judge_given(other + 'x.py'))


def test_deny_root_case_folded_on_macos(fence):
    """Review M2: macOS volumes fold case by default, so a deny root inside the tree is matched case-blind there (Pi's
    agent folder at <tree>/agent: `AGENT/x` lands in it). Linux keeps exact case (`AGENT` is another folder)."""
    roots = core.write_deny_roots({**fence.env, 'PI_CODING_AGENT_DIR': str(fence.tree / 'agent')})

    def judge_on(platform, raw):
        return core.judge_write(raw, str(fence.tree), str(fence.tree), str(fence.scratch), roots, core.PI_PROTECTED,
                                platform=platform)

    for raw in ('AGENT/extensions/x.ts', 'Agent/x.ts', 'agent/x.ts'):
        assert 'which a Pi session on the board never writes' in denied(judge_on('darwin', raw)), raw
    assert judge_on('darwin', 'src/a.py')[0] is True
    assert judge_on('linux', 'AGENT/extensions/x.ts')[0] is True
    assert 'which a Pi session on the board never writes' in denied(judge_on('linux', 'agent/x.ts'))


def test_other_temp_blocked_own_temp_allowed(fence):
    assert judge(fence, str(fence.scratch / 'notes.txt')) == (True, real(fence.scratch / 'notes.txt'))
    assert judge(fence, str(fence.scratch / 'a' / 'b.txt')) == (True, real(fence.scratch / 'a' / 'b.txt'))
    denied(judge(fence, str(fence.temp / 'claude' / 'x.txt')))  # another folder in the same temp folder
    denied(judge(fence, str(fence.temp / core.SCRATCH_FOLDER / core.row_id('other', core.PI_PREFIX) / 'x.txt')))
    denied(judge(fence, str(fence.scratch)))  # the folder itself
    denied(judge(fence, str(fence.scratch) + 'x/y.txt'))  # a sibling that only starts like it


def test_unresolvable_denied(fence, monkeypatch):
    """Doubt -> denied for Pi (AG keeps allowing): no text, empty, a NUL, a relative or missing tree or folder, a path
    that never settles, realpath failing."""
    for raw in (None, 5, '', 'a' + chr(0) + 'b'):
        denied(judge(fence, raw))
    denied(core.judge_write('x.py', 'relative', 'relative', str(fence.scratch), fence.roots, core.PI_PROTECTED))
    gone = fence.tree / 'gone'
    denied(core.judge_write('x.py', str(gone), str(gone), str(fence.scratch), fence.roots, core.PI_PROTECTED))
    denied(judge(fence, 'x.py', cwd='relative'))
    calls = iter(range(10 ** 6))
    with monkeypatch.context() as patch:
        patch.setattr(os.path, 'realpath', lambda path, *args, **kwargs: f'{path}{next(calls)}')
        reason = denied(judge(fence, 'src/a.py'))
    assert 'settle' in reason

    def broken(path, *args, **kwargs):
        raise OSError('the device is not ready')

    with monkeypatch.context() as patch:
        patch.setattr(os.path, 'realpath', broken)
        reason = denied(judge(fence, 'src/a.py'))
    assert 'the device is not ready' in reason


# -- the core under `python -I` (N1): each script puts its own folder and the one above on sys.path ---------------

PROBE = ('import runpy, sys; runpy.run_path(sys.argv[1]); '
         "print(sys.modules['outside_hook_core'].__file__)")


def probe(script: Path, cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, '-I', '-c', PROBE, str(script)], capture_output=True, text=True,
                          cwd=cwd, timeout=60, creationflags=FLAGS)


def test_guard_pi_imports_core_under_isolated_mode(tmp_path):
    """The repo's and a Claude install's layout (<skills>/sessions/pi/guard_pi.py, the core one folder above), run
    from an unrelated folder: the guard judges, and the core it loaded is the one beside its own folder."""
    elsewhere = tmp_path / 'elsewhere'
    elsewhere.mkdir()
    install = tmp_path / 'install' / 'sessions'
    (install / 'pi').mkdir(parents=True)
    shutil.copy2(GUARD_FILE, install / 'pi' / GUARD_FILE.name)
    shutil.copy2(CORE_FILE, install / CORE_FILE.name)
    clone = tmp_path / 'clone'
    (clone / 'src').mkdir(parents=True)
    (clone / 'src' / 'a.py').write_text('x = 1\n', encoding='utf-8')
    (clone / 'brief.md').write_text('brief\n', encoding='utf-8')
    call = json.dumps({'toolName': 'read', 'input': {'path': 'src/a.py'}}).encode('utf-8')
    for guard, core_file in ((GUARD_FILE, CORE_FILE), (install / 'pi' / GUARD_FILE.name, install / CORE_FILE.name)):
        done = subprocess.run([sys.executable, '-I', str(guard), '--clone', str(clone), '--brief',
                               str(clone / 'brief.md')], input=call, capture_output=True, cwd=elsewhere, timeout=60,
                              creationflags=FLAGS)
        assert done.returncode == 0, done.stderr
        assert json.loads(done.stdout) == {'block': False, 'path': real(clone / 'src' / 'a.py')}
        found = probe(guard, elsewhere)
        assert found.returncode == 0, found.stderr
        assert Path(found.stdout.strip()) == core_file


def test_pi_hook_imports_core_under_isolated_mode(tmp_path):
    """The repo's layout (the core one folder above pi/) and Pi's install (<agent>/extensions/sinter-session/: the hook
    and the core side by side), run from an unrelated folder: the core it loaded is its own."""
    elsewhere = tmp_path / 'elsewhere'
    elsewhere.mkdir()
    extension = tmp_path / 'agent' / 'extensions' / 'sinter-session'
    extension.mkdir(parents=True)
    shutil.copy2(HOOK_FILE, extension / HOOK_FILE.name)
    shutil.copy2(CORE_FILE, extension / CORE_FILE.name)
    for hook, core_file in ((HOOK_FILE, CORE_FILE), (extension / HOOK_FILE.name, extension / CORE_FILE.name)):
        found = probe(hook, elsewhere)
        assert found.returncode == 0, found.stderr
        assert Path(found.stdout.strip()) == core_file
