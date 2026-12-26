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
    ('### T3B-M1 (Minor): a letter after the task number', ['T3B-M1']),
])
def test_a_review_line_opening_with_an_id_is_a_finding(line, ids):
    assert testing_findings.review_ids(line + '\n').ids == ids


@pytest.mark.parametrize('text', ['## M0 Foundations\n', '### M0: scope and gates\n', '- M0 (milestone) done\n', '## M00\n'])
def test_a_zero_is_a_milestone_never_a_finding_id(text):
    # j579: finding numbers start at 1; M0 headed a milestone and was read as a finding (AMBIGUOUS across reviews)
    found = testing_findings.review_ids(text)
    assert found.ids == [] and found.unread == []


def test_ids_with_a_zero_inside_stay_findings():
    assert testing_findings.review_ids('I10. a\nM20: b\n').ids == ['I10', 'M20']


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


def test_a_plan_task_opening_a_ledger_line_with_its_commit_is_no_finding(closed):
    repo, sha = closed
    task = run(repo, '- F1: bug\n', f'- T9 {sha}: the walk\n- F1: FIXED {sha}\n')
    assert task.code == 0 and 'T9' not in task.out, task.out
    for line in ('T9: the walk stops', 'T9 1234567 rows lost'):  # no commit
        finding = run(repo, '- F1: bug\n', f'- {line}\n- F1: FIXED {sha}\n')
        assert finding.code == 1 and 'T9  OPEN' in finding.out, finding.out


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


def test_a_finding_line_with_no_id_is_listed_when_the_review_has_no_other(closed):
    repo, _ = closed
    result = run(repo, '- Minor: no id here.\n', '- nothing\n')
    assert result.code == 1 and 'review.md:1 - Minor: no id here.' in result.out, result.out + result.err


def test_a_missing_input_file_exits_2(closed):
    repo, _ = closed
    result = repo.cli('findings', '--review', 'temp/none.md', '--ledger', 'temp/none.md')
    assert result.code == 2, result.out


def run_many(repo, reviews: dict, ledger: str, *flags: str):
    """Reviews {name: text} under temp/, one ledger; flags default to one `--review` with every review."""
    for name, text in reviews.items():
        repo.write(f'temp/{name}', text)
    repo.write('temp/ledger.md', ledger)
    paths = [f'temp/{name}' for name in reviews]
    review_args = list(flags) if flags else ['--review', *paths]
    return repo.cli('findings', *review_args, '--ledger', 'temp/ledger.md')


def test_hyphenated_ids_are_read_never_skipped(closed):
    """j308 review-2: `I-1`, `M-a`, `I-2` were skipped and the check closed 2 of 2."""
    repo, sha = closed
    review = '| Id | Finding |\n|---|---|\n| I-1 | bug |\n| M-a | nit |\n| I-2 | bug |\n'
    result = run(repo, review, f'- I-1 fixed {sha[:8]}\n- I-2 fixed {sha[:8]}\n')
    assert result.code == 1 and 'M-a  OPEN' in result.out and '2 of 3 closed' in result.out, result.out


def test_a_hyphenated_review_with_one_fix_names_the_open_lettered_id(closed):
    repo, sha = closed
    result = run(repo, '- I-1: bug\n- M-a: nit\n', f'- I-1 fixed {sha[:8]}\n')
    assert result.code == 1 and 'M-a  OPEN' in result.out and 'I1  fixed' in result.out, result.out


def test_round_lettered_ids_close_through_the_ledger(closed):
    repo, sha = closed
    result = run(repo, 'F1. bug\nR2. nit\n', f'- F1 fixed {sha[:8]}\n- R2 ruling: src/tokens.ts guards it\n')
    assert result.code == 0 and '2 of 2 closed' in result.out, result.out


def test_a_review_of_only_round_lettered_ids_is_read(closed):
    repo, sha = closed
    review = '### F9 a\n### S3 b\n### T2 c\n### U4 d\n### V1 e\n'
    ledger = f'- F9, S3, T2, U4 fixed {sha[:8]}\n'
    result = run(repo, review, ledger)
    assert result.code == 1 and 'V1  OPEN' in result.out and '4 of 5 closed' in result.out, result.out


def test_an_id_shaped_token_the_parser_cannot_place_is_unread(closed):
    repo, sha = closed
    result = run(repo, 'I1. bug\n- I-1a: odd id\n', f'- I1 fixed {sha[:8]}\n')
    assert result.code == 1 and 'I-1a: odd id' in result.out, result.out


@pytest.mark.parametrize('sha', ['1234567', 'abcdefab'])
def test_a_short_sha_of_one_character_kind_counts_when_it_resolves(closed, monkeypatch, sha):
    """Bugs 3 and 5: a digits-only (or letters-only) short sha read as no commit; a fresh tmp commit hit it at random."""
    repo, _ = closed
    monkeypatch.setattr(testing_findings.Resolver, 'commit', lambda self, token: token == sha)
    result = run(repo, 'M1. nit\n', f'- M1: FIXED {sha}\n')
    assert result.code == 0 and f'M1  fixed {sha}' in result.out, result.out


def test_a_digits_only_number_that_resolves_nowhere_is_a_word(closed):
    repo, sha = closed
    result = run(repo, 'I1. bug\n', f'- I1 fixed {sha[:8]}: 20261210 run\n')
    assert result.code == 0, result.out


@pytest.mark.parametrize('style', ['spaced', 'repeated'])
def test_every_review_file_is_read(closed, style):
    repo, sha = closed
    reviews = {'review-a.md': 'I1. bug\n', 'review-b.md': 'I2. bug\n', 'review-c.md': 'M1. nit\n'}
    flags = () if style == 'spaced' else tuple(
        part for name in reviews for part in ('--review', f'temp/{name}'))
    result = run_many(repo, reviews, f'- I1 fixed {sha[:8]}\n', *flags)
    assert result.code == 1 and 'I2  OPEN' in result.out and 'M1  OPEN' in result.out, result.out


@pytest.mark.parametrize('ledger', ['- T2 M1: FIXED {sha}\n- T3 M1: fixed {sha}\n',
                                    '- T2-M1 fixed {sha}\n- T3-M1 fixed {sha}\n'])
def test_a_shared_id_closes_by_the_ledger_task_prefix(closed, ledger):
    repo, sha = closed
    reviews = {'review-t2.md': 'M1. nit\n', 'review-t3.md': 'M1. other nit\n'}
    result = run_many(repo, reviews, ledger.format(sha=sha[:8]))
    assert result.code == 0 and '2 of 2 closed' in result.out, result.out


def test_a_task_prefix_closes_only_its_own_review(closed):
    repo, sha = closed
    reviews = {'review-t2.md': 'M1. nit\n', 'review-t3.md': 'M1. other nit\n'}
    result = run_many(repo, reviews, f'- T2 M1: FIXED {sha[:8]}\n')
    assert result.code == 1 and 'T3 M1  OPEN' in result.out and '1 of 2 closed' in result.out, result.out


def test_an_unprefixed_ledger_line_for_a_shared_id_is_ambiguous(closed):
    repo, sha = closed
    reviews = {'review-t2.md': 'M1. nit\n', 'review-t3.md': 'M1. other nit\n'}
    result = run_many(repo, reviews, f'- M1 fixed {sha[:8]}\n')
    assert result.code == 1 and 'AMBIGUOUS' in result.out and '0 of 2 closed' in result.out, result.out


def test_another_tasks_prefix_never_closes_a_tagged_review(closed):
    """Review I1 (1): `T3 M1` closed review-t2's M1 when T3 was no tag in the call."""
    repo, sha = closed
    result = run_many(repo, {'review-t2.md': 'M1. nit\n'}, f'- T2 M1: not fixed\n- T3 M1: FIXED {sha[:8]}\n')
    assert result.code == 1 and 'M1  OPEN' in result.out, result.out


def test_a_prefixed_ledger_line_never_closes_an_untagged_review(closed):
    """Review I1 (2)."""
    repo, sha = closed
    result = run(repo, 'M1. nit\n', f'- T2 M1: FIXED {sha[:8]}\n')
    assert result.code == 1 and 'M1  OPEN' in result.out, result.out


def test_a_task_prefix_never_closes_a_round_id_of_its_name(closed):
    """Review I1 (3): a review whose round ids are T1, T2; `T2 M1` is T2-M1, not T2."""
    repo, sha = closed
    result = run(repo, 'T1. bug\nT2. bug\n', f'- T2 M1: FIXED {sha[:8]}\n')
    assert result.code == 1 and 'T2  OPEN' in result.out, result.out


def test_a_task_prefix_holds_across_a_comma_run(closed):
    """Review I1 (4): `T3 M1, M2` is T3-M1, T3-M2: review-t2's M2 stays open."""
    repo, sha = closed
    reviews = {'review-t2.md': 'M1. nit\nM2. nit\n', 'review-t3.md': 'M1. nit\n'}
    result = run_many(repo, reviews, f'- T3 M1, M2: FIXED {sha[:8]}\n')
    assert result.code == 1 and 'M2  OPEN' in result.out and 'T3 M1  fixed' in result.out, result.out


def test_task_prefixed_ledger_lines_add_no_round_findings(closed):
    """Review I1 (5), j327: a final review run against a ledger of `T<n> M1` lines."""
    repo, sha = closed
    ledger = ''.join(f'- T{task} M1: FIXED {sha[:8]}\n' for task in range(1, 7)) + f'- F1 fixed {sha[:8]}\n'
    result = run_many(repo, {'final-review.md': 'F1. bug\n'}, ledger)
    rows = [line.split('  ')[0] for line in result.out.splitlines()]
    assert result.code == 0 and not {f'T{task}' for task in range(1, 7)} & set(rows), result.out


@pytest.mark.parametrize('token', ['M-ab', 'M-A', 'M-a1', 'Minor-1', '#I2'])
def test_an_id_like_token_no_rule_reads_is_unread(closed, token):
    """Review I2: these were skipped silently and the run closed."""
    repo, sha = closed
    result = run(repo, f'I1. bug\n- {token}: odd id\n', f'- I1 fixed {sha[:8]}\n')
    assert result.code == 1 and f'{token}: odd id' in result.out, result.out


def test_two_reviews_with_one_tag_leave_a_prefixed_claim_ambiguous(closed):
    """Review M1."""
    repo, sha = closed
    reviews = {'review-t2.md': 'M1. nit\n', 'rereview-t2.md': 'M1. nit\n'}
    result = run_many(repo, reviews, f'- T2 M1: FIXED {sha[:8]}\n')
    assert result.code == 1 and 'AMBIGUOUS' in result.out and '0 of 2 closed' in result.out, result.out


def test_a_severity_heading_with_text_is_unread(closed):
    repo, sha = closed
    result = run(repo, 'I1. bug\n### Important: the lock leaks\n', f'- I1 fixed {sha[:8]}\n')
    assert result.code == 1 and 'the lock leaks' in result.out, result.out


@pytest.mark.parametrize('text, ids', [
    ('## Findings\n1. I1 bug\n', ['I1']),
    ('- [I1] bug\n- (M2) nit\n', ['I1', 'M2']),
])
def test_numbered_and_bracketed_openers_are_ids(text, ids):
    assert testing_findings.review_ids(text).ids == ids


def test_a_review_named_twice_is_read_once(closed):
    repo, sha = closed
    result = run_many(repo, {'review.md': 'M1. nit\n'}, f'- M1 fixed {sha[:8]}\n',
                      '--review', 'temp/review.md', 'temp/review.md')
    assert result.code == 0 and '1 of 1 closed' in result.out, result.out


@pytest.mark.parametrize('review, ledger_id', [('- M-a: nit\n', 'M-a'), ('- I-1: bug\n', 'I1')])
def test_a_ledger_id_closes_its_review_form(closed, review, ledger_id):
    repo, sha = closed
    result = run(repo, review, f'- {ledger_id} fixed {sha[:8]}\n')
    assert result.code == 0 and '1 of 1 closed' in result.out, result.out


def test_a_round_range_expands():
    assert testing_findings.ids_in('- F1-F3 fixed') == ['F1', 'F2', 'F3']


def test_an_id_in_a_ledger_lines_prose_never_claims(closed):
    """Real use: `M1 scope = writers` in N1's ruling line overrode M1's own FIXED line."""
    repo, sha = closed
    repo.write('temp/x.md', 'ruling\n')
    ledger = f'- M1 FIXED {sha[:8]}\n- N1 RULED temp/x.md: spec accepts it; M1 scope = writers\n'
    result = run(repo, 'M1. bug\nN1. nit\n', ledger)
    assert f'M1  fixed {sha[:8]}' in result.out and 'N1  ruled temp/x.md' in result.out, result.out


def test_an_id_run_at_a_ledger_lines_head_claims_each(closed):
    repo, sha = closed
    result = run(repo, 'M1. nit\nM2. nit\n', f'- M1, M2: FIXED {sha[:8]}\n')
    assert result.code == 0 and '2 of 2 closed' in result.out, result.out


@pytest.mark.parametrize('tail', [', I2 open', '; I2 remains', '; I2 in round 2'])
def test_a_fate_word_before_never_closes_ids_in_later_prose(closed, tail):
    """Re-review R1: a line not opening with ids closed I2 through `Fix round 1` before it."""
    repo, sha = closed
    result = run(repo, 'I1. bug\nI2. bug\n', f'- Fix round 1: {sha[:8]}; I1 fixed{tail}\n')
    assert result.code == 1 and 'I2  OPEN' in result.out and 'I1  fixed' in result.out, result.out


def test_a_numbered_ledger_line_closes_only_its_own_fixed_id(closed):
    repo, sha = closed
    result = run(repo, 'I1. bug\nI2. bug\n', f'1. I1 fixed {sha[:8]}; I2 in round 2\n')
    assert result.code == 1 and 'I2  OPEN' in result.out, result.out


def test_a_ruling_whose_prose_names_ids_closes_none(closed):
    repo, sha = closed
    ledger = (f'- Ruling (dev lead, round 5): blind spot beyond U2/U3 forms; re-review scoped to the U1-U4 change. '
              f'Spec {sha[:8]}\n')
    result = run(repo, 'U1. a\nU2. b\nU3. c\nU4. d\n', ledger)
    assert result.code == 1 and '0 of 4 closed' in result.out, result.out


@pytest.mark.parametrize('line, ids', [
    ('*I1* bug', ['I1']),
    ('`I1` bug', ['I1']),
    ('> I1. bug', ['I1']),
    ('_I1_ bug', ['I1']),
    ('- I1/I2: x', ['I1', 'I2']),
    ('- I1,I2: x', ['I1', 'I2']),
])
def test_emphasis_code_quote_and_combined_openers_are_read(line, ids):
    assert testing_findings.review_ids(line + '\n').ids == ids


@pytest.mark.parametrize('line', ['- **Important** I1 bug', '- Finding I1: bug'])
def test_an_item_naming_an_id_near_its_start_but_reading_none_is_unread(line):
    found = testing_findings.review_ids(line + '\n')
    assert found.ids == [] and [number for number, _ in found.unread] == [1], found


@pytest.mark.parametrize('line', ['PI_NO_EXTENSION is set by the launcher', 'A.create runs once'])
def test_underscore_and_dot_names_are_not_id_shaped(line):
    assert testing_findings.review_ids(line + '\n').unread == []


SUB_BULLETS = ('- **I1** (Important) a.py:3 loses data.\n  - Test: I1 pin fails before the fix\n'
               '  - Fix: M2 style guard (a.py:5)\n- M3 (Minor) b.py:1 typo.\n')


def test_test_and_fix_sub_bullets_under_a_finding_are_not_unread_lines():
    found = testing_findings.review_ids(SUB_BULLETS)
    assert found.ids == ['I1', 'M3'] and found.unread == []


@pytest.mark.parametrize('text', ['- Test: I1 pin\n', '- **I1** x\n- Test: I2 pin\n', '## Notes\n  - Fix: M1 guard\n',
                                  '- **I1** x\n- Fix: M1 guard\n', '- **I1** x\n  - Other: M1 guard\n'])
def test_a_test_or_fix_bullet_not_under_a_finding_stays_a_checked_line(text):
    # no finding above it at a lesser indent (or another label): the near-start id rule still applies
    assert testing_findings.review_ids(text).unread != []


@pytest.mark.parametrize('text', [
    '# Review\nChecked the diff.\n\nFindings: none\n\nChecked, no findings:\n- the lock\n', '**Findings:** None.\n',
    '```\nI looked\n```\n**findings: none**\n'])
def test_a_review_without_ids_passes_by_its_line_findings_none(closed, text):
    repo, _ = closed
    result = run(repo, text, '- nothing to close\n')
    assert result.code == 0 and 'no findings' in result.out, result.out + result.err


@pytest.mark.parametrize('text', [
    '# Review of a change\n\n## Findings\n', '# Review\n\nThe delete runs before the copy: a full disk loses it.\n',
    'No findings.\nCritical: none\n', '````\n```\nFindings: none\n```\nFindings: none\n````\n',
    '- Critical - the key leaks\n'])
def test_a_review_with_neither_an_id_nor_that_line_is_no_pass_and_says_what_to_write(closed, text):
    repo, _ = closed
    result = run(repo, text, '- nothing\n')
    assert result.code == 1 and 'review.md names no finding id' in result.out, result.out + result.err
    assert 'write the line `Findings: none`' in result.out, result.out


def test_a_review_is_read_by_its_byte_order_mark_and_other_bytes_cannot_be_checked(closed):
    repo, _ = closed
    run(repo, '', '- nothing\n')
    command = ('findings', '--review', 'temp/bytes.md', '--ledger', 'temp/ledger.md')
    text = '# Review\n\n- I1: loses data\n'
    for raw in (text.encode('utf-16'), b'\xfe\xff' + text.encode('utf-16-be'), text.encode('utf-8-sig')):
        repo.write_bytes('temp/bytes.md', raw)
        result = repo.cli(*command)
        assert result.code == 1 and 'I1  OPEN' in result.out, result.out + result.err
    for raw in (text.encode('utf-16-le'), 'Findings: none\ncaf\xe9\n'.encode('cp1252'), text.encode('utf-16')[:-1]):
        repo.write_bytes('temp/bytes.md', raw)
        result = repo.cli(*command)
        assert result.code == 2 and 'bytes.md' in result.err, result.out + result.err


def test_a_review_with_closed_ids_does_not_hide_one_beside_it_that_says_nothing(closed):
    repo, sha = closed
    result = run_many(repo, {'review-a.md': 'I1. bug\n', 'review-b.md': '# Review\n\n## Findings\n'},
                      f'- I1 fixed {sha[:8]}\n')
    assert result.code == 1 and 'review-b.md names no finding id' in result.out, result.out


def test_an_empty_review_file_is_no_pass(closed):
    repo, _ = closed
    result = run(repo, '\n', '- nothing\n')
    assert result.code == 2, result.out + result.err


def test_no_review_file_named_is_no_pass(closed):
    repo, _ = closed
    repo.write('temp/ledger.md', '- nothing\n')
    assert repo.cli('findings', '--ledger', 'temp/ledger.md').code == 2
