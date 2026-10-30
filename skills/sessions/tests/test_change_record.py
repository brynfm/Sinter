"""The production-change gate (spec docs/2026-10-17-production-change-design.md): his check_record.py, ported with
its logic unchanged. Each gate fails its fault, a record inside the contract passes, and the output survives a
non-cp1252 character on Windows."""
import subprocess
import sys
from pathlib import Path

import pytest

GATE = Path(__file__).resolve().parents[3] / 'skills' / 'production-change' / 'skill' / 'scripts' / 'check_record.py'

PASSING = """# Patch vault cluster firmware to 4.2.1

Drafted 2026-10-17 · Ticket: none · Task: j7 · Project: none · Status: draft
**Verdict:** risk=Low · impact=transparent · abort-safe=yes · window 2026-10-20 18:00→19:00 (out-of-hours)
Sources: docs/runbooks/vault-firmware.md; vendor release notes 4.2.1
Runbook: 2026-10-20-patch-vault-runbook.md

## STAC

**Scope.** Firmware on the two vault nodes, one node at a time.
**Technical impact.** Each node reboots once; the peer serves during the reboot.
**Approvals.** Peer reviewer plus team lead.
**Communication.** Monitoring on-call before and after.
**Contingency.** Reflash the previous image from the node console.

## Identity

**Related services.** Vault cluster.
**Category.** Infrastructure.
**Summary.** Patch vault cluster firmware to 4.2.1.

## Description / Justification

**What changes.** Both nodes move from 4.1.9 to 4.2.1.
**Driver.** The vendor advisory closes a certificate rotation defect.

## Schedule

**Start.** 2026-10-20 18:00
**End.** 2026-10-20 19:00
**Change type.** _(pending)_

## Classification

**Environment.** Production.
**Internet-facing.** No.
**Reason.** Maintenance.
**Risk.** Low.
**Impact.** Transparent, not degradation.

## Risk Evaluation

**Worst case.** A node fails to boot on the new image.
**Abort-safe.** Yes. The console reflash restores the old image in ten minutes.
**Blast radius.** None while the peer serves; a double failure would stop secret reads for the reflash time.
**Working hours.** Out of hours from 18:00.

## What Changes

- Certificate rotation defect fixed.
- Audit log format gains a node field.
- Known issue: the web console caches the old version string until a reload.

## Implementation Shape

**Stages.** Two, one per node; each takes twenty minutes.
**Service.** Reads continue through the peer during each reboot.
Full steps: [runbook](2026-10-20-patch-vault-runbook.md)

## Validation

**Proven.** Rehearsed on the lab pair last week.
**Success.** Both nodes report 4.2.1 and the health check is green.
**Backout trigger.** A health check red for five minutes.

## Backout

**Path.** Reflash the previous image from the console, one node at a time.
**Abort-safe.** Yes; fifteen minutes per node.
Full steps: [runbook](2026-10-20-patch-vault-runbook.md)
"""

THREE_SENTENCE_SCOPE = '**Scope.** Firmware on the two vault nodes. One node at a time. The peer serves.'
FAULTS = {
    'budget': PASSING.replace('**Driver.** The vendor',
                              '**Driver.** ' + ' '.join(f'filler{i}' for i in range(700)) + ' The vendor'),
    'sections': PASSING.replace('## Backout\n\n', ''),
    'verdict': '\n'.join(line for line in PASSING.splitlines() if not line.startswith('**Verdict:**')) + '\n',
    'em-dash': PASSING.replace('**Worst case.** A node', '**Worst case.** A node — one — of — two — nodes — maybe —'),
    'paragraphs': PASSING.replace('**Scope.** Firmware on the two vault nodes, one node at a time.',
                                  THREE_SENTENCE_SCOPE),
    'repetition': PASSING.replace('**Approvals.** Peer', '**Approvals.** Certificate rotation defect fixed. Peer')
                         .replace('**Driver.** The vendor advisory closes a certificate rotation defect.',
                                  '**Driver.** Certificate rotation defect fixed by the vendor.'),
    'contrastive': PASSING.replace('**Reason.** Maintenance.', '**Reason.** Maintenance, not incident.'),
    # Identity over its 50 words while the record stays under 950: only the per-section budget trips (final review 3).
    'section-size': PASSING.replace('**Related services.** Vault cluster.',
                                    '**Related services.** ' + ' '.join(f'service{i}' for i in range(60)) + '.'),
}


def gate(tmp_path: Path, text: str, name: str = '2026-10-20-patch-vault.md') -> tuple[int, str, str]:
    path = tmp_path / name
    path.write_text(text, encoding='utf-8')
    done = subprocess.run([sys.executable, '-I', str(GATE), str(path)], capture_output=True, encoding='utf-8',
                          errors='replace')
    return done.returncode, done.stdout, done.stderr


def test_a_record_inside_the_contract_passes(tmp_path):
    code, out, _ = gate(tmp_path, PASSING)
    assert code == 0, out
    assert 'RESULT: PASS' in out


@pytest.mark.parametrize('fault', sorted(FAULTS))
def test_each_gate_fails_its_fault(tmp_path, fault):
    code, out, _ = gate(tmp_path, FAULTS[fault])
    assert code == 1, out
    assert f'FAIL  {fault}' in out, out


def test_header_dashes_fail_where_none_markers_pass(tmp_path):
    # Two header dashes fail em-dash (0.4 per 100 words) only below 500 words: the fixture must stay short for this
    # test to mean anything, and that is why the skill writes empty header fields as `none`.
    _, out, _ = gate(tmp_path, PASSING)
    budget = next(line for line in out.splitlines() if 'budget' in line)
    assert int(budget.split()[2]) < 500, budget
    code, out, _ = gate(tmp_path, PASSING.replace('Ticket: none', 'Ticket: —').replace('Project: none', 'Project: —'))
    assert code == 1 and 'FAIL  em-dash' in out, out


def test_an_outcome_after_the_body_is_not_budgeted(tmp_path):
    outcome = '\n## Outcome\n\n' + ' '.join(f'word{i}' for i in range(1200)) + '\n'
    code, out, _ = gate(tmp_path, PASSING + outcome)
    assert code == 0, out


def test_the_runbook_and_a_missing_file_are_refused(tmp_path):
    code, _, err = gate(tmp_path, PASSING, '2026-10-20-patch-vault-runbook.md')
    assert code == 2 and 'applies to the change record' in err, err
    done = subprocess.run([sys.executable, '-I', str(GATE), str(tmp_path / 'nope.md')], capture_output=True,
                          encoding='utf-8', errors='replace')
    assert done.returncode == 2 and 'no such record' in done.stderr, done.stderr


def test_a_failing_detail_with_an_arrow_still_reports(tmp_path):
    # A FAIL line echoes record text; on Windows a cp1252 stdout once crashed on `→` (plan review 3).
    text = PASSING.replace('**Scope.** Firmware on the two vault nodes, one node at a time.',
                           THREE_SENTENCE_SCOPE.replace('**Scope.**', '**Scope →.**'))
    code, out, _ = gate(tmp_path, text)
    assert code == 1, out
    assert 'FAIL  paragraphs' in out and 'RESULT: FAIL' in out, out
