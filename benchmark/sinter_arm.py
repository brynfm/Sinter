"""Harbor agent, both arms of the comparison: `-a sinter_arm:SinterArm --ak arm=plain|sinter`. Needs PYTHONPATH=benchmark.

One class so install path, CLI version, brief and timeouts match; the only difference is the Sinter install in setup.
"""
from __future__ import annotations

import shlex
from pathlib import Path

from harbor.agents.installed.claude_code import ClaudeCode

ARMS = ('plain', 'sinter')
BRIEF = ('\n\nNobody can answer questions in this session. When a choice comes up, decide and carry on '
         'until the task is done.')
REMOTE_BUNDLE = '/tmp/sinter-bundle.tar'
REMOTE_MACHINE = '/tmp/sinter-machine.json'
REMOTE_SINTER = '$HOME/sinter'
MACHINE_LIST = Path(__file__).with_name('machine.json')


class SinterArm(ClaudeCode):
    def __init__(self, logs_dir: Path, *args, arm: str = 'plain', sinter_bundle: str | None = None, **kwargs):
        if arm not in ARMS:
            raise ValueError(f'arm must be one of {ARMS}, got {arm!r}')
        if arm == 'sinter' and not (sinter_bundle and Path(sinter_bundle).is_file()):
            raise ValueError(f'arm=sinter needs sinter_bundle=<file from bundle.py>, got {sinter_bundle!r}')
        self.arm, self.sinter_bundle = arm, sinter_bundle
        super().__init__(logs_dir, *args, **kwargs)

    def render_instruction(self, instruction: str) -> str:
        return super().render_instruction(instruction) + BRIEF

    async def install(self, environment) -> None:
        await super().install(environment)
        # Both arms: Sinter needs python3 and git, and a tool one arm alone has would skew the comparison.
        await self.ensure_system_dependencies(environment, ('python3', 'git'))
        if self.arm == 'plain':
            return
        await environment.upload_file(self.sinter_bundle, REMOTE_BUNDLE)
        await environment.upload_file(MACHINE_LIST, REMOTE_MACHINE)
        # run() sets this same CLAUDE_CONFIG_DIR; without it Sinter lands in ~/.claude and the session never sees it.
        config_dir = (self.environment_logs_dir / 'sessions').as_posix()
        await self.exec_as_agent(
            environment,
            command=(
                'set -euo pipefail; export PATH="$HOME/.local/bin:$PATH"; '
                f'mkdir -p "{REMOTE_SINTER}" {shlex.quote(config_dir)}; '
                f'tar -xf {REMOTE_BUNDLE} -C "{REMOTE_SINTER}"; '
                f'python3 "{REMOTE_SINTER}/sinter.py" install --machine-file {REMOTE_MACHINE} --root "$PWD" --apply; '
                f'rm -f {REMOTE_BUNDLE}'
            ),
            env={'CLAUDE_CONFIG_DIR': config_dir},
        )
