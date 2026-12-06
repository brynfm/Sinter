"""Rehearsal kit tests: `rehearsal/` first on sys.path, so `import guard` loads the kit's own flat modules."""
import sys
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent
if sys.path[:1] != [str(KIT)]:
    sys.path.insert(0, str(KIT))
