"""The start hook's line when the model table changed after a project's notes (hooks/sinter-notice.py table_line)."""
import os
from concurrent.futures import ThreadPoolExecutor

from helpers import make_world, run_hook


def test_one_line_per_change_and_project_whose_older_notes_name_a_model(tmp_path):
    # Faults: silence, so old notes steer sessions; the line at every start; one for new notes,
    # for notes that name no model, or for other rule text.
    world = make_world(tmp_path)
    world.env.pop('CLAUDE_CODE_ENTRYPOINT', None)
    table = world.claude / 'sinter' / 'rules' / 'agents.md'
    table.parent.mkdir(parents=True)

    def project(name, *notes, text='reviews run on Opus at high'):
        memory = world.claude / 'projects' / name / 'memory'
        memory.mkdir(parents=True)
        for note in notes:
            (memory / note).write_text(text, encoding='utf-8')
            os.utime(memory / note, (1_000_000_000, 1_000_000_000))
        return memory

    def said(name):
        done = run_hook(world, world.home, transcript=world.claude / 'projects' / name / 'one.jsonl')[0]
        return sum('table of models' in line for line in done.stdout.decode('utf-8').splitlines())

    project('first', 'review.md')
    project('second', 'review.md')
    project('index-only', 'MEMORY.md')
    project('no-model', 'places.md', text='The opuscule and fables folder is on D:')
    assert said('first') == 0  # no table installed
    table.write_text('# Agents\n| Build | opus |\n', encoding='utf-8')
    world.env['CLAUDE_CODE_ENTRYPOINT'] = 'sdk-cli'
    assert said('first') == 0  # a headless run takes no one's line
    del world.env['CLAUDE_CODE_ENTRYPOINT']
    assert [said(name) for name in ('first', 'first', 'index-only', 'no-model', 'second')] == [1, 0, 0, 0, 1]
    table.write_text('# Agents, other words\n| Build | opus |\n', encoding='utf-8')
    assert said('first') == 0
    late = project('late')
    (late / 'review.md').write_text('opus', encoding='utf-8')  # written after the change
    assert said('late') == 0
    table.write_text('# Agents\n| Build | sonnet |\n', encoding='utf-8')
    assert [said('first'), said('first'), said('second')] == [1, 0, 1]
    assert said('no-model') == 0
    # Read once per change, nothing of a note kept: one table's folder holds the three projects done, all files empty.
    kept = [path for path in (world.claude / 'sinter' / 'model-table').rglob('*') if path.is_file()]
    assert {'no-model.done', 'first.done', 'second.done', 'since'} == {path.name for path in kept}
    assert all(path.stat().st_size == 0 for path in kept)
    # Fault: starts at the same moment each tell, or undo what another start wrote down.
    table.write_text('# Agents\n| Build | haiku |\n', encoding='utf-8')
    with ThreadPoolExecutor(6) as pool:
        assert sum(pool.map(said, ['first', 'second'] * 3)) == 2
    assert [said('first'), said('second')] == [0, 0]
