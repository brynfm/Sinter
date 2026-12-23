"""uninstall --harness codex (j636 spec §Uninstall; plan review I4, M6): from the record alone, in order hooks.json,
guard folder, AGENTS.md (own.md back, else gone), recorded skill folders, ~/.codex/sinter. Every check runs before the
first removal; a refusal removes nothing. Confined: home, Claude config and CODEX_HOME under tmp_path."""
import json
import re
import shutil
from datetime import datetime
from pathlib import Path

import pytest

from helpers import ROOT
from sinterlib import antigravity, codex, config
from sinterlib import apply as applying
from sinterlib import plan as planning
from test_codex_install import INTERPRETER, NOW, ROOT_VARIABLES, SURFACE, codex_world, install, make_link, snapshot

MINE = b'# Mine\n\nMy own Codex text.\n'
OUTSIDE = ('.claude/settings.json', '.codex/../.ssh/x', 'C:/x', '/etc/x', '.codex\\..\\x', '.codex/worktrees/a/x')


@pytest.fixture(autouse=True)
def confined(tmp_path, monkeypatch):
    for name in ROOT_VARIABLES:
        monkeypatch.setenv(name, str(tmp_path / 'home'))
    monkeypatch.delenv('CODEX_HOME', raising=False)
    monkeypatch.delenv('CLAUDE_CONFIG_DIR', raising=False)
    monkeypatch.setattr(codex, 'find_interpreter', lambda command: INTERPRETER)
    monkeypatch.setattr(codex, 'interpreter_present', lambda path: True)  # INTERPRETER is a stand-in path
    monkeypatch.setattr(antigravity, 'validate', lambda root: [])


def module():
    from sinterlib import codex_uninstall  # here: a missing module fails each test at run time, not collection
    return codex_uninstall


def installed(tmp_path, agents: bytes | None = None):
    world = codex_world(tmp_path)
    if agents is not None:
        plant(world, codex.AGENTS, agents)
    code, out = install(world, '--apply')
    assert code == 0, out
    return world


def plant(world, rel: str, data: bytes) -> Path:
    path = world.home / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def uninstall(world, *more):
    return world.run('uninstall', '--harness', 'codex', *more, now=NOW)


def calls_recorded(monkeypatch, fail: str | None = None) -> list:
    """Replace the module's remover and writer: each call -> (verb, home-relative path); `fail` raises there."""
    calls, real_remove, real_restore = [], module()._remove, module()._restore

    def remove(path):
        calls.append(('remove', path))
        if fail is not None and path.as_posix().endswith(fail):
            raise OSError(f'locked: {path.name}')
        real_remove(path)

    def restore(path, data):
        calls.append(('restore', path))
        real_restore(path, data)
    monkeypatch.setattr(module(), '_remove', remove)
    monkeypatch.setattr(module(), '_restore', restore)
    return calls


def relative(world, calls) -> list:
    return [(verb, path.relative_to(world.home).as_posix()) for verb, path in calls]


def test_uninstall_order(tmp_path, monkeypatch):
    world = installed(tmp_path)
    assert (world.home / codex.LAUNCHED_ID).is_file()  # S1 install state: the launcher's hash record
    calls = calls_recorded(monkeypatch)
    code, out = uninstall(world, '--apply')
    assert code == 0, out
    assert not (world.home / codex.LAUNCHED_ID).exists()
    assert relative(world, calls) == [('remove', '.codex/hooks.json'), ('remove', '.codex/sinter/guard'),
                                      ('remove', '.codex/AGENTS.md'), ('remove', '.agents/skills/knowledge'),
                                      ('remove', '.agents/skills/sinter-check'),
                                      ('remove', '.agents/skills/sinter-roles'), ('remove', '.codex/sinter')], out
    assert [path.relative_to(world.home).as_posix() for _, path in module().steps(world.home, planning.Record(
        files={'.agents/skills/knowledge/SKILL.md': 'x', codex.HOOKS: 'x'}))] == [
        '.codex/hooks.json', '.codex/sinter/guard', '.codex/AGENTS.md', '.agents/skills/knowledge', '.codex/sinter']


def test_own_md_edits_restored(tmp_path):
    world = installed(tmp_path, agents=MINE)
    edited = MINE + b'\nAdded after the install.\n'
    plant(world, codex.OWN_FILE, edited)
    code, out = uninstall(world, '--apply')
    assert code == 0, out
    assert (world.home / codex.AGENTS).read_bytes() == edited
    assert not (world.home / '.codex' / 'sinter').exists()


def test_no_own_md_deletes_agents(tmp_path):
    world = installed(tmp_path)
    kept = {rel: plant(world, rel, f'{rel} of yours\n'.encode()) for rel in
            ('.codex/config.toml', '.codex/auth.json', '.codex/history.jsonl', '.codex/sessions/a.jsonl',
             '.codex/worktrees/a/x')}
    code, out = uninstall(world, '--apply')
    assert code == 0, out
    assert not (world.home / codex.AGENTS).exists() and not (world.home / codex.HOOKS).exists()
    assert not (world.home / '.codex' / 'sinter').exists()
    assert all(path.read_bytes() == f'{rel} of yours\n'.encode() for rel, path in kept.items())
    skills = world.home / '.agents' / 'skills'
    assert skills.is_dir() and not any(skills.iterdir())


def test_uninstall_after_sandbox_verdict(tmp_path):
    """$sinter-check ran, a later --apply kept its sandbox verdict: uninstall still removes ~/.codex/sinter whole."""
    world = installed(tmp_path)
    marks = {SURFACE: {'tried': datetime.now().astimezone().isoformat(), 'cwd': str(tmp_path)}}
    plant(world, codex.PROOF_ID, json.dumps({'surfaces': {}, 'sandbox': marks}).encode('utf-8'))
    plant(world, codex.PROBE_HOME_FILE, b'sinter')  # the probe wrote outside its workspace: "does NOT hold"
    code, out = install(world, '--apply')
    assert code == 0 and (world.home / codex.VERDICTS_ID).is_file(), out
    code, out = uninstall(world, '--apply')
    assert code == 0, out
    assert not (world.home / '.codex' / 'sinter').exists()


def test_failed_step_stops(tmp_path, monkeypatch):
    world = installed(tmp_path, agents=MINE)
    calls_recorded(monkeypatch, fail='.codex/sinter/guard')
    code, out = uninstall(world, '--apply')
    assert code == 1, out
    assert '.codex/sinter/guard' in out.splitlines()[-1] and 'locked' in out, out
    assert (world.home / codex.AGENTS).read_bytes() != MINE  # step 3 not run: still Sinter's file
    assert (world.home / '.agents/skills/knowledge/SKILL.md').is_file()
    assert (world.home / '.codex/sinter/installed.json').is_file()
    assert not (world.home / codex.HOOKS).exists()


def test_rerun_after_stop_finishes(tmp_path, monkeypatch):
    world = installed(tmp_path, agents=MINE)
    with monkeypatch.context() as patch:
        calls_recorded(patch, fail='.agents/skills/knowledge')  # stops after AGENTS.md got own.md back
        code, out = uninstall(world, '--apply')
    assert code == 1 and (world.home / codex.AGENTS).read_bytes() == MINE, out
    code, out = uninstall(world, '--apply')
    assert code == 0, out
    assert (world.home / codex.AGENTS).read_bytes() == MINE
    assert not (world.home / '.agents/skills/knowledge').exists() and not (world.home / '.codex/sinter').exists()


def add_record_id(world, item_id: str) -> None:
    path = world.home / '.codex/sinter/installed.json'
    data = json.loads(path.read_text(encoding='utf-8'))
    data['files'][item_id] = '0' * 64
    path.write_text(json.dumps(data), encoding='utf-8')


@pytest.mark.parametrize('item_id', OUTSIDE)
def test_record_id_outside_refused(tmp_path, item_id):
    world = installed(tmp_path)
    add_record_id(world, item_id)
    before = snapshot(tmp_path)
    for more in ((), ('--apply',)):
        code, out = uninstall(world, *more)
        assert code == 1 and item_id in out and 'Nothing was removed.' in out, out
    assert snapshot(tmp_path) == before


def test_link_refused_before_delete(tmp_path):
    world = installed(tmp_path)
    clone = tmp_path / 'clone' / 'skills'
    shutil.move(str(world.home / '.agents' / 'skills'), str(clone))
    make_link(clone, world.home / '.agents' / 'skills')
    before = snapshot(clone)
    code, out = uninstall(world, '--apply')
    assert code == 1 and 'is a symbolic link or junction' in out and 'Nothing was removed.' in out, out
    assert (world.home / codex.HOOKS).is_file()
    assert snapshot(clone) == before


def test_changed_file_refused(tmp_path):
    world = installed(tmp_path)
    hooks = world.home / codex.HOOKS
    data = json.loads(hooks.read_text(encoding='utf-8'))
    data['hooks']['PreToolUse'].append({'hooks': [{'type': 'command', 'command': 'my-hook'}]})
    hooks.write_text(json.dumps(data), encoding='utf-8')
    before = snapshot(tmp_path)
    code, out = uninstall(world, '--apply')
    assert code == 1 and '.codex/hooks.json' in out and 'Nothing was removed.' in out, out
    assert snapshot(tmp_path) == before


def test_unrecorded_file_refused(tmp_path):
    world = installed(tmp_path)
    notes = plant(world, '.agents/skills/knowledge/notes.md', b'mine\n')
    plant(world, '.agents/skills/knowledge/__pycache__/x.cpython-313.pyc', b'cache')  # a cache is not the owner's
    before = snapshot(tmp_path)
    code, out = uninstall(world, '--apply')
    assert code == 1 and '.agents/skills/knowledge/notes.md' in out and 'x.cpython' not in out, out
    assert snapshot(tmp_path) == before
    notes.unlink()
    plant(world, '.codex/sinter/x.txt', b'mine\n')
    before = snapshot(tmp_path)
    code, out = uninstall(world, '--apply')
    assert code == 1 and '.codex/sinter/x.txt' in out and 'Nothing was removed.' in out, out
    assert snapshot(tmp_path) == before


def test_plan_writes_nothing(tmp_path):
    world = installed(tmp_path, agents=MINE)
    before = snapshot(tmp_path)
    code, out = uninstall(world)
    assert code == 0, out
    assert snapshot(tmp_path) == before
    for shown in ('.codex/hooks.json', '.codex/sinter/guard/', '.codex/AGENTS.md', '.agents/skills/knowledge/',
                  '.codex/sinter/', 'own.md', '--harness codex --apply'):
        assert shown in out, shown


def test_backup_never_holds_settings(tmp_path, monkeypatch):
    world = installed(tmp_path)
    plant(world, 'settings.json', b'{"mine": true}\n')
    seen = []
    real_backup = applying._backup

    def backup(ctx, items, now, first=False):
        seen.append(ctx)
        return real_backup(ctx, items, now, first)
    monkeypatch.setattr(applying, '_backup', backup)
    calls_recorded(monkeypatch, fail='.codex/sinter')  # the last step fails: the backup stays to be read
    code, out = uninstall(world, '--apply')
    assert code == 1, out
    assert [getattr(ctx, 'harness', None) for ctx in seen] == [config.CODEX]
    backups = world.home / '.codex' / 'sinter' / 'backup'
    held = {path.relative_to(backups).as_posix().split('/', 1)[1] for path in backups.rglob('*') if path.is_file()}
    assert codex.HOOKS in held and codex.AGENTS in held
    assert not any(name.endswith('settings.json') for name in held), held


def test_uninstall_harness_flag(tmp_path):
    world = installed(tmp_path)
    code, out = uninstall(world)
    assert code == 0 and out.startswith('Uninstall Sinter for Codex'), out
    before = {name: snapshot(world.home / name) for name in ('.codex', '.agents')}
    for more in ((), ('--apply',)):
        world.run('uninstall', *more, now=NOW)
    assert {name: snapshot(world.home / name) for name in ('.codex', '.agents')} == before
    code, out = world.run('uninstall', '--harness', 'antigravity', now=NOW)
    assert code == 1 and config.CLAUDE_ONLY.format(what='uninstall') in out, out


def codex_section() -> str:
    text = (ROOT / 'INSTALL.md').read_text(encoding='utf-8')
    return text.split('## OpenAI Codex', 1)[1].split('\n## ', 1)[0]


def test_install_md_step_4_is_proof():
    step = next(line for line in codex_section().splitlines() if line.startswith('4. '))
    assert '`$sinter-check`' in step and 'refus' in step, step  # the probe skill proves the hook per surface


def test_install_md_codex_lines():
    section = ' '.join(codex_section().split())  # wrapped lines read as one
    assert 'uninstall --harness codex' in section
    assert ('a later reinstall of the same hook may run without a new trust prompt (UNCONFIRMED: depends on what '
            "Codex's trust hash covers); remove the trust in Codex if wanted") in section
    assert 'Set SINTER_ROLE_FENCE in the shell before starting codex; never paste it into a chat.' in section
    assert chr(0x2014) not in section and 'C:/Users' not in section
    assert not re.search(r'\bj\d{3}\b', section)


def test_slow_hook_sleeps_past_timeout(monkeypatch):
    import importlib.util
    spec = importlib.util.spec_from_file_location('slow_hook', ROOT / 'harness' / 'codex' / 'probes' / 'slow_hook.py')
    probe = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(probe)
    template = json.loads((ROOT / 'harness' / 'codex' / 'hooks.json').read_text(encoding='utf-8'))
    timeout = template['hooks']['PreToolUse'][0]['hooks'][0]['timeout']
    slept = []
    monkeypatch.setattr(probe.time, 'sleep', slept.append)
    assert probe.main() == 0
    assert slept == [timeout + probe.PAST_TIMEOUT_SECONDS] and probe.PAST_TIMEOUT_SECONDS > 0
