"""Guard G9 (mods/guard/hooks/dbwrite.ts) names the sessions database by its own copy of the file name: a rename on
one side alone would blind the tripwire. Reads the TS file by path; imports nothing from the mod."""
import re
from pathlib import Path

import sessions_store

DBWRITE = Path(__file__).resolve().parents[3] / 'mods' / 'guard' / 'hooks' / 'dbwrite.ts'


def test_guard_db_name_matches_store() -> None:
    match = re.search(r"DB_NAME = '([^']+)'", DBWRITE.read_text(encoding='utf-8'))
    assert match is not None, f'no DB_NAME constant in {DBWRITE}'
    assert match.group(1) == sessions_store.DB_NAME
