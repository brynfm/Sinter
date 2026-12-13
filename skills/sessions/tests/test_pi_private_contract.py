"""j455/j447. Only synthetic data. Never supply runnable commands, real settings or live state."""
import argparse
from contextlib import redirect_stdout
import io
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import privacy_sandbox as sandbox
import sessions_directory
import sessions_pi as pi
import sessions_pi_private as private
import sessions_pi_private_runner as worker
import sessions_pi_run_local as local
from sessions_base import Refusal
from sessions_pi_state import RunView


def args_for(*options):
    parser = argparse.ArgumentParser()
    pi.add_pi_parser(parser.add_subparsers())
    return parser.parse_args(['pi', 'run', 'j7', '--model', 'fixture', '--tier', 'mechanical',
                              '--brief', 'synthetic', *options])


def view(**fields):
    record = {'private': True, 'state': 'done', 'result': {'error': 'none', 'testExit': None, 'outputs': []}}
    return RunView('j7-1', {**record, **fields}, False)


class Controls(unittest.TestCase):
    def test_private_test_option_refused_before_dispatch(self):
        for want in ('headers', 'stand-in', 'result'):
            for value in ('', ' ', 'fixture-only'):
                args = args_for('--private', 'fictional.csv', '--want', want, '--test', value)
                with self.subTest(want=want, value=value), patch.object(pi, 'state_dir', return_value=Path('state')), \
                        patch.object(pi, '_run', side_effect=AssertionError), \
                        patch.object(sessions_directory, 'find_caller', side_effect=AssertionError):
                    with self.assertRaises(Refusal) as caught:
                        pi.run_pi(Path('fixture'), {}, None, args)
                    self.assertEqual(str(caught.exception), private.TEST_PRIVATE)

    def test_legacy_test_records_stop_before_budget_or_round(self):
        for value in ('fixture-only', ' ', ['fixture'], {'value': 'fixture'}):
            stub = SimpleNamespace(record={'private': True, 'test': value}, budget_start=Mock(side_effect=AssertionError),
                                   pi_round=Mock(side_effect=AssertionError), tests=Mock(side_effect=AssertionError))
            self.assertEqual(worker.PrivateRunner.loop(stub), ('failed', 'worker-failed'))
            stub.budget_start.assert_not_called()
            stub.pi_round.assert_not_called()
            stub.tests.assert_not_called()

    def test_nested_result_only_shows_counts_and_fixed_values(self):
        row = view(result={'error': 'fixture-text', 'testExit': True, 'message': 'fixture-text',
                           'outputs': [{'name': None, 'bytes': 4, 'rows': [0, 2], 'stdout': 'fixture-text'},
                                       {'name': None, 'bytes': False, 'rows': [True]}]})
        shown = pi.summary(row)
        self.assertNotIn('fixture-text', shown)
        self.assertIn('Result: error unknown; test exit ?.', shown)
        self.assertIn('Output (name withheld): 4 bytes; rows per sheet 0, 2.', shown)
        self.assertIn('Output (name withheld): size ?; rows per sheet ?.', shown)
        self.assertIn('test exit none.', pi.summary(view()))

    def test_ordinary_summary_still_reports_tests(self):
        text = pi.summary(view(private=False, testExit=0, testOutput='fictional-log'))
        self.assertIn('Tests: exit 0, output fictional-log.', text)

    def test_linux_marker_precedes_scope_reads(self):
        with patch.object(sandbox, 'PLATFORM', 'linux'), patch.object(sandbox, '_scope_files', side_effect=AssertionError):
            for marker in ('1', 'unexpected', 'false'):
                with self.assertRaises(Refusal) as caught:
                    sandbox.refuse_sandboxed({'SANDBOX_RUNTIME': marker}, Path('project'))
                self.assertEqual(str(caught.exception), sandbox.SANDBOXED)
                self.assertNotIn('terminal', str(caught.exception))

    def test_changed_shell_project_also_refuses_before_source_or_gate(self):
        caller, shell = Path('caller'), Path('shell')
        args = args_for('--private', 'fictional.csv', '--want', 'result')
        denied = Mock()
        denied.read_bytes.side_effect = PermissionError('fixture-text')
        with patch.object(sessions_directory, 'find_caller', return_value=SimpleNamespace(root=caller)), \
                patch.object(private, 'project_root', return_value=shell), patch.object(sandbox, 'PLATFORM', 'linux'), \
                patch.object(sandbox, '_scope_files', side_effect=[[], [denied]]) as scopes, \
                patch.object(private, 'gate', side_effect=AssertionError), \
                patch.object(private.os.path, 'lexists', side_effect=AssertionError):
            with self.assertRaises(Refusal) as caught:
                private.prepare_private(Path('config'), {}, args, Path('state'))
        self.assertEqual(str(caught.exception), sandbox.SANDBOXED)
        self.assertEqual([call.args[1] for call in scopes.call_args_list], [caller, shell])

    def test_linux_mixed_scope_uncertainty_and_false_control(self):
        first, last = Mock(), Mock()
        first.read_bytes.return_value = b'{"sandbox":{"enabled":false}}'
        with patch.object(sandbox, '_scope_files', return_value=[first, last]):
            for data in (b'\xff', b'{"sandbox":{},"sandbox":{}}', b'{"sandbox":{"enabled":false,"enabled":false}}',
                         b'{"sandbox":{"enabled":null}}', b'{"sandbox":{"enabled":true}}'):
                last.read_bytes.return_value = data
                self.assertTrue(sandbox.sandbox_on({'SANDBOX_RUNTIME': '0'}, Path('synthetic'), 'linux'))
            last.read_bytes.return_value = b'{}'
            self.assertFalse(sandbox.sandbox_on({}, Path('synthetic'), 'linux'))


class Refusals(unittest.TestCase):
    def test_explicit_blank_private_refuses_before_caller_or_dispatch(self):
        for options in (('--private=',), ('--private', ''), ('--private', ' \t ')):
            for test in ((), ('--test', 'fixture-only')):
                args = args_for(*options, *test)
                with self.subTest(options=options, test=test), \
                        patch.object(pi, 'state_dir', return_value=Path('state')), \
                        patch.object(pi, '_run', side_effect=AssertionError), \
                        patch.object(sessions_directory, 'find_caller', side_effect=AssertionError):
                    with self.assertRaisesRegex(Refusal, '--private'):
                        pi.run_pi(Path('fixture'), {}, None, args)

    def test_omitted_is_ordinary_and_nonblank_path_is_unchanged(self):
        for options in (('--test', 'fixture-only'), ('--private', ' file.csv ', '--want', 'result')):
            args = args_for(*options)
            with self.subTest(options=options), patch.object(pi, 'state_dir', return_value=Path('state')), \
                    patch.object(pi, '_run', return_value=0) as dispatch, \
                    patch.object(pi, 'prepare_private') as prepare:
                self.assertEqual(pi.run_pi(Path('fixture'), {}, None, args), 0)
                if args.private is None:
                    prepare.assert_not_called()
                    self.assertIsNone(dispatch.call_args.args[-1])
                else:
                    self.assertEqual(prepare.call_args.args[2].private, ' file.csv ')
                    self.assertIs(dispatch.call_args.args[-1], prepare.return_value)

    def test_private_summary_ignores_clone_test_fields(self):
        text = pi.summary(view(testExit='fixture-exit', testOutput='fixture-log'))
        self.assertNotIn('fixture-', text)
        self.assertNotIn('Tests: exit', text)

    def test_private_summary_does_not_advertise_report(self):
        text = pi.summary(view(report='fixture-report', clone='fixture-clone', branch='fixture-branch'))
        self.assertNotIn('fixture-', text)
        self.assertNotIn('pi report', text)

    def test_private_summary_revalidates_reason(self):
        self.assertNotIn('fixture-detail', pi.summary(view(reason='fixture-detail')))

    def test_linux_non_json_constants_count_as_uncertain(self):
        source = Mock()
        with patch.object(sandbox, '_scope_files', return_value=[source]), patch.object(sandbox, 'PLATFORM', 'linux'):
            for token in (b'NaN', b'Infinity', b'-Infinity'):
                with self.subTest(token=token):
                    source.read_bytes.return_value = b'{"sandbox":{"enabled":false},"other":' + token + b'}'
                    with self.assertRaises(Refusal):
                        sandbox.refuse_sandboxed({}, Path('project'))


class Status(unittest.TestCase):
    def shown(self, row, mode):
        # Intercept both reconciliation and local lease management before invoking the public formatter paths.
        state, root = Path('state'), Path('root')
        output = io.StringIO()
        with patch.object(pi, 'reconcile'), patch.object(pi, 'read_run', return_value=row), \
                patch.object(pi, 'runs', return_value=[row]), patch.object(local, 'project_of', return_value=root), \
                patch.object(local, 'settle'), patch.object(pi.time, 'sleep', side_effect=AssertionError), \
                redirect_stdout(output):
            if mode == 'wait':
                self.assertEqual(pi.wait_run(state, row.run), 0 if row.record['state'] == 'done' else 1)
            else:
                self.assertEqual(pi._status(root, {}, state, None, row.run if mode == 'detail' else None), 0)
        return output.getvalue().rstrip()

    def test_private_wait_detail_and_list_use_only_safe_fields(self):
        row = view(reason='fixture-reason', job='fixture-job', project='fixture-project', model='fixture-model',
                   provider='fixture-provider', tier='fixture-tier', testExit=1, testOutput='fixture-log',
                   branch='fixture-branch', clone='fixture-clone', commit='fixture-commit', report='fixture-report',
                   costUsd=0.125, rounds=1, turns=2,
                   handed={'file': 'headers.json', 'sheets': 1, 'columns': 2, 'rows': 3},
                   result={'error': 'none', 'testExit': None, 'outputs': [
                       {'name': 'result.csv', 'bytes': 4, 'rows': [2]}, {'name': 'fixture-\n', 'bytes': 1}]})
        for mode in ('wait', 'detail', 'list'):
            with self.subTest(mode=mode):
                text = self.shown(row, mode)
                self.assertNotIn('fixture-', text)
                self.assertNotIn('Tests:', text)
                self.assertNotIn('pi report', text)
                self.assertIn('Pi run j7-1: done (worker-failed).', text)
                self.assertIn('$0.1250', text)
                if mode == 'list':
                    self.assertNotIn('\n', text)
                else:
                    self.assertIn('rounds 1; turns 2.', text)
                    self.assertIn('Handed headers.json: sheets 1, columns 2, rows 3.', text)
                    self.assertIn('Result: error none; test exit none.', text)
                    self.assertIn('Output result.csv: 4 bytes; rows per sheet 2.', text)
                    self.assertIn('Output (name withheld): 1 bytes; rows not counted.', text)

    def test_private_status_rejects_malformed_metadata(self):
        for cost in (False, {'amount': 1}, ['fixture-cost'], '1.25', -1, float('inf'), float('nan'), 10**400):
            row = view(state='failed', reason=['fixture-reason'], tier=['fixture-tier'], costUsd=cost,
                       turns=True, rounds=-1, result={'testExit': {}, 'error': [], 'outputs': [None]})
            with self.subTest(kind=type(cost).__name__):
                text = self.shown(row, 'wait')
                self.assertNotIn('fixture-', text)
                self.assertIn('Cost ?', text)
                self.assertIn('rounds ?; turns ?.', text)
                self.assertIn('Result: error unknown; test exit ?.', text)
                self.assertNotIn('$', self.shown(row, 'list'))

    def test_private_live_status_and_damaged_flag(self):
        for marker in (True, None, [], 'fixture-marker'):
            row = view(private=marker, state={'fixture-stage': 1}, model='fixture-name',
                       report='fixture-report', runnerPid=0, billing=['fixture-billing'], costUsd=1)
            live = RunView(row.run, row.record, True)
            for mode in ('detail', 'list'):
                text = self.shown(live, mode)
                self.assertIn('Pi run j7-1: running.', text)
                self.assertNotIn('fixture-', text)
                self.assertNotIn('$', text)

    def test_private_enum_reasons_and_plan_tokens(self):
        for reason in private.REASONS:
            row = view(state='failed', reason=reason, tier='bounded', billing='plan', costUsd=17,
                       tokens={'input': 2, 'output': 3, 'cacheRead': 4, 'cacheWrite': 1})
            with self.subTest(reason=reason):
                text = self.shown(row, 'detail')
                self.assertIn(f'failed ({reason}).', text)
                self.assertIn('bounded', text)
                self.assertNotIn('$', text)
                self.assertIn('plan (no dollars): 10 tokens', text)
                self.assertIn('plan (no dollars): 10 tokens', self.shown(row, 'list'))
        for tokens in ([], {'input': True}, {'input': -1}, {'fixture-anything': 999}):
            text = pi.summary(view(billing='plan', costUsd=17, tokens=tokens))
            self.assertNotIn('$', text)
            self.assertNotIn('999', text)
            self.assertIn('?', text.splitlines()[1].split('tokens')[0])

    def test_ordinary_paths_retain_test_report_and_metadata(self):
        row = view(job='j7', project='fictional', model='demo', tier='bounded', provider='offline',
                   reason='ok', costUsd=1, testExit=0, testOutput='log', report='report-file', branch='demo',
                   clone='folder', commit='revision')
        del row.record['private']  # ordinary records omit the flag
        expected = ('Pi run j7-1: done (ok).\nCost $1.0000 (demo, offline, bounded); rounds 0; turns 0.\n'
                    'Tests: exit 0, output log.\nBranch demo in folder; commit revision.\n'
                    f'Report {pi.OUTSIDE}: pi report j7-1 (report-file).')
        self.assertEqual(self.shown(row, 'wait'), expected)
        self.assertEqual(self.shown(row, 'detail'), expected)
        self.assertEqual(self.shown(row, 'list'), 'Pi run j7-1: done (ok). Job j7, demo, $1.0000, fictional.')
