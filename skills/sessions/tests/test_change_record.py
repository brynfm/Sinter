"""The production-change gate (spec docs/2026-10-17-production-change-design.md): his check_record.py, ported; the
record shape and the runbook check from issue #44 (j183). Each gate fails its fault, a record inside the contract
passes, and the output survives a non-cp1252 character on Windows."""
import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

GATE = Path(__file__).resolve().parents[3] / 'skills' / 'production-change' / 'skill' / 'scripts' / 'check_record.py'

PASSING = """# Patch vault cluster firmware to 4.2.1

Drafted 2026-10-17 · Ticket: none · Task: j7 · Project: none · Status: draft
**Verdict:** risk=Low · impact=Low · abort-safe=yes · window 2026-10-20 18:00→19:00 (out-of-hours)
Sources: docs/runbooks/vault-firmware.md; vendor release notes 4.2.1
Runbook: 2026-10-20-patch-vault-runbook.md

## Executive Summary

Both vault nodes move from firmware 4.1.9 to 4.2.1, one at a time. The vendor advisory closes a certificate rotation
defect. The work runs on 2026-10-20 from 18:00 to 19:00, and users notice nothing because the peer node serves.

## Description and Justification

**What changes.** Both nodes move from 4.1.9 to 4.2.1.
**Driver.** The vendor advisory closes a certificate rotation defect.
**Material changes.** Audit log format gains a node field.
**Known issues.** The web console caches the old version string until a reload.

## Risk and Impact

**Affected services and users.** Firmware on the two vault nodes, one node at a time.
**Impact during the change.** Each node reboots once; the peer serves during the reboot.
**Risk.** A node fails to boot on the new image.
**Backout readiness.** Yes. The console reflash restores the old image in ten minutes.
**Change window.** Out of hours from 18:00.
**Approvals.** Peer reviewer plus team lead.
**Communication.** Monitoring on-call before and after.

## Summary and Services

**Summary.** Patch vault cluster firmware to 4.2.1.
**Affected services.** Vault cluster.
**Category.** Infrastructure.

## Schedule

**Start.** 2026-10-20 18:00
**End.** 2026-10-20 19:00

## Classification

**Change type.** Normal.
**Risk.** Low.
**Impact.** Low, not Medium.

## Implementation Plan

**Stages.** Two, one per node; each takes twenty minutes.
**Service.** Reads continue through the peer during each reboot.
Full steps: [runbook](2026-10-20-patch-vault-runbook.md)

## Test Plan

**Proven.** Rehearsed on the lab pair last week.
**Success.** Both nodes report 4.2.1 and the health check is green.
**Backout trigger.** A health check red for five minutes.

## Backout Plan

**Path.** Reflash the previous image from the console, one node at a time.
**Abort-safe.** Yes; fifteen minutes per node.
Full steps: [runbook](2026-10-20-patch-vault-runbook.md)
"""

THREE_SENTENCE_AFFECTED = '**Affected services and users.** Firmware on the two vault nodes. One node at a time. The peer serves.'
RESTATED = ' Certificate rotation defect fixed now.'
SUMMARY_END = 'users notice nothing because the peer node serves.'
SUMMARY_SECTION = PASSING[PASSING.index('## Executive Summary'):PASSING.index('## Description and Justification')]
FAULTS = {
    'budget': PASSING.replace('**Driver.** The vendor',
                              '**Driver.** ' + ' '.join(f'filler{i}' for i in range(700)) + ' The vendor'),
    'sections': PASSING.replace('## Backout Plan\n\n', ''),
    'verdict': '\n'.join(line for line in PASSING.splitlines() if not line.startswith('**Verdict:**')) + '\n',
    'em-dash': PASSING.replace('**Risk.** A node', '**Risk.** A node — one — of — two — nodes — maybe —'),
    'paragraphs': PASSING.replace('**Affected services and users.** Firmware on the two vault nodes, one node at a time.',
                                  THREE_SENTENCE_AFFECTED),
    'repetition': PASSING.replace('**Approvals.** Peer reviewer plus team lead.', '**Approvals.** Peer reviewer.' + RESTATED)
                         .replace('**Category.** Infrastructure.', '**Category.** Infrastructure.' + RESTATED)
                         .replace('**Proven.** Rehearsed on the lab pair last week.', '**Proven.** Lab pair.' + RESTATED),
    'contrastive': PASSING.replace('**Change type.** Normal.', '**Change type.** Normal, not emergency.'),
    # Summary and Services over its 50 words while the record stays under its whole budget: only the per-section budget trips.
    'section-size': PASSING.replace('**Affected services.** Vault cluster.',
                                    '**Affected services.** ' + ' '.join(f'service{i}' for i in range(60)) + '.'),
    # j183 (issue #44): the summary is at most three sentences, and the first section after the header.
    'summary': PASSING.replace(SUMMARY_END, SUMMARY_END + ' A fourth sentence restates the window.'),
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


def test_a_missing_file_is_refused(tmp_path):
    done = subprocess.run([sys.executable, '-I', str(GATE), str(tmp_path / 'nope.md')], capture_output=True,
                          encoding='utf-8', errors='replace')
    assert done.returncode == 2 and 'no such record' in done.stderr, done.stderr


def test_a_summary_after_another_section_fails_summary(tmp_path):
    moved = PASSING.replace(SUMMARY_SECTION, '').replace('## Backout', SUMMARY_SECTION + '## Backout')
    code, out, _ = gate(tmp_path, moved)
    assert code == 1 and 'FAIL  summary' in out, out


# j183 (issue #44): approvers never open the scripts, so every runbook step that runs one says what it does.
WHAT_IT_DOES = """
    **What it does.** Runs on node 1 as root. Reads the image file; writes the boot partition, then reboots node 1
    once. Stops without writing when the image checksum differs. No typed confirmation. Never touches node 2. Logs to
    /var/log/fw-flash.log.
"""
RUNBOOK = """# Runbook: patch vault cluster firmware to 4.2.1

Window 2026-10-20 18:00 to 19:00. Record: [record](2026-10-20-patch-vault.md)

## Numbered steps

1. [admin] Drain node 1 from the load balancer.

    ```
    vaultctl drain node1
    ```

2. [admin] Flash the image on node 1.

    ```
    sudo bash /opt/fw/flash.sh --image 4.2.1
    ```
{what}
3. [admin] Check health: `vaultctl status node1` shows healthy.

## Reference detail

- Files: /opt/fw/flash.sh, /opt/fw/verify.py (inventory only).
"""
FLASH = 'sudo bash /opt/fw/flash.sh --image 4.2.1'
BACKSLASH = chr(92)


@pytest.mark.parametrize('command', [FLASH, './flash.sh', 'python3 tools/flash.py', f'pwsh -File .{BACKSLASH}flash.ps1',
                                     'bash /opt/fw/flash', f'C:{BACKSLASH}fw{BACKSLASH}flash.ps1 -Node 1'])
def test_a_runbook_step_that_runs_a_script_without_what_it_does_fails(tmp_path, command):
    text = RUNBOOK.replace('{what}', '').replace(FLASH, command)
    code, out, _ = gate(tmp_path, text, '2026-10-20-patch-vault-runbook.md')
    assert code == 1 and 'FAIL  scripts' in out and 'step 2' in out, out


def test_a_runbook_whose_script_steps_say_what_they_do_passes(tmp_path):
    code, out, _ = gate(tmp_path, RUNBOOK.replace('{what}', WHAT_IT_DOES), '2026-10-20-patch-vault-runbook.md')
    assert code == 0 and 'PASS  scripts' in out and 'RESULT: PASS' in out, out
    # No script step at all: nothing to explain; the record's gates never run on a runbook.
    code, out, _ = gate(tmp_path, RUNBOOK.replace('{what}', '').replace(FLASH, 'fwctl flash'),
                        '2026-10-20-patch-vault-runbook.md')
    assert code == 0 and 'budget' not in out, out


def test_a_failing_detail_with_an_arrow_still_reports(tmp_path):
    # A FAIL line echoes record text; on Windows a cp1252 stdout once crashed on `→` (plan review 3).
    text = PASSING.replace('**Affected services and users.** Firmware on the two vault nodes, one node at a time.',
                           THREE_SENTENCE_AFFECTED.replace('**Affected services and users.**',
                                                           '**Affected services →.**'))
    code, out, _ = gate(tmp_path, text)
    assert code == 1, out
    assert 'FAIL  paragraphs' in out and 'RESULT: FAIL' in out, out


def gate_module():
    spec = importlib.util.spec_from_file_location('check_record', GATE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# Task review (j183): commands that run a script, however prefixed, and lines that only name or handle one.
@pytest.mark.parametrize('line', ['sudo -u svc ./x.sh', 'powershell.exe -ExecutionPolicy Bypass -File C:/x/y.ps1',
                                  './deploy', 'ssh -p 22 host /opt/x.sh', 'time ./x.sh', 'nohup ./x.sh &',
                                  'env A=1 /opt/x.sh', '. ./env.sh', 'sh x.sh', '$ bash /opt/fw/flash',
                                  '1. [admin] Run `sudo ./x.sh` on node 1.', 'cd /opt && ./x.sh', './x.sh',
                                  '$ /opt/fw/flash.sh', 'sudo /opt/fw/flash.sh', '/opt/fw/flash.sh --image 4.2.1'])
def test_a_script_run_is_seen_however_it_is_written(line):
    assert gate_module().runs_script(line), line


@pytest.mark.parametrize('line', ['2. [admin] Drain node 1/2 from the pool.', 'Confirm source /var/log is quiet.',
                                  'check python /usr/bin', 'cp /tmp/x.sh /opt/x.sh', 'scp run.sh host:/opt/',
                                  'mv a.py /bak/', 'python -m pip list', 'bash -c "echo hi"', 'vi settings.py',
                                  'Edit `settings.py` and set the port.', '    /opt/a.sh', '- /opt/a.sh',
                                  '  scripts/a.py', 'C:/x/a.ps1', 'Edit `./x.sh` and save.',
                                  'The file `./x.sh` holds config.'])
def test_a_line_that_names_or_handles_a_script_runs_none(line):
    assert gate_module().runs_script(line) is None, line


def test_a_what_it_does_block_at_the_margin_counts_and_a_loose_script_warns(tmp_path):
    margin = RUNBOOK.replace('{what}', '\n**What it does.** Runs on node 1 as root; flashes and reboots it once.\n')
    code, out, _ = gate(tmp_path, margin, '2026-10-20-patch-vault-runbook.md')
    assert code == 0 and 'PASS  scripts' in out, out
    loose = RUNBOOK.replace('{what}', WHAT_IT_DOES).replace('## Numbered steps', 'Prepare: `sudo ./prepare.sh --dry-run`\n\n## Numbered steps')
    code, out, _ = gate(tmp_path, loose, '2026-10-20-patch-vault-runbook.md')
    assert code == 0 and 'WARN  scripts' in out and './prepare.sh' in out, out


def test_the_summary_may_restate_and_counts_e_g_as_no_sentence_end(tmp_path):
    restating = PASSING.replace('**Approvals.** Peer reviewer plus team lead.', '**Approvals.** Peer reviewer.' + RESTATED) \
                       .replace('**Category.** Infrastructure.', '**Category.** Infrastructure.' + RESTATED) \
                       .replace(SUMMARY_END, SUMMARY_END.replace('serves.', 'serves (e.g. the certificate rotation defect fixed now).'))
    code, out, _ = gate(tmp_path, restating)
    assert code == 0 and 'PASS  summary' in out and 'PASS  repetition' in out, out


def test_a_summary_over_its_words_fails_section_size(tmp_path):
    long = PASSING.replace(SUMMARY_END, SUMMARY_END[:-1] + ' ' + ' '.join(f'word{i}' for i in range(40)) + '.')
    code, out, _ = gate(tmp_path, long)
    assert code == 1 and 'FAIL  section-size' in out and 'Executive Summary' in out, out


# j355 (R7): a draft written to the old shape is told which heading replaced each old one.
OLD_SHAPE = {'Risk and Impact': 'Risk and Impact (old label)', 'Summary and Services': 'Identity',
             'Implementation Plan': 'Implementation Shape', 'Test Plan': 'Validation', 'Backout Plan': 'Backout'}


@pytest.mark.parametrize('new', sorted(OLD_SHAPE))
def test_an_old_heading_is_named_with_its_replacement_before_what_is_missing(tmp_path, new):
    old = OLD_SHAPE[new]
    draft = PASSING.replace(f'## {new}\n', f'## {old}\n').replace('## Schedule\n', '')
    code, out, _ = gate(tmp_path, draft)
    assert code == 1 and 'FAIL  sections' in out, out
    message = f'`## {old}` is now `## {new}`'
    assert message in out and 'missing: Schedule\n' in out, out  # a renamed heading is not listed as missing too
    assert out.index(message) < out.index('missing:'), out


def test_a_draft_wholly_in_the_old_shape_names_each_rename_once(tmp_path):
    draft = PASSING
    for new, old in OLD_SHAPE.items():
        draft = draft.replace(f'## {new}\n', f'## {old}\n')
    code, out, _ = gate(tmp_path, draft)
    line = next(line for line in out.splitlines() if 'FAIL  sections' in line)
    for new, old in OLD_SHAPE.items():
        assert line.count(f'`## {old}` is now `## {new}`') == 1, line
    assert 'missing:' not in line and line.count('Summary and Services') == 1, line
