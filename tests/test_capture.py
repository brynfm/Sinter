import json

import pytest

from helpers import ROOT
from sinterlib import config, levels, pack


def test_home_rules_assemble_in_list_order_a_blank_line_apart():
    # The capture test this replaced (fixture of the live file, 2026-10-14) retired 2026-10-17: Sinter is the source.
    context = config.load(ROOT, {'USERPROFILE': 'C:/Users/X'}, 'home')
    tier = config.machine_profile(context).get('tier')  # j394: the agents rule keeps only that tier's row set
    parts = [config.render_profile(context) if name == config.PROFILE_RULE else  # A-F9: rendered, no rules/ file
             (ROOT / 'rules' / f'{name}.md').read_bytes().replace(b'\r\n', b'\n') for name in context.machine['rules']]
    parts = [levels.apply_pairs(name, config.agents_for_tier(part, tier) if name == config.AGENTS_RULE else part, tier)
             for name, part in zip(context.machine['rules'], parts)]
    assert config.assemble_rules(context) == b''.join(parts)
    assert all(part.endswith(b'\n\n') for part in parts[:-1])  # else a heading runs into the rule before it


def test_every_machine_installs_every_rule():
    """Except `sandbox` (CIDE #21): only a machine whose Bash is sandboxed takes it, by its list or the install. And
    `contribute` (j376): install's recorded answer adds it, never a list (a list ships to strangers; load refuses one
    naming it). `profile` (A-F9) has no rules/ file: rendered from the list."""
    rules = {path.stem for path in (ROOT / 'rules').glob('*.md')} - {'sandbox', 'contribute'} | {config.PROFILE_RULE}
    for path in sorted((ROOT / 'machines').glob('*.json')):
        listed = json.loads(path.read_text(encoding='utf-8'))
        assert set(listed['rules']) - {'sandbox'} == rules, path.stem
        assert 'contribute' not in listed['rules'] + listed.get('rules_add', []), path.stem


def test_every_machine_installs_the_framework_skills():
    # j227: the knowledge core and new-project start every project the same way, on every machine; j405: so does
    # the backup role; j446: and stacks, what new-project picks from and every machine contributes to.
    for path in sorted((ROOT / 'machines').glob('*.json')):
        skills = json.loads(path.read_text(encoding='utf-8'))['skills']
        assert {'knowledge', 'new-project', 'backup', 'stacks'} <= set(skills), path.stem


def test_every_machine_list_loads_and_names_only_what_sinter_has():
    paths = sorted((ROOT / 'machines').glob('*.json'))
    assert paths  # an empty loop would pass with no machine lists at all
    for path in paths:
        context = config.load(ROOT, {'USERPROFILE': 'C:/Users/X', 'HOME': '/home/x'}, path.stem)
        wants = config.desired(context)
        assert 'skills/sessions/SKILL.md' in wants
        # j131: a files-only list (cloud) installs no hooks, by design
        assert ('hooks/compact-handoff.py' in wants) is not config.files_only(context), path.stem
        assert list(wants)[-1] == 'CLAUDE.md'


# j394: skillOverrides `name-only` entries in settings/shared.json (token cut; docs/knowledge/context-floor-2026-12-09.md)
NAME_ONLY = ['dataviz', 'update-config', 'keybindings-help', 'fewer-permission-prompts', 'claude-approvals', 'schedule',
             'loop', 'run', 'workflow-authoring', 'production-change', 'project-tracker', 'project-analysis',
             'project-design', 'project-report', 'redesign-page', 'routine']
# owner 2026-12-16: private-data and security-test keep their descriptions: a missed trigger costs most there
# Claude Code bundled skills, not in repo
BUNDLED_NAME_ONLY = {'dataviz', 'update-config', 'keybindings-help', 'fewer-permission-prompts', 'claude-approvals',
                     'schedule', 'loop', 'run', 'workflow-authoring'}


def test_shared_settings_hold_no_machine_path_and_no_effort():
    text = (ROOT / 'settings' / 'shared.json').read_text(encoding='utf-8')
    assert 'C:/Users' not in text and 'C:\\\\' not in text and 'effortLevel' not in text
    shared = json.loads(text)
    assert 'cleanupPeriodDays' not in shared and 'pluginConfigs' not in shared
    # j92: skillOverrides holds only the duplicate-pair losers (test_skill_pairs.py); a machine's own leaves stay local
    from test_skill_pairs import PAIRS, PLUGIN_LOSERS
    overrides = shared.get('skillOverrides', {})
    assert {name for name, mode in overrides.items() if mode == 'off'} == set(PAIRS) - PLUGIN_LOSERS
    # j394: rarely used skills load name only; each is a real skill (Sinter's, or a Claude Code bundled one)
    assert {name for name, mode in overrides.items() if mode == 'name-only'} == set(NAME_ONLY)
    assert set(overrides.values()) <= {'off', 'name-only'}
    sinter_skills = {path.parent.parent.name for path in (ROOT / 'skills').glob('*/skill/SKILL.md')}
    assert set(NAME_ONLY) - BUNDLED_NAME_ONLY <= sinter_skills
    assert not any(key.endswith('@sinter-mods') for key in shared['enabledPlugins'])


def test_an_agent_with_no_effort_named_runs_at_high():
    # j124 (the user, 2026-11-13): a brief that names no effort gets high, not the session's or the model's default.
    shared = json.loads((ROOT / 'settings' / 'shared.json').read_text(encoding='utf-8'))
    assert shared['env']['CLAUDE_CODE_SUBAGENT_EFFORT'] == 'high'


def test_every_sinter_hook_entry_has_a_timeout():
    # Spec: each hook entry Sinter owns carries a timeout, so a hung script never holds a session.
    shared = json.loads((ROOT / 'settings' / 'shared.json').read_text(encoding='utf-8'))
    hooks = [hook for groups in shared['hooks'].values() for group in groups for hook in group['hooks']]
    assert hooks and all(isinstance(hook.get('timeout'), int) and hook['timeout'] > 0 for hook in hooks)


def test_each_third_party_pack_says_where_it_came_from():
    for pack in (ROOT / 'third-party').iterdir():
        assert (pack / 'SOURCE.md').is_file()


def test_no_tracked_file_holds_a_private_name():
    """The owner's name and projects (the user, 2026-10-30: a clone holds no private name, person or work detail). Their
    list, private-names.local.txt, is on the owner's machine only: elsewhere there is nothing to check."""
    if not pack.names_file(ROOT).is_file():
        pytest.skip('no private names list on this machine')
    assert pack.private_hits(ROOT) == []


def test_the_private_name_check_is_in_the_main_tier_and_selected_by_its_own_code():
    """The check runs in the main tier (an uncovered push range) and when the scanner or its test changes; the
    pre-push scan and the publish check still catch a name in any file."""
    targets = json.loads((ROOT / '.claude/tests.json').read_text(encoding='utf-8'))['targets']
    check = [target for target in targets if 'private_name' in ' '.join(target['command'])]
    assert check and check[0].get('main') is True
    assert {'tests/test_capture.py', 'sinterlib/pack.py'} <= set(check[0]['paths'])
