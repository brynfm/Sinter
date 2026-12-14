"""A store schema bump in the sessions skill without a board reader update fails here."""
from contextlib import closing
from pathlib import Path
import re
import sqlite3
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "workspace"))
from board_viewer import live

STORE = HERE.parents[2] / "skills/sessions/skill/sessions_store.py"
# The tables the board reads, as the store makes them from schema 21 on (synthetic: no session code loaded)
TABLES = """
CREATE TABLE sessions(id INTEGER PRIMARY KEY, conversation_id TEXT UNIQUE, name TEXT, cwd TEXT, has_file INTEGER);
CREATE TABLE jobs(id INTEGER PRIMARY KEY, owner INTEGER, title TEXT, text TEXT, stage TEXT, current INTEGER,
                  set_aside TEXT, closed_at TEXT, origin TEXT, cleared_at TEXT, cleared_by TEXT,
                  plan_file TEXT, plan_done INTEGER, plan_total INTEGER);
CREATE TABLE job_after(job INTEGER, after INTEGER, PRIMARY KEY(job, after));
CREATE TABLE asks(session INTEGER, id INTEGER, run TEXT, why TEXT, turn INTEGER, at_pc INTEGER,
                  later INTEGER, blocks INTEGER, detail TEXT, PRIMARY KEY(session,id));
CREATE TABLE ask_answers(session INTEGER, id INTEGER, text TEXT, PRIMARY KEY(session,id));
CREATE TABLE relayed_answers(id INTEGER PRIMARY KEY);
CREATE TABLE notes(id INTEGER PRIMARY KEY, owner INTEGER, job INTEGER, origin TEXT, origin_from INTEGER,
                   origin_name TEXT, title TEXT, text TEXT, reason TEXT, created_at TEXT,
                   read_at TEXT, read_by INTEGER, promoted INTEGER);
CREATE TABLE job_links(job INTEGER, other INTEGER, kind TEXT, at TEXT, by INTEGER);
CREATE TABLE refused(id INTEGER PRIMARY KEY, target INTEGER, sender INTEGER, sender_name TEXT,
                     title TEXT, text TEXT, at TEXT, resent INTEGER, resent_kind TEXT);
CREATE TABLE role_members(role TEXT, member_id TEXT, PRIMARY KEY(role, member_id));
INSERT INTO notes(owner, origin, title, text) VALUES (1, 'notice', 'Heads up', 'Body');
"""


class StoreContract(unittest.TestCase):
    def test_reader_accepts_the_current_store_schema(self):
        current, = re.findall(r"^SCHEMA_VERSION = (\d+)", STORE.read_text(encoding="utf-8"), re.M)
        self.assertIn(int(current), live.SCHEMAS)

    def test_schemas_pin_store_version(self):
        current = int(re.findall(r"^SCHEMA_VERSION = (\d+)", STORE.read_text(encoding="utf-8"), re.M)[0])
        self.assertIn(current, live.SCHEMAS)
        self.assertEqual(max(live.SCHEMAS), current)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve() / "Game #1"
            path = root.joinpath(".claude", "session-roles", "sessions" + ".db")
            path.parent.mkdir(parents=True)
            with closing(sqlite3.connect(path)) as conn:
                conn.executescript(TABLES + f"PRAGMA user_version={current};")
                conn.execute("INSERT INTO sessions VALUES (1, 'id-1', 'Review', ?, 1)", (str(root),))
                conn.commit()
            data = live.read(root, expected=live.binding(root))  # queue tables required, unread notes counted
            self.assertEqual([row["detail"] for row in data["sessions"]], ["1 unread note"])
            with closing(sqlite3.connect(path)) as conn:
                conn.execute("DROP TABLE notes")
                conn.commit()
            with self.assertRaises(live.snapshot.Unavailable):
                live.read(root, expected=live.binding(root))
