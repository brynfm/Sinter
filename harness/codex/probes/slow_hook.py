"""Probe: what Codex does with a hook that runs past its timeout (refuses the command, runs it, or shows an error).
Never installed. Use it only in a scratch project: a trusted project-level .codex/hooks.json naming this file runs it
before every command. Stdlib only. Sleeps past the timeout of Sinter's hook template (harness/codex/hooks.json), then
exits 0 (allow), so a command that waits and then runs means Codex waited past its own timeout."""
import json
import sys
import time
from pathlib import Path

TEMPLATE = Path(__file__).resolve().parents[1] / 'hooks.json'  # the timeout Sinter's installed hook carries
PAST_TIMEOUT_SECONDS = 5  # how far past the template's timeout this hook sleeps


def timeout_seconds() -> int:
    """The template's one PreToolUse hook timeout."""
    data = json.loads(TEMPLATE.read_text(encoding='utf-8'))
    return int(data['hooks']['PreToolUse'][0]['hooks'][0]['timeout'])


def main() -> int:
    time.sleep(timeout_seconds() + PAST_TIMEOUT_SECONDS)
    return 0


if __name__ == '__main__':
    sys.exit(main())
