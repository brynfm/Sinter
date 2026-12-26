"""j550 T9 (spec C3): the Claude start hook spawns the rule-budget start child first, collects it last and prints its
line, inside the startup entry's time limit. A stand-in knowledge.py records each call; config root, home and cwd are
temp folders."""
import importlib.util
import json
import time

import pytest

from helpers import BUDGET_LINE, NOTICE_LINE, NOTICE_HOOK as HOOK, ROOT, SLOW, answer, make_world, \
    marked_project, run_hook

# One logic (spec Tests, adapters): files that spawn the start child hold no pricing (T9, T10 Pi, T11 Antigravity).
ADAPTERS = ('hooks/sinter-notice.py', 'skills/sessions/skill/pi/pi_budget_start.py', 'harness/antigravity/ag_hook.py')
BUDGET_NAMES = ('CHARS_PER_TOKEN', 'RULE_FILE_TOKENS', 'READ_TOKENS', 'ALWAYS_TOKENS', 'START_LINE')


def load_hook():
    spec = importlib.util.spec_from_file_location('sinter_notice_hook', HOOK)
    hook = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hook)
    return hook


def calls(world):
    path = world.claude / 'budget-calls.jsonl'
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()]


def test_over_project_prints_the_child_line(tmp_path):
    world = make_world(tmp_path, answer(BUDGET_LINE))
    done, _ = run_hook(world, marked_project(world))
    assert done.returncode == 0
    assert done.stdout.decode('utf-8').splitlines() == [BUDGET_LINE], done.stderr


def test_within_budget_prints_nothing(tmp_path):
    world = make_world(tmp_path, answer(''))
    done, _ = run_hook(world, marked_project(world))
    assert (done.returncode, done.stdout) == (0, b'')
    assert len(calls(world)) == 1  # spawned, said nothing


def test_knowledge_missing_prints_nothing(tmp_path):
    world = make_world(tmp_path, None)
    done, _ = run_hook(world, marked_project(world))
    assert (done.returncode, done.stdout) == (0, b'')


SLOW_CHILD_TRIES = 4  # load only slows a start: one within the limit proves the hook's own waits fit


def test_slow_child_never_costs_the_other_lines_or_the_limit(tmp_path):
    limit, seen = load_hook().EVENT_LIMIT_SECONDS, []
    for number in range(SLOW_CHILD_TRIES):
        (tmp_path / str(number)).mkdir()
        world = make_world(tmp_path / str(number), SLOW, others=True)
        done, elapsed = run_hook(world, marked_project(world), model='fable')
        assert done.returncode == 0
        beat, lines = world.claude / 'budget-beat', done.stdout.decode('utf-8').splitlines()
        seen.append((elapsed, lines))  # main()'s own time: interpreter start is the margin's
        if elapsed < limit and len(lines) == 3 and beat.exists():
            break
    # the nudge cannot show beside the child: both read the same marker (a marked top never nudges)
    assert elapsed < limit and len(lines) == 3, seen
    assert lines[0] == NOTICE_LINE and 'not refreshed' in lines[1] and lines[2].startswith('Fable is past its share')
    time.sleep(0.5)  # Windows can show a killed child's last write late (up to 143 ms measured)
    first = beat.read_bytes()
    time.sleep(0.5)
    assert beat.read_bytes() == first  # killed at the collect deadline, not left running


def test_unmarked_folder_never_spawns(tmp_path):
    world = make_world(tmp_path, answer(BUDGET_LINE))
    top = world.home / 'proj'
    (top / '.git').mkdir(parents=True)  # git, no marker: the nudge's case
    done, _ = run_hook(world, top)
    assert calls(world) == []
    assert done.stdout.decode('utf-8').splitlines() == [load_hook().NUDGE]


def test_marked_linked_worktree_spawns_with_its_cwd(tmp_path):
    world = make_world(tmp_path, answer(''))
    inner = marked_project(world, linked=True) / 'src'
    inner.mkdir()
    run_hook(world, inner)
    [call] = calls(world)
    argv = call['argv']
    assert argv[:3] == ['budget', '--start-line', '--json']
    assert argv[argv.index('--cwd') + 1] == str(inner)
    hook = load_hook()
    seconds = float(argv[argv.index('--deadline-seconds') + 1])
    assert 0 < seconds <= hook.EVENT_LIMIT_SECONDS - 2 * hook.START_MARGIN_SECONDS
    assert (call['isolated'], call['no_bytecode']) == (1, True)  # -I -B: no project code, no .pyc writes


@pytest.mark.parametrize('source', ['resume', 'compact', 'clear', None])
def test_only_a_startup_source_spawns(tmp_path, source):
    world = make_world(tmp_path, answer(BUDGET_LINE))
    done, _ = run_hook(world, marked_project(world), source=source)
    assert (calls(world), done.stdout) == ([], b'')


def test_event_limit_is_the_startup_entry_timeout():
    settings = json.loads((ROOT / 'settings' / 'shared.json').read_text(encoding='utf-8'))
    timeouts = [hook['timeout'] for entry in settings['hooks']['SessionStart'] if entry.get('matcher') == 'startup'
                for hook in entry['hooks'] if 'sinter-notice.py' in hook['command']]
    assert timeouts == [load_hook().EVENT_LIMIT_SECONDS]


def test_existing_steps_and_margin_fit_the_limit():
    hook = load_hook()
    worst = hook.BUDGET_SECONDS + hook.TABLE_SECONDS + hook.GUARD_PATHS_SECONDS + hook.FABLE_SECONDS
    assert worst + hook.START_MARGIN_SECONDS < hook.EVENT_LIMIT_SECONDS


def test_adapters_hold_no_budget_logic():
    budget = (ROOT / 'skills' / 'knowledge' / 'skill' / 'knowledge_budget.py').read_text(encoding='utf-8')
    assert all(f'{name} = ' in budget for name in BUDGET_NAMES)  # still KB's names: a rename keeps this honest
    for name in ADAPTERS:
        text = (ROOT / name).read_text(encoding='utf-8')
        assert [word for word in BUDGET_NAMES if word in text] == [], name
        assert 'paths:' not in text, name
