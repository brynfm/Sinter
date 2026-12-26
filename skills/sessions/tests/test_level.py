"""The usage level as sessions.py shows it: the record read, the plan hint and its keep, `account` and `register`."""
import dataclasses
import json
import sys
from datetime import timedelta

import pytest

import sessions
import sessions_accounts as accounts
import sessions_board
import sessions_level as level
from helpers import (
    NOW, SID_A, SID_C, START, alive, coordinated, coordinator_file, crew, me, patch_all,
    register_env)

NOW_MS = int(NOW.timestamp() * 1000)
DAY = {'date': '2026-10-06', 'state': 'open', 'atOnce': 3, 'granted': 0, 'pausedUntil': None}
FIRST, SECOND = '2026-10-09T15:00:00Z', '2026-10-12T08:00:00Z'  # two accounts' weekly resets
OPENED = []  # every path opened while a test listens
LISTENING = []


def _hear(event, args):
    if event == 'open' and LISTENING:
        OPENED.append(str(args[0]))


sys.addaudithook(_hear)  # a hook cannot be removed: idle unless LISTENING


@pytest.fixture
def claude(tmp_path):
    """~/.claude of the temp home: the one config folder, as on most machines."""
    folder = tmp_path / '.claude'
    install(folder, 'full')
    return folder


def install(folder, name, sinter='C:/Sinter'):
    record = {'sinter': sinter, **({} if name is None else {'level': name})}
    (folder / 'sinter').mkdir(parents=True, exist_ok=True)
    (folder / 'sinter' / 'installed.json').write_text(json.dumps(record), encoding='utf-8')


def env_of(folder):
    return {'CLAUDE_CONFIG_DIR': str(folder)}


def seen(resets, days_ago=0):
    at = sessions._stamp(NOW - timedelta(days=days_ago))
    return accounts.record_reading(accounts.accounts_path(), {'percentUsed': 40, 'resetsAt': resets}, None, at, None)


def request(resets, **body):
    done, said = accounts.apply_request(accounts.accounts_path(), {'anchor': accounts.anchor_of(resets), **body}, NOW)
    assert done, said


def track(resets, plan, days_ago=0):
    seen(resets, days_ago)
    request(resets, action='track', plan=plan)


def registry():
    return accounts.load(accounts.accounts_path())


def shown(folder):
    return level.board_level(env_of(folder), registry())


def board(root):
    env = me(root, sid=SID_C, pid=102)
    caller = sessions.find_caller(root, env)
    directory = sessions.build_directory(root, env, NOW, alive, caller=caller)
    return sessions.board_data(root, caller, directory, sessions.load_session_files(caller.root), NOW, alive, env)


def account_run(root, *words, **options):
    return sessions.run_account(root, me(root), NOW, list(words), state_of=alive, **options)


@pytest.mark.parametrize('text', [
    None, '', '{', '[]', '"full"', '{}', '{"level": ""}', '{"level": null}', '{"level": 3}', '{"level": ["full"]}',
    '{"level": "FULL"}', '{"level": "ultra"}'])
def test_a_record_without_a_known_level_gives_none(tmp_path, text):
    if text is not None:
        (tmp_path / 'installed.json').write_text(text, encoding='utf-8')
    assert level.installed_level(tmp_path) is None


def test_the_board_names_the_recorded_level(claude):
    for number, name in enumerate(level.LEVELS, 1):
        install(claude, name)
        assert shown(claude) == {'name': name, 'number': number, 'names': list(level.LEVELS), 'suggested': None,
                                 'hint': None, 'scope': 'Applies to every project on this machine.'}
    install(claude, None)
    assert (shown(claude)['name'], shown(claude)['number']) == (None, None)


def test_every_plan_has_a_level_and_a_larger_plan_never_a_lower_one():
    assert set(level.PLAN_LEVELS) == set(accounts.PLAN_SIZES)
    by_size = sorted(accounts.PLAN_SIZES, key=accounts.PLAN_SIZES.get)
    numbers = [level.LEVELS.index(level.PLAN_LEVELS[plan]) for plan in by_size]
    assert numbers == sorted(numbers)


def test_the_largest_tracked_plan_suggests_however_long_idle(claude):
    seen(FIRST)
    assert level.suggested(registry().accounts) is None  # not tracked
    track(SECOND, 'pro')
    assert level.suggested(registry().accounts) == 'economy'
    request(FIRST, action='track', plan='ultra')
    assert level.suggested(registry().accounts) == 'full'
    idle = [dataclasses.replace(item, last_seen='2026-01-01T00:00:00Z') if item.plan == 'ultra' else item
            for item in registry().accounts]
    assert level.suggested(idle) == 'full'
    planless = [dataclasses.replace(item, plan=None) if item.plan == 'ultra' else item for item in idle]
    assert level.suggested(planless) == 'economy'
    request(FIRST, action='retire')
    assert level.suggested(registry().accounts) == 'economy'


def test_a_plan_that_fits_another_level_gives_the_hint(claude):
    track(FIRST, 'pro')
    assert shown(claude)['hint'] == 'Your largest tracked plan is Pro: economy fits it.'
    install(claude, 'economy')
    assert shown(claude)['hint'] is None
    install(claude, None)
    assert (shown(claude)['suggested'], shown(claude)['hint']) == ('economy', None)


def test_extended_is_a_choice_a_full_sized_plan_never_questions(claude):
    install(claude, 'extended')
    track(FIRST, 'ultra')
    assert (shown(claude)['suggested'], shown(claude)['hint']) == ('full', None)
    request(FIRST, action='set', plan='max')
    assert shown(claude)['hint'] == 'Your largest tracked plan is Max: standard fits it.'


def test_several_config_folders_give_no_hint_and_say_whom_the_level_covers(tmp_path, claude):
    track(FIRST, 'pro')
    install(tmp_path / '.claude-work', 'standard')
    for folder, name in ((claude, 'full'), (tmp_path / '.claude-work', 'standard')):
        assert shown(folder) == {
            'name': name, 'number': level.LEVELS.index(name) + 1, 'names': list(level.LEVELS), 'suggested': None,
            'hint': None, 'scope': "Applies to every project opened with this Claude folder; other accounts' folders "
                                   'follow at their next install.'}


def test_a_config_folder_elsewhere_counts_as_several(tmp_path, claude):
    assert not level.several_folders(tmp_path, claude / 'sinter')
    assert level.several_folders(tmp_path, tmp_path / 'elsewhere' / 'sinter')


def test_a_kept_hint_returns_when_the_plan_or_the_level_changes(claude):
    track(FIRST, 'pro')
    assert level.keep_level(env_of(claude))[0]
    assert (shown(claude)['suggested'], shown(claude)['hint']) == ('economy', None)
    assert level.keep_level(env_of(claude))[0]  # one request applied twice
    request(FIRST, action='set', plan='max')
    assert shown(claude)['hint'] == 'Your largest tracked plan is Max: standard fits it.'
    request(FIRST, action='set', plan='pro')
    assert shown(claude)['hint'] is None
    install(claude, 'extended')
    assert shown(claude)['hint'] == 'Your largest tracked plan is Pro: economy fits it.'


def test_every_registry_write_keeps_the_kept_hint(claude):
    track(FIRST, 'pro')
    level.keep_level(env_of(claude))
    kept = registry().level_kept
    assert list(kept.values()) == [('full', 'economy')]
    path = accounts.accounts_path()
    seen(SECOND)  # record_reading
    assert registry().level_kept == kept
    fable = {'percentUsed': 5, 'resetsAt': FIRST}
    assert accounts.record_fable(path, fable, FIRST, sessions._stamp(NOW)) is not None
    assert registry().level_kept == kept
    request(FIRST, action='set', name='Mine')
    assert registry().level_kept == kept
    request(SECOND, action='moved', into=accounts.anchor_of(FIRST))
    assert registry().level_kept == kept


@pytest.mark.parametrize('kept', [None, [], 'x', {'a': 'full'}, {'a': ['full']}, {'a': ['full', 3]}])
def test_a_registry_with_no_readable_keep_still_reads_and_shows_the_hint(claude, kept):
    track(FIRST, 'pro')
    path = accounts.accounts_path()
    data = json.loads(path.read_text(encoding='utf-8'))
    assert 'levelKept' not in data
    if kept is not None:
        path.write_text(json.dumps({**data, 'levelKept': kept}), encoding='utf-8')
    assert accounts.load_for_write(path).level_kept == {}
    assert shown(claude)['hint'] is not None


def test_the_keep_command_writes_the_request_the_mod_applies(claude, capsys):
    crew(claude)
    coordinated(claude)
    coordinator_file(claude, SID_C, 102, START + 102, day=DAY, grants={})
    with pytest.raises(sessions.Refusal, match='No level hint to keep'):
        account_run(claude, 'keep-level')
    track(FIRST, 'pro')
    with pytest.raises(sessions.Refusal, match='takes nothing else'):
        account_run(claude, 'keep-level', plan='pro')
    before = accounts.accounts_path().read_bytes()
    assert account_run(claude, 'keep-level') == 0
    assert accounts.accounts_path().read_bytes() == before  # the mod's to write
    capsys.readouterr()
    assert sessions.run_requests(claude, me(claude, sid=SID_C, pid=102), NOW, state_of=alive) == 0
    reply = json.loads(capsys.readouterr().out)
    assert reply['ok'] and reply['said'].startswith('Level full kept')
    assert shown(claude)['hint'] is None


@pytest.mark.parametrize('body', [
    {'levelKeep': False}, {'levelKeep': 1}, {'levelKeep': ['full', 'economy']}, {'levelKeep': True, 'level': 'economy'},
    {'levelKeep': True, 'atOnce': 2}])
def test_a_keep_request_carries_no_value_and_nothing_beside_it(claude, capsys, body):
    crew(claude)
    coordinated(claude)
    coordinator_file(claude, SID_C, 102, START + 102, day=DAY, grants={})
    track(FIRST, 'pro')
    folder = sessions.find_caller(claude, me(claude)).root / '.claude' / 'session-roles' / 'dashboard' / 'requests'
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f'{NOW_MS}-a1b2.json').write_text(json.dumps({'at': NOW_MS, **body}), encoding='utf-8')
    capsys.readouterr()
    assert sessions.run_requests(claude, me(claude, sid=SID_C, pid=102), NOW, state_of=alive) == 0
    assert json.loads(capsys.readouterr().out)['ok'] is False
    assert registry().level_kept == {}


def test_account_says_the_level_first(claude, capsys):
    crew(claude)
    track(FIRST, 'pro')
    capsys.readouterr()
    assert account_run(claude) == 0
    assert capsys.readouterr().out.splitlines()[:2] == [
        'Level: full (3 of 4). Applies to every project on this machine. Change: python C:/Sinter/sinter.py profile '
        '--tier <name> --apply', 'Your largest tracked plan is Pro: economy fits it.']


@pytest.mark.parametrize('sinter, antigravity, change', [
    ('C:/My Projects/Sinter', False, 'python "C:/My Projects/Sinter/sinter.py" profile --tier <name> --apply'),
    ('C:/Sinter', True, 'python C:/Sinter/sinter.py profile --tier <name> --apply --harness antigravity')])
def test_the_change_command_pastes_and_changes_the_install_it_was_read_from(tmp_path, claude, monkeypatch, sinter, antigravity,
                                                                           change):
    scope = 'Applies to every project on this machine.'
    if antigravity:
        monkeypatch.setattr(level, 'antigravity_data_dir', lambda: tmp_path / '.gemini' / 'sinter')
        install(tmp_path / '.gemini', 'full', sinter)
        scope = 'Applies to every project opened with Antigravity.'
    else:
        install(claude, 'full', sinter)
    registry = accounts.load(accounts.accounts_path(env_of(claude)))
    assert level.account_level_lines(env_of(claude), registry) == [f'Level: full (3 of 4). {scope} Change: {change}']


def test_the_board_carries_the_level_on_accounts_and_on_codex(tmp_path, claude, monkeypatch):
    crew(claude)
    track(FIRST, 'ultra')
    entries = [{'tool': tool, 'key': tool, 'name': None, 'plan': None, 'windows': [], 'at': None, 'state': 'none',
                'near': False} for tool in ('codex', 'antigravity')]
    monkeypatch.setattr(sessions_board, 'board_other_tools', lambda env, now: [dict(item) for item in entries])
    data = board(claude)
    assert (data['level']['name'], data['accounts'][0]['level']) == ('full', 'full')
    assert [item.get('level', 'absent') for item in data['otherTools']] == [None, 'absent']  # no record there
    install(tmp_path / '.codex', 'standard')
    install(tmp_path / '.claude-work', 'economy')
    data = board(claude)
    assert data['accounts'][0]['level'] is None  # the registry does not say which folder it uses
    assert data['otherTools'][0]['level'] == 'standard'


def test_the_board_stands_when_the_level_cannot_be_read(claude, monkeypatch):
    crew(claude)
    track(FIRST, 'ultra')

    def broken(*arguments):
        raise RuntimeError('unreadable')
    monkeypatch.setattr(level, 'installed_level', broken)
    data = board(claude)
    assert data['level'] is None and data['accounts'][0]['level'] is None


def test_codex_level_opens_only_sinters_own_record(tmp_path):
    codex = tmp_path / '.codex'
    install(codex, 'standard')
    (codex / 'auth.json').write_text('{}', encoding='utf-8')
    data = {'accounts': [], 'otherTools': [{'tool': 'codex'}]}
    OPENED.clear()
    LISTENING.append(True)
    try:
        level.add_levels(data, env_of(tmp_path / '.claude'), accounts.Registry())
    finally:
        LISTENING.clear()
    assert data['otherTools'] == [{'tool': 'codex', 'level': 'standard'}]
    under_codex = [path for path in OPENED if '.codex' in path]
    assert under_codex == [str(codex / 'sinter' / 'installed.json')]


@pytest.mark.parametrize(('name', 'statuses', 'line'), [
    ('economy', ('idle', 'busy', 'busy'), 'Level economy: 2 other session(s) working here. Each working session is '
                                          'the largest share of usage; allowed.'),
    ('standard', ('busy', 'busy', 'idle'), 'Level standard: 1 other session(s) working here. Each working session is '
                                           'the largest share of usage; allowed.'),
    ('standard', ('busy', 'idle', 'idle'), None),  # only this session
    ('full', ('idle', 'busy', 'busy'), None), ('extended', ('idle', 'busy', 'busy'), None),
    (None, ('idle', 'busy', 'busy'), None)])
def test_register_says_at_the_smaller_levels_that_others_work(claude, capsys, monkeypatch, name, statuses, line):
    install(claude, name)
    crew(claude, statuses)
    build = sessions.build_directory  # register checks for real processes: the crew's are made up
    patch_all(monkeypatch, 'build_directory', lambda *args, **options: build(*args, **{**options, 'state_of': alive}))
    assert sessions.run_register(claude, register_env(claude, sid=SID_A, pid=100), NOW, 'Guns.', state_of=alive) == 0
    said = [text for text in capsys.readouterr().out.splitlines() if text.startswith('Level ')]
    assert said == ([] if line is None else [line])
