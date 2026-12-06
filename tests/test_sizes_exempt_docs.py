"""D7: docs/ is tracked in the private repo; its files are notes, not code to split: `testing.py sizes` exempts them."""
import json
import sys

import helpers
from helpers import ROOT

sys.path.insert(0, str(ROOT / 'skills' / 'testing' / 'skill'))
import testing  # noqa: E402
import testing_sizes  # noqa: E402

DOC_FILES = ['docs/tool.py', 'skills/sessions/docs/tool.py', 'mods/docs/tool.py']


def test_sizes_exempt_docs(tmp_path):
    data = json.loads((ROOT / '.claude' / 'tests.json').read_text(encoding='utf-8'))
    limits = testing_sizes.parse_limits(data)
    assert set(limits.exempt) >= {'docs/**', 'skills/*/docs/**', 'mods/docs/**'}
    assert testing_sizes.checked_paths(tmp_path, DOC_FILES + ['sinterlib/tool.py'], limits) == ['sinterlib/tool.py']
    assert testing.matches(limits.exempt, 'skills/a/docs/b/c.py')
