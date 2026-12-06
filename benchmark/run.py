"""Benchmark runner on a Linux server with Docker; no tokens unless a paid stage is named. benchmark/README.md: steps.

    python3 benchmark/run.py preflight       what this server has; spends nothing
    python3 benchmark/run.py oracle          Harbor's oracle on the sample: tasks build and verify; no tokens
    python3 benchmark/run.py smoke [--go]    1 task x 1 attempt x both arms; prints the commands unless --go
    python3 benchmark/run.py short [--go]    8 tasks x 3 attempts x both arms (needs the owner's yes)
    python3 benchmark/run.py report JOBS     result text for an issue, from a jobs folder
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import statistics
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
DATASET = 'terminal-bench/terminal-bench-2-1'
MODEL = 'anthropic/opus'
EFFORT = 'high'
SAMPLE = ['fix-git', 'regex-log', 'kv-store-grpc', 'db-wal-recovery', 'git-multibranch', 'cancel-async-tasks',
          'fix-code-vulnerability', 'path-tracing']
STAGES = {'smoke': (['fix-git'], 1), 'short': (SAMPLE, 3)}
MIN_DISK_GB = 60
ARMS = ('plain', 'sinter')


def harbor_command(task: str, arm: str, attempts: int, bundle: str, jobs: str, job_name: str) -> list[str]:
    command = ['harbor', 'run', '-d', DATASET, '-i', task, '-a', 'sinter_arm:SinterArm', '-m', MODEL,
               '--ak', f'reasoning_effort={EFFORT}', '--ak', f'arm={arm}',
               '-k', str(attempts), '-n', '2', '-r', '0', '-o', jobs, '--job-name', job_name]
    if arm == 'sinter':
        command += ['--ak', f'sinter_bundle={bundle}']
    return command


def stage_commands(stage: str, bundle: str, jobs: str) -> list[list[str]]:
    """One job per arm per task; the arm going first alternates task by task, so load and drift hit both evenly."""
    tasks, attempts = STAGES[stage]
    commands = []
    for index, task in enumerate(tasks):
        arms = ARMS if index % 2 == 0 else tuple(reversed(ARMS))
        for arm in arms:
            commands.append(harbor_command(task, arm, attempts, bundle, jobs, f'{stage}-{task}-{arm}'))
    return commands


def preflight(which=shutil.which, env=os.environ, disk_free=None) -> list[str]:
    """Problems that stop a run; empty = ready."""
    problems = []
    for program in ('docker', 'harbor', 'git'):
        if not which(program):
            problems.append(f'{program} not found')
    if which('docker'):
        for args in (['info'], ['compose', 'version']):
            if subprocess.run(['docker', *args], capture_output=True).returncode != 0:
                problems.append(f'docker {" ".join(args)} failed: daemon down, no permission, or no compose plugin')
    free = disk_free if disk_free is not None else shutil.disk_usage(str(REPO)).free / 2**30
    if free < MIN_DISK_GB:
        problems.append(f'{free:.0f} GB free; want {MIN_DISK_GB} GB for task images')
    if not (env.get('CLAUDE_CODE_OAUTH_TOKEN') or env.get('ANTHROPIC_API_KEY')):
        problems.append('no CLAUDE_CODE_OAUTH_TOKEN or ANTHROPIC_API_KEY in this shell (oracle does not need one)')
    return problems


def make_bundle(out_dir: Path) -> Path:
    """HEAD through git archive: export-ignore keeps benchmark/, tests and docs out of the container."""
    sha = subprocess.run(['git', 'rev-parse', '--short', 'HEAD'], cwd=REPO, capture_output=True, text=True,
                         check=True).stdout.strip()
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f'sinter-{sha}.tar'
    subprocess.run(['git', 'archive', '--format=tar', '-o', str(path), 'HEAD'], cwd=REPO, check=True)
    return path


def trial_rows(jobs: Path) -> list[dict]:
    """Whitelisted fields only: exception messages, paths and instructions stay out of a report that leaves the server."""
    rows = []
    for path in sorted(jobs.glob('*/*/result.json')):
        data = json.loads(path.read_text(encoding='utf-8'))
        kwargs = (data.get('config') or {}).get('agent', {}).get('kwargs') or {}
        agent = data.get('agent_result') or {}
        rewards = (data.get('verifier_result') or {}).get('rewards') or {}
        exception = (data.get('exception_info') or {}).get('exception_type')
        rows.append({'task': data['task_name'].split('/')[-1], 'arm': kwargs.get('arm', '?'),
                     'reward': rewards.get('reward'), 'exception': exception,
                     'cost_usd': agent.get('cost_usd'), 'input': agent.get('n_input_tokens') or 0,
                     'cache': agent.get('n_cache_tokens') or 0, 'output': agent.get('n_output_tokens') or 0,
                     'models': sorted(agent.get('model_usage') or {})})
    return rows


def summarize(rows: list[dict]) -> str:
    lines = ['| arm | attempts | solved | timeouts | infra errors | cost $ per solved | median input M | median output k |',
             '|---|---|---|---|---|---|---|---|']
    for arm in ARMS:
        mine = [row for row in rows if row['arm'] == arm]
        infra = [row for row in mine if row['exception'] and 'Timeout' not in row['exception']]
        scored = [row for row in mine if row not in infra]  # an agent timeout counts as a real failure
        solved = sum(1 for row in scored if row['reward'] == 1)
        timeouts = sum(1 for row in mine if row['exception'] and 'Timeout' in row['exception'])
        costs = [row['cost_usd'] for row in scored if row['cost_usd'] is not None]
        per_solved = f'{sum(costs) / solved:.2f}' if solved and len(costs) == len(scored) else 'none'
        inputs = statistics.median(row['input'] for row in scored) / 1e6 if scored else 0
        outputs = statistics.median(row['output'] for row in scored) / 1e3 if scored else 0
        lines.append(f'| {arm} | {len(scored)} | {solved} | {timeouts} | {len(infra)} | {per_solved} | '
                     f'{inputs:.1f} | {outputs:.1f} |')
    lines += ['', '| task | arm | reward | exception | cost $ | input M | cache M | output k | models |',
              '|---|---|---|---|---|---|---|---|---|']
    for row in sorted(rows, key=lambda r: (r['task'], r['arm'])):
        cost = 'none' if row['cost_usd'] is None else f"{row['cost_usd']:.2f}"
        lines.append(f"| {row['task']} | {row['arm']} | {row['reward']} | {row['exception'] or ''} | {cost} | "
                     f"{row['input'] / 1e6:.1f} | {row['cache'] / 1e6:.1f} | {row['output'] / 1e3:.1f} | "
                     f"{' '.join(row['models'])} |")
    return '\n'.join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('command', choices=['preflight', 'oracle', 'smoke', 'short', 'report'])
    parser.add_argument('jobs', nargs='?', default=str(REPO.parent / 'sinter-benchmark-jobs'))
    parser.add_argument('--go', action='store_true', help='run a paid stage; without it the commands are only printed')
    args = parser.parse_args(argv)
    jobs = Path(args.jobs)
    if args.command == 'report':
        print(summarize(trial_rows(jobs)))
        return 0
    problems = preflight()
    if args.command == 'preflight':
        print('\n'.join(problems) or 'ready')
        return 1 if problems else 0
    env = {**os.environ, 'PYTHONPATH': str(HERE)}
    if args.command == 'oracle':
        command = ['harbor', 'run', '-d', DATASET, '-a', 'oracle', '-n', '2', '-r', '0', '-o', str(jobs),
                   '--job-name', 'oracle']
        for task in SAMPLE:
            command += ['-i', task]
        return subprocess.run(command, env=env).returncode
    bundle = str(make_bundle(jobs))
    commands = stage_commands(args.command, bundle, str(jobs))
    if not args.go:
        print('\n'.join(' '.join(command) for command in commands))
        print(f'{len(commands)} jobs. Nothing run: add --go.')
        return 0
    if problems:
        print('\n'.join(problems))
        return 1
    return max(subprocess.run(command, env=env).returncode for command in commands)


if __name__ == '__main__':
    sys.exit(main())
