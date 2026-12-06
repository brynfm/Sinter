"""Runner and report without Docker; the agent class with a fake environment where Harbor is installed."""
import asyncio
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run  # noqa: E402


def write_trial(jobs, name, task, arm, reward=1.0, exception=None, cost=1.0):
    folder = jobs / f'job-{arm}' / name
    folder.mkdir(parents=True)
    (folder / 'result.json').write_text(json.dumps({
        'task_name': f'terminal-bench/{task}',
        'config': {'agent': {'kwargs': {'arm': arm}}},
        'agent_result': {'cost_usd': cost, 'n_input_tokens': 2_000_000, 'n_cache_tokens': 1_500_000,
                         'n_output_tokens': 4000, 'model_usage': {'claude-opus-5-5': {}}},
        'verifier_result': {'rewards': {'reward': reward}},
        'exception_info': {'exception_type': exception, 'exception_message': 'SECRET host detail'} if exception else None,
    }), encoding='utf-8')


def test_each_task_runs_both_arms_and_the_first_arm_alternates():
    commands = run.stage_commands('short', 'b.tar', 'jobs')
    assert len(commands) == 16
    arms = [command[command.index('--job-name') + 1].rsplit('-', 1)[1] for command in commands]
    assert arms[:4] == ['plain', 'sinter', 'sinter', 'plain']
    assert sum(arm == 'sinter' for arm in arms) == 8


def test_only_the_sinter_arm_gets_the_bundle_and_retries_stay_off():
    plain, sinter = run.stage_commands('smoke', 'b.tar', 'jobs')
    assert 'sinter_bundle=b.tar' not in plain and 'sinter_bundle=b.tar' in sinter
    assert plain[plain.index('-r') + 1] == '0'
    assert plain[plain.index('-m') + 1] == sinter[sinter.index('-m') + 1]


def test_report_counts_timeout_as_failure_and_excludes_infra(tmp_path):
    write_trial(tmp_path, 'a', 'fix-git', 'plain', cost=2.0)
    write_trial(tmp_path, 'b', 'fix-git', 'plain', reward=0.0, exception='AgentTimeoutError', cost=4.0)
    write_trial(tmp_path, 'c', 'fix-git', 'plain', reward=None, exception='DockerError', cost=9.0)
    text = run.summarize(run.trial_rows(tmp_path))
    assert '| plain | 2 | 1 | 1 | 1 | 6.00 |' in text  # (2 + 4) / 1 solved; infra's 9 out


def test_report_never_carries_an_exception_message(tmp_path):
    write_trial(tmp_path, 'a', 'fix-git', 'sinter', reward=0.0, exception='DockerError')
    assert 'SECRET' not in run.summarize(run.trial_rows(tmp_path))


def test_no_solve_has_no_cost_per_solved(tmp_path):
    write_trial(tmp_path, 'a', 'fix-git', 'sinter', reward=0.0)
    assert '| sinter | 1 | 0 | 0 | 0 | none |' in run.summarize(run.trial_rows(tmp_path))


def test_preflight_names_what_is_missing():
    problems = run.preflight(which=lambda program: None, env={}, disk_free=10)
    assert {'docker not found', 'harbor not found', 'git not found'} <= set(problems)
    assert any('GB free' in problem for problem in problems)
    assert any('CLAUDE_CODE_OAUTH_TOKEN' in problem for problem in problems)


def test_the_machine_list_leaves_out_the_mods_the_benchmark_does_not_test():
    plugins = json.loads((run.HERE / 'machine.json').read_text(encoding='utf-8'))['settings']['enabledPlugins']
    assert plugins['guard@sinter-mods'] is True
    assert plugins['coordinator@sinter-mods'] is False and plugins['screen-share@sinter-mods'] is False


class FakeEnvironment:
    def __init__(self):
        self.uploads, self.commands = [], []

    async def upload_file(self, source, target):
        self.uploads.append(target)

    async def exec(self, command, **kwargs):
        self.commands.append(command)
        from types import SimpleNamespace
        return SimpleNamespace(return_code=0, stdout='', stderr='')


def arm_class():
    pytest.importorskip('harbor')
    import sinter_arm
    return sinter_arm


async def fake_install(self, environment):
    return None


def make_arm(sinter_arm, monkeypatch, tmp_path, **kwargs):
    monkeypatch.setattr(sinter_arm.ClaudeCode, 'install', fake_install)
    async def no_dependencies(self, environment, dependencies):
        environment.commands.append('deps ' + ' '.join(dependencies))
    monkeypatch.setattr(sinter_arm.SinterArm, 'ensure_system_dependencies', no_dependencies)
    return sinter_arm.SinterArm(tmp_path, model_name=run.MODEL, **kwargs)


def test_plain_arm_installs_no_sinter_but_the_same_tools(monkeypatch, tmp_path):
    sinter_arm = arm_class()
    environment = FakeEnvironment()
    asyncio.run(make_arm(sinter_arm, monkeypatch, tmp_path, arm='plain').install(environment))
    assert environment.uploads == []
    assert environment.commands == ['deps python3 git']


def test_sinter_arm_installs_into_the_session_config_dir(monkeypatch, tmp_path):
    sinter_arm = arm_class()
    bundle = tmp_path / 'b.tar'
    bundle.write_bytes(b'x')
    environment = FakeEnvironment()
    agent = make_arm(sinter_arm, monkeypatch, tmp_path, arm='sinter', sinter_bundle=str(bundle))
    asyncio.run(agent.install(environment))
    assert sinter_arm.REMOTE_BUNDLE in environment.uploads and sinter_arm.REMOTE_MACHINE in environment.uploads
    assert environment.commands[0] == 'deps python3 git'
    assert any('sinter.py" install --machine-file' in command and '--apply' in command
               for command in environment.commands)


def test_sinter_arm_refuses_without_a_bundle(monkeypatch, tmp_path):
    sinter_arm = arm_class()
    with pytest.raises(ValueError, match='sinter_bundle'):
        sinter_arm.SinterArm(tmp_path, arm='sinter', model_name=run.MODEL)


def test_both_arms_get_the_same_brief(monkeypatch, tmp_path):
    sinter_arm = arm_class()
    agent = make_arm(sinter_arm, monkeypatch, tmp_path, arm='plain')
    assert agent.render_instruction('do it') == 'do it' + sinter_arm.BRIEF
