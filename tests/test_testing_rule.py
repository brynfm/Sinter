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
    assert "a command-guard review's brief" in ' '.join(read('rules/on-demand/agents.md').split())


def test_review_first_only_for_history_data_secrets_deployments():
    # Owner 2026-12-18 (j723): every change lands first, its review behind, except these; the job stays open until
    # the findings close. New work keeps its spec and review before the build. The always-loaded text says it too: it
    # decides the order of work.
    rule = next(part for part in read('rules/on-demand/agents.md').split('\n- ') if part.startswith('Land first, review behind'))
    text = ' '.join(rule.split())
    assert 'Review first only for history rewrites, data migrations, keys and secrets, deployments' in text
    assert 'stays open until its findings close' in text
    assert 'A spec or plan written -> its independent review, unasked' in ' '.join(read('rules/on-demand/agents.md').split())
    short = ' '.join(read('rules/agents.md').split())
    assert 'Before landing only for history, data migrations, keys, deployments' in short
