"""Sinter's data moves when Claude Code's install comes or goes: nothing lost, nothing replaced silently, the original
kept. Confined as test_codex_main: every root under tmp_path."""
import copy
import json
import os
import shutil
import subprocess
import sys

import pytest

from helpers import ROOT
from sinterlib import codex, config, main_tool, own_root, pi_session, store_move
from sinterlib import plan as planning
from test_codex_install import NOW, live, snapshot
from test_codex_install_stop import AT_CODEX_RECORD, stop_at
from test_codex_main import by_name, claude_install, confined, own_world  # noqa: F401  (confined: autouse)

DATA = {'private-names.txt': 'Robin Example\n', 'knowledge/notes.json': '{"a": 1}', 'tests/p/runs.jsonl': 'one\n'}
OWN, CLAUDE = '.sinter/sinter', '.claude/sinter'
ASIDE, LEFT = '.sinter-moved-20261216', '.claude/sinter-moved-20261216'
LATE = 'tests/p/runs.jsonl'
_KEPT = {}  # what this process installed once: name -> (its copy, the World)


@pytest.fixture
def tmp_path(tmp_path_factory):
    """The same folder for every test here: an installed home holds its own path, so a kept one fits only there. What
    the last test left moves aside."""
    place = tmp_path_factory.getbasetemp() / 'move'
    if place.exists():
        place.rename(tmp_path_factory.mktemp('left') / 'move')
    place.mkdir()
    return place


def kept(tmp_path, name, build):
    """The world `build(world)` installs, made by the first test that asks and copied back for the others."""
    if name not in _KEPT:
        world = own_world(tmp_path, small=True)
        build(world)
        copied = shutil.copytree(tmp_path, tmp_path.with_name(f'kept-{name}'))
        _KEPT[name] = copied, copy.deepcopy(world)
        return world
    shutil.copytree(_KEPT[name][0], tmp_path, dirs_exist_ok=True)
    return copy.deepcopy(_KEPT[name][1])


def put(world, root, files=DATA):
    for name, text in files.items():
        path = live(world, f'{root}/{name}')
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8', newline='')


def held(world, root, names=tuple(DATA)) -> dict:
    return {name: live(world, f'{root}/{name}').read_text(encoding='utf-8') for name in names
            if live(world, f'{root}/{name}').is_file()}


def arrive(world, *more):
    return claude_install(world, '--machine', 'home', *more, '--apply')


def depart(world, *more):
    return world.run('uninstall', '--harness', 'claude', *more, now=NOW)


def codex_first(tmp_path):
    def build(world):
        assert by_name(world, '--apply')[0] == 0
        put(world, OWN)
    return kept(tmp_path, 'codex', build)


def both(tmp_path):
    """Claude Code and Codex, the data in Claude's folder, Codex the main tool."""
    def build(world):
        assert arrive(world)[0] == 0
        code, out = by_name(world, '--main', 'codex', '--apply')
        assert code == 0, out
        put(world, CLAUDE)
    return kept(tmp_path, 'both', build)


def at(monkeypatch, act, name=None, count=1):
    """`act(path)` at the `count`th step (called `name`)."""
    seen = []

    def step(called, path):
        if name in (None, called):
            seen.append(called)
            if len(seen) == count:
                act(path)
    monkeypatch.setattr(store_move, '_step', step)
    return seen


def stop(path):
    raise OSError('stopped here')


def move(world, direction, *more):
    """The command that causes the move; without --apply its plan."""
    if direction == 'arrival':
        return claude_install(world, '--machine', 'home', *more)
    return depart(world, *more)


def finish(world, direction, *more):
    return (claude_install if direction == 'arrival' else by_name)(world, *more)


def start(tmp_path, direction):
    """(world, source, target, the state folder an original is kept in)."""
    if direction == 'arrival':
        return codex_first(tmp_path), OWN, CLAUDE, f'{ASIDE}/sinter'
    return both(tmp_path), CLAUDE, OWN, LEFT


def account(world, name=None):
    """The folder Claude Code's commands mean from here on: `~/.claude-<name>`, else `~/.claude`."""
    world.env.pop('CLAUDE_CONFIG_DIR', None)
    if name:
        world.env['CLAUDE_CONFIG_DIR'] = str(world.home / f'.claude-{name}')


def link(at_, to):
    to.mkdir(parents=True, exist_ok=True)
    at_.parent.mkdir(parents=True, exist_ok=True)
    if os.name == 'nt':
        import _winapi
        _winapi.CreateJunction(str(to), str(at_))  # needs no right
    else:
        at_.symlink_to(to, target_is_directory=True)


def clash_lines(out) -> list[str]:
    return [line for line in out.splitlines() if 'stays as it is' in line]


both_ways = pytest.mark.parametrize('direction', ('arrival', 'departure'))


def test_arrival_moves_everything_and_keeps_the_original(tmp_path):
    world = codex_first(tmp_path)
    put(world, OWN, {'accounts.json': '{}'})
    put(world, '.sinter', {'mine.txt': 'mine'})
    os.utime(live(world, f'{OWN}/private-names.txt'), (1000, 1000))
    before = snapshot(world.home)
    code, plan = claude_install(world, '--machine', 'home')
    assert code == 0 and snapshot(world.home) == before, plan
    code, out = arrive(world)
    assert code == 0 and out.rstrip().endswith('Check: pass'), out
    for said in (plan, out):
        assert '5 files' in said and f'{ASIDE}: mine.txt' in said and 'Main tool stays Codex.' in said, said
    names = (*DATA, 'accounts.json')
    assert held(world, CLAUDE, names) == held(world, f'{ASIDE}/sinter', names) == {**DATA, 'accounts.json': '{}'}
    assert live(world, f'{CLAUDE}/private-names.txt').stat().st_mtime == 1000
    assert not live(world, '.sinter').exists() and main_tool.read(world.claude) == 'codex'
    assert planning.load_record(world.claude).machine == 'home'
    assert set(own_root.load(world.home).files) == {own_root.LAUNCHER}


def test_departure_moves_the_allowlist_and_names_what_stays(tmp_path):
    world = both(tmp_path)
    put(world, CLAUDE, {'sessions-notes.txt': 'stays'})
    before = snapshot(world.home)
    code, plan = depart(world)
    assert code == 0 and snapshot(world.home) == before, plan
    code, out = depart(world, '--apply')
    assert code == 0 and out.rstrip().endswith('Check: pass'), out
    assert 'sessions-notes.txt' in plan and 'sessions-notes.txt' in out and 'Main tool stays Codex.' in plan
    assert held(world, OWN) == held(world, LEFT) == DATA and held(world, CLAUDE) == {}
    assert live(world, f'{CLAUDE}/sessions-notes.txt').is_file() and main_tool.read(live(world, '.sinter')) == 'codex'
    assert live(world, '.sinter/skills/sessions/sessions.py').is_file()
    code, out = arrive(world)  # and back: nothing of the kept original returns
    assert code == 0 and held(world, CLAUDE) == DATA and main_tool.read(world.claude) == 'codex', out


@both_ways
def test_stop_at_each_step_then_rerun(tmp_path, monkeypatch, direction):
    """The command the stop names finishes. A test run that began before ends in between: its line is added to the
    history, or, once that was renamed aside, begins a new file, which is kept and named and replaces nothing."""
    world, source, target, _ = start(tmp_path, direction)
    shutil.copytree(world.home, tmp_path / 'built')
    late, fragments = live(world, f'{source}/{LATE}'), 0
    for count in range(1, 60):
        shutil.rmtree(world.home)
        shutil.copytree(tmp_path / 'built', world.home)
        with monkeypatch.context() as patch:
            seen = at(patch, stop, count=count)
            code, out = move(world, direction, '--apply')
        if len(seen) < count:
            assert code == 0 and count > 10 and fragments > 2
            return
        assert code == 1 and 'stopped here' in out and out.rstrip().endswith('Check: FAIL'), out
        assert 'To finish: ' in out and '--apply' in out.split('To finish: ')[1]
        fragment = not late.is_file()
        late.parent.mkdir(parents=True, exist_ok=True)
        with late.open('a', newline='') as lines:
            lines.write('two\n')
        planned = clash_lines(finish(world, direction)[1]) if fragment else []
        code, out = finish(world, direction, '--apply')
        assert code == 0 and out.rstrip().endswith('Check: pass'), (count, out)
        assert clash_lines(out) == planned and len(planned) == fragment, (count, planned, out)
        assert held(world, target) == {**DATA, **({} if fragment else {LATE: 'one\ntwo\n'})}, count
        if fragment:
            fragments += 1
            keeper = planned[0].split('is kept in ')[1].rstrip('.')
            assert open(f'{keeper}/{LATE}', encoding='utf-8').read() == 'two\n', count
        assert held(world, source) == {} and not list(world.home.rglob(store_move.JOURNAL))
        assert not list(world.home.rglob(f'*{store_move.TEMP_SUFFIX}'))
        assert main_tool.read(live(world, target).parent) == 'codex', count
    pytest.fail('more steps than expected')


@pytest.mark.parametrize('case', ('new', 'replaced'))
def test_target_written_just_before_the_placing_stays(tmp_path, monkeypatch, case):
    world = codex_first(tmp_path)
    if case == 'replaced':
        with monkeypatch.context() as patch:
            at(patch, stop, 'rename')
            assert arrive(world)[0] == 1
        put(world, OWN, {'private-names.txt': 'Robin Example\nmore\n'})

    def step(name, path):
        if name == 'place':
            assert max(len(each.name) for each in path.parent.glob(f'*{store_move.TEMP_SUFFIX}')) <= 16
            if path.name == 'private-names.txt':
                path.write_text('theirs\n', encoding='utf-8', newline='')
    monkeypatch.setattr(store_move, '_step', step)
    code, out = arrive(world)
    assert code == 0 and 'stays as it is: private-names.txt' in out, out
    assert held(world, CLAUDE)['private-names.txt'] == 'theirs\n'
    assert held(world, f'{ASIDE}/sinter')['private-names.txt'].startswith('Robin Example\n')


def test_target_written_during_the_move_is_never_replaced(tmp_path, monkeypatch):
    world = codex_first(tmp_path)
    at(monkeypatch, lambda path: put(world, CLAUDE, {'private-names.txt': 'other\n'}), 'check')
    code, out = arrive(world)
    assert code == 0 and 'stays as it is: private-names.txt' in out, out
    assert held(world, CLAUDE)['private-names.txt'] == 'other\n' and held(world, f'{ASIDE}/sinter') == DATA


@both_ways
def test_source_written_during_the_move_arrives(tmp_path, monkeypatch, direction):
    """Through a file held open across the rename."""
    world, _, target, aside = start(tmp_path, direction)
    changed = {LATE: 'one\ntwo\n', 'tests/new': 'x'}
    at(monkeypatch, lambda path: put(world, aside, changed), 'check')
    code, out = move(world, direction, '--apply')
    assert code == 0 and not clash_lines(out) and held(world, target, tuple(changed)) == changed, out


def test_original_used_again_takes_the_second_runs_lines(tmp_path, monkeypatch):
    world = both(tmp_path)
    with monkeypatch.context() as patch:
        at(patch, stop, 'renamed', 2)
        assert depart(world, '--apply')[0] == 1
    put(world, CLAUDE, {'knowledge/notes.json': '{"a": 2}'})
    at(monkeypatch, lambda path: put(world, LEFT, {'knowledge/notes.json': '{"a": 3}'}), 'check')
    code, out = by_name(world, '--apply')
    assert code == 0 and not clash_lines(out) and not live(world, f'{LEFT}-2').exists(), out
    assert held(world, OWN) == {**DATA, 'knowledge/notes.json': '{"a": 3}'}


def test_clash_keeps_the_target_and_names_the_other(tmp_path):
    world = codex_first(tmp_path)
    put(world, CLAUDE, {'private-names.txt': 'here first\n'})
    for more in ((), ('--apply',)):
        code, out = claude_install(world, '--machine', 'home', *more)
        assert code == 0 and 'stays as it is: private-names.txt' in out and 'Robin' not in out, out
    assert held(world, CLAUDE)['private-names.txt'] == 'here first\n' and held(world, f'{ASIDE}/sinter') == DATA


def test_half_arrival_then_departure_keeps_the_newer(tmp_path, monkeypatch):
    world = codex_first(tmp_path)
    with monkeypatch.context() as patch:
        at(patch, stop, 'rename')
        assert arrive(world)[0] == 1
    put(world, CLAUDE, {'tests/p/runs.jsonl': 'one\nnewer\n'})
    code, out = depart(world, '--apply')
    assert code == 0 and held(world, OWN) == {**DATA, 'tests/p/runs.jsonl': 'one\nnewer\n'}, out


def test_half_arrival_then_departure_keeps_the_newer_there(tmp_path, monkeypatch):
    """The own root got a line the stopped arrival had noted and not yet placed."""
    world = codex_first(tmp_path)
    placing = []

    def step(name, path):
        if name == 'compare':
            put(world, OWN, {LATE: 'one\ntwo\n'})
            placing.append(path)
        elif name == 'place' and placing:
            stop(path)
    with monkeypatch.context() as patch:
        patch.setattr(store_move, '_step', step)
        assert arrive(world)[0] == 1
    assert held(world, CLAUDE) == DATA
    code, out = depart(world, '--apply')
    assert code == 0 and held(world, OWN) == {**DATA, LATE: 'one\ntwo\n'} and held(world, LEFT) == DATA, out


def test_rename_refused_leaves_both_and_says_so(tmp_path, monkeypatch):
    world = codex_first(tmp_path)
    real = os.replace

    def replace(source, target):
        if str(source).endswith('.sinter'):
            raise PermissionError('in use')
        real(source, target)
    with monkeypatch.context() as patch:
        patch.setattr(os, 'replace', replace)
        patch.setattr(store_move.applying, 'REPLACE_PAUSE_SECONDS', 0)
        code, out = arrive(world)
    assert code == 1 and '.sinter is in use' in out and held(world, OWN) == held(world, CLAUDE) == DATA, out
    assert claude_install(world, '--apply')[0] == 0 and not live(world, '.sinter').exists()


@pytest.mark.parametrize('kind,place', (('database', f'{OWN}/knowledge/odd'), ('link', f'{OWN}/knowledge/odd'),
                                        ('link', '.sinter/moving.jsonl'), ('link', CLAUDE)))
def test_link_or_database_in_the_store_refuses(tmp_path, kind, place):
    world = codex_first(tmp_path)
    if kind == 'database':
        live(world, place).write_bytes(store_move.SQLITE_HEADER + b'x')
    else:
        link(live(world, place), tmp_path / 'elsewhere')
        put(world, place, {'theirs': 'theirs'})
    before = snapshot(world.home)
    code, out = arrive(world)
    assert code == 1 and f'{place} is a ' in out and out.rstrip().endswith('Nothing was written.'), out
    assert snapshot(world.home) == before


def test_one_name_in_two_cases_is_one_file_where_the_system_says_so(tmp_path):
    world = codex_first(tmp_path)
    put(world, CLAUDE, {'Tests/P/Runs.jsonl': 'theirs\n'})
    is_one = live(world, f'{CLAUDE}/{LATE}').is_file()
    code, out = arrive(world)
    assert code == 0 and len(clash_lines(out)) == is_one, out
    assert held(world, CLAUDE, (LATE, 'Tests/P/Runs.jsonl')) == {LATE: 'theirs\n' if is_one else 'one\n',
                                                                 'Tests/P/Runs.jsonl': 'theirs\n'}
    assert held(world, f'{ASIDE}/sinter') == DATA


def test_pi_failing_first_changes_nothing(tmp_path, monkeypatch):
    world = both(tmp_path)
    before = snapshot(world.home)
    with monkeypatch.context() as patch:
        patch.setattr(pi_session, 'uninstall_lines', lambda env, apply: (['Pi: failed'], True))
        code, out = depart(world, '--apply')
    assert code == 1 and 'Pi: failed' in out and snapshot(world.home) == before, out
    assert depart(world, '--apply')[0] == 0 and held(world, OWN) == DATA


def test_arrival_asks_codex_before_it_writes(tmp_path):
    world = codex_first(tmp_path)
    live(world, codex.AGENTS).write_text('changed by hand', encoding='utf-8')
    before = snapshot(world.home)
    for more in ((), ('--apply',)):
        code, out = move(world, 'arrival', *more)
        assert code == 1 and codex.AGENTS in out and out.rstrip().endswith('Nothing was written.'), out
    assert snapshot(world.home) == before


def test_uninstall_refuses_first_when_codex_could_not_install(tmp_path):
    world = both(tmp_path)
    live(world, codex.AGENTS).write_text('changed by hand', encoding='utf-8')
    before = snapshot(world.home)
    code, out = depart(world, '--apply')
    assert code == 1 and out.rstrip().endswith('Nothing was removed.') and snapshot(world.home) == before, out


@both_ways
def test_codex_pieces_rerun_in_the_same_apply(tmp_path, monkeypatch, direction):
    """Stopped in Codex's part, after the move: the named command finishes that too."""
    world = (codex_first if direction == 'arrival' else both)(tmp_path)
    with monkeypatch.context() as patch:
        stop_at(patch, AT_CODEX_RECORD)
        code, out = arrive(world) if direction == 'arrival' else depart(world, '--apply')
    assert code == 1 and "Codex's part is not done" in out and out.rstrip().endswith('Check: FAIL'), out
    code, out = claude_install(world, '--apply') if direction == 'arrival' else by_name(world, '--apply')
    files = own_root.load(world.home).files
    assert code == 0 and any(name.startswith('.sinter/') for name in files) == (direction == 'departure'), out
    assert held(world, CLAUDE if direction == 'arrival' else OWN) == DATA
    assert ('Left out: ' in out) == (direction == 'arrival'), out  # Claude Code's list lacks the skill


def test_departure_without_a_codex_record_moves_nothing(tmp_path):
    world = own_world(tmp_path, small=True)
    assert arrive(world)[0] == 0
    put(world, CLAUDE)
    code, out = depart(world, '--apply')
    assert code == 0 and held(world, CLAUDE) == DATA and not live(world, '.sinter').exists(), out
    code, out = by_name(world, '--apply')  # Codex's first install finds what was left
    assert code == 0 and held(world, OWN) == held(world, LEFT) == DATA, out


def test_data_in_several_folders_or_an_old_one_refuses(tmp_path):
    world = own_world(tmp_path, small=True)
    put(world, '.claude/cide')
    code, out = by_name(world, '--apply')
    assert code == 1 and '.claude/cide' in out and 'old version' in out, out
    put(world, '.claude-work/sinter')
    before = snapshot(world.home)
    code, out = by_name(world, '--apply')
    assert code == 1 and '.claude-work/sinter' in out and '.claude/cide' in out and 'Robin' not in out, out
    assert snapshot(world.home) == before


def test_late_state_in_the_old_root_is_seen_and_moved(tmp_path):
    world = both(tmp_path)
    assert store_move.two_homes(world.env) is None
    put(world, OWN, {'calls.jsonl': '{}'})
    assert store_move.two_homes(world.env) is None  # Sinter's own log is nobody's data
    put(world, OWN, {'tests/late': 'late'})
    assert 'Two Sinter homes' in world.run('status', '--harness', 'codex')[1]
    hook = subprocess.run([sys.executable, '-I', str(live(world, codex.HOOK_SCRIPT))], capture_output=True, text=True,
                          input=json.dumps({'hook_event_name': 'SessionStart', 'cwd': str(tmp_path)}), timeout=60)
    assert 'two Sinter homes' in hook.stdout, hook
    code, out = by_name(world, '--apply')
    assert code == 0 and held(world, CLAUDE, ('tests/late',)) == {'tests/late': 'late'}, out
    assert not live(world, '.sinter').exists() and store_move.two_homes(world.env) is None


def test_journal_lines_that_leave_the_folder_or_cannot_be_read_count_for_nothing(tmp_path):
    path = tmp_path / store_move.JOURNAL
    good = {'file': 'tests/a', 'sha': 'a' * 64}
    rows = [good, {**good, 'file': '../a'}, {**good, 'file': 'C:/a'}, {**good, 'file': '/a'}, {**good, 'sha': 1}, [], 7]
    path.write_bytes(b'\xff\n{"file"\n' + b''.join(json.dumps(row).encode() + b'\n' for row in rows))
    assert store_move._Journal(path).held == {'tests/a': ['a' * 64]}


def test_hook_and_move_agree_on_what_is_no_data():
    from sinterlib.publish_checks import _skill_module
    from sinterlib import update_check, update_notice
    text = (ROOT / 'harness/codex/codex_hook.py').read_text(encoding='utf-8')
    calls = _skill_module('sessions_calls').CALLS_FILE
    for name in (calls, f'{calls}.1', update_notice.CACHE, update_check.CHECK_LOCK, update_check.APPLY_LOCK,
                 store_move.TEMP_SUFFIX):
        assert f"'{name}'" in text


def test_account_folder_named_by_the_variable_departs(tmp_path):
    world = own_world(tmp_path, small=True)
    world.env['CLAUDE_CONFIG_DIR'] = str(world.home / '.claude-work')
    assert arrive(world)[0] == 0 and by_name(world, '--apply')[0] == 0
    put(world, '.claude-work/sinter')
    code, out = depart(world, '--apply')
    assert code == 0 and 'CLAUDE_CONFIG_DIR still names' in out and held(world, OWN) == DATA, out
    assert config.home_dir(world.env) == world.home


def test_late_fragment_never_replaces_the_history(tmp_path, monkeypatch):
    """Stopped once `tests` was renamed aside; a test run then makes a new short file in its old place."""
    world = both(tmp_path)
    put(world, CLAUDE, {LATE: 'one\ntwo\nthree\n'})
    with monkeypatch.context() as patch:
        at(patch, stop, 'renamed', 2)
        assert depart(world, '--apply')[0] == 1
    assert not live(world, f'{CLAUDE}/{LATE}').exists()
    put(world, CLAUDE, {LATE: 'four\n'})
    line = f'stays as it is: {LATE}. The other version is kept in {live(world, LEFT).as_posix()}-2.'
    for more in ((), ('--apply',)):
        code, out = by_name(world, *more)
        assert code == 0 and line in out and f'look at {LATE} there first' in out, out
        assert f'{live(world, LEFT).as_posix()}. You can delete it' in out, out
    assert held(world, OWN, (LATE,)) == held(world, LEFT, (LATE,)) == {LATE: 'one\ntwo\nthree\n'}
    assert held(world, f'{LEFT}-2', (LATE,)) == {LATE: 'four\n'}


def test_a_name_that_is_no_text_moves_and_is_printed_escaped(tmp_path):
    world = both(tmp_path)
    name = 'knowledge/caf\udce9.json'
    put(world, CLAUDE, {name: 'mine'})
    put(world, OWN, {name: 'here first'})
    for more in ((), ('--apply',)):
        code, out = depart(world, *more)
        assert code == 0 and r'stays as it is: knowledge/caf\udce9.json' in out, out
    assert held(world, OWN) == DATA and held(world, LEFT, (name,)) == {name: 'mine'}


class Killed(BaseException):
    """What no handler catches: a kill, a power cut."""


def test_killed_once_claude_code_is_gone_every_command_says_how_to_finish(tmp_path, monkeypatch, capsys):
    world = both(tmp_path)

    def die(move):
        raise Killed
    printed = []
    with monkeypatch.context() as patch:
        patch.setattr(store_move, 'apply', die)
        patch.setattr('builtins.print', lambda *words, **more: printed.append((words, more)))
        with pytest.raises(Killed):
            depart(world, '--apply')
    command = 'install --harness codex --apply'
    (first,), how = printed[0]
    assert first.startswith('If this stops') and command in first and how == {'flush': True}, printed
    before = snapshot(world.home)
    code, out = depart(world, '--apply')
    assert code == 1 and 'Codex is not finished' in out and command in out, out
    code, out = world.run('uninstall', now=NOW)
    assert code == 1 and 'Nothing was removed.' in out, out
    assert out.index(command) < out.index('uninstall --harness codex'), out
    code, out = world.run('status', '--harness', 'codex')
    assert code == 1 and command in out and out.rstrip().endswith('Check: FAIL') and 'Check: pass' not in out, out
    assert snapshot(world.home) == before
    code, out = by_name(world, '--apply')
    assert code == 0 and held(world, OWN) == DATA, out
    assert 'not finished' not in world.run('status')[1]


def test_folder_only_the_variable_finds_is_in_the_finish_command(tmp_path, monkeypatch):
    world, away = own_world(tmp_path, small=True), tmp_path / 'away'
    world.env['CLAUDE_CONFIG_DIR'] = str(away)
    assert arrive(world)[0] == 0 and by_name(world, '--apply')[0] == 0
    put(world, '../away/sinter')
    with monkeypatch.context() as patch:
        at(patch, stop, 'copy')
        code, out = depart(world, '--apply')
    said = f'set CLAUDE_CONFIG_DIR to {away.as_posix()}, then run '
    assert code == 1 and f'To finish: {said}' in out and out.count(said) == 2, out  # and before it began
    assert said in world.run('status', '--harness', 'codex')[1]
    with monkeypatch.context() as patch:
        stop_at(patch, AT_CODEX_RECORD)
        code, out = by_name(world, '--apply')
    assert code == 1 and held(world, OWN) == DATA, out
    account(world)
    assert by_name(world, '--apply')[0] == 0 and held(world, OWN) == DATA


@pytest.mark.parametrize('case', ('working', 'stopped'))
def test_terminal_without_the_variable_never_sends_codex_away_from_its_data(tmp_path, monkeypatch, case):
    world, away = own_world(tmp_path, small=True), tmp_path / 'away'
    world.env['CLAUDE_CONFIG_DIR'] = str(away)
    assert arrive(world)[0] == 0 and by_name(world, '--apply')[0] == 0
    put(world, '../away/sinter')
    if case == 'stopped':
        with monkeypatch.context() as patch:
            at(patch, stop, 'copy')
            assert depart(world, '--apply')[0] == 1
    del world.env['CLAUDE_CONFIG_DIR']
    for words in (('status', '--harness', 'codex'), ('uninstall',)):
        code, out = world.run(*words)
        assert code == 1 and 'Codex is not finished' not in out, out
        assert out.index('set CLAUDE_CONFIG_DIR to that folder first') < out.index('install --harness codex'), out


def test_originals_of_a_stopped_departure_are_named_by_their_own_path(tmp_path, monkeypatch):
    world = both(tmp_path)
    with monkeypatch.context() as patch:
        at(patch, stop, 'check')
        assert depart(world, '--apply')[0] == 1
    aside = f'{live(world, LEFT).as_posix()} ('
    assert aside in world.run('status', '--harness', 'codex')[1]
    put(world, '.claude-work/sinter')
    code, out = by_name(world, '--apply')
    assert code == 1 and aside in out and 'more than one folder' in out, out
    live(world, LEFT).rename(tmp_path / 'aside')
    code, out = by_name(world, '--apply')
    assert code == 0, out


def test_two_accounts(tmp_path):
    """The data went to one account's folder; Codex works from the other: said, and the way out ends."""
    world = codex_first(tmp_path)
    account(world, 'work')
    assert arrive(world)[0] == 0 and held(world, '.claude-work/sinter') == DATA
    world.env['CLAUDE_CONFIG_DIR'] = str(world.claude)
    line = f"Sinter's data is also in {live(world, '.claude-work/sinter').as_posix()} (tests, knowledge, private-names.txt)"
    said = [move(world, 'arrival'), arrive(world)]
    account(world)
    said += [by_name(world), by_name(world, '--apply'), world.run('status', '--harness', 'codex'),
             world.run('status', '--harness', 'claude')]
    for code, out in said:
        assert code == 0 and out.count(line) == 1, out
    code, out = depart(world, '--apply')
    assert code == 1 and '.claude-work. Codex would work from there next' in out, out
    account(world, 'work')
    code, out = depart(world, '--apply')
    assert code == 0 and held(world, '.claude-work/sinter') == DATA and 'stays there' in out, out
    account(world)
    main_tool.write(world.claude, 'codex')
    for more in ((), ('--apply',)):
        code, out = depart(world, *more)
        assert code == 0 and f'{world.claude.as_posix()} holds no data of yours' in out, out
    assert held(world, OWN) == held(world, '.claude-work/sinter-moved-20261216') == DATA
    assert main_tool.read(live(world, '.sinter')) == 'codex' and not main_tool.file(world.claude).exists()
    assert line not in world.run('status')[1]


def test_data_in_the_leaving_folder_and_another_refuses(tmp_path):
    world = both(tmp_path)
    put(world, '.claude-work/sinter')
    before = snapshot(world.home)
    code, out = depart(world, '--apply')
    assert code == 1 and 'Move that aside first' in out and '.claude-work/sinter' in out, out
    assert snapshot(world.home) == before


def test_account_beside_another_takes_nothing(tmp_path):
    world = both(tmp_path)
    put(world, OWN, {'tests/late': 'late'})
    account(world, 'work')
    code, out = arrive(world)
    assert code == 0 and held(world, OWN, ('tests/late',)) == {'tests/late': 'late'}, out
    assert held(world, '.claude-work/sinter', ('tests/late',)) == {}


def test_written_after_a_whole_departure_is_named_by_status(tmp_path):
    world = both(tmp_path)
    assert depart(world, '--apply')[0] == 0
    put(world, CLAUDE, {LATE: 'late\n'})
    code, out = world.run('status')
    line = next(line for line in out.splitlines() if "Sinter's data is also in" in line)
    assert '(tests)' in line and 'install --harness codex' in line, out
    code, out = by_name(world, '--apply')
    assert code == 0 and held(world, OWN) == DATA and clash_lines(out), out
    assert "Sinter's data is also in" not in out and "Sinter's data is also in" not in world.run('status')[1]


@both_ways
def test_a_move_names_the_hooks_command(tmp_path, direction):
    """Fault: a project's older hooks refuse every commit after a move, or once Codex's uninstall took the launcher,
    and nothing said what to run; or it is said more than once."""
    world = start(tmp_path, direction)[0]
    python = 'python' if sys.platform == 'win32' else 'python3'
    command = f'run this once in that project\'s folder: {python} "$HOME/.agents/sinter/run.py" sessions/privacy_hooks.py renew'
    for more in ((), ('--apply',)):
        code, out = move(world, direction, *more)
        assert code == 0 and out.count(command) == out.count('Git hooks:') == 1, out
    if direction == 'arrival':
        code, out = arrive(world)
        assert code == 0 and 'Git hooks:' not in out, out  # nothing moved
        for more in ((), ('--apply',)):
            code, out = world.run('uninstall', '--harness', 'codex', *more, now=NOW)
            assert code == 0 and out.count('Git hooks:') == 1, out
            assert f'{python} "{world.claude.as_posix()}/skills/sessions/privacy_hooks.py" renew' in out, out
        assert not live(world, own_root.LAUNCHER).exists()
