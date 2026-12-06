"""The project skills (specs docs/2026-10-17-analysis-and-design-design.md, docs/2026-10-17-production-change-design.md,
docs/2026-10-17-project-report-and-tracker-design.md): each stays small, keeps its spec's rules, and names only
commands this script takes, whole and as it would run them."""
import importlib.util
import re
import shlex
from pathlib import Path

import pytest

import sessions

SKILLS = Path(__file__).resolve().parents[3] / 'skills'  # the repo's skills/
PHASE_SKILLS = ['project-analysis', 'project-design', 'production-change', 'project-report', 'project-tracker']
COMMAND = re.compile(r'^(sessions\.py )?(project |projects(?= |$)|job |backlog |status |go )')
NEGATION = re.compile(r'\b(no|not|never|none|nothing)\b')


def only_negated(text: str, names) -> None:
    """Every line that names an effort word says it is never written (projects anti-goal: no effort, no ETA)."""
    for line in text.splitlines():
        if names(line):
            assert NEGATION.search(line.lower()), line


def skill_text(name: str, file: str = 'SKILL.md') -> str:
    return (SKILLS / name / 'skill' / file).read_text(encoding='utf-8')  # the default here is cp1252: it garbles —


def commands_in(text: str) -> list[list[str]]:
    """Each backticked command as argv: placeholders `<...>` become 1, `a | b` keeps a, brackets go."""
    found = []
    for span in re.findall(r'`([^`\n]+)`', text):
        if not COMMAND.match(span):
            continue
        line = re.sub(r'<[^<>]*>', '1', span.removeprefix('sessions.py '))
        line = re.sub(r'\s*\|\s*[^\s\]]+', '', line).replace('[', '').replace(']', '')
        found.append(shlex.split(line))
    return found


def files(skill: str) -> list[str]:
    return sorted(path.name for path in (SKILLS / skill / 'skill').glob('*.md'))


def test_commands_in_reads_a_span_as_the_script_would_take_it():
    assert commands_in('run `project p<id> --note "decided: <option>"` and `job j<task> [done | drop]`; '
                       'read `projects.md`, `projects`') == [
        ['project', 'p1', '--note', 'decided: 1'], ['job', 'j1', 'done'], ['projects']]


@pytest.mark.parametrize('skill', PHASE_SKILLS)
def test_skill_has_frontmatter_and_stays_under_6000_characters(skill):
    text = skill_text(skill)
    assert text.startswith(f'---\nname: {skill}\ndescription: ')
    assert len(text) <= 6000


@pytest.mark.parametrize('skill, file', [(skill, file) for skill in PHASE_SKILLS for file in files(skill)])
def test_every_command_a_skill_names_parses(skill, file):
    found = commands_in(skill_text(skill, file))
    if file != 'SKILL.md' and not found:
        pytest.skip('this file names no command')
    assert found
    for argv in found:
        try:
            sessions.build_parser().parse_args(argv)
        except SystemExit:
            pytest.fail(f'{skill}/{file} names a command the script does not take: {" ".join(argv)}')


@pytest.mark.parametrize('skill', PHASE_SKILLS)
def test_skill_commands_avoid_runtime_refusals(skill):
    for file in files(skill):
        for argv in commands_in(skill_text(skill, file)):
            assert not (argv[:2] == ['job', 'new'] and {'--project', '--phase', '--after'} & set(argv)), argv
            assert argv != ['job', 'done'], argv  # by handle: the current job moves when the lead takes an entry
            assert not (argv[:2] == ['project', 'new'] and '--note' in argv), argv
            assert not (argv[0] == 'project' and {'done', 'drop', 'reopen'} & set(argv[2:3])
                        and {'--note', '--docs', '--due', '--start', '--lead'} & set(argv)), argv


def test_analysis_keeps_the_specs_rules():
    text = skill_text('project-analysis')
    for words in ('capability', 'Task: j', 'never effort', 'deep-research', 'grilling', '—', 'analysis decided:',
                  'analysis rejected:', 'analysis deferred:', 'job j<task> done', 'house template',
                  '.claude/templates/analysis.md'):
        assert words in text, words
    template = skill_text('project-analysis', 'analysis-template.md')
    for heading in ('1 Summary', '2 Need and trigger', '3 Requirements', '4 Options', '5 Recommendation', '6 Shape',
                    '7 Running it', '8 Out of scope', '9 Staging', '10 Risks and assumptions', '11 Deferred to design',
                    '12 Decision asked', '13 Sources'):
        assert heading in template, heading
    assert 'shoulds met' in template


def test_design_keeps_the_specs_rules():
    extra = SKILLS / 'project-design' / 'skill' / 'handovers.md'
    text = skill_text('project-design') + (skill_text('project-design', 'handovers.md') if extra.exists() else '')
    for words in ('Project: p<id>', '(design)', '(build)', '--after', 'superpowers:brainstorming',
                  'backlog add --from <id> --job j<id>', 'backlog done j<entry>', 'not closed', 'design closed',
                  'design reopened:', 'Registered, not running', 'job j<lead task> current',
                  '.claude/templates/design.md', 'product given by', '--next', 'job j<task> done',
                  'project p<id> --docs <folder>',  # final review 1: the docs folder when design comes first
                  'meant for another session',  # 2: no build piece left as the lead's current job
                  '(when ordered)',  # 5: the after line only for an ordered piece
                  'constraints:',  # 6: a design question carries its constraints
                  'one round',  # 7: drafted first, one round of asks
                  '/production-change', 'Change p<id>:', '--phase rollout',  # production change: rollout tasks early
                  'its outcome is recorded'):  # final review 6: the early change task has its own done condition
        assert words in text, words
    assert 'never run superpowers:brainstorming' in text.lower()
    template = skill_text('project-design', 'design-template.md')
    for heading in ('Shape', 'Decisions', 'Pieces', 'Seams', 'change task', 'Exit gate', 'Parked'):
        assert heading in template, heading


def test_design_serves_a_feature_across_sessions_and_its_seams():
    # The user, 2026-10-21: a game feature (a tank: hull, turret, guns, HUD, sound, effects, look) is a project too.
    # The lead designs the whole and the seams between pieces; each piece's session designs, plans and builds its own.
    skill = skill_text('project-design')
    description = skill.split('\n')[2]
    assert 'a feature built across sessions' in description
    assert 'one session builds' in skill  # still not for a feature one session builds alone (body: description cap)
    assert 'Seams.' in skill
    assert 'meeting the seams' in skill_text('project-design', 'handovers.md')
    assert 'a feature built across sessions' in (SKILLS / 'sessions' / 'skill' / 'projects.md').read_text(encoding='utf-8')


@pytest.mark.parametrize('skill', PHASE_SKILLS)
def test_no_backticked_span_wraps_across_a_line(skill):
    # A command split over two lines escapes commands_in, and so the parse test (Task 7 ruling).
    for file in files(skill):
        for number, line in enumerate(skill_text(skill, file).splitlines(), 1):
            assert line.startswith('    ') or line.count('`') % 2 == 0, f'{skill}/{file}:{number}: {line}'


def test_project_notes_only_in_the_leads_steps():
    # Only a project's lead or the coordinator may write its notes (_may_change_project): an owner session closing a
    # handed-over change would be refused, so its steps hand the result back and the lead's steps write the note.
    named = set()
    for file in files('production-change'):
        for argv in commands_in(skill_text('production-change', file)):
            if argv[0] == 'project' and '--note' in argv:
                assert file == 'lead-rollout.md', (file, argv)
                named.add(file)
    assert named == {'lead-rollout.md'}


GENERIC_TENANT_WORDS = ('data/docs/', 'Contoso')  # not private: a tenant-style doc path, the stock example company


def assert_no_tenant_values(skill: str, monkeypatch) -> None:
    """No tenant's values in the skill's files. A real tenant's values are private: they live in the owner's gitignored
    names list (sinterlib/pack.py finds and reads it, matches as publish does), never in this tracked file. No list
    -> skip, after the generic words are checked; a failure names file and line, never the private name."""
    for file in files(skill):
        text = skill_text(skill, file)
        for word in GENERIC_TENANT_WORDS:
            assert word not in text, (file, word)
    monkeypatch.syspath_prepend(str(SKILLS.parent))
    from sinterlib import pack
    names = pack._names(SKILLS.parent)
    if not names:
        pytest.skip('no private names list in this checkout: tenant values not checked')
    private = pack.private_pattern(names)
    hits = [(file, number) for file in files(skill)
            for number, line in enumerate(skill_text(skill, file).splitlines(), 1) if private.search(line)]
    assert hits == [], f'private names at {hits}'


def test_change_keeps_the_specs_rules(monkeypatch):
    text = '\n'.join(skill_text('production-change', file) for file in files('production-change'))
    for words in ('Task: j', 'reads `none`', '.claude/templates/change.md', 'template: <path>', 'check_record.py',
                  '${CLAUDE_SKILL_DIR}', 'abort-safe', 'irreversible', 'at most 80 characters', 'job j<task> done',
                  'job j<task> drop', 'every record final',  # final review 1: the retry is the same task
                  'retry <slug>',  # 5: a retried change's row keeps its earlier attempts
                  'stays open', 'never push', 'interview.md', 'record.md', 'runbook.md', 'profile.md',
                  'lead-rollout.md', 'Status: submitted', '## Outcome', '--next', 'Change p<id>:',
                  '--phase rollout', 'Rollout: <project>', 'rollout done', 'only on an open task',
                  'backlog add --from <id> --job j<id> --text-file <file>', 'backlog done j<entry>',
                  'Registered, not running', 'job j<rollout task> current'):
        assert words in text, words
    assert_no_tenant_values('production-change', monkeypatch)  # one framework: no tenant's values in the skill


def test_record_contract_names_every_gate_section():
    path = SKILLS / 'production-change' / 'skill' / 'scripts' / 'check_record.py'
    spec = importlib.util.spec_from_file_location('check_record', path)
    assert spec is not None and spec.loader is not None
    gate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gate)
    record = skill_text('production-change', 'record.md')
    for section in gate.REQUIRED_SECTIONS:  # whole heading: `## Backout` inside `## Backout Plan` passes no leftover
        assert f'`## {section}`' in record, section
    named = [record.index(f'`## {section}`') for section in gate.REQUIRED_SECTIONS]
    assert named == sorted(named), 'record.md lists the gate sections out of gate order'
    assert f'under {gate.WORD_BUDGET} words' in record


# j355 (R2, R3): the record's risk labels and impact meanings, in the skill and its chat copy; the old shape's
# terms gone from both. Step 1's **Scope.** label is a workflow step, not a record label: not swept.
CHAT_CHANGE = SKILLS.parent / 'chat' / 'skills' / 'production-change'
RISK_LABELS = ('Affected services and users', 'Impact during the change', 'Risk', 'Backout readiness',
               'Change window', 'Approvals', 'Communication')
IMPACT_MEANINGS = ('Low = users notice nothing', 'Medium = reduced capability in the window',
                   'High = the service unavailable to some users in the window')
OLD_RECORD_TERMS = re.compile(r'STAC|profile-halo|\bIdentity\b|Implementation Shape|transparent|degradation|'
                              r'level_of_impact|reason_for_change|internet_facing|change_category|change-plan|'
                              r'Technical impact|Abort-safe and contingency')


@pytest.mark.parametrize('folder', [SKILLS / 'production-change' / 'skill', CHAT_CHANGE], ids=['skill', 'chat'])
def test_the_record_keeps_the_common_risk_labels_and_impact_meanings(folder):
    record = ' '.join((folder / 'record.md').read_text(encoding='utf-8').split())
    assert '; '.join(RISK_LABELS) in record  # the shape table, in order
    for label in RISK_LABELS:
        assert f'**{label}.**' in record, label
    for meaning in IMPACT_MEANINGS:
        assert meaning in record, meaning
    for path in sorted(folder.glob('*.md')):
        hits = OLD_RECORD_TERMS.findall(path.read_text(encoding='utf-8'))
        assert hits == [], f'{path.name}: {hits}'


def test_the_stock_form_example_shows_no_values_as_every_forms():
    # Each house configures its change form: an enum row shown with bare values would be pasted as if every form had
    # them (final review 2). Each enum row carries a `<your form's ...>` placeholder.
    rows = {line.split('|')[1].strip(): line for line in skill_text('production-change', 'profile.md').splitlines()
            if line.startswith('| ') and not line.startswith('| Field')}
    for field in ('change_type', 'risk', 'impact', 'affected_services', 'approvals'):
        assert '<' in rows[field], rows[field]


def joined(skill: str) -> str:
    return '\n'.join(skill_text(skill, file) for file in files(skill))


def test_report_keeps_the_specs_rules():
    text = joined('project-report')
    for words in ('export --json', 'Reported:', 'Progress:', 'to date', 'Changes to the plan',
                  '.claude/templates/report.md', 'template: <path>', 'on track, at risk, late, no date', 'scope grew',
                  'suffix `-2`', "on the user's word", 'Needs attention', '.claude/rules/sessions.md',
                  'done 5 -> 7, counted 24 -> 31',  # final review M3: a done jump with no task listed is said
                  'reopened',  # M4: a reopen is a change to the plan
                  'no lead'):  # M1: a project whose lead was forgotten
        assert words in text, words
    only_negated(text, lambda line: 'estimat' in line.lower() or re.search(r'\bETA\b', line))
    template = skill_text('project-report', 'report-template.md')
    for heading in ('Headline', 'Progress', 'Changes to the plan', 'Done in the period', 'In progress',
                    'Risks and blockers', 'Decisions needed', 'Next', 'Needs attention'):
        assert heading in template, heading


def test_only_the_tracker_and_the_rollout_write_project_notes_among_the_new_skills():
    # project-report is read-only; the tracker's one note is the lead's first push (only a lead may write notes).
    for skill, allowed in (('project-report', set()), ('project-tracker', {'SKILL.md'})):
        named = {file for file in files(skill) for argv in commands_in(skill_text(skill, file))
                 if argv[0] == 'project' and '--note' in argv}
        assert named == allowed, (skill, named)


def test_tracker_keeps_the_specs_rules(monkeypatch):
    text = joined('project-tracker')
    for words in ('Lead check, first', 'before any connector call', '(j<id>)', 'adopted',
                  'the moment its create returns', 'never closed as done', "Won't Do", 'not planned', '`dropped: `',
                  'not mirrored', 'tools/list', '.claude/templates/tracker.md', 'template: <path>', 'Dropped:',
                  'Confirm:', 'project p<id> --json', 'never applied to Sinter', 'paste-ready',
                  'https://mcp.asana.com/v2/mcp', 'at most 30 dependencies', 'a house skill that already pushes plans',
                  'No mapping file', 'history row `tracker: <tool> <url>`',  # final review I1: no twin project
                  'lead.id', 'CLAUDE_CODE_SESSION_ID',  # M2: the lead compared by id, not by a name that changes
                  'lead is null'):  # M1: a lead-less project
        assert words in text, words
    only_negated(text, lambda line: 'estimat' in line.lower() or ('task' in line.lower() and 'due' in line.lower()))
    assert_no_tenant_values('project-tracker', monkeypatch)


EXPORT_PAGE = SKILLS / 'sessions' / 'skill' / 'export.md'


def flat(text: str) -> str:
    return ' '.join(text.split())


def test_report_and_tracker_read_the_export():  # j200: every reader takes the same numbers
    assert 'export --json' in skill_text('project-report') and 'export --json' in skill_text('project-tracker')


def test_report_takes_its_numbers_from_the_export_not_project_json():
    text = joined('project-report')
    assert 'project p<id> --json' not in text and 'projects --json' not in text
    skill = flat(skill_text('project-report'))
    for words in ('`export --json --project p<id>`', '`export --json`', 'never recomputed', '`--with-text`',
                  '`--since <previous Reported: stamp minus 60 s>`', '`closed_how` done', '`closed_at`', 'dedupe by job id',
                  'as_of'):
        assert words in skill, words
    # j200 fix: the filter takes the margin too, a job the previous report already listed is dropped
    assert 'at or after (previous `Reported:` stamp minus 60 s)' in skill
    assert 'already listed as done in the previous report' in skill


def test_report_names_only_fields_the_export_page_spells():
    page = EXPORT_PAGE.read_text(encoding='utf-8')
    skill = skill_text('project-report')
    for field in ('percent', 'done', 'counted', 'phases', 'state', 'closed_at', 'closed_how', 'as_of', 'after', 'owner',
                  'stage', 'due_why', 'change', 'lead', 'start', 'due', 'history', 'phase', 'at'):
        assert f'`{field}`' in page, field
    for field in ('percent', 'done', 'counted', 'phases', 'state', 'closed_at', 'closed_how', 'as_of', 'after', 'due_why',
                  'change'):
        assert f'`{field}`' in skill, field


def test_report_template_reported_line_is_the_exports_as_of():
    template = flat(skill_text('project-report', 'report-template.md'))
    assert 'Reported: <UTC stamp>' in template and "the export's `as_of`" in template


def test_report_derives_what_the_export_leaves_out():
    skill = flat(skill_text('project-report'))
    for words in ('elapsed', 'days left', 'held', 'export.md', 'Left out'):
        assert words in skill, words


def test_tracker_keeps_project_json_for_the_lead_check_only():
    text = skill_text('project-tracker')
    assert text.count('`project p<id> --json`') == 1
    lead_step = text.split('1. **Lead check, first.**', 1)[1].split('2. **Profile.**', 1)[0]
    assert '`project p<id> --json`' in lead_step and 'no session ids' in flat(lead_step)
    flat_text = flat(text)
    assert '`export --json --project p<id> --with-text`' in flat_text
    assert 'history `change`' in flat_text and 'tracker: <tool> <url>' in flat_text
    assert 'project p<id> --json' not in skill_text('project-tracker', 'tracker-asana.md')


NOT_EXPORT_KEYS = {'go', 'language', 'none'}  # backticked words in these files that name no export key


def test_every_lowercase_backticked_word_in_the_report_and_tracker_is_an_export_key():
    page = EXPORT_PAGE.read_text(encoding='utf-8')
    for skill, file in (('project-report', 'SKILL.md'), ('project-report', 'report-template.md'),
                        ('project-tracker', 'SKILL.md')):
        words = set(re.findall(r'`([a-z_]+)`', skill_text(skill, file)))
        for word in sorted(words - NOT_EXPORT_KEYS):
            assert f'`{word}`' in page, (skill, file, word)


def test_report_matches_done_tasks_by_the_ids_it_wrote_in_the_previous_report():
    skill, template = flat(skill_text('project-report')), flat(skill_text('project-report', 'report-template.md'))
    assert 'each done task as `<title> (j<id>)`' in skill and "matches the previous report's Done section by those ids" in skill
    assert '`<title> (j<id>)`' in template


def test_report_scopes_a_projects_tasks_and_the_portfolio_from_the_one_export():
    skill = flat(skill_text('project-report'))
    assert "A project's tasks = `jobs` with `project` = its `id` and `counted` true" in skill
    assert 'the portfolio covers only projects with `closed_how` null' in skill


def test_report_stamp_is_the_plain_calls_as_of_and_a_missing_due_leaves_elapsed_and_days_left_out():
    skill = flat(skill_text('project-report'))
    assert "`Reported:` = the plain call's `as_of`" in skill
    assert 'with no `due`, elapsed % and days left are left out' in skill


def test_tracker_facts_name_handle_and_counted_and_say_with_text_also_returns_job_text():
    text = flat(skill_text('project-tracker'))
    assert '`handle`' in text and '`counted`' in text
    assert '`--with-text` also returns job `text` and history `note`: read, never pushed' in text


def test_portfolio_counts_projects_by_state_and_splits_who_each_wait_is_on():  # j202: read interface item 4
    skill, template = flat(skill_text('project-report')), flat(skill_text('project-report', 'report-template.md'))
    portfolio = template[template.index('# Portfolio'):]
    assert 'By state: on track <n> · at risk <n> · late <n> · no date <n> · no tasks yet <n>' in portfolio
    assert '## Waiting on a person' in portfolio and '## Waiting on a session or team' in portfolio
    assert 'Waiting on a person = `waiting_on` items with `kind` `user`' in skill
    assert '`kind` `session` (its `name`) or `blocked`' in skill
    assert 'Decisions needed: the `kind` `user` items first' in skill
    assert 'One project: its `session` and `blocked` items go in Risks' in skill
    assert "Portfolio: projects counted by `state` and both waiting lists, from its projects' jobs only" in skill
    assert 'never ask text' in skill and '| ask id |' in portfolio and 'never quoted ask text' in portfolio
    assert '"unnamed session"' in portfolio and '"blocked"' in portfolio
