"""j376: contributing back to Sinter is opt-in, asked once at install (`install --contribute yes|no`, recorded); yes ->
CLAUDE.md takes rules/contribute.md last; no or unanswered -> absent, the plan and the apply ask again."""
import json
from datetime import datetime

import pytest

from helpers import ROOT, World
from sinterlib import config, contribute, notice, plan

NOW = datetime(2026, 12, 12, 9, 0, 0)
HEADING = '# Contributing back to Sinter'
RULE_TEXT = f'{HEADING}\n\nOffer once.\n'
REFUSED = 'set by install --contribute yes|no'
NOT_ADOPTED = 'Not adopted: the contributing section follows install --contribute yes|no'


@pytest.fixture
def world(tmp_path, monkeypatch):
    """A World with rules/contribute.md; no managed folder, so no sandbox rule joins from this machine."""
    made = World(tmp_path)
    made.sinter_file('rules/contribute.md', RULE_TEXT)
    monkeypatch.setattr(config, 'managed_folders', lambda: [])
    return made


def recorded(world) -> dict:
    return json.loads(plan.record_path(world.claude).read_text(encoding='utf-8'))


def test_an_unanswered_plan_asks_and_installs_no_contributing_rule(world):
    code, out = world.run('install', '--machine', 'home')
    assert code == 0, out
    assert contribute.QUESTION in out.splitlines()
    assert 'An AI installing for you asks you; it never answers for you.' in contribute.QUESTION
    assert config.load(world.sinter, world.env, 'home').machine['rules'] == ['one']
    assert world.live_bytes('CLAUDE.md') is None and not plan.record_path(world.claude).exists()


def test_contribute_yes_apply_records_yes_and_installs_the_rule(world):
    code, out = world.run('install', '--machine', 'home', '--contribute', 'yes', '--apply', now=NOW)
    assert code == 0, out
    assert recorded(world)['contribute'] == 'yes'
    assert HEADING in world.live_bytes('CLAUDE.md').decode('utf-8')


def test_a_recorded_yes_keeps_the_rule_and_asks_nothing(world):
    world.run('install', '--machine', 'home', '--contribute', 'yes', '--apply', now=NOW)
    code, out = world.run('install')
    assert code == 0, out
    assert contribute.QUESTION not in out and 'Nothing to write.' in out
    ctx = config.load(world.sinter, world.env, 'home', plan.load_record(world.claude))
    assert ctx.machine['rules'] == ['one', 'contribute']
    assert HEADING in world.live_bytes('CLAUDE.md').decode('utf-8')


def test_contribute_no_apply_records_no_and_leaves_the_rule_out(world):
    code, out = world.run('install', '--machine', 'home', '--contribute', 'no', '--apply', now=NOW)
    assert code == 0, out
    assert recorded(world)['contribute'] == 'no'
    assert HEADING not in world.live_bytes('CLAUDE.md').decode('utf-8')
    assert contribute.QUESTION not in out


def test_the_flag_on_a_plan_shows_the_rule_records_nothing_and_write_it_repeats_it(world):
    world.run('install', '--machine', 'home', '--apply', now=NOW)
    code, out = world.run('install', '--contribute', 'yes')
    assert code == 0, out
    assert f'+{HEADING}' in out
    assert 'Write it: sinter.py install --machine home --contribute yes --apply' in out
    assert 'contribute' not in recorded(world)
    assert contribute.QUESTION not in out


def test_an_unanswered_apply_asks_before_the_check_line(world):
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)
    lines = out.splitlines()
    assert code == 0 and lines[-1] == 'Check: pass', out
    assert lines.index(contribute.QUESTION) < len(lines) - 1
    assert 'contribute' not in recorded(world)


@pytest.mark.parametrize('local', [False, True])
def test_a_machine_list_naming_contribute_is_refused(world, local):
    if local:  # a local list laid over its kind, by rules_add
        world.sinter_file(config.LOCAL_LIST_DEFAULT, json.dumps({'base': 'home', 'rules_add': ['contribute']}))
    else:
        world.machine({'root': '{home}/dev', 'rules': ['one', 'contribute']})
    code, out = world.run('install', '--machine', 'home', '--contribute', 'yes', '--apply', now=NOW)
    assert code == 1 and REFUSED in out, out
    assert world.live_bytes('CLAUDE.md') is None and not plan.record_path(world.claude).exists()


def test_adopt_on_a_yes_machine_never_saves_or_adopts_the_contributing_section(world):
    world.run('install', '--machine', 'home', '--contribute', 'yes', '--apply', now=NOW)
    world.live_file('CLAUDE.md', f'# One\n\nText.\n# Two new\n\nT.\n{HEADING}\n\nChanged.\n')
    code, out = world.run('adopt', 'CLAUDE.md')
    assert code == 0 and NOT_ADOPTED in out, out
    assert json.loads((world.sinter / 'machines/home.json').read_text())['rules'] == ['one', 'two-new']
    assert (world.sinter / 'rules/contribute.md').read_text(encoding='utf-8') == RULE_TEXT


def test_adopt_on_a_yes_machine_with_the_section_unchanged_says_nothing_of_it(world):
    world.run('install', '--machine', 'home', '--contribute', 'yes', '--apply', now=NOW)
    world.live_file('CLAUDE.md', f'# One\n\nText.\n# Two new\n\nT.\n{RULE_TEXT}')
    code, out = world.run('adopt', 'CLAUDE.md')
    assert code == 0 and 'contribut' not in out.lower(), out
    assert json.loads((world.sinter / 'machines/home.json').read_text())['rules'] == ['one', 'two-new']


def test_adopt_on_a_yes_machine_with_the_section_deleted_says_so(world):
    world.run('install', '--machine', 'home', '--contribute', 'yes', '--apply', now=NOW)
    world.live_file('CLAUDE.md', '# One\n\nText.\n')
    code, out = world.run('adopt', 'CLAUDE.md')
    assert code == 0 and NOT_ADOPTED in out and 'Dropped' not in out, out
    assert (world.sinter / 'rules/contribute.md').read_text(encoding='utf-8') == RULE_TEXT


def test_adopt_on_a_no_machine_with_the_section_hand_added_writes_nothing_to_rules(world):
    world.run('install', '--machine', 'home', '--contribute', 'no', '--apply', now=NOW)
    before = {path.name: path.read_bytes() for path in (world.sinter / 'rules').iterdir()}
    world.live_file('CLAUDE.md', f'# One\n\nText.\n{HEADING}\n\nMine.\n')
    code, out = world.run('adopt', 'CLAUDE.md')
    assert code == 0 and NOT_ADOPTED in out, out
    assert {path.name: path.read_bytes() for path in (world.sinter / 'rules').iterdir()} == before
    assert json.loads((world.sinter / 'machines/home.json').read_text())['rules'] == ['one']


def test_an_unanswered_record_writes_no_contribute_key():
    record = plan.Record(machine='home')
    assert 'contribute' not in json.loads(plan.record_json(record))
    assert json.loads(plan.record_json(plan.Record(machine='home', contribute='yes')))['contribute'] == 'yes'


@pytest.mark.parametrize('value', ['maybe', 'YES', 5, None])
def test_any_recorded_value_but_yes_or_no_is_unanswered(value):
    assert contribute.answer(None, plan.record_from({'machine': 'home', 'contribute': value})) == ''


def test_the_flag_wins_over_the_record():
    assert contribute.answer('no', plan.Record(contribute='yes')) == 'no'
    assert contribute.answer(None, plan.Record(contribute='yes')) == 'yes'
    assert contribute.answer(None, None) == ''


def test_status_on_a_yes_machine_shows_no_claude_md_drift(world):
    world.run('install', '--machine', 'home', '--contribute', 'yes', '--apply', now=NOW)
    code, out = world.run('status')
    assert code == 0 and 'CLAUDE.md' not in out, out


def test_the_session_start_notice_on_a_yes_machine_shows_no_drift(world):
    world.run('install', '--machine', 'home', '--contribute', 'yes', '--apply', now=NOW)
    assert notice.brief_line(world.sinter, world.env) == ''
    world.live_file('CLAUDE.md', '# One\n\nText.\n')  # the notice does see a real edit
    assert notice.brief_line(world.sinter, world.env) != ''


def read(relative: str) -> str:
    return ' '.join((ROOT / relative).read_text(encoding='utf-8').split())


def test_no_shipped_text_starts_a_contribution_unasked():
    """Test 14: only rules/contribute.md (installed on a yes) raises or offers; everything else waits for the user."""
    assert 'sessions.py raise' not in read('rules/working-with-the-user.md')
    rule = read('rules/contribute.md')
    assert rule.startswith(HEADING) and 'sessions.py raise' in rule
    assert "post only on the person's yes to that one item" in rule
    assert 'contribute it' not in read('skills/stacks/skill/choose.md')
    assert 'stacks contribution' not in read('skills/sessions/skill/suggest.md')
    when = read('skills/stacks/skill/contribute.md').split('When: ')[1].split('. ')[0]
    assert 'the user asks' in when and 'contribute rule' in when and 'offer once' not in when
    assert 'contribute mode' not in read('skills/security-test/skill/SKILL.md')
    assert 'every machine and project' not in read('skills/stacks/skill/SKILL.md')
    for relative in ('mods/guard/hooks/crash.ts', 'skills/sessions/skill/pi/sinter-session/guard/crash.ts',
                     'skills/sessions/skill/pi/sinter-session/index.ts'):
        assert 'raise it for Sinter' not in read(relative), relative
    assert '--contribute' in read('.claude/skills/setup-sinter/SKILL.md')
    failures = read('AGENTS.md').split('## Failures')[1]
    assert "only on the user's yes" in failures and 'issues/' in failures


def test_a_sandbox_rule_added_later_goes_before_the_contributing_rule():
    """install --sandbox appends after load: the contributing rule stays last, so CLAUDE.md keeps one order."""
    machine, _ = config.with_sandbox_rule({'rules': ['one', 'contribute']}, 'install --sandbox')
    assert machine['rules'] == ['one', 'sandbox', 'contribute']


def test_flipping_a_yes_install_to_no_takes_the_section_out_and_records_no(world):
    world.run('install', '--machine', 'home', '--contribute', 'yes', '--apply', now=NOW)
    assert HEADING in world.live_bytes('CLAUDE.md').decode('utf-8')
    code, out = world.run('install', '--contribute', 'no', '--apply', now=NOW)
    assert code == 0 and 'Check: pass' in out, out
    assert recorded(world)['contribute'] == 'no'
    assert HEADING not in world.live_bytes('CLAUDE.md').decode('utf-8')
    assert contribute.QUESTION not in out


def test_every_rule_but_contribute_ends_with_a_blank_line_so_the_next_rule_never_runs_on():
    ends = {path.name: path.read_bytes().endswith(b'\n\n') for path in (ROOT / 'rules').glob('*.md')
            if path.name != 'contribute.md'}
    assert ends and all(ends.values()), [name for name, ok in ends.items() if not ok]
