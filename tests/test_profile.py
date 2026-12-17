"""Review A-F9: the profile rule, rendered at install from the machine list's "profile" (who the user is, the plan
tier, their languages); never a file in rules/, so no per-person text is tracked."""
import json
from datetime import datetime

import pytest

from helpers import ROOT, World
from sinterlib import config

NOW = datetime(2026, 11, 12, 9, 30, 0)
MOVED = ('The user does not write or review code, nor long technical documents. Done = proven by checks Claude ran and '
         'read (tests, build, gates); anything else is reported as unverified. Never ask the user to review code. A '
         'spec or plan: after its independent review, ask the user to review it (plain-words summary, file linked); '
         'in a project switched to autonomous mode its lead approves instead.')
READS_CODE = ("The user reads code. Done = proven by checks Claude ran and read; anything else is reported as "
              "unverified. At a job's close, point them at the diff and the review file. A spec or plan: after its "
              "independent review, ask them to review it; in a project switched to autonomous mode its lead approves "
              "instead.")


def flat(data: bytes) -> str:
    return ' '.join(data.decode('utf-8').split())


AGENTS_STUB = '# Agents\n\nA.\n\n`full` tier F.\n\n| f |\n\n`standard` tier S.\n\n| s |\n\nB.\n'  # j394: both tier markers


def rendered(tmp_path, profile=None, rules=('profile', 'agents')) -> str:
    world = World(tmp_path)
    world.sinter_file('rules/agents.md', AGENTS_STUB)
    machine = {'root': '{home}/dev', 'rules': list(rules)}
    if profile is not None:
        machine['profile'] = profile
    world.machine(machine)
    return flat(config.assemble_rules(config.load(world.sinter, world.env, 'home')))


def test_a_profile_that_reviews_no_code_says_the_moved_sentences(tmp_path):
    text = rendered(tmp_path, {'reviews_code': False, 'tier': 'full', 'languages': ['Python', 'Rust']})
    assert text.startswith('# Profile ') and MOVED in text and 'reads code' not in text
    assert 'Plan tier: full: use that row set in the agents rule.' in text
    assert 'Languages the user knows: Python, Rust. No other language from thin air.' in text
    assert text.endswith('# Agents A. `full` tier F. | f | B.')


def test_a_profile_that_reviews_code_points_at_the_diff(tmp_path):
    text = rendered(tmp_path, {'reviews_code': True, 'tier': 'standard', 'languages': ['Go']})
    assert READS_CODE in text and 'does not write or review code' not in text
    assert 'Plan tier: standard: use that row set in the agents rule.' in text
    assert 'Languages the user knows: Go.' in text


def test_no_profile_renders_the_generic_one(tmp_path):
    text = rendered(tmp_path)
    assert 'Plan tier: standard: use that row set in the agents rule.' in text
    assert ('Unknown whether the user reviews code: treat them as not reviewing it (Done = proven by checks Claude ran '
            'and read; anything else is reported as unverified; never ask them to review code; a spec or plan goes to '
            'them after its independent review, except in autonomous mode) until they say they do.') in text
    assert 'Ask them' not in text
    assert 'Languages: those the project already uses; ask before a new one.' in text
    assert 'does not write or review code' not in text and 'The user reads code' not in text


def test_each_missing_field_falls_back_alone(tmp_path):
    text = rendered(tmp_path, {'reviews_code': True})
    assert READS_CODE in text and 'Plan tier: standard' in text and 'those the project already uses' in text


def test_no_tier_line_without_the_agents_rule(tmp_path):
    text = rendered(tmp_path, {'tier': 'full'}, rules=('profile',))
    assert 'Plan tier' not in text and text.startswith('# Profile ')


@pytest.mark.parametrize('rules', [('agents',), ('working-with-the-user',), ('languages',)])
def test_a_list_from_before_the_profile_gets_it_first(tmp_path, rules):
    # Review I1: a local list written before A-F9 names no profile rule; its pointers need the section.
    world = World(tmp_path)
    for name in ('agents', 'working-with-the-user', 'languages'):
        world.sinter_file(f'rules/{name}.md', f'# {name}\n\nA.\n')
    world.machine({'root': '{home}/dev', 'rules': list(rules)})
    text = flat(config.assemble_rules(config.load(world.sinter, world.env, 'home')))
    assert text.startswith('# Profile ') and 'Unknown whether the user reviews code' in text, text
    code, out = world.run('install', '--machine', 'home', now=NOW)
    assert code == 0 and 'names no profile rule' in out, out


def test_a_list_naming_none_of_its_readers_gets_no_profile(tmp_path):
    assert not rendered(tmp_path, rules=()).startswith('# Profile')


@pytest.mark.parametrize('rules', [(), ('agents',)])
def test_a_wrong_profile_is_refused_without_the_rule_named(tmp_path, rules):
    with pytest.raises(config.Refusal) as refused:
        rendered(tmp_path, 'junk', rules=rules)
    assert '"profile"' in str(refused.value) and 'an object' in str(refused.value), str(refused.value)


@pytest.mark.parametrize('profile, problem', [
    (['full'], 'an object'),
    ({'tier': 'max'}, '"tier"'),
    ({'reviews_code': 'no'}, '"reviews_code"'),
    ({'languages': 'Python'}, '"languages"'),
    ({'languages': []}, '"languages"'),
    ({'plan': 'full'}, '"plan"'),
])
def test_a_wrong_profile_is_refused_by_its_field(tmp_path, profile, problem):
    with pytest.raises(config.Refusal) as refused:
        rendered(tmp_path, profile)
    assert '"profile"' in str(refused.value) and problem in str(refused.value), str(refused.value)


def test_no_rules_file_holds_a_profile():
    assert not (ROOT / 'rules' / f'{config.PROFILE_RULE}.md').exists()


def test_the_home_render_says_what_it_said_before_the_split(tmp_path):
    # the old home list's profile = the behaviour before A-F9: no code review, the full row set, the four languages.
    # j104: that profile now lives in a machine's own local list, so build it here: the repo's own gitignored local
    # list differs per machine (CI has none).
    world = World(tmp_path)
    world.sinter_file('rules/agents.md', (ROOT / 'rules' / 'agents.md').read_text(encoding='utf-8'))
    old_profile = {'reviews_code': False, 'tier': 'full', 'languages': ['Python', 'TypeScript', 'C++', 'Rust']}
    world.machine({'root': '{home}/dev', 'rules': ['profile', 'agents'], 'profile': old_profile})
    data = config.assemble_rules(config.load(world.sinter, world.env, 'home'))
    text = flat(data)
    assert MOVED in text and 'Plan tier: full' in text
    assert 'Languages the user knows: Python, TypeScript, C++, Rust. No other language from thin air.' in text
    agents = (ROOT / 'rules' / 'agents.md').read_text(encoding='utf-8')
    full = agents[agents.index('`full` tier'):agents.index('`standard` tier')]
    for line in ('Sessions run the newest Opus (`opus`; `opus[1m]` hides the VS Code panel\'s effort control) at high '
                 'effort.',
                 '| Review of a spec or plan (brainstorming, writing-plans) | `opus` | `high` |',
                 '| Final whole-branch review | `opus` | risky work (areas: Review rounds): `xhigh`; else `high` |'):
        assert line in ' '.join(full.split()), line
    assert full.replace('\r\n', '\n') in data.decode('utf-8')
    # Owner 2026-12-16: a final review at extra-high only for these areas, in text every tier keeps
    rounds = ' '.join(agents[agents.index('Review rounds:'):].split())
    assert 'risky task (history, data, deployments, security, concurrency and timing)' in rounds


def test_the_standard_row_set_runs_lighter():
    agents = (ROOT / 'rules' / 'agents.md').read_text(encoding='utf-8')
    standard = agents[agents.index('`standard` tier'):]
    standard = standard[:standard.index('\n\n', standard.index('|'))]
    assert 'medium effort' in standard and 'fable' not in standard and 'xhigh' not in standard
    rows = [line for line in standard.splitlines() if line.startswith('| ') and not line.startswith('| Agent')]
    assert rows and all(row.rstrip().endswith(('`high` |', 'by task, below |')) for row in rows), rows
    assert '`standard` tier: `high`' in ' '.join(agents.split())  # the effort list's Hard line


def test_the_autonomous_fable_line_sits_under_the_full_table():
    agents = (ROOT / 'rules' / 'agents.md').read_text(encoding='utf-8')
    full = ' '.join(agents[agents.index('`full` tier'):agents.index('`standard` tier')].split())
    standard = ' '.join(agents[agents.index('`standard` tier'):].split())
    # Owner 2026-12-15: Fable for specialist cases the coordinator names; final reviews and stand-ins on Opus
    for line in ('Fable: an agent runs it only when the coordinator (none: the user) names it for that job',
                 'same brief and effort, never reworded for Fable; say it fell back.',
                 'Autonomous project: the table; a stand-in answering for the user runs `opus` `high` (`xhigh` when '
                 'irreversible or hard to see); `opus` refuses -> `sessions.py ask --job jN`.'):
        assert line in full, line
    assert 'Autonomous project' not in standard


def tiered(tmp_path, tier=None, agents=None) -> str:
    # j394: the agents rule (default: the shipped one) assembled for a machine of `tier` (None: a profile without one)
    world = World(tmp_path)
    world.sinter_file('rules/agents.md', agents or (ROOT / 'rules' / 'agents.md').read_text(encoding='utf-8'))
    world.machine({'root': '{home}/dev', 'rules': ['profile', 'agents'],
                   'profile': {'tier': tier} if tier else {'reviews_code': False}})
    return config.assemble_rules(config.load(world.sinter, world.env, 'home')).decode('utf-8')


FULL_HEADER, STANDARD_HEADER = '`full` tier (Max 20x', '`standard` tier (Pro'
FULL_ROW, STANDARD_ROW = '| Final whole-branch review |', '| Review of a spec or plan, or final whole-branch'


def test_a_full_tier_machine_gets_only_the_full_row_set(tmp_path):
    text = tiered(tmp_path, 'full')
    assert FULL_HEADER in text and FULL_ROW in text and 'Autonomous project: the table' in text
    assert STANDARD_HEADER not in text and STANDARD_ROW not in text
    assert 'Effort by task; pass it on every agent' in text and '`standard` tier: `high`' in text  # shared text stays


def test_a_standard_tier_machine_gets_only_the_standard_row_set(tmp_path):
    text = tiered(tmp_path, 'standard')
    assert STANDARD_HEADER in text and STANDARD_ROW in text
    assert FULL_HEADER not in text and FULL_ROW not in text and 'Autonomous project: the table' not in text
    assert text.index('One row set, by the profile rule') < text.index(STANDARD_HEADER) < text.index('Effort by task')


def test_a_machine_without_a_tier_keeps_both_row_sets(tmp_path):
    text = tiered(tmp_path)
    assert FULL_HEADER in text and STANDARD_HEADER in text
    assert (ROOT / 'rules' / 'agents.md').read_text(encoding='utf-8').replace('\r\n', '\n') in text


@pytest.mark.parametrize('tier', config.TIERS)
def test_a_tier_with_a_marker_missing_is_refused(tmp_path, tier):
    with pytest.raises(config.Refusal) as refused:
        tiered(tmp_path, tier, agents='# Agents\n\n`full` tier F.\n\n| f |\n\nA.\n')
    assert '`standard` tier' in str(refused.value) and 'Nothing was written' in str(refused.value)


@pytest.mark.parametrize('case, agents, problem', [
    ('no full marker', '# Agents\n\n`standard` tier S.\n\n| s |\n\nA.\n', '`full` tier'),
    ('standard first', '# Agents\n\n`standard` tier S.\n\n| s |\n\n`full` tier F.\n\n| f |\n\nA.\n', 'before'),
    ('no standard table', '# Agents\n\n`full` tier F.\n\n| f |\n\n`standard` tier S.\n\nA.\n\nB.\n', 'table'),
])
def test_a_misshapen_agents_rule_is_refused_for_a_full_machine(tmp_path, case, agents, problem):
    # j394 review M2, M3: each refusal branch; a standard block without its table never cuts the rest of the rule
    with pytest.raises(config.Refusal) as refused:
        tiered(tmp_path, 'full', agents=agents)
    assert problem in str(refused.value) and 'Nothing was written' in str(refused.value), case


def test_each_tier_text_names_no_row_of_the_cut_table(tmp_path):
    # j394 review I1: a row pointing at the other tier's table dangles once that table is cut
    standard = ' '.join(tiered(tmp_path / 'standard', 'standard').split())
    full = ' '.join(tiered(tmp_path / 'full', 'full').split())
    for gone in ('`full` row', '`full` table'):
        assert gone not in standard, gone
    for gone in ('`standard` row', '`standard` table'):
        assert gone not in full, gone


def test_the_agents_rule_points_at_the_pi_workers_file():
    # j394 review M4: the moved Pi workers text stays reachable from the always-loaded rule and the skill
    assert 'pi-workers.md' in (ROOT / 'rules' / 'agents.md').read_text(encoding='utf-8')
    assert (ROOT / 'skills' / 'sessions' / 'skill' / 'pi-workers.md').is_file()
    assert '${CLAUDE_SKILL_DIR}/pi-workers.md' in (ROOT / 'skills' / 'sessions' / 'skill' / 'SKILL.md').read_text(
        encoding='utf-8')


def test_every_list_with_rules_names_the_profile_first():
    lists = [*sorted((ROOT / 'machines').glob('*.json')), ROOT / 'benchmark' / 'machine.json',
             ROOT / 'harness' / 'antigravity' / 'machine-example.json']
    for path in lists:
        rules = json.loads(path.read_text(encoding='utf-8'))['rules']
        assert rules[0] == config.PROFILE_RULE, path.name


def test_working_with_the_user_points_at_the_profile_and_languages_follows_it():
    working = (ROOT / 'rules' / 'working-with-the-user.md').read_text(encoding='utf-8')
    assert '- Who the user is (reviews code or not): the profile rule.\n' in working
    assert 'does not write or review code' not in working
    languages = (ROOT / 'rules' / 'languages.md').read_text(encoding='utf-8')
    assert "Of the profile's languages, by where the code runs:" in languages and 'thin air' not in languages


def test_adopt_keeps_the_rendered_profile_out_of_rules(tmp_path):
    world = World(tmp_path)
    world.machine({'root': '{home}/dev', 'rules': ['profile', 'one'], 'profile': {'tier': 'full'}})
    world.run('install', '--machine', 'home', '--apply', now=NOW)
    live = world.live_bytes('CLAUDE.md')
    world.live_file('CLAUDE.md', live.replace(b'Text.', b'Changed.'))
    code, out = world.run('adopt', 'CLAUDE.md')
    assert code == 0 and 'Updated: rules/one.md' in out and 'profile' not in out, out
    assert not (world.sinter / 'rules' / 'profile.md').exists()
    assert json.loads((world.sinter / 'machines/home.json').read_text())['rules'] == ['profile', 'one']


def test_adopt_of_an_edited_profile_names_the_list_and_writes_no_rule(tmp_path):
    world = World(tmp_path)
    world.machine({'root': '{home}/dev', 'rules': ['profile', 'one']})
    world.run('install', '--machine', 'home', '--apply', now=NOW)
    live = world.live_bytes('CLAUDE.md')
    world.live_file('CLAUDE.md', live.replace(b'# Profile\n', b'# Profile\n\nMine.\n'))
    code, out = world.run('adopt', 'CLAUDE.md')
    assert code == 0 and 'Not adopted: the # Profile section' in out and '"profile"' in out, out
    assert not (world.sinter / 'rules' / 'profile.md').exists()
    assert json.loads((world.sinter / 'machines/home.json').read_text())['rules'] == ['profile', 'one']
