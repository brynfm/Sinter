"""testing.py findings: every review finding id ends fixed (an existing commit on a ledger line naming it) or ruled
(ruling/accept/reject/defer + an existing commit or path); anything else exits 1."""
import pytest

import testing_findings


@pytest.mark.parametrize('line, ids', [
    ('I1. mods/x/tokens.ts:372-376 sends a total.', ['I1']),
    ('- M1 (Minor) sessions_advance.py:204 frees a place.', ['M1']),
    ('### I1 Guard G6 lacks the env half', ['I1']),
    ('- N4 No tripwire for `git push --no-verify`', ['N4']),
    ('- **C2** crash on empty input', ['C2']),
    ('| T2-M1 heading in a fence | fix | x |', ['T2-M1']),
])
def test_a_review_line_opening_with_an_id_is_a_finding(line, ids):
    assert testing_findings.review_ids(line + '\n').ids == ids


def test_numbered_items_under_a_severity_heading_take_its_letter():
    text = '## Important\n\n1. G6 carve-out desynchronised\n2. tests missing\n## Minor\n1. typo\n'
    assert testing_findings.review_ids(text).ids == ['I1', 'I2', 'M1']


def test_numbered_items_under_another_heading_are_not_findings():
    assert testing_findings.review_ids('## Checks asked\n\n1. Callers of `_place`\n').ids == []


def test_a_finding_line_with_no_id_is_kept_as_unread():
    text = '## New findings\n- Minor: needs.ts summary has no DOM test.\n- Critical/Important: none.\n'
    assert [number for number, _ in testing_findings.review_ids(text).unread] == [2]


@pytest.mark.parametrize('text, ids', [
    ('- I1, I2, M2-M6 fixed in abc1234', ['I1', 'I2', 'M2', 'M3', 'M4', 'M5', 'M6']),
    ('- T9-M1..M3 deferred', ['T9-M1', 'T9-M2', 'T9-M3']),
    ('- RR-m1 ruling: x', ['RR-m1']),
    ('- fixes A: (T2-M1/M2/M4, N1)', ['T2-M1', 'T2-M2', 'T2-M4', 'N1']),
])
def test_a_ledger_line_names_each_id_of_a_range(text, ids):
    assert testing_findings.ids_in(text) == ids


@pytest.fixture
def closed(repo):
    """A repo with one commit and a tracked file; returns (repo, sha)."""
    repo.write('src/tokens.ts', 'x\n')
    sha = repo.commit()
    return repo, sha


def run(repo, review: str, ledger: str):
    repo.write('temp/review.md', review)
    repo.write('temp/ledger.md', ledger)
    return repo.cli('findings', '--review', 'temp/review.md', '--ledger', 'temp/ledger.md')


def test_fixed_with_an_existing_commit_closes_a_finding(closed):
    repo, sha = closed
    result = run(repo, 'I1. bug\n', f'- I1 fixed {sha[:8]}\n')
    assert result.code == 0 and f'fixed {sha[:8]}' in result.out, result.out + result.err


def test_a_finding_no_ledger_line_fixes_or_rules_is_open(closed):
    repo, sha = closed
    result = run(repo, 'I1. bug\nM1. nit\n', f'- I1 fixed {sha[:8]}\n')
    assert result.code == 1 and 'M1  OPEN' in result.out, result.out


def test_a_line_that_only_lists_ids_decides_nothing(closed):
    repo, _ = closed
    result = run(repo, 'I1. bug\n', '# ledger. Review temp/review.md: I1.\n')
    assert result.code == 1 and 'I1  OPEN' in result.out, result.out


def test_fixed_without_a_commit_is_no_proof(closed):
    repo, _ = closed
    result = run(repo, 'M1. nit\n', '- M1 fixed (src/tokens.ts comment)\n')
    assert result.code == 1 and 'NO PROOF' in result.out, result.out


def test_a_ruling_with_an_existing_path_closes_a_finding(closed):
    repo, _ = closed
    result = run(repo, 'M1. nit\n', '- M1 ruling: no action -- src/tokens.ts:12 already guards it\n')
    assert result.code == 0 and 'ruled src/tokens.ts' in result.out, result.out


def test_a_bare_file_name_matches_a_tracked_file(closed):
    repo, _ = closed
    result = run(repo, 'M1. nit\n', '- M1 accepted: tokens.ts:40 has the check\n')
    assert result.code == 0, result.out


def test_a_ruling_naming_no_commit_or_path_is_no_proof(closed):
    repo, _ = closed
    result = run(repo, 'M1. nit\n', "- M1 ruling: the file's existing shape; no action\n")
    assert result.code == 1 and 'NO PROOF' in result.out, result.out


def test_a_named_commit_that_does_not_exist_fails(closed):
    repo, sha = closed
    result = run(repo, 'I1. bug\n', f'- I1 fixed {sha[:8]} and 0badc0de1\n')
    assert result.code == 1 and 'MISSING' in result.out and '0badc0de1' in result.out, result.out


def test_a_named_path_that_does_not_exist_fails(closed):
    repo, _ = closed
    result = run(repo, 'M1. nit\n', '- M1 deferred: see docs/gone.md\n')
    assert result.code == 1 and 'MISSING' in result.out and 'docs/gone.md' in result.out, result.out


def test_a_bare_name_that_resolves_nowhere_is_a_word_not_a_missing_path(closed):
    repo, _ = closed
    result = run(repo, 'M1. nit\n', '- M1 ruling: live.json shrinks after reboot; src/tokens.ts guards it\n')
    assert result.code == 0, result.out


def test_a_fix_line_naming_a_commit_is_fixed_even_beside_a_ruling(closed):
    repo, sha = closed
    result = run(repo, 'I1. bug\n', f'- Fixes A: {sha[:8]} (I1). Ruling: the lock stays put\n')
    assert f'I1  fixed {sha[:8]}' in result.out, result.out


def test_a_later_proven_line_closes_what_an_earlier_line_only_planned(closed):
    repo, sha = closed
    result = run(repo, 'I1. bug\n', f'- I1: fix round 1 (builder resumed)\n- Fix round 1: {sha[:8]}; I1 fixed.\n')
    assert result.code == 0, result.out


def test_an_id_opening_a_ledger_line_is_a_finding_without_a_review_entry(closed):
    repo, _ = closed
    result = run(repo, 'I1. bug\n', '- RR-m1 ruling: no DOM test\n')
    assert 'RR-m1  NO PROOF' in result.out, result.out


def test_unread_review_lines_count_as_not_closed(closed):
    repo, sha = closed
    result = run(repo, 'I1. bug\n- Minor: summary has no DOM test.\n', f'- I1 fixed {sha[:8]}\n')
    assert result.code == 1 and 'give these an id' in result.out and 'summary has no DOM test' in result.out, result.out


def test_a_path_with_a_folder_must_match_a_tracked_path_end(closed):
    repo, _ = closed
    result = run(repo, 'M1. nit\n', '- M1 ruling: see docs/bogus/nowhere/tokens.ts\n')
    assert result.code == 1 and 'MISSING' in result.out, result.out


def test_a_fix_line_quoting_a_ruling_word_stays_fixed(closed):
    repo, _ = closed
    result = run(repo, 'M6. nit\n', '- M6 fixed: src/tokens.ts says "only if you accept"\n')
    assert 'M6  NO PROOF: fixed' in result.out, result.out


def test_a_negated_fix_never_fixes(closed):
    repo, sha = closed
    result = run(repo, 'M2. nit\n', f'- M2 not fixed yet; wrongly blamed {sha[:8]}\n')
    assert result.code == 1 and 'M2  OPEN' in result.out, result.out


def test_a_fix_line_with_an_existing_commit_ignores_a_path_outside_the_repo(closed):
    repo, sha = closed
    result = run(repo, 'I1. bug\n', f'- I1 fixed {sha[:8]}: writes sinter/installed.json\n')
    assert result.code == 0, result.out


def test_no_finding_ids_at_all_exits_2(closed):
    repo, _ = closed
    result = run(repo, '- Minor: no id here.\n', '- nothing\n')
    assert result.code == 2 and 'no finding ids' in result.err, result.out + result.err


def test_a_missing_input_file_exits_2(closed):
    repo, _ = closed
    result = repo.cli('findings', '--review', 'temp/none.md', '--ledger', 'temp/none.md')
    assert result.code == 2, result.out
