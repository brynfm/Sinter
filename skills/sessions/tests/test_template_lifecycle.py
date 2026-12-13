"""A verified project starter suggests a staged roster. Only explicit registrations fill it."""
import json
from pathlib import Path


def test_verified_starter_through_first_tests_registration(tmp_path, monkeypatch, capsys, privacy_git):
    import sessions
    import sessions_agreement
    from helpers import NOW, SID_A, SID_B, alive, cli, project, register_env, write_record
    from sessions_base import board_page
    from sessions_files import load_session_files

    monkeypatch.syspath_prepend(str(Path(sessions.__file__).resolve().parents[2] / 'new-project' / 'skill'))
    monkeypatch.delenv('SINTER_ORG_STACKS', raising=False)
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(tmp_path))
    monkeypatch.setattr(sessions.sessions_setup, 'keep_conversations', lambda *args, **kwargs: None)
    import project_templates as starter

    folder = project(tmp_path, 'river', set_up=False)
    monkeypatch.chdir(folder)
    env = {'CLAUDE_CONFIG_DIR': str(tmp_path)}
    note = folder / 'SINTER-START.md'
    original = starter.brief(starter.GAME, 'claude', folder.name, env)
    note.write_bytes(original.replace(b'Coordinator preference `claude`', b'Coordinator preference `pi`'))
    assert starter.main(['--inspect', '--json']) == 2
    assert not capsys.readouterr().out
    note.write_bytes(original)
    assert starter.main(['--inspect', '--json']) == 0
    verified = json.loads(capsys.readouterr().out)
    assert verified['action'] == 'verified' and verified['template']['id'] == 'game'
    assert verified['coordinator'] == 'claude'
    assert {item['role'] for item in verified['review']} == {'Security', 'Backup', 'Tests', 'Project manager'}
    assert list(folder.iterdir()) == [note]

    # Model the approved survey decision separately. The note alone cannot set up a team.
    setup = ('setup', '--user', 'Robin', '--coordinator', '--staged-roles')
    assert cli(tmp_path, *setup, '--dry-run') == 0
    assert 'Role plan: staged-v1' in capsys.readouterr().out
    assert list(folder.iterdir()) == [note]
    assert cli(tmp_path, *setup) == 0
    agreement = folder / sessions.AGREEMENT
    initial = agreement.read_text(encoding='utf-8')
    assert sessions_agreement.staged_roles(initial) and not sessions_agreement.project_part_present(initial)
    assert not load_session_files(folder)

    def check_ready(coordinator, page, fixes, *, tests='planned', state_of=alive):
        capsys.readouterr()
        code = sessions.run_ready(tmp_path, env, True, state_of=state_of)
        assert code == (1 if fixes else 0)
        assert json.loads(capsys.readouterr().out) == {
            'coordinator': coordinator, 'page': page, 'fixes': fixes,
            'roles': {'coordinator': 'missing' if coordinator == 'missing' else 'registered',
                      'tests': tests, 'security': 'planned', 'backup': 'planned', 'pm': 'optional'},
        }

    check_ready('missing', 'missing', [sessions.FIX_COORDINATOR, sessions.FIX_PAGE])
    write_record(tmp_path, 100, SID_A, cwd=str(folder), name='river lead')
    assert sessions.run_register(tmp_path, register_env(tmp_path, SID_A, 100), NOW, 'Coordinates the game.',
                                 coordinator=True, state_of=alive) == 0
    check_ready('running', 'missing', [sessions.FIX_PAGE])

    # Readiness checks page presence. Supply just that file, without launching a publisher.
    page = board_page(folder)
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_text('<html></html>', encoding='utf-8')

    # The first design fill comes after Coordinator registration and must keep the staged roster.
    part = tmp_path / 'brief.md'
    part.write_text('Done means the river crossing is playable.', encoding='utf-8')
    assert cli(tmp_path, 'setup', '--project-part', str(part)) == 0
    filled = agreement.read_text(encoding='utf-8')
    assert sessions_agreement.staged_roles(filled) and sessions_agreement.project_part_present(filled)
    assert part.read_text(encoding='utf-8') in filled
    check_ready('not running', 'present', [sessions.FIX_COORDINATOR], state_of=lambda *_: sessions.State.GONE)
    check_ready('running', 'present', [])
    assert set(load_session_files(folder)) == {SID_A}

    write_record(tmp_path, 200, SID_B, cwd=str(folder), name='river checks')
    assert sessions.run_register(tmp_path, register_env(tmp_path, SID_B, 200), NOW, 'Checks the first crossing.',
                                 role='tests', state_of=alive) == 0
    check_ready('running', 'present', [], tests='registered')
    assert set(load_session_files(folder)) == {SID_A, SID_B}
    assert note.read_bytes() == original
