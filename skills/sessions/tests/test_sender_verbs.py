"""j325 T16: sender checks in the verbs (R20, R12, R16, R22; I3-I5, N1-N3; Q1, Q5, Q7). Tainted senders are injected
through sessions_sender_check.SENDER (Q5) or raised through the T14 writer; every run in process (seams hold)."""
import argparse
import contextlib
import functools
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

import outside_hook_core as core
import outside_hook_high_water as reader
import sessions
import sessions_ag
import sessions_directory
import sessions_external as external
import sessions_handover
import sessions_high_water as high_water
import sessions_outside as outside
import sessions_outside_verbs as outside_verbs  # go and done read _claim, _writing there
import sessions_pi_billing
import sessions_pi_state as pi_state
import sessions_pi_tree as pi_tree
import sessions_sender_check as check
import sessions_sender_verbs as verbs
import sessions_store as store
import sessions_triage
import sessions_work
from helpers import NOW, SID_A, SID_B, SID_C, alive, cli, message_file, request
from outside_cases import go_env
from outside_hook_privacy import NoTrustedStore
from sessions_pi_caller import NOT_PI, PiContext
from test_pi_session_send import (B_CHAT, BUILDER, M_CHAT, MAPPER, STAMP, board, claude, filed,  # noqa: F401
                                  clear, outside_job, pi, pi_env_of, pi_send, row)

SKILL = Path(__file__).resolve().parent.parent / 'skill'
SECRET = 'payroll of the north office'


class Store:
    trusted, reason = True, None

    def __init__(self, rule='machine', trust='open'):
        self.rule, self.trust = rule, trust

    def rule_for(self, level):
        return self.rule

    def trust_for_fields(self, fields):
        return self.trust


def opens(monkeypatch, store_of):
    """check.process_store replaced (conftest's teardown clears its cache: the fake keeps that method)."""
    store_of.cache_clear = lambda: None
    monkeypatch.setattr(check, 'process_store', store_of)


def use_store(monkeypatch, rule):
    opens(monkeypatch, lambda: Store(rule))


@pytest.fixture
def rig(board, monkeypatch):
    """board's joins ran the gate (SENDER set, one per process): each test starts as a new process."""
    monkeypatch.setattr(check, 'SENDER', None)
    return board


def as_pi(monkeypatch, tmp_path, chat=B_CHAT):
    """The gate's sender for Pi session `chat`, for a delivery called directly (its Claude targets kept alive)."""
    monkeypatch.setattr(check, 'SENDER', verbs.caller_sender(pi_env_of(tmp_path, chat), PiContext('caller', '', chat),
                                                              lambda: set()))


def tainted(monkeypatch, level='restricted', harness='pi'):
    monkeypatch.setattr(check, 'SENDER', check.Sender(harness, 'pi-x', level))


AG_CHAT, PAINTER = '7d1e2f30-4a5b-4c6d-8e9f-a0b1c2d3e4f5', 'antigravity:painter'
SHOWN_TITLE = check.SENDER_TITLE.format(harness='<harness>', level='<level>')


@pytest.fixture
def no_walk(monkeypatch):
    """The real verbs by the command line, their process checks answered `alive` (no process list read)."""
    for module, name in ((external, 'run_send'), (sessions_handover, 'run_backlog'), (outside, 'run_send')):
        monkeypatch.setattr(module, name, functools.partial(getattr(module, name), state_of=alive))


def main_as(monkeypatch, argv, env):
    """sessions.main as a new process: no gate ran yet (SENDER unset)."""
    monkeypatch.setattr(check, 'SENDER', None)
    return sessions.main(list(argv), env, NOW)


def outside_send(monkeypatch, tmp_path, to):
    """`send --external pi:builder` from an outside harness's shell: no Claude session in its env."""
    return main_as(monkeypatch, ['send', '--external', BUILDER, '--to', to, '--text', SECRET],
                   {'CLAUDE_CONFIG_DIR': str(tmp_path)})


def pi_as(monkeypatch, tmp_path, *argv, chat=B_CHAT):
    monkeypatch.setattr(check, 'SENDER', None)
    if argv and argv[0] == 'go':
        return sessions.main(['pi', 'session', *argv], go_env(pi_env_of(tmp_path, chat), NOW), NOW)
    return pi(tmp_path, *argv, chat=chat)


def judged_rows(monkeypatch):
    """Every row id recipient_for_session judges, in order."""
    judged, real = [], check.recipient_for_session
    monkeypatch.setattr(check, 'recipient_for_session', lambda row_id, store_view, name=None: judged.append(row_id)
                        or real(row_id, store_view, name))
    return judged


def started(monkeypatch, tmp_path, folder, number, chat=B_CHAT, name=BUILDER):
    """Job `number` granted to Pi row `chat` and started there (`pi session go`); git never run (done's tip read)."""
    assert sessions.run_grant(tmp_path, claude(tmp_path), NOW, name, 1, f'j{number}', state_of=alive) == 0
    assert pi_as(monkeypatch, tmp_path, 'go', '--entry', f'j{number}', chat=chat) == 0
    monkeypatch.setattr(pi_tree, 'branch_tip', lambda project, role: None)
    monkeypatch.setattr(pi_tree, 'target_of', lambda project: 'main')


def external_count(folder):
    with sessions._reading(folder) as conn:
        return conn.execute("SELECT COUNT(*) FROM jobs WHERE origin = 'external'").fetchone()[0]


def high_water_files():
    top = reader.root()
    return sorted(str(path.relative_to(top)) for path in top.rglob('*')) if top.exists() else []


def gate(*argv, env=None, pi_context=NOT_PI):
    args = sessions.build_parser().parse_args(list(argv))
    verbs.sender_gate(args, env or {}, NOW, pi_context, lambda: set())


def refused(*argv, **kwargs):
    with pytest.raises(sessions.Refusal) as caught:
        gate(*argv, **kwargs)
    assert 'This session read' in str(caught.value), str(caught.value)
    return str(caught.value)


def walk(parser, path=()):
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            yield path, action.dest, None
            for name, sub in action.choices.items():
                yield from walk(sub, path + (name,))
        elif type(action).__name__ in ('_StoreAction', '_AppendAction') and (
                action.type in (None, str) or getattr(action.type, '__name__', '') not in verbs.NUMBER_TYPES):
            yield path, action.dest, action  # j571 (S-M2): a converter not known to give numbers carries text


def test_every_text_argument_classified():
    seen = set()
    for path, dest, action in walk(sessions.build_parser()):
        if action is None:
            assert verbs.SUBVERBS.get(path) == dest, path
            continue
        rule = verbs.TEXT_ARGUMENTS.get(path, {}).get(dest)
        assert rule is not None, f'{path} {dest}: not classified'
        assert rule is not verbs.CHOICE or action.choices, f'{path} {dest}: CHOICE without choices'
        seen.add((path, dest))
    assert seen == {(path, dest) for path, table in verbs.TEXT_ARGUMENTS.items() for dest in table}
    assert set(verbs.RECIPIENTS) | set(verbs.AT_DELIVERY) <= set(verbs.TEXT_ARGUMENTS)


def test_pi_roles_previous_file_is_no_free_text(monkeypatch):
    """Review M1: a leveled Pi chat's bare /sinter-join passes Pi's previous session file (read, never delivered);
    an absolute `.jsonl` path is no free text, any other value still is."""
    tainted(monkeypatch)
    opens(monkeypatch, lambda: pytest.fail('store opened'))
    for path in ('/home/u/.pi/agent/sessions/a/2026-12-17_x.jsonl', 'C:/u/.pi/agent/sessions/a/2026-12-17_x.jsonl'):
        gate('pi', 'session', 'roles', '--previous', path)
    use_store(monkeypatch, 'open')
    for text in ('payroll notes.jsonl', '/a/b.txt', '/a/b' + chr(10) + 'c.jsonl'):
        refused('pi', 'session', 'roles', '--previous', text)


def test_new_modules_import_first():
    """Ruling F5: each imports first in a fresh interpreter (no cycle); writes nothing."""
    for module in ('sessions_sender_verbs', 'sessions_external', 'sessions_outside', 'sessions_files', 'sessions_work',
                   'sessions_export', 'sessions_handover', 'sessions_ask_record', 'sessions_ask'):
        code = f'import sys; sys.path.insert(0, sys.argv[1]); import {module}; print("ok")'
        ran = subprocess.run([sys.executable, '-I', '-B', '-c', code, str(SKILL)], capture_output=True, text=True,
                             timeout=60)
        assert ran.returncode == 0 and ran.stdout.strip() == 'ok', module + ran.stderr[-2000:]


def test_untainted_session_unchanged(monkeypatch):
    opens(monkeypatch, lambda: pytest.fail('store opened'))
    gate('status', '--doing', SECRET)
    assert check.SENDER == check.Sender(verbs.CLAUDE, None, None)


@pytest.mark.parametrize('argv', [['status', '--doing', SECRET], ['ask', '--why', SECRET], ['job', 'j3', '--why', SECRET],
                                  ['go', '--task', SECRET], ['raise', '--title', SECRET, '--text-file', 'x.md'], ['register', '--note', SECRET],
                                  ['decided', SECRET], ['queue', 'guns', '--job', SECRET],
                                  ['send', '--to', 'external:pi:a', '--text', SECRET], ['park', '--reason', SECRET]])
def test_tainted_free_text_refused(monkeypatch, argv):
    """test_status/ask_why/job_why/go_task/raise_text/register_note/decided/queue_tainted_to_claude/send_to_external."""
    use_store(monkeypatch, 'open')  # even at rule open: a Claude reader is below every rule (R2)
    tainted(monkeypatch)
    refused(*argv)


def test_tainted_stdin_text_refused(monkeypatch):
    """j571 (j461 S-M1): `background`'s standard input (task descriptions the board shows) counts as free text (S6
    gives Claude a level; today Pi and Antigravity callers are refused it earlier). The exact Stop-hook form runs
    before the gate: S-I1's caller check (test_background_gate.py)."""
    use_store(monkeypatch, 'open')
    tainted(monkeypatch)
    refused('background', '--hook')


@pytest.mark.parametrize('argv', [['remote', '--hook'], ['after-clear'], ['permission', '--hook'], ['fable', '--hook']])
def test_harness_hook_stdin_never_refused(monkeypatch, argv):
    """j571 R-M1: these hooks read Claude Code's input to guard a step, never deliver it to a reader; refusing them
    for a leveled sender would switch the guard off (`_hook_main` swallows a refusal)."""
    tainted(monkeypatch)
    opens(monkeypatch, lambda: pytest.fail('store opened'))
    gate(*argv)


def test_stdin_off_is_no_text(monkeypatch):
    tainted(monkeypatch)
    opens(monkeypatch, lambda: pytest.fail('store opened'))
    gate('remote', 'on')
    gate('fable')


# j571 (j461 S-M1, R-M4): every standard-input read in the skill, subfolders too. A new one: classify it in
# verbs.STDIN_TEXT (text a reader sees) or verbs.HOOK_STDIN, or say here why it is code-made; then update the count.
STDIN_READS = {
    'sessions.py': 6,  # remote --hook, after-clear, permission, fable --hook: HOOK_STDIN; background: STDIN_TEXT; the
    # sixth is _hook_input's own read
    'sessions_background.py': 1,  # background --hook fast path: S-I1's caller check before any save
    'sessions_files.py': 1,  # `--text-file -`: its argument is classified (text_file)
    'sessions_pi_session.py': 1,  # join --add nonce: read_nonce keeps 64 lowercase hex only (code-made)
    'sessions_trust_floor.py': 1,  # the store change's yes typed at the terminal, compared, never stored
    'prepush_scan.py': 2,  # git's pre-push ref lines, a git hook, no sessions verb
    'guard_pi.py': 1,  # Pi's guard hook: Pi's tool call JSON, judged, never stored
    'helper.py': 1,  # store helper: the person's confirmation at the terminal (root helper, no sessions verb)
}
STDIN_READ = re.compile(r"sys\.stdin\.buffer\.read\(|read_nonce\(sys\.stdin|getattr\(sys\.stdin, 'buffer'"
                        r"|(?<![\w.])_hook_input\(\)|(?<![\w.])input\(|sys\.stdin\.read|= sys\.stdin(?!\.isatty)")


def test_every_stdin_read_classified():
    found = {}
    for path in SKILL.rglob('*.py'):
        lines = path.read_text(encoding='utf-8').splitlines()
        count = sum(len(STDIN_READ.findall(line)) for line in lines if not line.lstrip().startswith('def '))
        if count:
            found[path.name] = count
    assert found == STDIN_READS
    for verb, flag in verbs.STDIN_TEXT.items():
        assert flag is None or flag in vars(sessions.build_parser().parse_args([*verb, f'--{flag}'])), verb
    assert not set(verbs.STDIN_TEXT) & verbs.HOOK_STDIN


def test_a_text_converter_is_walked_and_judged():
    """j571 (j461 S-M2): a future `type=Path` (or any converter not giving numbers) is neither skipped by the walk nor
    passed by the gate."""
    parser = argparse.ArgumentParser()
    parser.add_argument('--file', type=Path)
    parser.add_argument('--count', type=int)
    assert [dest for _, dest, action in walk(parser) if action is not None] == ['file']
    args = argparse.Namespace(command='x', file=Path('payroll.txt'), count=3, flag=True, none=None)
    assert verbs.free_arguments(args, ('x',)) == ['file']


def test_status_broadcast_code_made_only(monkeypatch):
    tainted(monkeypatch)
    opens(monkeypatch, lambda: pytest.fail('store opened'))
    for argv in (['status', '--job-done', 'j5'], ['go', '--entry', 'j7'], ['plan', 'add', 'dev', '--count', '2', '--tasks', 'j7, j9'],
                 ['external', 'show', 'j4'], ['pi', 'session', 'go', '--entry', 'j2']):
        gate(*argv)
    use_store(monkeypatch, 'open')
    refused('status', '--on', 'two words')  # a validator that fails counts as free text


def test_new_sender_arguments(monkeypatch):
    """A raised sender can report billing and name records. Free-form reasons still go through the gate."""
    tainted(monkeypatch)
    opens(monkeypatch, lambda: pytest.fail('store opened'))
    for argv in (['pi', 'session', 'billing', '--provider', 'openai-codex'], ['pi', 'models', 'plan-clear', 'openai'],
                 ['pi', 'models', 'set', 'sample', '--billing', 'key'], ['job', '--owner', 'dev'],
                 ['job', '--because', 'landed'], ['notes', '--for', 'dev'], ['note', 'n3'],
                 ['relabel', 'n3', '--into', 'J4'], ['relabel', 'j4', '--note']):
        gate(*argv)
    use_store(monkeypatch, 'open')
    refused('pi', 'session', 'billing', '--provider', 'two words')
    refused('pi', 'models', 'plan-clear', 'unknown')
    refused('pi', 'models', 'add', 'sample', '--billing', 'plan', '--model', SECRET)
    refused('note', 'free')
    refused('relabel', 'n3', '--into', 'free')
    refused('triage', '--why', SECRET)
    refused('job', '--owner', SECRET)


def test_raised_pi_billing_reaches_handler(rig, tmp_path, monkeypatch):
    high_water.raise_to(row(B_CHAT), 'personal', 'test', NOW)
    calls = []

    def record(env, now, provider):
        calls.append((provider, check.SENDER.level))
        return 0

    monkeypatch.setattr(sessions_pi_billing, 'run_billing', record)
    assert pi_as(monkeypatch, tmp_path, 'billing', '--provider', 'openai') == 0
    assert calls == [('openai', 'personal')]


def test_ag_caller_without_id_counts_restricted():
    markers = functools.cache(lambda: set())
    for env in ({'ANTIGRAVITY_X': '1'}, {verbs.AG_ID_ENV: ''}, {verbs.AG_ID_ENV: 'a b/c'}, {verbs.AG_ID_ENV: 'x' * 62}):
        assert verbs.caller_sender(env, NOT_PI, markers).level == 'restricted', env


def test_ag_fresh_id_takes_max_ag_level_ignoring_cwd(tmp_path, monkeypatch):
    """I5, N1: machine-wide max over `ag-` records; the cwd project and sessions.db count for nothing."""
    env = {verbs.AG_ID_ENV: 'fresh-1'}
    assert verbs.caller_sender(env, NOT_PI, lambda: set()).level is None
    high_water.raise_to('ag-other', 'personal', 'test', NOW)
    monkeypatch.chdir(tmp_path)
    assert verbs.caller_sender(env, NOT_PI, lambda: set()) == check.Sender('antigravity', 'ag-fresh-1', 'personal')


def test_ag_level_ignores_cwd_project(rig, tmp_path, monkeypatch):
    """N1: an AG row joined and raised in project A; a fresh id, cwd in project B, reads that level; the row then
    unbound from A's sessions.db (`external release`): the same level (machine-wide, never a project's database)."""
    with sessions._writing(rig) as conn:
        store.add_external(conn, PAINTER, STAMP)
    monkeypatch.setattr(sessions_ag, 'PREFIX_FILE', tmp_path / 'skill' / 'pi-command.json')
    env = {'CLAUDE_CONFIG_DIR': str(tmp_path), 'SINTER_AG_STATE': str(tmp_path / 'ag-state'), verbs.AG_ID_ENV: AG_CHAT}
    assert main_as(monkeypatch, ['ag', 'join', '--role', 'painter'], env) == 0
    painter = core.row_id(AG_CHAT, core.AG_PREFIX)
    high_water.raise_to(painter, 'personal', 'test', NOW)
    other = tmp_path / 'work' / 'Other'
    (other / '.claude').mkdir(parents=True)
    monkeypatch.chdir(other)
    fresh = {verbs.AG_ID_ENV: 'fresh-1'}
    assert verbs.caller_sender(fresh, NOT_PI, lambda: set()) == check.Sender('antigravity', 'ag-fresh-1', 'personal')
    assert external.run_external(tmp_path, claude(tmp_path), NOW, 'release', PAINTER, state_of=alive,
                                 in_chain=lambda pid: pid == 102) == 0
    with sessions._reading(rig) as conn:
        assert [each.get('name') for each in store.read_sessions(conn) if each['sessionId'] == painter] == [None]
    assert verbs.caller_sender(fresh, NOT_PI, lambda: set()).level == 'personal'


def test_sender_gate_one_ancestor_walk(monkeypatch):
    walks = []
    monkeypatch.setattr(sessions_directory, '_markers_above', lambda: pytest.fail('a second walk'))
    markers = functools.cache(lambda: walks.append(1) or set())
    markers()
    verbs.sender_gate(sessions.build_parser().parse_args(['ag', 'go', '--entry', 'j1']), {verbs.AG_ID_ENV: 'c-1'},
                      NOW, NOT_PI, markers)
    assert walks == [1] and check.SENDER.harness == 'antigravity'


def test_send_external_tainted_name_to_open_row_refused(monkeypatch):
    """I4: a Claude caller, `external:N` raised `own`: the sender is `external` at `own`; the row judged in file_sent."""
    high_water.raise_to('external:pi:builder', 'own', 'test', NOW)
    gate('send', '--external', 'pi:builder', '--to', 'pi:mapper', '--text', SECRET)
    assert check.SENDER == check.Sender('external', None, 'own')
    use_store(monkeypatch, 'org')
    with pytest.raises(sessions.Refusal, match='pi-row is open'):
        verbs.judge_named('pi-row', NOW, SECRET)
    use_store(monkeypatch, 'open')
    assert verbs.judge_named('pi-row', NOW, SECRET) == 'external work: sender read own data'
    assert reader.read_level('pi-row') == 'own'


def test_pi_tainted_sender_refused(rig, tmp_path, monkeypatch, capsys):
    """R22: a raised Pi row's status, send to a Claude session, done note to the coordinator: refused."""
    high_water.raise_to(row(B_CHAT), 'restricted', 'test', NOW)
    use_store(monkeypatch, 'open')
    assert pi(tmp_path, 'status', '--doing', SECRET) == 2
    assert 'This session read restricted data' in capsys.readouterr().out
    as_pi(monkeypatch, tmp_path)
    with pytest.raises(sessions.Refusal, match='This session read restricted data'):
        pi_send(tmp_path, 'guns', SECRET)
    with sessions._reading(rig) as conn:
        assert conn.execute("SELECT COUNT(*) FROM jobs WHERE origin = 'external'").fetchone()[0] == 0


def test_pi_send_raises_recipient_title_code_made_body_hidden(rig, tmp_path, monkeypatch, capsys):
    """R12, R23, I3, N2, N3, Q1: filed for the delivered row, that row raised, the title code-made; external show, job,
    the board and, once cleared, `export --with-text` print the sender line, never the body (T16 I1)."""
    high_water.raise_to(row(B_CHAT), 'personal', 'test', NOW)
    use_store(monkeypatch, 'open')
    judged = []
    real = check.recipient_for_session
    monkeypatch.setattr(check, 'recipient_for_session', lambda row_id, store, name=None: judged.append(row_id)
                        or real(row_id, store, name))
    capsys.readouterr()
    assert pi(tmp_path, 'send', '--to', MAPPER, '--text-file', str(message_file(tmp_path, SECRET))) == 0
    number = filed(capsys)
    found = outside_job(rig, number)
    with sessions._reading(rig) as conn:
        assert sessions.store.conversation_of(conn, found['owner']) == row(M_CHAT) == judged[0]
    assert reader.read_level(row(M_CHAT)) == 'personal'
    assert found['title'] == 'pi work: sender read personal data' and found['text'] == SECRET
    monkeypatch.setattr(check, 'SENDER', None)
    assert external.run_external(tmp_path, claude(tmp_path), NOW, 'show', f'j{number}', state_of=alive,
                                 in_chain=lambda pid: pid == 102) == 0
    print(sessions_work._job_shown(found, ''))
    assert sessions.main(['board', '--json'], claude(tmp_path), NOW) == 0
    shown = capsys.readouterr().out
    assert 'pi work: sender read personal data' in shown and 'payroll' not in shown
    assert clear(tmp_path, number) == 0  # cleared: every listing and export now carry the job
    capsys.readouterr()
    assert sessions.main(['export', '--json', '--with-text'], claude(tmp_path), NOW) == 0
    shown = capsys.readouterr().out
    [job] = [each for each in json.loads(shown)['jobs'] if each['id'] == number]
    assert job['text'] == 'pi work: sender read personal data' and 'payroll' not in shown


@pytest.fixture
def released_job(rig, tmp_path, monkeypatch, capsys):
    """Release moves a cleared external job to the Claude coordinator."""
    high_water.raise_to(row(B_CHAT), 'personal', 'test', NOW)
    use_store(monkeypatch, 'open')
    capsys.readouterr()
    assert pi(tmp_path, 'send', '--to', MAPPER, '--text-file', str(message_file(tmp_path, SECRET))) == 0
    number = filed(capsys)
    monkeypatch.setattr(check, 'SENDER', None)
    assert clear(tmp_path, number) == 0
    assert external.run_external(tmp_path, claude(tmp_path), NOW, 'release', MAPPER, state_of=alive,
                                 in_chain=lambda pid: pid == 102) == 0
    capsys.readouterr()
    return number


def test_released_sender_job_backlog_shows_sender_line(released_job, tmp_path, capsys):
    number = released_job
    assert sessions.run_backlog(tmp_path, claude(tmp_path), NOW, None, state_of=alive) == 0
    shown = capsys.readouterr().out
    assert f'j{number}.' in shown and 'pi work: sender read personal data' in shown and 'payroll' not in shown


def test_released_sender_job_coordinator_data_shows_sender_line(released_job, tmp_path):
    """j571 (j461 S-M3): the coordinator's data (board --json, the extension) carries the sender line, never the body."""
    from helpers import read_coordinator
    data = read_coordinator(tmp_path)
    items = [item for held in data.get('queue', {}).values() for item in held['items'] if item['id'] == released_job]
    assert items and items[0]['text'] == 'pi work: sender read personal data'
    assert 'payroll' not in json.dumps(data)


def test_coordinator_write_back_keeps_a_sender_jobs_body(rig):
    """j571 R-M3: read_coordinator gives a sender job its title as `text`; writing the data back with that job in
    `changed` keeps its stored body."""
    title = check.SENDER_TITLE.format(harness='pi', level='personal')
    with sessions._writing(rig) as conn:
        number = store.queue_work(conn, SID_A, 'guns', None, SID_C, 'terrain', title, SECRET, STAMP)
    data = sessions.load_coordinator(rig).data
    with sessions._writing(rig) as conn:
        store.write_coordinator(conn, data, STAMP, changed=[number])
        assert store.job(conn, number)['text'] == SECRET


def test_fold_pickup_line_hides_a_sender_jobs_body(monkeypatch):
    """j571 (j461 S-M3): a folded job whose title is a sender title shows that line, never its body."""
    import sessions_fold
    rows = [{'id': 7, 'title': 'pi work: sender read personal data', 'text': SECRET},
            {'id': 8, 'title': 'Harbour', 'text': 'plain body'}]
    monkeypatch.setattr(sessions_fold, '_under', lambda conn, new, open_only=True: rows)
    lines = sessions_fold.folded_lines(None, 9)
    assert 'payroll' not in ' '.join(lines) and 'j7 pi work: sender read personal data.' in lines[0]
    assert 'plain body' in lines[1]


@pytest.mark.parametrize('hints', [False, True])
def test_released_sender_triage(released_job, tmp_path, monkeypatch, capsys, hints):
    monkeypatch.setattr(sessions_triage, 'landed', lambda *args: {})
    assert sessions.run_triage(tmp_path, claude(tmp_path), NOW, hints=hints, state_of=alive) == 0
    shown = capsys.readouterr().out
    assert f'j{released_job} pi work: sender read personal data' in shown
    assert 'payroll' not in shown


def test_released_sender_retitle(released_job, rig, tmp_path, capsys):
    number = released_job
    with sessions._reading(rig) as conn:
        before = store.history(conn, number)
    with pytest.raises(sessions.Refusal, match='sender title'):
        sessions.run_job(tmp_path, claude(tmp_path), NOW, [f'j{number}'], title='Revised', state_of=alive)
    with sessions._reading(rig) as conn:
        assert store.history(conn, number) == before
    found = outside_job(rig, number)
    assert found['title'] == 'pi work: sender read personal data' and found['text'] == SECRET
    assert 'payroll' not in sessions_work._job_shown(found, '')
    assert 'payroll' not in capsys.readouterr().out


def test_ordinary_external_retitle_and_triage(rig, tmp_path, capsys):
    with sessions._writing(rig) as conn:
        owner = store.key_of(conn, SID_C)
        number = store.file_external(conn, owner, BUILDER, 'Initial', 'Visible body', STAMP)
        assert store.clear_external(conn, number, STAMP)
    assert sessions.run_job(tmp_path, claude(tmp_path), NOW, [f'j{number}'], title='Revised', state_of=alive) == 0
    capsys.readouterr()
    assert sessions.run_triage(tmp_path, claude(tmp_path), NOW, state_of=alive) == 0
    shown = capsys.readouterr().out
    assert f'j{number} Revised' in shown and '| Visible body' in shown


def test_relay_a_b_claude_refused_second_hop(rig, tmp_path, monkeypatch, capsys):
    high_water.raise_to(row(B_CHAT), 'personal', 'test', NOW)
    use_store(monkeypatch, 'open')
    assert pi(tmp_path, 'send', '--to', MAPPER, '--text-file', str(message_file(tmp_path, SECRET))) == 0
    as_pi(monkeypatch, tmp_path, M_CHAT)  # B's text raised M: M's own send to a Claude session is refused
    with pytest.raises(sessions.Refusal, match='This session read personal data'):
        pi_send(tmp_path, 'guns', SECRET, chat=M_CHAT)


def test_unwritable_raise_refuses_delivery(rig, tmp_path, monkeypatch, capsys):
    """R17: the recipient's record cannot be written -> nothing filed (the sender reads `restricted` meanwhile)."""
    high_water.raise_to(row(B_CHAT), 'own', 'test', NOW)
    (reader.root() / (reader.file_id(row(M_CHAT)) + reader.RECORD)).mkdir()  # its record cannot be written
    use_store(monkeypatch, 'open')
    assert pi(tmp_path, 'send', '--to', MAPPER, '--text-file', str(message_file(tmp_path, SECRET))) == 2
    assert 'could not be written' in capsys.readouterr().out
    with sessions._reading(rig) as conn:
        assert conn.execute("SELECT COUNT(*) FROM jobs WHERE origin = 'external'").fetchone()[0] == 0


def test_pi_spoofed_session_id_refused(rig, tmp_path, capsys):
    """M2: a bound row's id with another mark -> PI_NO_EXTENSION; a fresh id passes the gate, then the join check."""
    import sessions_pi_caller
    from test_pi_session_send import pi_env_of
    note = str(message_file(tmp_path, SECRET))
    env = {**pi_env_of(tmp_path, M_CHAT), core.PI_MARK_ENV: 'cd' * 32}
    assert sessions.main(['pi', 'session', 'send', '--to', 'guns', '--text-file', note], env, NOW) == 2
    assert sessions_pi_caller.PI_NO_EXTENSION in capsys.readouterr().out
    assert pi(tmp_path, 'send', '--to', 'guns', '--text-file', note, chat='fresh-chat-1') == 2
    assert 'join' in capsys.readouterr().out


@pytest.mark.parametrize('billing', ['key', 'plan'])
def test_d7_brief_needs_its_own_billing(monkeypatch, billing):
    import sessions_pi_private as private
    from outside_hook_privacy import identity_of

    data = {'providers': {'openai': {'baseUrl': 'https://fixture.invalid/v1', 'api': 'api', 'models': [{'id': 'm'}]}}}
    monkeypatch.setattr(private, '_pi_models', lambda _: data)
    entry = argparse.Namespace(name='box', provider='openai', model='openai/m', billing=billing)
    judged, _ = private.resolve_entry('box', 'openai', 'm', data, None, billing=billing)
    view = argparse.Namespace(trusted=True, trust_for_fields=lambda f: 'org' if identity_of(f) == identity_of(judged)
                              else 'open')
    assert verbs._brief_trust(entry, None, view) == 'org'
    entry.billing = 'key' if billing == 'plan' else 'plan'
    assert verbs._brief_trust(entry, None, view) == 'open'
    monkeypatch.setattr(private, '_pi_models', lambda _: {})
    entry.billing = billing
    assert verbs._brief_trust(entry, None, view) == 'open'


def test_d7_brief_never_falls_back_on_invalid_billing(monkeypatch):
    import sessions_pi_private as private

    entry = argparse.Namespace(name='box', provider='lab', model='lab/m', account='plan')
    data = {'providers': {'lab': {'baseUrl': 'https://fixture.invalid/v1', 'api': 'api', 'models': [{'id': 'm'}]}}}
    monkeypatch.setattr(private, '_pi_models', lambda _: data)
    monkeypatch.setattr(private, '_local_only', lambda *args: pytest.fail('must not grant local trust'))
    store = argparse.Namespace(trusted=True, trust_for_fields=lambda f: 'machine')
    for view in (store, NoTrustedStore('absent'), NoTrustedStore('untrusted')):
        assert verbs._brief_trust(entry, None, view) == 'open'
        for entry.billing in ('unknown', 'plan', 'teams-premium', [], None, True):
            assert verbs._brief_trust(entry, None, view) == 'open'
        del entry.billing


def test_pi_brief_s4_entry_counts_machine(monkeypatch):
    """R16, P15: no trusted store -> an S4 entry is `machine`, any other `open`; trusted -> the store's trust."""
    import sessions_pi_private as private
    from outside_hook_privacy import NoTrustedStore
    entry = argparse.Namespace(name='qwen', provider='local', model='local/m', billing='key')
    monkeypatch.setattr(private, '_local_only', lambda *args: None)
    assert verbs._brief_trust(entry, None, NoTrustedStore('absent')) == 'machine'
    monkeypatch.setattr(private, '_local_only', lambda *args: (_ for _ in ()).throw(sessions.Refusal('x')))
    assert verbs._brief_trust(entry, None, NoTrustedStore('absent')) == 'open'
    assert verbs._brief_trust(entry, None, NoTrustedStore('unjudged')) == 'open'
    tainted(monkeypatch, 'own')
    opens(monkeypatch, lambda: NoTrustedStore('absent'))
    with pytest.raises(sessions.Refusal, match='qwen is open'):  # by `pi run`: test_pi_brief_to_open_model_refused
        verbs.judge_brief(entry, None)
    monkeypatch.setattr(check, 'SENDER', None)
    assert verbs.judge_brief(entry, None) is None


def test_pi_brief_to_open_model_refused(tmp_path, monkeypatch, capsys):
    """R16 by `pi run`: the verb (run_pi, as _dispatch calls it) refuses a leveled sender's brief to a cloud model
    (open; no trusted store: only an S4 local entry counts machine) before any other refusal; unleveled, the same run
    meets the next refusal. By the command line the gate refuses first: `--test` is free text the run record keeps."""
    import sessions_pi
    from test_pi_run import ME, Pi
    rig = Pi(tmp_path, monkeypatch)
    try:
        argv = ['pi', 'run', 'j7', '--model', 'haiku', '--tier', 'hard', '--brief', str(rig.brief), '--test', 'x',
                '--no-wait']
        env = {'CLAUDE_CONFIG_DIR': str(rig.root), **ME}
        capsys.readouterr()
        monkeypatch.setattr(check, 'SENDER', None)
        with pytest.raises(sessions.Refusal, match='haiku is not trusted at tier hard'):
            sessions_pi.run_pi(rig.root, env, NOW, sessions.build_parser().parse_args(argv))
        tainted(monkeypatch, 'own')
        opens(monkeypatch, lambda: NoTrustedStore('absent'))
        with pytest.raises(sessions.Refusal) as caught:
            sessions_pi.run_pi(rig.root, env, NOW, sessions.build_parser().parse_args(argv))
        assert 'This session read own data' in str(caught.value) and 'haiku is open' in str(caught.value)
        assert cli(rig.root, *argv, **ME) == 2
        assert f'{check.CLAUDE_EVERY} is below every rule' in capsys.readouterr().out
        assert pi_state.runs(rig.state) == []
    finally:
        rig.finish()


def test_backlog_add_claude_caller_tainted_source_refused(rig, no_walk, tmp_path, monkeypatch, capsys):
    """R12, F12: `backlog add --from X` by a Claude session: X a raised Pi row -> refused (outside rows are no backlog
    source in S1: the only rows with a level); X a Claude session -> recorded. The Claude caller is never raised."""
    high_water.raise_to(row(B_CHAT), 'restricted', 'test', NOW)
    before = high_water_files()
    guns = claude(tmp_path, SID_A, 100)
    add = ['backlog', 'add', '--work', '--job', 'Fit the gun', '--text', SECRET, '--from']
    capsys.readouterr()
    assert main_as(monkeypatch, [*add, BUILDER], guns) == 2
    assert 'is a Pi session' in capsys.readouterr().out
    assert main_as(monkeypatch, [*add, 'ships'], guns) == 0
    assert 'Recorded as j' in capsys.readouterr().out
    with sessions._reading(rig) as conn:
        [sender] = [each[0] for each in conn.execute("SELECT origin_from FROM jobs WHERE title = 'Fit the gun'")]
        assert store.conversation_of(conn, sender) == SID_B
    assert high_water_files() == before and reader.read_level(SID_A) is None


def test_send_external_unwritable_record_refuses(rig, no_walk, tmp_path, monkeypatch, capsys):
    """R17 residual: `external:N` tainted, the delivered row's record cannot be written (a sandbox's merged deny) ->
    `send --external` refuses before filing anything; fail-closed, the deny never loosened."""
    high_water.raise_to(high_water.EXTERNAL + BUILDER, 'own', 'test', NOW)
    (reader.root() / (reader.file_id(row(M_CHAT)) + reader.RECORD)).mkdir()
    use_store(monkeypatch, 'open')
    capsys.readouterr()
    assert outside_send(monkeypatch, tmp_path, MAPPER) == 2
    assert 'could not be written' in capsys.readouterr().out
    assert external_count(rig) == 0


def test_ag_tainted_sender_refused(rig, tmp_path, monkeypatch, capsys):
    """R22, N1 by `ag status`: a joined Antigravity chat's free text goes until any `ag-` record on the machine is
    raised; then the gate refuses it before the verb runs (its doing line kept)."""
    with sessions._writing(rig) as conn:
        store.add_external(conn, PAINTER, STAMP)
    monkeypatch.setattr(sessions_ag, 'PREFIX_FILE', tmp_path / 'skill' / 'pi-command.json')
    env = {'CLAUDE_CONFIG_DIR': str(tmp_path), 'SINTER_AG_STATE': str(tmp_path / 'ag-state'), verbs.AG_ID_ENV: AG_CHAT}
    assert main_as(monkeypatch, ['ag', 'join', '--role', 'painter'], env) == 0
    assert main_as(monkeypatch, ['ag', 'status', '--doing', 'Paint the hull'], env) == 0
    high_water.raise_to('ag-other', 'restricted', 'test', NOW)  # another chat's record: machine-wide (N1)
    use_store(monkeypatch, 'open')
    capsys.readouterr()
    assert main_as(monkeypatch, ['ag', 'status', '--doing', SECRET], env) == 2
    assert 'This session read restricted data' in capsys.readouterr().out
    assert check.SENDER == check.Sender('antigravity', core.row_id(AG_CHAT, core.AG_PREFIX), 'restricted')
    with sessions._reading(rig) as conn:
        [own] = [each for each in store.read_sessions(conn) if each['sessionId'] == check.SENDER.row_id]
    assert own['status']['doing'] == 'Paint the hull'


def test_gate_judges_the_delivered_target(rig, no_walk, tmp_path, monkeypatch, capsys):
    """N3: the row judged == the row raised == the party filed for. `send --external`: the Pi row delivered to.
    `done --note` on a job with no sender: the coordinator, a Claude session: refused, nothing raised, filed or closed."""
    judged = judged_rows(monkeypatch)
    high_water.raise_to(high_water.EXTERNAL + BUILDER, 'own', 'test', NOW)
    use_store(monkeypatch, 'open')
    capsys.readouterr()
    assert outside_send(monkeypatch, tmp_path, MAPPER) == 0
    found = outside_job(rig, filed(capsys))
    with sessions._reading(rig) as conn:
        assert judged == [row(M_CHAT)] == [store.conversation_of(conn, found['owner'])]
    assert reader.read_level(row(M_CHAT)) == 'own' and found['title'] == 'external work: sender read own data'
    note = str(message_file(tmp_path, 'Paint the hull'))
    assert pi_as(monkeypatch, tmp_path, 'send', '--to', BUILDER, '--text-file', note, chat=M_CHAT) == 0
    number = filed(capsys)
    with sessions._reading(rig) as conn:
        assert conn.execute('SELECT origin_from FROM jobs WHERE id = ?', (number,)).fetchone()[0] is None  # outside work: done's note owner is the coordinator
    assert clear(tmp_path, number) == 0
    started(monkeypatch, tmp_path, rig, number)
    high_water.raise_to(row(B_CHAT), 'personal', 'test', NOW)
    judged.clear()
    filed_before, records = external_count(rig), high_water_files()
    capsys.readouterr()
    assert pi_as(monkeypatch, tmp_path, 'done', f'j{number}', '--note-file', str(message_file(tmp_path, SECRET))) == 2
    out = capsys.readouterr().out
    assert 'This session read personal data' in out and f'{SID_C} is below every rule' in out
    assert judged == [SID_C]  # terrain, the coordinator: the party _note_owner gives a job with no sender
    assert external_count(rig) == filed_before and high_water_files() == records
    with sessions._reading(rig) as conn:
        assert store.job(conn, number)['closed_at'] is None


def test_tainted_send_title_never_on_board(rig, no_walk, tmp_path, monkeypatch, capsys):
    """I3: a tainted Pi row's `pi session send` and `done --note-file` to a Pi row (rule open: every S1 Pi recipient is
    open, R23) pass; each stored title is SENDER_TITLE; title_of and the board's `outside` hold no sender text."""
    with sessions._writing(rig) as conn:
        [own] = [each for each in store.read_sessions(conn) if each['sessionId'] == row(B_CHAT)]
        store.write_session(conn, {**own, 'backlog': [request(row(M_CHAT), MAPPER, job='Map the coast')]}, STAMP)
        number, sender = conn.execute("SELECT id, origin_from FROM jobs WHERE title = 'Map the coast'").fetchone()
        assert store.conversation_of(conn, sender) == row(M_CHAT)  # done's note owner: the Pi row M
    started(monkeypatch, tmp_path, rig, number)
    high_water.raise_to(row(B_CHAT), 'personal', 'test', NOW)
    use_store(monkeypatch, 'open')
    capsys.readouterr()
    assert reader.read_level(row(M_CHAT)) is None
    assert pi_as(monkeypatch, tmp_path, 'done', f'j{number}', '--note-file', str(message_file(tmp_path, SECRET))) == 0
    assert reader.read_level(row(M_CHAT)) == 'personal'  # done's own R12 raise of its Pi owner (M4)
    assert pi_as(monkeypatch, tmp_path, 'send', '--to', MAPPER, '--text-file', str(message_file(tmp_path, SECRET))) == 0
    with sessions._reading(rig) as conn:
        filed_for = [store.conversation_of(conn, owner) for owner, in conn.execute(
            "SELECT owner FROM jobs WHERE origin = 'external' ORDER BY id")]
        titles = [each[0] for each in conn.execute("SELECT title FROM jobs WHERE origin = 'external' ORDER BY id")]
    assert filed_for == [row(M_CHAT)] * 2 and reader.read_level(row(M_CHAT)) == 'personal'
    assert titles == ['pi work: sender read personal data'] * 2
    assert [store.title_of(each) for each in titles] == titles
    capsys.readouterr()
    assert sessions.run_board(tmp_path, claude(tmp_path), NOW, state_of=alive, as_json=True) == 0
    shown = capsys.readouterr().out
    assert [each['title'] for each in json.loads(shown)['outside']] == titles and 'payroll' not in shown


def test_done_note_opens_the_store_before_the_write(rig, no_walk, tmp_path, monkeypatch, capsys):
    """Q7: a leveled sender's `done --note-file` builds the store view before done's write transaction opens."""
    with sessions._writing(rig) as conn:
        [own] = [each for each in store.read_sessions(conn) if each['sessionId'] == row(B_CHAT)]
        store.write_session(conn, {**own, 'backlog': [request(row(M_CHAT), MAPPER, job='Map the coast')]}, STAMP)
        [number] = [each[0] for each in conn.execute("SELECT id FROM jobs WHERE title = 'Map the coast'")]
    started(monkeypatch, tmp_path, rig, number)
    high_water.raise_to(row(B_CHAT), 'personal', 'test', NOW)
    writing, opened, real = [], [], outside._writing

    @contextlib.contextmanager
    def spied(project):
        writing.append(project)
        try:
            with real(project) as conn:
                yield conn
        finally:
            writing.pop()
    monkeypatch.setattr(outside_verbs, '_writing', spied)
    opens(monkeypatch, lambda: opened.append(bool(writing)) or Store('open'))
    assert pi_as(monkeypatch, tmp_path, 'done', f'j{number}', '--note-file', str(message_file(tmp_path, SECRET))) == 0
    assert opened[:1] == [False] and reader.read_level(row(M_CHAT)) == 'personal'


def test_coordinator_clears_a_sender_line_by_sender_alone():
    """N2, Q2: coordinator.md names the code-made line `external show` prints for a leveled sender's job (no body)
    and clears or drops it by who sent it."""
    words = ' '.join((SKILL / 'coordinator.md').read_text(encoding='utf-8').split())
    assert f'`{SHOWN_TITLE}`: clear or drop by sender (name, harness, level), never content.' in words
