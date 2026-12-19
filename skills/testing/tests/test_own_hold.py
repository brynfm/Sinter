"""j497 T5: `run` and `hold` ask `sessions.py busy --own --json` once they took a turn (review F2: a light run takes
none, a held turn queues first): over -> exit 75 with its line, nothing run; no answer -> go on (fail open). A stub sessions.py in the test's config dir stands in for the sessions skill."""
import json
import os
import sys

import testing_hold

HELD = "Held: this session's own processes use 9 threads (limit 8): builder.exe. Wait for them to finish."
OVER_STUB = ('import json, sys\nprint(json.dumps({"over": True, "threads": 9.0, "limit": 8, "line": %r}))\n'
             'sys.exit(75)\n' % HELD)


def test_testing_run_held_by_own(repo, simple_map, tmp_path):
    heavy = simple_map()
    heavy['targets'][0]['budget_seconds'] = 60  # HEAVY_SECONDS reached: takes the turn
    repo.write_map(heavy)
    repo.write('a/x.py')
    repo.write('b/x.py')
    repo.commit()
    repo.write('b/x.py', 'changed\n')
    stub = tmp_path / 'claude' / 'skills' / 'sessions' / 'sessions.py'
    stub.parent.mkdir(parents=True)
    stub.write_text(OVER_STUB)
    light = repo.cli('run', '--since', 'HEAD')  # b: light, no turn, never asked
    assert light.code == 0 and 'testing.py run:' in light.out, (light.out, light.err)
    repo.commit()
    repo.write('a/x.py', 'changed\n')
    held = repo.cli('run', '--since', 'HEAD')
    assert held.code == 75 and f'PAUSED: {HELD}' in held.out, (held.out, held.err)
    assert 'testing.py run:' not in held.out  # nothing ran
    lines = [json.loads(line) for path in (tmp_path / 'records').rglob('*.jsonl')
             for line in path.read_text(encoding='utf-8').splitlines()]
    assert [line['reason'] for line in lines if line.get('kind') == 'paused'] == ['own load']
    said: list[str] = []
    assert testing_hold.hold([sys.executable, '-c', 'raise SystemExit(3)'], dict(os.environ), 'k', tmp_path, 1, 0.0,
                             said.append, own_check=lambda: HELD) == 75
    assert said[-1:] == [f'hold: PAUSED: {HELD} Nothing ran.'], said
    stub.write_text('import sys\nsys.exit(1)\n')  # no answer: go on
    ran = repo.cli('run', '--since', 'HEAD')
    assert ran.code == 0 and 'testing.py run:' in ran.out, (ran.out, ran.err)
