"""A store schema bump in the sessions skill without a board reader update fails here."""
from pathlib import Path
import re
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "workspace"))
from board_viewer import live

STORE = HERE.parents[2] / "skills/sessions/skill/sessions_store.py"


class StoreContract(unittest.TestCase):
    def test_reader_accepts_the_current_store_schema(self):
        current, = re.findall(r"^SCHEMA_VERSION = (\d+)", STORE.read_text(encoding="utf-8"), re.M)
        self.assertIn(int(current), live.SCHEMAS)
