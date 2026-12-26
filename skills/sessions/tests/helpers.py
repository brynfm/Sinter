"""Constants and helpers the test files share. Each block arrived with the task that first needed it.

The fake Claude config folder is tmp_path itself (session records and transcripts, shaped like Claude Code
2.1.291's, measured 2026-10-06); projects live under tmp_path/work.
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'skill'))

import sessions  # noqa: E402
import sessions_base  # noqa: E402
import sessions_coordination  # noqa: E402
import sessions_store as store  # noqa: E402
from sessions import State  # noqa: E402


def patch_all(monkeypatch, name, value, raising=True):
    """Set `name` in every sessions part that holds it: a name one part imports from another is the importer's own
    binding (j207 split), so patching where it is defined alone misses its callers. raising=False: every part
    (a builtin, such as open)."""
    parts = [part for part in (sessions, *sessions._PARTS) if name in vars(part)]
    if not parts and raising:
        raise AttributeError(f'no sessions part holds {name}')
    for part in parts or (sessions, *sessions._PARTS):
        monkeypatch.setattr(part, name, value, raising=raising)

HOST = socket.gethostname()
SID_A = 'fe81d7a0-f69f-4560-9c4a-c374ba821894'
SID_B = '73239255-5541-4fe5-a139-c1bcc509206e'
SID_C = '2a9d8f32-98b6-4e76-ba4f-4ad78c78bccc'
SID_D = '5061669f-b8b8-4b80-be10-20554cbb8a6c'
START = 134357832219800188
NOW = datetime(2026, 10, 6, 20, 0, tzinfo=timezone.utc)
WINDOWS = pytest.mark.skipif(sys.platform != 'win32', reason='Windows process checks')
LINUX = pytest.mark.skipif(not sys.platform.startswith('linux'), reason='Linux process checks')
NOT_ROOT = pytest.mark.skipif(getattr(os, 'geteuid', lambda: 1)() == 0, reason='root ignores permissions')
FOLDER_MODES = pytest.mark.skipif(sys.platform == 'win32' or getattr(os, 'geteuid', lambda: 1)() == 0,
                                  reason='a folder made read-only by its mode: POSIX, not as root')


def _can_symlink():
    folder = tempfile.mkdtemp()
    try:
        os.symlink('missing', os.path.join(folder, 'link'))
        return True
    except (OSError, NotImplementedError):
        return False
    finally:
        shutil.rmtree(folder, ignore_errors=True)


SYMLINKS = pytest.mark.skipif(not _can_symlink(), reason='symbolic links not allowed here (Windows: Developer Mode)')


def project(root, name='Acme', set_up=True):
    """A project folder, <root>/work/<name>, set up for /sessions unless told otherwise."""
    folder = root / 'work' / name
    folder.mkdir(parents=True, exist_ok=True)
    agreement = folder / '.claude' / 'rules' / 'sessions.md'
    if set_up and not agreement.exists():
        agreement.parent.mkdir(parents=True, exist_ok=True)
        agreement.write_text('<!-- /sessions agreement for: Robin -->\n# Working with the other sessions\n',
                             encoding='utf-8')
    return folder


# -- session records ------------------------------------------------------------------------------

STAMP = sessions.machine_stamp(sys.platform, HOST)


def write_record(root, number, sid, **fields):
    """A session record as Claude Code writes it, as <root>/sessions/<number>.json, for process <number>.

    A field passed as None is left out; `pid=` overrides the process id written inside the file.
    """
    data = {'pid': number, 'sessionId': sid, 'cwd': str(project(root)), 'startedAt': 1791309622527,
            'procStart': str(START + number), 'version': '2.1.291', 'kind': 'interactive',
            'entrypoint': 'claude-vscode', 'pidDomain': STAMP, 'name': f'acme-{number % 256:02x}',
            'nameSource': 'derived', 'status': 'idle', 'statusUpdatedAt': 1791403162979}
    data.update(fields)
    path = root / 'sessions' / f'{number}.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({k: v for k, v in data.items() if v is not None}), encoding='utf-8')
    return path


# -- transcripts ----------------------------------------------------------------------------------

def jsonl(*entries):
    """Transcript lines exactly as Claude Code writes them: compact JSON, LF endings, UTF-8."""
    return ''.join(json.dumps(e, separators=(',', ':'), ensure_ascii=False) + '\n' for e in entries).encode('utf-8')


def title(sid, text):
    return {'type': 'custom-title', 'customTitle': text, 'sessionId': sid}


def message(text, sid=SID_A):
    return {'type': 'assistant', 'sessionId': sid,
            'message': {'role': 'assistant', 'content': [{'type': 'text', 'text': text}]}}


def model_request(at, context=120_000, sid=SID_A, **row):
    """The assistant row of one model request, as Claude Code writes it: when it ended, and the prompt it carried
    (input + cache read + cache write tokens, `context` in all)."""
    fresh, written = min(3, context), min(500, max(0, context - 3))
    usage = {'input_tokens': fresh, 'cache_creation_input_tokens': written,
             'cache_read_input_tokens': context - fresh - written, 'output_tokens': 120}
    return {'type': 'assistant', 'sessionId': sid, 'timestamp': at.strftime('%Y-%m-%dT%H:%M:%S.000Z'),
            'message': {'role': 'assistant', 'model': 'claude-opus-5-5', 'usage': usage,
                        'content': [{'type': 'text', 'text': 'ok'}]}, **row}


def write_transcript(root, sid, body, folder='C--Dev-Acme'):
    path = root / 'projects' / folder / f'{sid}.jsonl'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    return path


# -- session files ----------------------------------------------------------------------------------

class Stored:
    """A session's record in the project's database, standing where its file stood: `exists()` asks the database."""

    def __init__(self, folder, sid):
        self.folder, self.sid = folder, sid
        self.name, self.stem = f'{sid}.json', sid

    def exists(self):
        return self.sid in sessions.load_session_files(self.folder)

    def __fspath__(self):
        return str(self.folder / '.claude' / 'session-roles' / self.name)


def _record(root, sid, note, folder, fields):
    folder = folder or project(root)
    data = {'sessionId': sid, 'note': note, 'name': None, 'pid': None, 'procStart': None, 'cwd': str(folder),
            'updatedAt': '2026-09-01T00:00:00Z', 'backlog': [], 'waiting': None}
    data.update(fields)
    return folder, data


def put_file(root, sid, note, folder=None, **fields):
    """A session's record in its project's database, as the script writes it: last written over 14 days before NOW,
    so its session counts as recent only through its transcript, unless a test says otherwise. Read through the
    script's own parser first, as an import would."""
    folder, data = _record(root, sid, note, folder, fields)
    parsed = sessions._session_file(data, folder / '.claude' / 'session-roles' / f'{sid}.json')
    assert parsed is not None, f'put_file: not a session record: {data}'
    sessions.write_session_file(folder, {**sessions._payload(parsed, sid), 'formerIds': list(parsed.former_ids)})
    lines = list(parsed.status.next) if parsed.status is not None else []
    if lines:  # stage 4: next lines live as jobs; a record written with some lists them, as an import does
        with sessions._writing(folder) as conn:
            store.import_next(conn, store.key_of(conn, sid), lines, parsed.status.at, parsed.status.at)
    return Stored(folder, sid)


def link_folder(link, target):
    """A folder link at `link`: a junction on Windows, which needs no right a test machine may lack."""
    if os.name == 'nt':
        subprocess.run(['cmd', '/c', 'mklink', '/J', str(link), str(target)], check=True, capture_output=True)
    else:
        link.symlink_to(target, target_is_directory=True)


def read_file(root, sid=SID_A, folder=None):
    """A session's record as its payload, from the project's database; FileNotFoundError when it has none."""
    folder = folder or project(root)
    path = folder / '.claude' / 'session-roles' / store.DB_NAME
    if not path.is_file():
        raise FileNotFoundError(path)
    conn = store.connect(path, read_only=True)
    try:
        found = {data['sessionId']: data for data in store.read_sessions(conn)}
    finally:
        conn.close()
    if sid not in found:
        raise FileNotFoundError(f'{sid} in {path}')
    return found[sid]


def no_record(root, sid=SID_A, folder=None):
    """The session has no record in the project (a command that must write nothing wrote none)."""
    return sid not in sessions.load_session_files(folder or project(root))


def request(from_id, from_name, job='Fit the gun', text='The whole message.', received='2026-10-06T19:00:00Z'):
    return {'from': from_name, 'fromId': from_id, 'job': job, 'text': text, 'received': received}


def wait_on(on_id, on_name, job='Fit the gun', then='Test it', since='2026-10-06T19:00:00Z'):
    return {'on': on_name, 'onId': on_id, 'job': job, 'then': then, 'since': since}


# -- the listing ----------------------------------------------------------------------------------

def directory(root, pid=None, states=None, everything=False):
    env = {'CLAUDE_PID': str(pid)} if pid else {}
    states = states or {}
    return sessions.build_directory(root, env, NOW, state_of=lambda p, start: states.get(p, State.RUNNING),
                                    everything=everything)


def listing(root, pid=None, states=None, everything=False):
    return sessions.format_directory(directory(root, pid, states, everything))


def crew(root, statuses=('idle', 'idle', 'idle')):
    """Three running sessions in one project: guns (process 100), ships (101) and terrain (102)."""
    for (pid, sid, name), status in zip(((100, SID_A, 'guns'), (101, SID_B, 'ships'), (102, SID_C, 'terrain')),
                                        statuses):
        write_record(root, pid, sid, status=status)
        write_transcript(root, sid, jsonl(title(sid, name)))


# -- registering ----------------------------------------------------------------------------------

def register_env(root, sid=SID_A, pid=None):
    env = {'CLAUDE_CONFIG_DIR': str(root), 'CLAUDE_CODE_SESSION_ID': sid}
    if pid is not None:
        env['CLAUDE_PID'] = str(pid)
    return env


def live_record(root, sid=SID_A, **fields):
    """A record for this test process, so the real liveness check finds it running."""
    created = sessions.process_creation_time(os.getpid())
    return write_record(root, os.getpid(), sid, procStart=str(created) if created else None, **fields)


# -- setting a project up -------------------------------------------------------------------------

def git(folder, *args):
    return subprocess.run(['git', '-C', str(folder), *args], capture_output=True, text=True)


def fresh_repo(root, monkeypatch, name='Analysis'):
    """A new git repository with nothing set up, made the current directory."""
    folder = project(root, name, set_up=False)
    git(folder, 'init', '-q')
    monkeypatch.chdir(folder)
    return folder


def git_project(root, monkeypatch, name='Acme', init=True):
    """A set-up project that is a git repo (`mode autonomous` needs one, j68 T3), made the current directory. No
    machine or user git config reaches it: a global core.hooksPath would steer where the pre-push hook lands.
    init=False: no repository yet, the caller copies a prepared one in."""
    empty = root / 'gitconfig'
    empty.write_text('', encoding='utf-8')
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', str(empty))
    monkeypatch.setenv('GIT_CONFIG_NOSYSTEM', '1')
    folder = project(root, name)
    if init:
        git(folder, 'init', '-q')
    monkeypatch.chdir(folder)
    return folder


def setup(root, user=None, part=None, refresh=False, dry_run=False, env=None, coordinator=None, style=None,
          own_board=False):
    """run_setup; a first setup (a user given) without the coordinator section unless `coordinator` says (j387: the
    command's default is with it). An agreement already here: as given, so the call meets today's refusals."""
    here = Path.cwd()
    if coordinator is None and user and not refresh and (own_board or not any(  # own_board: a first setup too
            (folder / '.claude' / 'rules' / 'sessions.md').is_file() for folder in (here, *here.parents))):
        coordinator = 'remove'
    return sessions.run_setup(root, env or {'CLAUDE_CONFIG_DIR': str(root)}, user, str(part) if part else None,
                              refresh, dry_run, coordinator, style=style, own_board=own_board)


def use_home(monkeypatch, home):
    """Make `home` the user's home folder, as Path.home() reads it on Windows and on Linux."""
    for name in ('HOME', 'USERPROFILE'):
        monkeypatch.setenv(name, str(home))


def refuse_replace(monkeypatch):
    """Every file write fails, as when another process holds the file for good."""
    def refuse(source, target):
        raise PermissionError(5, 'Access is denied')

    monkeypatch.setattr(sessions.os, 'replace', refuse)
    monkeypatch.setattr(sessions.time, 'sleep', lambda seconds: None)


def coordinated(root, folder=None):
    """The project's agreement with the coordinator section, as setup --coordinator writes it."""
    agreement = (folder or project(root)) / '.claude' / 'rules' / 'sessions.md'
    agreement.parent.mkdir(parents=True, exist_ok=True)
    agreement.write_text(sessions.render_agreement(sessions._template(), 'Robin', 'sessions.py', '',
                                                   sessions.render_coordinator_part('Robin', 'sessions.py')),
                         encoding='utf-8')


def with_spaces(root, *spaces, folder=None):
    """The project's agreement as it stands, with this `## Spaces` part (none: the section goes)."""
    path = (folder or project(root)) / '.claude' / 'rules' / 'sessions.md'
    path.write_text(sessions._assemble(path.read_text(encoding='utf-8'), sessions.render_spaces(spaces)),
                    encoding='utf-8')
    return path


def coordinator_file(root, holder, pid, proc_start, folder=None, **fields):
    """The project's coordinator record, as register --coordinator writes it."""
    folder = folder or project(root)
    data = {'holder': holder, 'holderPid': pid,
            'holderProcStart': str(proc_start) if proc_start is not None else None, 'since': '2026-10-08T21:00:00Z'}
    data.update(fields)
    sessions.write_coordinator(folder, data, '2026-10-08T21:00:00Z')
    return folder / '.claude' / 'session-roles' / store.DB_NAME


def triaged(*session_ids, at=NOW):
    """coordinator_file's `triage` field: a fresh stamp (`triage done` at `at`) for each session, all four by default.
    For fixtures whose test is not about triage: no stamp = due (j478 T), and go, grant, jobs, backlog and the board
    then put triage first."""
    stamp = {'date': at.astimezone().date().isoformat(), 'at': sessions._stamp(at), 'count': 0}
    return {session_id: dict(stamp) for session_id in session_ids or (SID_A, SID_B, SID_C, SID_D)}


def stamp_triage(root, *session_ids, at=NOW, folder=None):
    """triaged() written into the coordinator's record as it stands (the rest kept), as `triage done` writes it."""
    with sessions._writing(folder or project(root)) as conn:
        for session_id, stamp in triaged(*session_ids, at=at).items():
            assert store.set_triage_stamp(conn, session_id, stamp['count'], stamp['date'], stamp['at'])


def read_coordinator(root, folder=None):
    coordinator = sessions.load_coordinator(folder or project(root))
    return coordinator.data if coordinator is not None else None


def drop_coordinator(root, folder=None):
    """No session holds the coordinator role any more (the record gone, as deleting _coordinator.json did)."""
    with sessions._writing(folder or project(root)) as conn:
        store.delete_coordinator(conn, '2026-10-08T21:00:00Z')


OUTSIDE_NAME = 'antigravity:builder'  # the outside harness `crewed` lets file work (j58)


@pytest.fixture
def crewed(tmp_path, monkeypatch):
    """guns (100), ships (101) and terrain (102) running in Acme; terrain is the coordinator; OUTSIDE_NAME may file
    work. The working folder is the project, as an outside harness runs there."""
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    monkeypatch.chdir(project(tmp_path))
    with sessions._writing(project(tmp_path)) as conn:
        store.add_external(conn, OUTSIDE_NAME, NOW.strftime('%Y-%m-%dT%H:%M:%SZ'))
    return tmp_path


CODEX_SEAT, CODEX_SEAT_CHAT = 'codex-5e6f7a8b', 'codex-0a1b2c3d'  # the coordinating member's id; its chat's own


def seat_codex(folder, label='Planner', chat_state='member', at='2026-10-06T19:00:00Z', thread_hash='d' * 64,
               seated=True):
    """The coordinator's seat held by an admitted Codex chat, as a join and a takeover stored it: the record keeps
    its day, grants and parks, and names no holder. `chat_state`: the chat's since then (`left`, `revoked`).
    `seated` False: joined to the role alone, the seat as it was."""
    import sessions_msg_store as msg_store
    import sessions_role_store as roles
    with sessions._writing(folder) as conn:
        msg_store.insert_pending(conn, msg_store.ChatMember(
            CODEX_SEAT_CHAT, 'codex', label, thread_hash, 'pending', 'c' * 64, at, at, None, None, None, None))
        msg_store.set_state(conn, CODEX_SEAT_CHAT, 'member', at, '1')
        if chat_state != 'member':
            msg_store.set_state(conn, CODEX_SEAT_CHAT, chat_state, at, '1')
        roles.add_member(conn, roles.Member('coordinator', CODEX_SEAT, None, 'codex', None, None, label, at, 'owner', None,
                                            CODEX_SEAT_CHAT))
        if seated:
            move_seat(conn, CODEX_SEAT, at=at)


def old_token_hash(token):
    """What an older version stored of a Codex holder's token: it opens nothing now."""
    import hashlib
    return hashlib.sha256(token.encode('utf-8')).hexdigest()


def move_seat(conn, holder, reserved_for=None, at='2026-10-06T19:00:00Z', token=None):
    """The coordinator's binding moved in any state, and the record's holder fields after it, as every seat verb does.
    `token`: the holder's fence token, as a takeover to a Codex chat stores it."""
    import sessions_role_store as roles
    held = roles.binding(conn, 'coordinator')
    roles.move_seat(conn, 'coordinator', held.revision if held else None, holder=holder, reserved_for=reserved_for,
                    fence_hash=old_token_hash(token) if token else None, claim_tip=None, since=at)
    store.write_coordinator(conn, store.read_coordinator(conn) or {}, at)


def answer(root, sid=SID_A, number=1):
    """The user's words for an ask, as the coordinator (terrain) records them by relay."""
    with sessions._writing(project(root)) as conn:
        store.put_answer(conn, sid, number, 'B.', '2026-10-06T19:55:00Z', SID_C)


def refuse_database(monkeypatch):
    """Every database write fails busy, as when another process holds the write lock past its wait."""
    def refuse(conn):
        raise store.StoreBusy(conn.path, 'database is locked')

    monkeypatch.setattr(store, 'begin_write', refuse)


# -- the backlog and waits ------------------------------------------------------------------------

def me(root, sid=SID_A, pid=100):
    return {'CLAUDE_CONFIG_DIR': str(root), 'CLAUDE_CODE_SESSION_ID': sid, 'CLAUDE_PID': str(pid)}


def alive(pid, start):
    return State.RUNNING


def message_file(root, text):
    path = root / 'scratch' / 'message.md'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')
    return path


def add(root, sender, job='Fit the gun', text='The whole message.', env=None):
    return sessions.run_backlog(root, env or me(root), NOW, 'add', sender=sender, job=job,
                                text_file=str(message_file(root, text)), state_of=alive,
                                work=sessions.JOB_HANDLE.fullmatch(job.strip()) is None)  # a jN part takes no label


# -- the command line -----------------------------------------------------------------------------

def seen_all(root, at=NOW):
    """j209: every test session seen at `at` (the board folder's seen.json), so a text board shows plain `idle`, never
    `finished, not seen`."""
    path = project(root) / sessions.FILES_DIR / 'dashboard' / sessions.SEEN_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(dict.fromkeys((SID_A, SID_B, SID_C, SID_D), at.strftime('%Y-%m-%dT%H:%M:%S.000Z'))),
                    encoding='utf-8')


def cli(root, *argv, **env):
    return sessions.main(list(argv), {'CLAUDE_CONFIG_DIR': str(root), **env}, NOW)


def event_file(root, data, name='1791316810000-a1b2.json'):
    """An event file as the coordinator mod writes it, in the project's events folder."""
    folder = project(root) / '.claude' / 'session-roles' / 'events'
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text(json.dumps(data), encoding='utf-8')
    return path


def jobs_of(root):
    """Every job row of the project, by id."""
    with sessions._reading(project(root)) as conn:
        return [dict(row) for row in conn.execute('SELECT * FROM jobs ORDER BY id')] if conn is not None else []


# -- decisions (j194 D4) --------------------------------------------------------------------------------------

DECISION_HEADER = ('Decisions on this (work that redoes or contradicts one -> ask the user first; '
                   'knowledge.py show <path>):')
DECISION_COUNT = 'Decisions on this: 1 (knowledge.py find --decisions shows them).'


def decision_note(folder, name='2026-11-20-logo-fox', title='Logo uses the blue fox', tags=('logo', 'branding')):
    """docs/knowledge/decisions/<name>.md under `folder`: a current owner decision, as knowledge.py decide writes one;
    its hit line's path."""
    path = folder / 'docs' / 'knowledge' / 'decisions' / f'{name}.md'
    path.parent.mkdir(parents=True, exist_ok=True)
    head = ['---', f'description: {json.dumps(title, ensure_ascii=False)}', 'kind: "decision"', 'decided: "2026-11-20"',
            'decided_by: "owner"', 'status: "current"', 'tags: [' + ', '.join(json.dumps(tag, ensure_ascii=False) for tag in tags) + ']',
            '---']
    path.write_text('\n'.join(head) + f'\n# {title}\n## Decision\nx\n## Why\ny\n', encoding='utf-8')
    return f'docs/knowledge/decisions/{name}.md'


# -- the Linux Bash sandbox ----------------------------------------------------------------------------

HOST = 'linux:0f1e2d3c:pid:[4026531836]'  # the host's namespace, where Claude Code wrote every record
SANDBOX = 'linux:0f1e2d3c:pid:[4026532494]'  # this command's own namespace, same machine id


def viewed_from(root, monkeypatch, stamp, nested, domains=None):
    """Every record carries the host's namespace (`domains`: pid -> another); this command reads `stamp` as its own,
    and the kernel says `nested`. The chain walk never finds a host pid (False, as the real walk gives inside the
    sandbox's own /proc, and on a host for a pid outside the caller's chain)."""
    for path in (root / 'sessions').glob('*.json'):
        data = json.loads(path.read_text(encoding='utf-8'))
        domain = (domains or {}).get(data['pid'], HOST)
        path.write_text(json.dumps({**data, 'pidDomain': domain}), encoding='utf-8')
    monkeypatch.setattr(sessions_base, 'machine_stamp', lambda platform, hostname: stamp)
    monkeypatch.setattr(sessions_base, 'PID_NAMESPACE_NESTED', lambda: nested)
    monkeypatch.setattr(sessions_coordination, 'CHAIN', lambda pid, caller: False)


def trap(folder, mark):
    """`core.fsmonitor` of `folder` now names a program that makes the file `mark`; a plain look proves that it does."""
    subprocess.run(['git', 'config', 'core.fsmonitor', f"sh -c 'echo x >> {mark.as_posix()}'"], cwd=folder, check=True)
    subprocess.run(['git', 'status'], cwd=folder, capture_output=True, check=True)
    assert mark.exists(), 'the trap itself does not work here'
    mark.unlink()
