"""Sinter's Pi session hook (Pi sessions spec D5, D6): called by the sinter-session Pi extension, stdlib only, never
imports sessions.py; its shared rules live in outside_hook_core.py, found beside this file (Pi's install:
<Pi agent dir>/extensions/sinter-session/) or one folder above (the repo and the Claude install keep it above pi/).
`python -I` puts neither on sys.path: this file does, after the standard library.

Plan T7 part A: the import shim only. The events (`start turn heartbeat idle end path`) come with part B; until then
every call fails closed (exit 2: a `path` call blocks the write)."""
from __future__ import annotations

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
for _folder in (_HERE, os.path.dirname(_HERE)):
    if _folder not in sys.path:
        sys.path.append(_folder)  # after the standard library: a planted json.py never wins
import outside_hook_core as core  # noqa: E402,F401

NOT_BUILT = 'Sinter: the Pi session hook has no events yet (Pi plan T7 part B)'


def main(argv: list[str]) -> int:
    print(NOT_BUILT, file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
