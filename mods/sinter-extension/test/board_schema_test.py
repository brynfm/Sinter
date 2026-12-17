"""A store schema bump in the sessions skill without a board reader update fails here."""
from contextlib import closing
from pathlib import Path
import re
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "workspace"))
from board_viewer import live

SKILL = HERE.parents[2] / "skills/sessions/skill"
STORE = SKILL / "sessions_store.py"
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
CREATE TABLE messages(id INTEGER PRIMARY KEY, body TEXT, collected_at TEXT);
INSERT INTO notes(owner, origin, title, text) VALUES (1, 'notice', 'Heads up', 'Body');
INSERT INTO messages(body, collected_at) VALUES ('PRIVATE body', NULL), ('PRIVATE read', '2026-01-01');
"""


def _from_skill(module):
    return Path(getattr(module, "__file__", None) or HERE).resolve().is_relative_to(SKILL)


class StoreContract(unittest.TestCase):
    def test_schemas_pin_store_version(self):
        current = int(re.findall(r"^SCHEMA_VERSION = (\d+)", STORE.read_text(encoding="utf-8"), re.M)[0])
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
            self.assertEqual(data["messagesUnread"], 1)  # schema 23: a count only, never a body
            self.assertNotIn("PRIVATE", repr(data))
            for table in ("messages", "notes"):
                with closing(sqlite3.connect(path)) as conn:
                    conn.execute(f"ALTER TABLE {table} RENAME TO hidden")
                    conn.commit()
                with self.assertRaises(live.snapshot.Unavailable):
                    live.read(root, expected=live.binding(root))
                with closing(sqlite3.connect(path)) as conn:
                    conn.execute(f"ALTER TABLE hidden RENAME TO {table}")
                    conn.commit()

    def test_queue_columns_match_the_store_its_own_create_makes(self):
        # The store's own create, on a file in this test's temp folder only: never a real store.
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder).resolve()
            root = base / "Game #2"
            path = root.joinpath(".claude", "session-roles", "sessions.db")
            self.assertTrue(path.is_relative_to(base) and not path.exists())
            sys.path.append(str(SKILL))  # last: never shadows the workspace modules
            self.addCleanup(sys.path.remove, str(SKILL))
            loaded = set(sys.modules)

            def forget():
                for name in set(sys.modules) - loaded:
                    if _from_skill(sys.modules[name]):
                        del sys.modules[name]
            self.addCleanup(forget)
            import sessions_store as store
            self.assertEqual(Path(store.__file__).resolve(), STORE)
            self.assertEqual(store.SCHEMA_VERSION, max(live.SCHEMAS))
            conn = store.connect(path)
            try:
                self.assertEqual(Path(conn.path), path)
                store.begin_write(conn)
                store.create(conn)
                conn.execute("INSERT INTO sessions (conversation_id, name, cwd, has_file) VALUES (?, ?, ?, 1)",
                             ("id-1", "Review", str(root)))
                store.commit(conn)
            finally:
                conn.close()
            self.assertEqual([p.name for p in path.parent.iterdir()], ["sessions.db"])
            pin = live.binding(root)
            data = live.read(root, expected=pin)  # every table and queue column as the store makes them
            self.assertEqual([row["title"] for row in data["sessions"]], ["Review"])
            self.assertEqual(data["messagesUnread"], 0)
            for table, columns in live._QUEUE.items():
                drifted = "x" + columns  # first column renamed: the check must see it
                with self.subTest(table=table), patch.dict(live._QUEUE, {table: drifted}):
                    with self.assertRaises(live.snapshot.Unavailable):
                        live.read(root, expected=pin)
        # The store modules leave with the test: later tests never see them. Standard-library
        # modules the store pulled in stay, so later imports never make second copies.
        others = {name for name in set(sys.modules) - loaded if not _from_skill(sys.modules[name])}
        self.doCleanups()
        self.assertEqual([name for name, module in list(sys.modules.items()) if _from_skill(module)], [])
        self.assertLessEqual(others, set(sys.modules))
        self.assertNotIn(str(SKILL), sys.path)
