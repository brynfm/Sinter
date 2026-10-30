"""Claude Code SessionStart hook, matcher "startup": one line when this machine differs from CIDE, else nothing.

Never in a session's way: any failure, or a status slower than the budget, prints nothing (the entry's own
timeout is 5 s; this keeps it to about 1)."""
import json
import os
import subprocess
import sys
from pathlib import Path

BUDGET_SECONDS = 1.0


def main() -> int:
    try:
        claude = Path(os.environ.get('CLAUDE_CONFIG_DIR') or Path.home() / '.claude')
        record = json.loads((claude / 'cide' / 'installed.json').read_text(encoding='utf-8'))
        done = subprocess.run([sys.executable, str(Path(record['cide']) / 'cide.py'), 'status', '--brief'],
                              capture_output=True, timeout=BUDGET_SECONDS,
                              creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        line = done.stdout.decode('utf-8', 'replace').strip()
        if done.returncode == 0 and line:
            sys.stdout.buffer.write((line + '\n').encode('utf-8'))
            sys.stdout.buffer.flush()
    except Exception:
        pass
    return 0


if __name__ == '__main__':
    sys.exit(main())
