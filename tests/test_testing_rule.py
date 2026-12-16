import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def read(path):
    return (ROOT / path).read_text(encoding='utf-8')


def test_every_machine_composes_the_testing_rule_after_heavy_work():
    machines = sorted((ROOT / 'machines').glob('*.json'))
    assert machines
    for path in machines:
        rules = json.loads(path.read_text(encoding='utf-8'))['rules']
        assert 'testing' in rules, path.name
        assert rules.index('testing') == rules.index('heavy-work') + 1, path.name


def test_rule_names_the_runner_tiers_and_precedence():
    text = read('rules/testing.md')
    assert text.startswith('# Testing')
    assert text.endswith('\n\n')  # a blank line last: rules join end to end (test_capture), headings stay apart
    assert text.count('\n# ') == 0
    for needle in ('~/.claude/skills/testing/testing.py', 'run --since <BASE>', '--full --fresh', 'CANNOT RUN',
                   'PAUSED', 'test-driven-development', 'verification-before-completion', 'executing-plans',
                   'subagent-driven-development', 'push batch'):
        assert needle in text, needle
    assert 'Robin' not in text


def test_rule_confines_a_destructive_test_before_its_first_failing_run():
    # plugin machines run the marketplace TDD skill, which Sinter cannot patch: the always-loaded rule carries it
    text = ' '.join(read('rules/testing.md').split())
    for needle in ('deletes, overwrites or writes outside the test', 'temp working folder', 'every root redirected',
                   'before its first failing run'):
        assert needle in text, needle


def test_fix_proof_is_targeted_and_the_full_tier_runs_per_push_batch():
    text = ' '.join(read('rules/agents.md').split())
    assert 'the suite is green' not in text
    assert 'reads the report and runs the suite' not in text
    for needle in ('targeted tests', 'full tier', 'never re-runs', 'push batch'):
        assert needle in text, needle


def test_code_review_labels_map_onto_the_ledger():
    # j136: /code-review (2.1.328) labels Important / Pre-existing / Nit; /simplify takes cleanups.
    text = ' '.join(read('rules/agents.md').split())
    for needle in ('`/code-review` labels', 'Pre-existing', 'Nit -> Minor', '`/simplify`'):
        assert needle in text, needle


def test_screenshot_reviews_run_on_opus_in_the_full_tier():
    # j388 (owner 2026-12-08): Fable only for final reviews of the most demanding work; screenshots move to Opus.
    agents = read('rules/agents.md')
    full = ' '.join(agents[agents.index('`full` tier'):agents.index('`standard` tier')].split())
    row = [line for line in full.split('| Review of ') if line.startswith('screenshots')]
    shot = row[0].split('| |')[0] if row else ''
    assert shot.endswith('`opus` | `high` ') and 'fable' not in shot.casefold(), shot
    table = agents[agents.index('`full` tier'):agents.index('`standard` tier')].splitlines()
    fable_rows = [line for line in table if line.startswith('| ') and '`fable`' in line]
    assert len(fable_rows) == 1 and fable_rows[0].startswith('| Final whole-branch review'), fable_rows


def test_lean_worker_owns_its_scratch_and_commit_message():
    text = ' '.join(read('agents/lean-worker.md').split())
    for rule in ('fresh, unique folder', 'exclusive creation', 'never overwrite or delete',
                 'fresh message file for each commit attempt', 'Refuse a stale or unowned `-F` file',
                 'If staging fails', 'check the staged paths'):
        assert rule in text


def test_lean_worker_checks_generated_outputs_and_shared_builds():
    text = ' '.join(read('agents/lean-worker.md').split())
    for rule in ('shared compiled tree', 'compile and fail at run time', 'outside the build',
                 'regenerate dependent files', 'committed generator', 'map audit for the affected targets',
                 'report any unchecked outputs'):
        assert rule in text


def test_carriers_point_at_the_tiers():
    assert 'targeted' in read('agents/lean-worker.md')
    assert 'path of the file holding the details' in ' '.join(read('agents/lean-worker.md').split())
    heavy = read('rules/heavy-work.md')
    assert 'full test tier' in heavy
    assert 'whole test suite' not in heavy
    handovers = ' '.join(read('skills/project-design/skill/handovers.md').split())
    assert 'targeted tests green' in handovers
    assert "tested by your area's rules" not in handovers
    assert 'testing rule' in read('rules/working-with-the-user.md')


def test_a_brief_quotes_the_decision_hits_for_its_topic():
    # j194 (owner, a145): a brief carries the owner decisions its topic matches; redoing or contradicting one asks first.
    agents = read('rules/agents.md')
    start = agents.index("An agent's brief carries every decision")
    brief = ' '.join(agents[start:agents.index('\n\n', start)].split())
    for needle in ('decision-hit lines for its topic', '`knowledge.py find --decisions`',
                   'redoes or contradicts one -> ask the user first'):
        assert needle in brief, needle


def test_worktrees_names_the_plan_batch_rule():
    # j207 (owner, 2026-11-27): a passed plan batch runs at once; inline and agentless surfaces run in order.
    agents = read('skills/sessions/skill/agent-rules.md')
    start = agents.index('## Worktrees (')
    worktrees = ' '.join(agents[start:agents.index('\n\n##', start)].split())
    for needle in ('`sessions.py batch', 'passed batch only', 'run the tasks in order',
                   'plan review checks independence', 'up to 3 builders'):
        assert needle in worktrees, needle


def test_a_command_guard_review_brief_names_the_shell_quoting_forms():
    agents = read('skills/sessions/skill/agent-rules.md')
    brief = ' '.join(agents[agents.index('## The brief, the rest'):].split())
    for needle in ('command-parsing guard', 'backslash escape', 'line continuation', "ANSI-C `$'...'`",
                   'locale `$"..."`', 'heredoc delimiter', 'backtick escape', "here-strings `@'...'@`",
                   'typographic quotes', '`--%`', 'names the covering test or reports the gap'):
        assert needle in brief, needle
    assert "a command-guard review's brief" in ' '.join(read('rules/agents.md').split())


def test_a_fix_to_landed_work_carries_its_escape_stage():
    agents = read('rules/agents.md')
    rounds = ' '.join(agents[agents.index('Review rounds:'):agents.index('Agent type:')].split())
    for needle in ('trailer `Escape: <stage>`', 'last paragraph', 'the earliest stage that should have caught it',
                   '`testing.py escapes`'):
        assert needle in rounds, needle


def test_a_trap_met_twice_becomes_a_test_hook_or_check():
    text = ' '.join(read('rules/working-with-the-user.md').split())
    for needle in ('met a second time', 'a test, hook or check that fails on it', 'not another prose line'):
        assert needle in text, needle


def test_a_change_a_person_sees_ends_with_one_real_run():
    text = ' '.join(read('rules/testing.md').split())
    for needle in ('one real run of that use', 'tests alone do not close it', 'unverified, and why'):
        assert needle in text, needle
