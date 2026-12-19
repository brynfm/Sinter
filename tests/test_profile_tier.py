"""j755: `sinter.py profile` at its seam: the read-only print, and --tier's one list write followed by install.
Confined (conftest CONFINED_PREFIXES): every home root under a temp folder; every main() call names a temp Sinter
(machines/, rules/ with a copy of the real rules/agents.md, settings/), never this clone."""
import contextlib
import io
import json
import shutil
from datetime import datetime
from pathlib import Path

import pytest

from helpers import ROOT, installer
from sinterlib import config, extensions, plan, profile_tier
from sinterlib.old_names import OLD_STATE

NOW = datetime(2026, 12, 19, 10, 0, 0)
KIND = {'system': 'windows', 'root': '{home}/dev', 'python': 'python', 'install': 'files', 'skills': [],
        'third_party': [], 'rules': ['profile', 'agents'], 'settings': {}}


class Rig:
    def __init__(self, roots, rules=('profile', 'agents')):
        self.base = roots.base
        self.sinter = roots.base / 'Sinter'
        for folder in ('machines', 'rules', 'settings'):
            (self.sinter / folder).mkdir(parents=True)
        shutil.copy2(ROOT / 'rules' / 'agents.md', self.sinter / 'rules' / 'agents.md')
        (self.sinter / 'rules' / 'one.md').write_text('# One\n\nText.\n', encoding='utf-8')
        (self.sinter / 'settings' / 'shared.json').write_text('{}', encoding='utf-8')
        self.kind = self.sinter / 'machines' / 'home.json'
        self.kind.write_text(json.dumps({**KIND, 'rules': list(rules)}, indent=2), encoding='utf-8')
        self.overlay = self.sinter / config.LOCAL_LIST_DEFAULT
        self.env = dict(roots.env)
        self.claude = Path(self.env['CLAUDE_CONFIG_DIR'])
        self.copy = self.claude / 'sinter' / 'machine.json'

    def record(self, machine):
        path = self.claude / 'sinter' / 'installed.json'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({'machine': machine, 'sinter': config.posix(self.sinter)}), encoding='utf-8')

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
        return config.assemble_rules(config.load(self.sinter, self.env, record.machine, record))


@pytest.fixture
def rig(confine_roots):
    return Rig(confine_roots)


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
    assert '- tier: full -> Plan tier: full: use that row set in the agents rule.' in out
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

def test_a_kind_alone_gets_a_new_overlay_and_the_plan_shows_the_new_row_set(rig):
    rig.record('home')
    kind = rig.kind.read_bytes()
    code, out = rig.run('profile', '--tier', 'full')
    assert code == 0, out
    assert rig.kind.read_bytes() == kind
    assert read(rig.overlay) == {'base': 'home', 'profile': {'tier': 'full'}}
    assert f'tier: not set -> full in {config.posix(rig.overlay)} (created)' in out
    assert profile_tier.SHARED_OVERLAY in out and 'machines/home.json + ' in out  # install's plan followed
    rules = rig.rules()  # a marker at a line start heads its row set; the shared text names both tiers inline
    assert b'\n' + config.TIER_MARKERS['full'] in rules and b'\n' + config.TIER_MARKERS['standard'] not in rules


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
    code, out = rig.run('profile', '--tier', 'full')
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
    code, out = rig.run('profile', '--tier', 'full')
    assert code == 0, out
    for path in (rig.copy, rig.overlay):
        assert read(path) == {**own, 'profile': {'tier': 'full', 'languages': ['Go']}}
        assert f'tier: standard -> full in {config.posix(path)}' in out
    assert 'still says' not in out


def test_a_local_copy_whose_source_differs_warns_and_leaves_the_source(rig):
    rig.record('local')
    rig.write(rig.copy, {**KIND, 'profile': {'tier': 'standard'}})
    source = rig.write(rig.overlay, {'base': 'home', 'profile': {'tier': 'full'}})
    code, out = rig.run('profile', '--tier', 'full')
    assert code == 0, out
    assert read(rig.copy)['profile'] == {'tier': 'full'} and rig.overlay.read_bytes() == source
    assert profile_tier.SOURCE_DIFFERS.format(old='standard') in out


def test_the_same_tier_writes_nothing(rig):
    rig.record('home')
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


def test_apply_installs_the_new_row_set_and_prints_the_effort(rig, monkeypatch):
    monkeypatch.setattr(extensions, 'apply', lambda *args: ([], True))  # never an editor's command line
    rig.record('home')
    rig.write(rig.claude / 'settings.json', {'modelSettings': {'opus': {'effortLevel': 'medium'}}})
    code, out = rig.run('profile', '--tier', 'full', '--apply')
    assert code == 0 and out.rstrip().endswith('Check: pass'), out
    assert 'The full tier runs sessions at high effort' in out and '(settings.json has medium now)' in out
    installed = (rig.claude / config.CLAUDE_MD).read_bytes()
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
