"""Install rehearsal live phase units: finish (report before stage removal, keep-hit lines) and combine precedence.
Invented names; the keep check is a fake label matcher; nothing outside tmp_path."""
import types

import rehearse_install  # noqa: F401  puts the repo root (sinterlib) on sys.path before live_phase
import live_phase
import report
from pass_check import Criterion
from redact import Redactor
from report import ReportMeta
from test_driver import FAKE_TOKEN

SECRET = 'quuxhome'  # stands for a real-home path the scrub missed
META = ReportMeta('install', 'quux-model', 'C:/quux/claude.exe', '0.0.0', 1.0, 'c' * 40, 'd' * 40, [], [])


def fake_staged():
    return types.SimpleNamespace(scrub=lambda text: text, redactor=Redactor(FAKE_TOKEN),
                                 keep_check=lambda text: ['real-home'] if SECRET in text else [])


def removed():
    return Criterion('stage_removed', True)


def test_keep_hit_prints_labels_and_line_numbers_never_content(tmp_path, capsys):
    rows = [Criterion('quux_row', False, f'seen {SECRET} here')]
    conversation, left = live_phase.empty_conversation(), []
    verdict = live_phase.finish(fake_staged(), tmp_path / 'r', 'PASS', rows, conversation, META,
                                leave=lambda: left.append(True) or removed())
    out, err = capsys.readouterr()
    assert verdict == live_phase.FAIL and not (tmp_path / 'r').exists() and left == [True]
    assert 'report: none (keep check hit; nothing kept)' in out
    text = report.report_texts('PASS', rows, conversation, META, lambda value: value)[report.REPORT_NAME]
    numbers = [str(number) for number, line in enumerate(text.splitlines(), 1) if SECRET in line]
    assert numbers
    assert f'keep check: {report.REPORT_NAME}: real-home at line {", ".join(numbers)}' in err.splitlines()
    assert report.STREAM_NAME not in err and SECRET not in out + err


def test_leave_runs_after_the_report_and_its_failure_fails(tmp_path, capsys):
    folder, seen = tmp_path / 'r', []

    def leave():
        seen.append((folder / report.REPORT_NAME).exists())
        return Criterion('stage_removed', False, 'stage not removed: quux')

    verdict = live_phase.finish(fake_staged(), folder, 'PASS', [Criterion('quux_row', True)],
                                live_phase.empty_conversation(), META, leave=leave)
    out, err = capsys.readouterr()
    assert verdict == live_phase.FAIL and seen == [True] and 'verdict: FAIL' in out
    assert 'stage_removed: stage not removed: quux' in err
    assert 'stage_removed' not in (folder / report.REPORT_NAME).read_text(encoding='utf-8')
    verdict = live_phase.finish(fake_staged(), tmp_path / 'r2', live_phase.CANNOT_RUN, [], live_phase.empty_conversation(),
                                META, leave=leave)
    assert verdict == live_phase.CANNOT_RUN
    capsys.readouterr()


def test_combine_witness_and_real_root_fail_outrank_cannot_run_rows():
    cannot = [Criterion('no_survivors', False, '4242')]
    for name in ('witness_unchanged', 'no_fail_class'):
        assert live_phase.combine('FAIL', cannot, [Criterion(name, False, 'quux')]) == live_phase.FAIL, name
    assert live_phase.combine('FAIL', cannot, [Criterion('tool_uses_matched', False)]) == live_phase.CANNOT_RUN
    assert live_phase.combine('FAIL', [*cannot, Criterion('post_facts', False)]) == live_phase.CANNOT_RUN
    assert live_phase.combine('PASS', [Criterion('post_facts', False)]) == live_phase.FAIL
    assert live_phase.combine('PASS', [], [Criterion('witness_unchanged', True)]) == 'PASS'
