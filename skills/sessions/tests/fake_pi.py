"""Fake Pi for the runner tests (j240 Task 5): stands in for `node <pi cli.js>` through sessions_pi_runner.PI_COMMAND.

argv: `fake_pi.py SCRIPT <Pi's own args>`. SCRIPT (JSON; FAKE_PI_SCRIPT in the plan: a file path, since the runner
hands Pi only its env allowlist) = {"rounds": [[step, ...], ...]}: each start takes the next round (`SCRIPT.index`
counts them), so a resumed run (`--session`) gets its own steps. Each start appends one line to `SCRIPT.calls.jsonl`:
argv, cwd, the env keys it got, the text of `<--agent-dir>/models.json` (None without one). Steps, in order:
  {"events": [...]}            print each as one JSON line (shapes from data/pi_events_sample.jsonl)
  {"sample": true}             print every line of data/pi_events_sample.jsonl
  {"sleep": seconds}
  {"until": file}              wait for the file (absolute), 30 s at most
  {"edit": {"path": rel, "text": t}}   write a file under the cwd (the clone)
  {"stdin": true}              block while stdin is open; records whether it read EOF
  {"sleeper": pidfile}         start a child that sleeps; its pid in pidfile (absolute)
  {"pidfile": path}            this process's pid in path
  {"session": [entries]}       append entries to <--session-dir>/<stamp>_<session id>.jsonl
  {"crash": code}              exit at once with code (stream cut)
  {"stderr": text}             write text to stderr
  {"exit": code}               exit with code (end of steps: 0)
argv starting `auth check` (the runner's login probe, j484 R11): answers `{"status": "ready", "provider": P,
"authType": T}`, T = the next of SCRIPT's "auth" list (counter `SCRIPT.auth-index`; past its end the last; no list ->
"api_key"); a null T answers `{"status": "missing"}`. Logged to `SCRIPT.auth.jsonl`; takes no round, no calls.jsonl line.
Never imports the skill: a separate process, as Pi is."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

SAMPLE = Path(__file__).resolve().parent / 'data' / 'pi_events_sample.jsonl'


def emit(line: str) -> None:
    sys.stdout.write(line.rstrip('\n') + '\n')
    sys.stdout.flush()


def flag(argv: list[str], name: str) -> str | None:
    return argv[argv.index(name) + 1] if name in argv else None


def write_now(path: Path, text: str) -> None:
    temp = path.with_name(path.name + '.tmp')
    temp.write_text(text, encoding='utf-8')
    os.replace(temp, path)


def auth_check(script: Path, data: dict, argv: list[str]) -> int:
    counter = script.with_name(script.name + '.auth-index')
    probe = int(counter.read_text()) if counter.exists() else 0
    counter.write_text(str(probe + 1))
    kinds = data.get('auth') or ['api_key']
    kind = kinds[min(probe, len(kinds) - 1)]
    answer = {'status': 'missing'} if kind is None else {
        'status': 'ready', 'provider': flag(argv, '--provider'), 'authType': kind}
    with open(script.with_name(script.name + '.auth.jsonl'), 'a', encoding='utf-8') as log:
        log.write(json.dumps({'probe': probe, 'argv': argv, 'answer': answer}) + '\n')
    emit(json.dumps(answer))
    return 0


def main() -> int:
    script, argv = Path(sys.argv[1]), sys.argv[2:]
    data = json.loads(script.read_text(encoding='utf-8'))
    if argv[:2] == ['auth', 'check']:
        return auth_check(script, data, argv)
    index_file = script.with_name(script.name + '.index')
    index = int(index_file.read_text()) if index_file.exists() else 0
    index_file.write_text(str(index + 1))
    rounds = data['rounds']
    steps = rounds[min(index, len(rounds) - 1)]
    agent = flag(argv, '--agent-dir')
    models = Path(agent) / 'models.json' if agent else None
    call = {'round': index, 'argv': argv, 'cwd': os.getcwd(), 'env': sorted(os.environ),
            'run': os.environ.get('SINTER_PI_RUN'), 'guard': os.environ.get('SINTER_PI_GUARD_CONFIG'),
            'agentModels': models.read_text(encoding='utf-8') if models is not None and models.is_file() else None}
    with open(script.with_name(script.name + '.calls.jsonl'), 'a', encoding='utf-8') as calls:
        calls.write(json.dumps(call) + '\n')
    session = flag(argv, '--session-id') or flag(argv, '--session')
    for step in steps:
        if 'events' in step:
            for event in step['events']:
                emit(json.dumps(event))
        elif 'sample' in step:
            for line in SAMPLE.read_text(encoding='utf-8').splitlines():
                emit(line)
        elif 'sleep' in step:
            time.sleep(step['sleep'])
        elif 'until' in step:
            for _ in range(3000):
                if Path(step['until']).exists():
                    break
                time.sleep(0.01)
        elif 'edit' in step:
            target = Path.cwd() / step['edit']['path']
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(step['edit']['text'], encoding='utf-8')
        elif 'stdin' in step:
            read = sys.stdin.read()
            write_now(script.with_name(script.name + '.stdin'), json.dumps({'eof': True, 'read': read}))
        elif 'sleeper' in step:
            child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(600)'],
                                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            write_now(Path(step['sleeper']), str(child.pid))
        elif 'pidfile' in step:
            write_now(Path(step['pidfile']), str(os.getpid()))
        elif 'session' in step:
            folder = Path(flag(argv, '--session-dir') or '.')
            folder.mkdir(parents=True, exist_ok=True)
            with open(folder / f'2026-12-02T00-00-00-000Z_{session}.jsonl', 'a', encoding='utf-8') as log:
                for entry in step['session']:
                    log.write(json.dumps(entry) + '\n')
        elif 'stderr' in step:
            sys.stderr.write(step['stderr'] + '\n')
            sys.stderr.flush()
        elif 'crash' in step:
            sys.stdout.flush()
            os._exit(step['crash'])
        elif 'exit' in step:
            return int(step['exit'])
    return 0


if __name__ == '__main__':
    sys.exit(main())
