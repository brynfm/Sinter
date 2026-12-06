"""Sinter probe sidecar for Antigravity (S0a): a long-running process that logs a heartbeat and, when the probe folder
holds `wake-target` (a conversation id), calls `agentapi send-message <id> "Sinter probe wake"` once and logs its exit
code. Stdlib only. Logs NAMES and numbers, never the message text, env values or agentapi output.
Follows agy-customizations/docs/ (Antigravity builtin skill `automation`, sidecar section) where it says anything;
sidecar.json fields for a plain command sidecar are unverified (see sidecar.json).
Usage: python probe_sidecar.py [probe_dir]. Never raises out of the loop."""
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import probe_hook  # noqa: E402  installed beside this file

LOG_NAME = 'sidecar.log'
WAKE_FILE = 'wake-target'
WAKE_MESSAGE = 'Sinter probe wake'
INTERVAL_SECONDS = 5
AGENTAPI_TIMEOUT_SECONDS = 60


def send_wake(conversation):
    """Runs agentapi once; (exit code or None, error class name or None)."""
    try:
        program = shutil.which('agentapi')  # PATHEXT-aware: a .cmd or .bat stub too
        if program is None:
            raise FileNotFoundError('agentapi')
        ran = subprocess.run([program, 'send-message', conversation, WAKE_MESSAGE], capture_output=True,
                             timeout=AGENTAPI_TIMEOUT_SECONDS)
        return ran.returncode, None
    except Exception as error:
        return None, type(error).__name__


def loop_once(folder, clock=time.time, sender=send_wake):
    """One pass: heartbeat line, then the wake when asked (the file is removed so it fires once)."""
    probe_hook.append_line(folder, LOG_NAME, {'t': clock(), 'kind': 'heartbeat'})
    target = folder / WAKE_FILE
    try:
        conversation = target.read_text(encoding='utf-8').strip()
    except OSError:
        return
    try:
        target.unlink()
    except OSError:
        pass
    if not conversation:
        return
    code, error = sender(conversation)
    probe_hook.append_line(folder, LOG_NAME, {'t': clock(), 'kind': 'wake', 'conversation': conversation,
                                              'exit_code': code, 'error': error})


def run(folder, loops=None, clock=time.time, sleep=time.sleep, sender=send_wake, env=None):
    env = os.environ if env is None else env
    probe_hook.append_line(folder, LOG_NAME, {
        't': clock(), 'kind': 'start', 'env_names': sorted(str(key) for key in env),
        'ancestors': probe_hook.ancestor_names()})
    done = 0
    while loops is None or done < loops:
        try:
            loop_once(folder, clock, sender)
        except Exception:
            pass
        done += 1
        if loops is None or done < loops:
            sleep(INTERVAL_SECONDS)


def main(argv=None, home=None):
    argv = sys.argv if argv is None else argv
    folder = Path(argv[1]) if len(argv) > 1 else probe_hook.probe_dir(os.environ, Path.home() if home is None else home)
    run(folder)
    return 0


if __name__ == '__main__':
    sys.exit(main())
