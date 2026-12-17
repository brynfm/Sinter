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


def test_rule_confines_a_destructive_test_before_its_first_failing_run():
    # plugin machines run the marketplace TDD skill, which Sinter cannot patch: the always-loaded rule carries it
    text = ' '.join(read('rules/testing.md').split())
    for needle in ('deletes, overwrites or writes outside the test', 'temp working folder', 'every root redirected',
                   'before its first failing run'):
        assert needle in text, needle


def test_code_review_labels_map_onto_the_ledger():
    # j136: /code-review (2.1.328) labels Important / Pre-existing / Nit; /simplify takes cleanups.
    text = ' '.join(read('rules/agents.md').split())
    for needle in ('`/code-review` labels', 'Pre-existing', 'Nit -> Minor', '`/simplify`'):
        assert needle in text, needle


def test_screenshot_reviews_run_on_opus_in_the_full_tier():
    # Screenshots on Opus (owner 2026-12-08); no row runs Fable (owner 2026-12-15: only where the coordinator names it).
    agents = read('rules/agents.md')
    full = ' '.join(agents[agents.index('`full` tier'):agents.index('`standard` tier')].split())
    row = [line for line in full.split('| Review of ') if line.startswith('screenshots')]
    shot = row[0].split('| |')[0] if row else ''
    assert shot.endswith('`opus` | `high` ') and 'fable' not in shot.casefold(), shot
    table = agents[agents.index('`full` tier'):agents.index('`standard` tier')].splitlines()
    fable_rows = [line for line in table if line.startswith('| ') and '`fable`' in line]
    assert not fable_rows, fable_rows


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


def test_only_a_small_low_risk_change_is_handed_over_before_its_review():
    # Owner 2026-12-16: risky areas keep review first; the job stays open until the findings close.
    rule = next(part for part in read('rules/agents.md').split('\n- ') if part.startswith('Small low-risk change'))
    text = ' '.join(rule.split())
    assert 'Never for history, data, deployments, security, guard and hooks, concurrency' in text
    assert 'stays open until its findings close' in text and 'Unsure -> review first' in text
