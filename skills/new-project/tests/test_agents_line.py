"""j508 D8/T14: the new-project shared guide carries sessions_role.AGENTS_LINE verbatim. The constant is read from the
module's source text (ast literal), not imported: this suite has no sessions confinement fixtures."""
import ast
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
GUIDE = REPO / 'skills' / 'new-project' / 'skill' / 'shared-guide.md'
ROLE_MODULE = REPO / 'skills' / 'sessions' / 'skill' / 'sessions_role.py'


def agents_line():
    tree = ast.parse(ROLE_MODULE.read_text(encoding='utf-8'))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == 'AGENTS_LINE'
                                                for target in node.targets):
            return ast.literal_eval(node.value)
    raise AssertionError('AGENTS_LINE not found in sessions_role.py')


def test_shared_guide_holds_agents_line():
    line = agents_line()
    assert line.startswith('Before acting for a project role run ') and 'role show <role>' in line
    shared = re.findall(r'^```markdown\n(.*?)^```$', GUIDE.read_text(encoding='utf-8'), re.M | re.S)[0]
    assert line in shared.splitlines()  # a whole line of the AGENTS.md block, nothing appended
