"""`sinter.py profile` at its seam: the read-only print, and --tier's one list write followed by install.
Confined (conftest CONFINED_PREFIXES): every home root under a temp folder; every main() call names a temp Sinter
(machines/, rules/ with a copy of the real agents texts, settings/), never this clone."""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

from helpers import ROOT, installer
from sinterlib import apply, config, extensions, harness, on_demand, plan, profile_tier, update_check
from sinterlib.old_names import OLD_STATE

NOW = datetime(2026, 12, 19, 10, 0, 0)
KIND = {'system': 'windows', 'root': '{home}/dev', 'python': 'python', 'install': 'files', 'skills': [],
        'third_party': [], 'rules': ['profile', 'agents'], 'settings': {}}


class Rig:
    def __init__(self, roots, rules=('profile', 'agents')):
        self.base = roots.base
        self.sinter = roots.base / 'Sinter'
        for folder in ('machines', on_demand.SOURCE, 'settings'):
            (self.sinter / folder).mkdir(parents=True)
        for source in ('rules/agents.md', f'{on_demand.SOURCE}/agents.md'):
            shutil.copy2(ROOT / source, self.sinter / source)
        (self.sinter / 'rules' / 'one.md').write_text('# One\n\nText.\n', encoding='utf-8')
        (self.sinter / 'settings' / 'shared.json').write_text('{}', encoding='utf-8')
        shutil.copytree(ROOT / 'settings' / 'levels', self.sinter / 'settings' / 'levels')
        self.kind = self.sinter / 'machines' / 'home.json'
        self.kind.write_text(json.dumps({**KIND, 'rules': list(rules)}, indent=2), encoding='utf-8')
        self.overlay = self.sinter / config.LOCAL_LIST_DEFAULT
        self.env = dict(roots.env)
        self.claude = Path(self.env['CLAUDE_CONFIG_DIR'])
        self.copy = self.claude / 'sinter' / 'machine.json'

    def record(self, machine, **more):
        path = self.claude / 'sinter' / 'installed.json'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({'machine': machine, 'sinter': config.posix(self.sinter), **more}), encoding='utf-8')

    def level(self) -> str:
        return plan.load_record(self.claude).level

    def list(self, tier) -> bytes:
        return self.write(self.overlay, {'base': 'home', 'profile': {'tier': tier}})

    def live(self) -> tuple:
        return read(self.claude / 'settings.json'), self.agents_text().read_text(encoding='utf-8')

    def agents_text(self) -> Path:
        return self.claude / on_demand.CLAUDE_FOLDER / 'agents.md'

    def edit_claude_md(self):
        path = self.claude / config.CLAUDE_MD
        path.write_bytes(path.read_bytes() + b'\nMine.\n')

    def write(self, path: Path, data) -> bytes:
        path.parent.mkdir(parents=True, exist_ok=True)
        text = data if isinstance(data, str) else json.dumps(data, indent=2)
        path.write_text(text, encoding='utf-8')
        return path.read_bytes()

    def snapshot(self) -> dict:
        return {path: path.read_bytes() for path in sorted(self.base.rglob('*')) if path.is_file()}

    def run(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = installer().main(list(argv), env=self.env, sinter_dir=self.sinter, now=NOW,
                                    python_ok=lambda command: True)
        return code, out.getvalue()

    def rules(self):
        record = plan.load_record(self.claude)
        context = config.load(self.sinter, self.env, record.machine, record)
        return config.assemble_rules(context) + b''.join(want.data for want in on_demand.files(context).values())


@pytest.fixture
def rig(confine_roots, monkeypatch):
    monkeypatch.setattr(extensions, 'apply', lambda *args: ([], True))  # never an editor's command line
    return Rig(confine_roots)


@pytest.fixture
def installed(rig):
    """A machine installed at `standard`, by profile itself."""
    rig.record('home')
    code, out = rig.run('profile', '--tier', 'standard', '--apply')
    assert code == 0 and rig.level() == 'standard', out
    return rig


def read(path: Path):
    return json.loads(path.read_text(encoding='utf-8'))


# --- read only ---

def test_show_a_local_copy_names_it_and_each_rendered_field(rig):
    rig.record('local')
    rig.write(rig.copy, {**KIND, 'profile': {'tier': 'full', 'reviews_code': False, 'languages': ['Python', 'Rust']}})
    before = rig.snapshot()
    code, out = rig.run('profile')
    assert code == 0, out
    assert f'Profile from {config.posix(rig.copy)}:' in out
    assert '- tier: full -> Plan tier: full: use that row set.' in out
    assert '- reviews_code: false -> The user does not write or review code' in out
    assert '- languages: Python, Rust -> Languages the user knows: Python, Rust.' in out
    assert rig.snapshot() == before


def test_show_a_kind_with_its_overlay_names_both(rig):
    rig.record('home')
    rig.write(rig.overlay, {'base': 'home', 'profile': {'tier': 'standard', 'reviews_code': True}})
    code, out = rig.run('profile')
    assert code == 0, out
    assert f'Profile from machines/home.json + {config.posix(rig.overlay)}:' in out
    assert '- tier: standard -> Plan tier: standard' in out and '- reviews_code: true -> The user reads code.' in out


def test_show_a_kind_alone_gives_the_generic_lines(rig):
    rig.record('home')
    code, out = rig.run('profile')
    assert code == 0, out
    assert '- tier: not set -> Plan tier: standard' in out and 'Both row sets stay' in out
    assert '- reviews_code: not set -> Unknown whether the user reviews code' in out
    assert f'- languages: not set -> {config.GENERIC_LANGUAGES_LINE}' in out


def test_show_without_the_agents_rule_says_the_tier_is_unused(confine_roots):
    rig = Rig(confine_roots, rules=('profile', 'one'))
    rig.record('home')
    code, out = rig.run('profile')
    assert code == 0 and '- tier: not set (unused: no agents rule)' in out, out


# --- --tier ---

def test_a_kind_alone_gets_a_new_overlay(rig):
    rig.record('home')
    kind = rig.kind.read_bytes()
    code, out = rig.run('profile', '--tier', 'full', '--apply')
    assert code == 0, out
    assert rig.kind.read_bytes() == kind
    assert read(rig.overlay) == {'base': 'home', 'profile': {'tier': 'full'}}
    assert f'tier: not set -> full in {config.posix(rig.overlay)} (created)' in out
    assert profile_tier.SHARED_OVERLAY in out
    rules = rig.rules()  # a marker at a line start heads its row set; the shared text names both tiers inline
    assert b'\n' + config.TIER_MARKERS['full'] in rules and b'\n' + config.TIER_MARKERS['standard'] not in rules


@pytest.mark.parametrize('ending', ['ended', 'cut off'])
def test_a_plan_is_for_the_new_level_and_writes_nothing(installed, monkeypatch, ending):
    """The list too, at every moment: an install by anyone else in between would set the level."""
    before, listed, seen = installed.snapshot(), installed.overlay.read_bytes(), []
    build = plan.build

    def planned(*args):
        seen.append(installed.overlay.read_bytes() == listed)
        if ending == 'cut off':
            raise KeyboardInterrupt
        return build(*args)
    monkeypatch.setattr(plan, 'build', planned)
    if ending == 'cut off':
        with pytest.raises(KeyboardInterrupt):
            installed.run('profile', '--tier', 'full')
    else:
        code, out = installed.run('profile', '--tier', 'full')
        assert code == 0 and out.startswith(profile_tier.PLAN_ONLY + '\ntier: standard -> full in '), out
        assert f'{on_demand.CLAUDE_FOLDER}/agents.md' in out, out
        assert 'Write it: sinter.py profile --tier full --apply (' in out and 'sinter.py install --machine' not in out
    assert seen == [True] and installed.snapshot() == before
    monkeypatch.setattr(plan, 'build', build)
    assert installed.run('install', '--apply')[0] == 0 and installed.level() == 'standard'


def test_a_plan_with_an_edited_file_names_a_route_that_works(installed):
    installed.edit_claude_md()
    code, out = installed.run('profile', '--tier', 'full')
    assert code == 0 and 'Settle these first, at the level set now: sinter.py install --apply' in out, out
    code, out = installed.run('install', '--apply', '--discard', 'CLAUDE.md')
    assert code == 0 and installed.level() == 'standard', out
    code, out = installed.run('profile', '--tier', 'full', '--apply')
    assert code == 0 and installed.level() == 'full', out


@pytest.mark.parametrize('foreign', ['{"base": "other"}', '[]', '{"root": "x"}', 'not json'])
def test_a_foreign_local_list_on_a_kind_is_refused(rig, foreign):
    rig.record('home')
    rig.write(rig.overlay, foreign)
    before = rig.snapshot()
    code, out = rig.run('profile', '--tier', 'full')
    assert code == 1 and out.startswith('Refused: ') and config.posix(rig.overlay) in out, out
    assert rig.snapshot() == before


def test_an_overlay_keeps_its_other_keys_and_order(rig):
    rig.record('home')
    rig.write(rig.overlay, {'base': 'home', 'root': '{home}/mine', 'profile': {'reviews_code': True, 'tier': 'standard'},
                            'skills_add': []})
    kind = rig.kind.read_bytes()
    code, out = rig.run('profile', '--tier', 'full', '--apply')
    assert code == 0, out
    data = read(rig.overlay)
    assert list(data) == ['base', 'root', 'profile', 'skills_add']
    assert data['profile'] == {'reviews_code': True, 'tier': 'full'} and rig.kind.read_bytes() == kind
    assert 'Way back: python sinter.py profile --tier standard --apply' in out


def test_a_local_copy_and_its_matching_source_are_both_written(rig):
    rig.record('local')
    own = {'base': 'home', 'python': 'python', 'profile': {'tier': 'standard', 'languages': ['Go']}}
    rig.write(rig.copy, own)
    rig.write(rig.overlay, own)
    code, out = rig.run('profile', '--tier', 'full', '--apply')
    assert code == 0, out
    for path in (rig.copy, rig.overlay):
        assert read(path) == {**own, 'profile': {'tier': 'full', 'languages': ['Go']}}
        assert f'tier: standard -> full in {config.posix(path)}' in out
    assert 'still says' not in out


def test_a_local_copy_whose_source_differs_warns_and_leaves_the_source(rig):
    rig.record('local')
    rig.write(rig.copy, {**KIND, 'profile': {'tier': 'standard'}})
    source = rig.write(rig.overlay, {'base': 'home', 'profile': {'tier': 'full'}})
    code, out = rig.run('profile', '--tier', 'full', '--apply')
    assert code == 0, out
    assert read(rig.copy)['profile'] == {'tier': 'full'} and rig.overlay.read_bytes() == source
    assert profile_tier.SOURCE_DIFFERS.format(old='standard') in out


def test_the_same_tier_writes_nothing(rig):
    rig.record('home', level='full')
    rig.write(rig.overlay, {'base': 'home', 'profile': {'tier': 'full'}})
    before = rig.snapshot()
    code, out = rig.run('profile', '--tier', 'full')
    assert (code, out.strip()) == (0, 'The tier is already full: nothing written.')
    assert rig.snapshot() == before


def test_no_install_record_is_refused(rig):
    before = rig.snapshot()
    code, out = rig.run('profile', '--tier', 'full')
    assert (code, out.strip()) == (1, profile_tier.NOT_INSTALLED)
    assert rig.snapshot() == before


def test_an_unknown_tier_exits_2(rig):
    rig.record('home')
    with pytest.raises(SystemExit) as stopped, contextlib.redirect_stderr(io.StringIO()):
        rig.run('profile', '--tier', 'max')
    assert stopped.value.code == 2


def test_apply_installs_the_new_row_set_and_prints_the_effort(rig):
    rig.record('home')
    rig.write(rig.claude / 'settings.json', {'modelSettings': {'opus': {'effortLevel': 'medium'}}})
    code, out = rig.run('profile', '--tier', 'full', '--apply')
    assert code == 0 and out.rstrip().endswith('Check: pass'), out
    assert 'The full tier runs sessions at high effort: set it with the VS Code effort control or /model, or ' \
           '"modelSettings.opus.effortLevel" in settings.json (settings.json has medium now).\n' in out
    installed = rig.agents_text().read_bytes()
    assert b'\n' + config.TIER_MARKERS['full'] in installed and b'\n' + config.TIER_MARKERS['standard'] not in installed


# --- refusals before any write (review F7) ---

def test_another_clone_is_named_by_the_print_and_refused_by_the_write(rig):
    elsewhere = rig.base / 'Elsewhere'
    path = rig.claude / 'sinter' / 'installed.json'
    rig.write(path, {'machine': 'home', 'sinter': config.posix(elsewhere)})
    code, out = rig.run('profile')
    assert code == 0 and f'Read from {config.posix(rig.sinter)}; the install uses {config.posix(elsewhere)}.' in out
    before = rig.snapshot()
    code, out = rig.run('profile', '--tier', 'full')
    assert (code, out.strip()) == (1, profile_tier.OTHER_CLONE.format(recorded=config.posix(elsewhere)))
    assert rig.snapshot() == before


def test_a_worktree_is_refused(rig):
    rig.record('home')
    rig.write(rig.sinter / '.git', f'gitdir: {config.posix(rig.base / "main" / ".git" / "worktrees" / "j1")}\n')
    before = rig.snapshot()
    code, out = rig.run('profile', '--tier', 'full')
    assert code == 1 and out.startswith('Refused: ') and 'git worktree' in out, out
    assert rig.snapshot() == before


def test_an_old_install_is_refused(rig):
    rig.write(rig.claude / OLD_STATE / 'installed.json', {'machine': 'home', 'sinter': config.posix(rig.sinter)})
    before = rig.snapshot()
    code, out = rig.run('profile', '--tier', 'full')
    assert code == 1 and 'migrate' in out and out.rstrip().endswith('Nothing was written.'), out
    assert rig.snapshot() == before


# --- the levels end to end, and the list kept in step with the install record ---

@pytest.mark.parametrize('level, row_set, said', [
    ('economy', 'economy', 'The economy tier runs sessions at high effort: set it with the VS Code effort control or '
     '/model, or "modelSettings.sonnet.effortLevel" in settings.json. Set the session model with /model sonnet.\n'),
    ('extended', 'extended', 'The extended tier runs sessions at high effort: set it with the VS Code effort control '
     'or /model, or "modelSettings.opus.effortLevel" in settings.json.\n'),
])
def test_economy_and_extended_are_listed_installed_and_named(installed, level, row_set, said):
    code, out = installed.run('profile', '--tier', level, '--apply')
    assert code == 0 and out.rstrip().endswith('Check: pass'), out
    assert read(installed.overlay)['profile'] == {'tier': level} and installed.level() == level
    assert f'\n`{row_set}` tier' in installed.agents_text().read_text(encoding='utf-8') and said in out
    assert 'Way back: python sinter.py profile --tier standard --apply (' in out
    assert not update_check.apply_lock_path(installed.env).exists()


SETTLE = ("Settle the edited items first: python sinter.py install --apply --discard <id> to take Sinter's version, or "
          'python sinter.py adopt <id> to keep yours. Then run this again.\n')


def test_a_refused_install_puts_the_list_back_and_both_ways_it_names_work(installed):
    for settle in (('install', '--apply', '--discard', 'CLAUDE.md'), ('adopt', 'CLAUDE.md')):
        installed.edit_claude_md()
        before = installed.snapshot()
        code, out = installed.run('profile', '--tier', 'full', '--apply')
        assert code == 1 and 'Edited on this machine' in out, out
        assert out.endswith('The level stays standard: nothing was changed.\n' + SETTLE), out
        assert installed.snapshot() == before
        assert installed.run(*settle)[0] == 0
        assert installed.run('profile', '--tier', 'full', '--apply')[0] == 0 and installed.level() == 'full'
        assert installed.run('profile', '--tier', 'standard', '--apply')[0] == 0


def test_a_list_changed_meanwhile_is_left_and_named(installed, monkeypatch):
    mine = {'base': 'home', 'profile': {'tier': 'economy'}, 'skills_add': []}

    def changes_the_list(*args):
        installed.write(installed.overlay, mine)
        raise config.Refusal('Refused here.')
    monkeypatch.setattr(apply, 'run', changes_the_list)
    code, out = installed.run('profile', '--tier', 'full', '--apply')
    assert code == 1 and read(installed.overlay) == mine, out
    assert out.endswith(f'The level stays standard.\n{config.posix(installed.overlay)} was changed meanwhile, so it '
                        'was left as it is: it names the level economy, and the next install sets that.\n'), out


def test_a_cut_off_between_the_list_and_the_install_puts_the_list_back(installed, monkeypatch):
    def cut_off(*args):
        raise KeyboardInterrupt
    monkeypatch.setattr(profile_tier, '_other_harness_lines', cut_off)
    before = installed.snapshot()
    with pytest.raises(KeyboardInterrupt):
        installed.run('profile', '--tier', 'full', '--apply')
    assert installed.snapshot() == before


def test_a_record_from_before_levels_names_the_lists_old_tier(installed):
    installed.record('home')
    installed.edit_claude_md()
    code, out = installed.run('profile', '--tier', 'full', '--apply')
    assert code == 1 and 'The level stays standard: nothing was changed.\n' in out, out


def test_a_refused_install_removes_the_list_it_made_and_says_no_level(rig):
    rig.record('home')
    rig.write(rig.claude / config.CLAUDE_MD, '# Mine\n')
    before = rig.snapshot()
    code, out = rig.run('profile', '--tier', 'full', '--apply')
    assert code == 1 and 'The level stays no level: nothing was changed.\n' in out, out
    assert rig.snapshot() == before


def test_a_refused_install_puts_the_copy_and_its_source_back(installed):
    own = {'base': 'home', 'python': 'python', 'profile': {'tier': 'standard'}}
    installed.record('local', level='standard')
    installed.write(installed.copy, json.dumps(own))
    installed.write(installed.overlay, own)
    before = installed.snapshot()
    code, out = installed.run('profile', '--tier', 'full', '--apply')
    assert code == 1 and f'tier: standard -> full in {config.posix(installed.overlay)}' in out, out
    assert installed.snapshot() == before


def test_an_install_cut_off_by_the_user_puts_the_list_back(installed, monkeypatch):
    def stopped(*args):
        raise KeyboardInterrupt
    monkeypatch.setattr(apply, 'run', stopped)
    before = installed.snapshot()
    with pytest.raises(KeyboardInterrupt):
        installed.run('profile', '--tier', 'full', '--apply')
    assert installed.snapshot() == before


class CutOff:
    """apply.write_bytes that fails at the compacting text, after the agents text, while `on`."""

    def __init__(self, monkeypatch):
        self.on, self.real = True, apply.write_bytes
        monkeypatch.setattr(apply, 'write_bytes', self)

    def __call__(self, path, data):
        if self.on and path.parts[-3:] == ('sinter', 'rules', 'compacting.md'):
            raise OSError('disk full')
        self.real(path, data)


WAYS = ('Finish it: python sinter.py profile --tier economy --apply. Or undo it: python sinter.py rollback --apply, '
        'then python sinter.py profile --tier full --apply.')


@pytest.fixture
def stopped(confine_roots, monkeypatch):
    """A full install at `full` with the shipped settings, then a change to economy cut off after the agents text."""
    monkeypatch.setattr(extensions, 'apply', lambda *args: ([], True))
    rig = Rig(confine_roots, rules=('profile', 'agents', 'compacting'))
    kind = read(rig.kind)
    del kind['install']
    rig.write(rig.kind, kind)
    for name in ('hooks', 'agents'):
        shutil.copytree(ROOT / name, rig.sinter / name, ignore=shutil.ignore_patterns('__pycache__', 'tests'))
    for folder in ('rules', on_demand.SOURCE):
        shutil.copy2(ROOT / folder / 'compacting.md', rig.sinter / folder)
    shutil.copy2(ROOT / 'settings' / 'shared.json', rig.sinter / 'settings')
    rig.record('home')
    code, out = rig.run('profile', '--tier', 'full', '--apply')
    assert code == 0, out
    rig.full = rig.live()
    cut_off = CutOff(monkeypatch)
    code, out = rig.run('profile', '--tier', 'economy', '--apply')
    assert code == 1 and out.endswith(f'{profile_tier.UNFINISHED.format(new="economy")} {WAYS}\n'), out
    assert rig.live() != rig.full and rig.level() == 'full'
    cut_off.on = False
    return rig


def test_a_stopped_change_is_undone_by_the_commands_it_names(stopped):
    before = stopped.snapshot()
    for level in ('full', 'standard'):
        code, out = stopped.run('profile', '--tier', level, '--apply')
        assert (code, out) == (1, profile_tier.STOPPED_BEFORE.format(ways=WAYS) + '\n')
        assert stopped.snapshot() == before
    code, out = stopped.run('rollback', '--apply')
    assert code == 0, out
    code, out = stopped.run('profile', '--tier', 'full', '--apply')
    assert code == 0 and out.rstrip().endswith('Check: pass'), out
    assert stopped.live() == stopped.full and stopped.level() == 'full'
    assert read(stopped.overlay)['profile'] == {'tier': 'full'}


def test_a_full_installs_plan_has_the_new_levels_settings(stopped):
    assert stopped.run('rollback', '--apply')[0] == 0
    code, out = stopped.run('profile', '--tier', 'full', '--apply')
    assert code == 0, out
    code, out = stopped.run('profile', '--tier', 'economy')
    share = read(stopped.sinter / 'settings' / 'levels' / 'economy.json')['env']['SINTER_FABLE_SHARE']
    line = next(line for line in out.splitlines() if 'SINTER_FABLE_SHARE' in line)
    assert code == 0 and line.rstrip().endswith((f'"{share}"', share)), out


def test_a_stopped_change_is_finished_by_the_same_command(stopped):
    code, out = stopped.run('profile', '--tier', 'economy', '--apply')
    assert code == 0 and out.startswith(profile_tier.RUNS_AGAIN) and out.rstrip().endswith('Check: pass'), out
    assert stopped.level() == 'economy' and '`economy` tier' in stopped.live()[1]
    code, out = stopped.run('profile', '--tier', 'full', '--apply')
    assert code == 0 and stopped.live() == stopped.full, out


def test_a_refusal_at_the_level_already_installed_does_not_say_it_was_set(installed):
    installed.edit_claude_md()
    installed.list('full')
    code, out = installed.run('profile', '--tier', 'standard', '--apply')
    assert code == 1 and out.endswith(profile_tier.LEVEL_ALREADY.format(tier='standard') + '\n' + SETTLE), out
    assert read(installed.overlay)['profile'] == {'tier': 'standard'}


def test_the_print_names_the_installed_level_when_the_list_is_ahead(installed):
    assert 'Installed now' not in installed.run('profile')[1]
    installed.list('economy')
    assert '\nInstalled now: standard. The next install sets economy, which the list names.\n' in \
        installed.run('profile')[1]


def test_an_install_that_set_the_level_but_failed_after_it_keeps_the_list(installed, monkeypatch):
    monkeypatch.setattr(extensions, 'apply', lambda *args: ([], False))
    code, out = installed.run('profile', '--tier', 'full', '--apply')
    assert code == 1 and out.endswith(profile_tier.LEVEL_SET.format(tier='full') + '\n'), out
    assert 'did not finish' not in out and installed.level() == 'full'
    assert read(installed.overlay)['profile'] == {'tier': 'full'}


def test_a_list_ahead_of_the_install_is_installed_without_a_write(installed):
    written = installed.list('full')
    code, out = installed.run('profile', '--tier', 'full', '--apply')
    assert code == 0 and out.startswith(profile_tier.LIST_AHEAD.format(tier='full', level='standard')), out
    assert installed.level() == 'full' and installed.overlay.read_bytes() == written
    installed.edit_claude_md()
    ahead = installed.list('economy')
    code, out = installed.run('profile', '--tier', 'economy', '--apply')
    assert code == 1 and installed.level() == 'full' and installed.overlay.read_bytes() == ahead, out
    assert out.endswith('The level stays full: nothing was changed.\n'
                        'The list still says economy, so the next install sets it.\n'
                        + profile_tier.SETTLE_AHEAD.format(flag='') + '\n'), out
    code, out = installed.run('install', '--apply', '--discard', 'CLAUDE.md')
    assert code == 0 and installed.level() == 'economy', out
    said = '"modelSettings.opus.effortLevel" in settings.json. Set the session model with /model opus.\n'
    assert said in installed.run('profile', '--tier', 'full')[1]


def test_after_a_rollback_the_same_command_applies_again(installed):
    assert installed.run('profile', '--tier', 'full', '--apply')[0] == 0
    code, out = installed.run('rollback', '--apply')
    assert code == 0 and installed.level() == 'standard', out
    code, out = installed.run('profile', '--tier', 'full', '--apply')
    assert code == 0 and installed.level() == 'full', out


@pytest.mark.parametrize('more', [(), ('--apply',)])
def test_a_change_waits_for_a_running_update(installed, more):
    lock = update_check.apply_lock_path(installed.env)
    lock.write_text('4242\n', encoding='ascii')
    before = installed.snapshot()
    code, out = installed.run('profile', '--tier', 'full', *more)
    minutes = update_check.STALE_APPLY_SECONDS // 60
    assert (code, out) == (1, profile_tier.LOCKED.format(minutes=minutes) + '\n') and installed.snapshot() == before
    old = lock.stat().st_mtime - update_check.STALE_APPLY_SECONDS - 60
    os.utime(lock, (old, old))
    assert installed.run('profile', '--tier', 'full', *more)[0] == 0 and not lock.exists()


def test_another_install_on_the_same_list_is_named_until_it_has_the_level(installed):
    data = harness.harness_dirs(installed.env, config.ANTIGRAVITY)[1]
    record = data / 'sinter' / 'installed.json'
    named = 'python sinter.py install --harness antigravity --apply'
    for level, said in (({}, 'standard'), ({'level': 'economy'}, 'economy')):
        installed.write(record, {'machine': 'home', 'sinter': config.posix(installed.sinter),
                                 'harness': 'antigravity', **level})
        installed.list('standard')
        code, out = installed.run('profile', '--tier', 'full', '--harness', 'claude')
        assert code == 0 and f'The antigravity install still has level {said}: {named}\n' in out, out
    installed.write(record, {'machine': 'home', 'sinter': config.posix(installed.sinter), 'harness': 'antigravity',
                             'level': 'full'})
    assert named not in installed.run('profile', '--tier', 'full', '--harness', 'claude')[1]


OUTLIVES = """import sys, time
sys.path.insert(0, sys.argv[1])
from pathlib import Path
from sinterlib.process import keep_printing
keep_printing(sys.stdout, sys.stderr)
print('started', flush=True)
sys.stdin.read()  # until the reader is gone
print('dropped'); print('dropped', file=sys.stderr); sys.stdout.flush()
Path(sys.argv[2]).write_text('finished')
"""


def test_a_run_whose_window_closed_finishes_its_writes(tmp_path):
    done = tmp_path / 'done'
    child = subprocess.Popen([sys.executable, '-u', '-c', OUTLIVES, str(ROOT), str(done)], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert child.stdout.readline().strip() == b'started'
    child.stdout.close()
    child.stderr.close()
    child.stdin.close()
    assert child.wait(timeout=30) == 0 and done.read_text() == 'finished'


def test_a_child_that_prints_where_the_run_prints_reaches_it_without_a_window(tmp_path):
    code = ("import subprocess, sys; sys.path.insert(0, sys.argv[1]); from sinterlib.process import pass_through_kwargs; "
            "subprocess.run([sys.executable, '-c', 'print(1)'], **pass_through_kwargs())")
    detached = getattr(subprocess, 'DETACHED_PROCESS', 0)  # as the extension starts it
    ran = subprocess.run([sys.executable, '-c', code, str(ROOT)], capture_output=True, text=True, timeout=60,
                         creationflags=detached)
    assert ran.stdout.strip() == '1', ran.stderr
