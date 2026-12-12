"""j786 D3/D4: the setup-sinter project skill and the README a colleague installs from stay true to sinter.py."""
import json
import re

from helpers import ROOT, confined_exists
from sinterlib import config, doctor

SKILL_DIR = ROOT / '.claude' / 'skills' / 'setup-sinter'
SKILL_LIMIT = 13798  # characters: the skill loads whole on every setup; detail goes in a file beside it
# `--flags` the README names that belong to other commands (claude plugin, gh, sessions.py, the board installer,
# xcode-select, agy)
OTHER_FLAGS = {'--dry-run', '--task', '--config', '--scope', '--part', '--publish', '--loop', '--title', '--body-file', '--install',
               '--text-file', '--post', '--strict', '--user-data-dir',  # --user-data-dir: VS Code's (INSTALL.md second account)
               '--version',  # `claude --version` (AGENTS.md: is Claude Code here)
               '--full',  # testing.py's (WHY.md "What is advice")
               '--hook',  # sessions.py's, in INSTALL.md's generated hook table
               '--prune'}  # `git fetch --prune origin` (UPDATING.md: an origin/good left from a replaced history)
SKILL_OTHER_FLAGS = {'--version', '--remove-extension'}  # `py -3 --version`; never offered (an `extra` is theirs)


def skill_text() -> str:
    return (SKILL_DIR / 'SKILL.md').read_text(encoding='utf-8')


def skill_texts() -> str:
    """SKILL.md and every side file beside it (elsewhere.md): the doctor fields, flags and commands any of them names."""
    return '\n'.join(path.read_text(encoding='utf-8') for path in sorted(SKILL_DIR.glob('*.md')))


def frontmatter(text: str) -> dict:
    head = text.split('---\n')[1]
    return dict(line.split(': ', 1) for line in head.strip().splitlines())


def test_setup_skill_frontmatter_names_its_folder_and_says_when():
    fields = frontmatter(skill_text())
    assert fields['name'] == SKILL_DIR.name
    assert fields['description'].startswith('Use when') and len(fields['description']) <= 300
    assert 'repository link' in fields['description']


def test_setup_skill_fits_its_budget_and_names_no_machine():
    for path in SKILL_DIR.iterdir():
        text = path.read_text(encoding='utf-8')
        assert not re.search(r'[A-Za-z]:[\\/]|/home/[a-z]|Users/', text), path.name
    assert len(skill_text()) < SKILL_LIMIT


def a_survey(tmp_path, monkeypatch) -> dict:
    """A real survey() with no program run: every probe injected, as tests/test_doctor.py does; one repo beside Sinter
    so `folders` holds an entry with its repos."""
    home = tmp_path / 'home'
    (tmp_path / 'some-repo' / '.git').mkdir(parents=True)
    sinter = tmp_path / 'Sinter'
    sinter.mkdir()
    (home / '.claude').mkdir(parents=True)
    monkeypatch.setattr(config, 'managed_folders', lambda: [tmp_path / 'managed'])
    probes = doctor.Probes(env={'USERPROFILE': str(home), 'HOME': str(home)}, home=home, platform='win32',
                           run=lambda args, env, timeout: None, which=lambda name: None, drives=lambda: [],
                           clock=lambda: 0.0, python=('3.12.4', 'C:/Tools/Python312/python.exe'),
                           os_detail='Windows-11', linux_roots=(), cwd=lambda: sinter,  # never this repo
                           network=lambda path: False, temp_roots=(), exists=confined_exists(tmp_path),
                           realpath=lambda text: text)
    return doctor.survey(sinter, probes)


def resolve(found, parts: list):
    """Walk a jq-style path (`.a.b`, `.a[].b`) through the survey; KeyError when a step is no key there."""
    if not parts:
        return
    step, rest = parts[0], parts[1:]
    if step.endswith('[]'):
        items = found[step[:-2]]
        assert isinstance(items, list) and items, step
        for item in items:
            resolve(item, rest)
        return
    if not isinstance(found, dict) or step not in found:
        raise KeyError(step)
    if rest:
        resolve(found[step], rest)


def test_setup_skill_reads_only_fields_doctor_writes(tmp_path, monkeypatch):
    # The skill names doctor fields jq-style (`.claude_dir.record_machine`); each must be a path in a real survey,
    # top-level names included, so a wrong name cannot read as null and take a wrong branch.
    found = a_survey(tmp_path, monkeypatch)
    named = re.findall(r'`(\.[a-z_]+(?:\[\])?(?:\.[a-z_]+(?:\[\])?)*)`', skill_texts())
    for token in named:
        try:
            resolve(found, token[1:].split('.'))
        except KeyError as missing:
            raise AssertionError(f'{token}: no {missing} in doctor --json') from None
    assert {'.claude_dir.record_machine', '.sandbox', '.marketplace_policy', '.folders[].path',
            '.sinter.location', '.sinter.default_folder'} <= set(named)


def sinter_flags() -> set:
    source = (ROOT / 'sinter.py').read_text(encoding='utf-8')
    return set(re.findall(r"add_argument\(\s*'(--[a-z-]+)'", source))


def sinter_commands() -> set:
    source = (ROOT / 'sinter.py').read_text(encoding='utf-8')
    return set(re.findall(r"add_parser\(\s*'([a-z-]+)'", source))


def named_flags_and_commands(text: str) -> tuple[set, set]:
    flags = set(re.findall(r'(?<![\w-])(--[a-z][a-z-]*)', text))
    commands = set(re.findall(r'sinter\.py"? ([a-z][a-z-]*)', text))
    return flags, commands


def test_every_sinter_flag_the_readme_names_exists():
    flags, commands = named_flags_and_commands(''.join((ROOT / name).read_text(encoding='utf-8')
                                                       for name in ('README.md', 'WHY.md', 'UPDATING.md', 'PRIVACY.md',
                                                                    'INSTALL.md', 'AGENTS.md')))
    assert {'--machine-file', '--root', '--apply', '--discard'} <= flags
    assert flags - OTHER_FLAGS - sinter_flags() == set()
    assert commands and commands <= sinter_commands(), commands - sinter_commands()


def test_every_sinter_flag_and_command_the_setup_skill_names_exists():
    flags, commands = named_flags_and_commands(skill_texts())
    assert {'--machine-file', '--root', '--apply', '--discard', '--json'} <= flags
    assert flags - OTHER_FLAGS - SKILL_OTHER_FLAGS - sinter_flags() == set()
    assert {'doctor', 'install', 'status', 'keep-local'} <= commands <= sinter_commands(), commands - sinter_commands()


def step(number: int) -> str:
    text = skill_text()
    start = text.index(f'## {number}.')
    following = text.find('\n## ', start + 1)
    return text[start:] if following < 0 else text[start:following]


def test_python_counts_only_from_3_10():
    # Review C1: sinterlib needs 3.10 (a `str | None` dataclass field); macOS's python3 is 3.9.
    assert 'sys.version_info >= (3, 10)' in step(0) and 'python.org' in step(0) and '3.9' in step(0)


def test_no_claude_binary_never_stops_the_setup():
    # j786 final review I2: the session runs inside Claude Code; false = no binary for `marketplace add`
    [line] = [line for line in step(1).splitlines() if '`.claude.present`' in line]
    assert 'Stop' not in line and 'copies path' in line


def test_copies_path_drops_the_marketplace_entry():
    # j786 T2-L2: under a policy the plan told them to take the copies path they took; settings.json kept a dead
    # entry. j96: ponytail left shared.json (sinter:retire), so only sinter-mods is left to drop. The sinter-mods path check belongs to the plugins path only (M4).
    removed = [line for line in step(4).splitlines() if '`settings_remove`' in line and 'Copies path' in line]
    assert len(removed) == 1, removed
    assert '`extraKnownMarketplaces.sinter-mods`' in removed[0] and 'ponytail' not in removed[0]
    checks = [line for line in step(5).splitlines() if '`sinter-mods`' in line]
    assert len(checks) == 1 and 'Plugins path: check' in checks[0] and 'section. check' not in checks[0], checks


def test_a_new_folder_is_made_before_the_plan_never_in_the_apply_command():
    # Review I1: install refuses a --root that does not exist, the plan included.
    text = skill_text()
    assert 'mkdir -p "<root>"' in text[:text.index('## 5.')]
    assert not [line for line in text.splitlines() if '--apply' in line and 'mkdir' in line]


def test_output_the_skill_does_not_cover_is_a_stop():
    # Review I2: never guess past a refusal or a half-done apply on someone else's config.
    stop = skill_text()[skill_text().index('## Stop'):]
    for case in ('non-zero', 'Refusal', '`remove`', '`replace`', 'exits 1', 'issues/'):
        assert case in stop, case


def test_every_path_after_keep_local_is_quoted():
    assert 'keep-local "<path>"' in skill_text() and 'keep-local <path>' not in skill_text()


SHIPPED_TEXT = ['README.md', 'WHY.md', 'UPDATING.md', 'PRIVACY.md', 'INSTALL.md', 'AGENTS.md', '.claude', 'skills', 'mods', 'rules', 'docs/linux-team-sandbox.md']


def test_no_shipped_text_puts_sinter_under_the_projects_folder():
    # j786 F1/M11: Sinter sits wherever it was cloned or unpacked; `<root>/Sinter` sent issues and installs elsewhere.
    for top in SHIPPED_TEXT:
        base = ROOT / top
        for path in [base] if base.is_file() else base.rglob('*'):
            if path.is_file() and path.suffix in {'.md', '.json', '.py', '.ts', '.txt'} and \
                    not {'tests', 'test', 'node_modules', 'worktrees'} & set(path.relative_to(ROOT).parts):
                assert '<root>/Sinter' not in path.read_text(encoding='utf-8', errors='replace'), path


def test_skills_follow_the_template_less_the_one_project_skill():
    # Review A-F11: redesign-page redesigns one project's Dash GUI; a colleague's list leaves it out.
    [line] = [line for line in step(4).splitlines() if line.strip().startswith('- `skills`:')]
    assert 'as the template' in line and 'less `redesign-page`' in line, line


def test_linux_with_plugins_starts_from_the_linux_list():
    # Review A-F18: machines/linux.json is the Linux list; a Windows list with "system": "linux" was a stand-in for it.
    template = ' '.join(step(4)[step(4).index('a. Template'):step(4).index('\nb. ')].split())
    assert 'Linux with plugins `linux`' in template, template
    assert '"system": "linux"' not in template, template


def test_the_preferences_are_one_message_and_the_compact_window_is_read_from_its_source():
    # Review A-F18: seven keep-or-drop messages made a long first interview; the window was copied from settings.
    preferences = ' '.join(step(4)[step(4).index('e. Preferences'):step(4).index('\nf. ')].split())
    assert 'ONE message' in preferences and 'ones to drop' in preferences, preferences
    assert 'one rule per message' not in preferences
    shared = json.loads((ROOT / 'settings' / 'shared.json').read_text(encoding='utf-8'))
    windows = {model['autoCompactWindow'] for model in shared['modelSettings'].values()}
    assert len(windows) == 1 and 'autoCompactWindow' not in shared  # j255: one window, per alias
    window = windows.pop()
    assert f'{window // 1000}k' not in preferences and str(window) not in preferences
    assert '`autoCompactWindow`' in preferences and '`settings/shared.json`' in preferences


def test_setup_asks_the_three_profile_questions_and_writes_the_profile():
    # Review A-F9: the profile rule renders from these answers; without them a colleague got the owner's persona and tier.
    decisions = ' '.join(step(4).split())
    for question in ('Do you read or review code Claude writes?',
                     'Which Claude plan: Pro, Max 5x, Max 20x, Team (standard or premium seat), Enterprise or API?',
                     'Which programming languages do you know?'):
        assert question in decisions, question
    for tier in ('"full"', '"standard"', '"reviews_code"', '"languages"'):
        assert tier in decisions, tier
    assert 'fall back to `opus`' not in decisions
    assert '`profile`' in ' '.join(step(5).split())


def test_after_install_reads_the_status_list_of_broken_files():
    # j137: /status lists broken agent, skill, command and output-style files and hook matchers that never match
    # (Claude Code 2.1.327); a session cannot run it, so the user types it.
    after = ' '.join(step(6).split())
    assert '`/status`' in after and 'never matches' in after and 'Stop section' in after


def test_a_survey_reads_no_real_project(tmp_path, monkeypatch):
    # The memory key reads the working project's .claude/settings*.json: a_survey's cwd is a temp folder, never this
    # repo, so the memory folder's key names that temp folder.
    found = a_survey(tmp_path, monkeypatch)['memory']['folder']
    assert found.split('/')[-2] == re.sub(r'[^A-Za-z0-9]', '-', str(tmp_path / 'Sinter'))


# j387 R1/R6/R7: the setup recommends the full set, says where the board is on each surface, ends on a first project.
def test_vscode_question_answers_no_vscode_and_the_desktop_code_tab():
    vscode = ' '.join(step(4)[step(4).index('c. VS Code'):step(4).index('\nd. ')].split())
    assert 'Code tab' in vscode and 'browser' in vscode, vscode


def test_coordinator_mod_is_recommended_by_default():
    mods = ' '.join(step(4)[step(4).index('d. Mods'):step(4).index('\ne. ')].split())
    assert '`coordinator` yes' in mods and 'several sessions' not in mods, mods


def test_preferences_recommend_keeping_all():
    preferences = ' '.join(step(4)[step(4).index('e. Preferences'):step(4).index('\nf. ')].split())
    assert 'Recommend keeping all' in preferences and 'unless it clashes' not in preferences, preferences


def test_the_agents_rule_is_a_preference_setup_offers_to_drop():
    # j407 (decided for the user 2026-12-09): one profile's model and effort tables were kept without asking.
    preferences = ' '.join(step(4)[step(4).index('e. Preferences'):step(4).index('\nf. ')].split())
    offered, kept = preferences.split('Kept without asking', 1)
    assert '- `agents`:' in step(4) and '`agents`' in offered and '`agents`' not in kept, preferences
    assert 'the eight below' in preferences
    why = ' '.join((ROOT / 'WHY.md').read_text(encoding='utf-8').split())  # j488: README's case moved there
    assert 'Setup lists eight and asks which to drop' in why and 'which model and effort each agent gets' in why

def test_reload_is_per_surface():
    after = ' '.join(step(6).split())
    assert 'Reload Window' in after and 'Code tab' in after and '/reload-plugins' in after, after


def test_end_points_to_the_value_the_board_and_a_first_project():
    end = ' '.join(step(7).split())
    for phrase in ('WHY.md, "What the session team costs and buys"', '.claude/session-roles/dashboard/index.html',
                   'never build another', '"new project"', 'empty folder'):
        assert phrase in end, phrase


def test_existing_config_branch_lives_beside_the_skill():
    side = (SKILL_DIR / 'existing-config.md').read_text(encoding='utf-8')
    assert 'own.md' in side and '`settings_remove`' in side and '--discard CLAUDE.md' in side
    assert 'existing-config.md' in step(5) and 'own.md' not in step(5)
