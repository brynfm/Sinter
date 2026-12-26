"""Synthetic schema-20 and schema-21 fixtures only. No installed Sinter or session code."""
from contextlib import closing, redirect_stderr
import io
import json
import os
from pathlib import Path
import shutil
import sqlite3
import stat
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "workspace"))
from board_viewer import live, snapshot
import start


SCHEMA = """
PRAGMA user_version=20;
CREATE TABLE sessions(id INTEGER PRIMARY KEY, conversation_id TEXT UNIQUE, name TEXT, cwd TEXT, has_file INTEGER);
CREATE TABLE jobs(id INTEGER PRIMARY KEY, owner INTEGER, title TEXT, text TEXT, stage TEXT, current INTEGER,
                  set_aside TEXT, closed_at TEXT, origin TEXT, cleared_at TEXT, cleared_by TEXT,
                  plan_file TEXT, plan_done INTEGER, plan_total INTEGER);
CREATE TABLE job_after(job INTEGER, after INTEGER, PRIMARY KEY(job, after));
CREATE TABLE asks(session INTEGER, id INTEGER, run TEXT, why TEXT, turn INTEGER, at_pc INTEGER,
                  later INTEGER, blocks INTEGER, detail TEXT, PRIMARY KEY(session,id));
CREATE TABLE ask_answers(session INTEGER, id INTEGER, text TEXT, PRIMARY KEY(session,id));
CREATE TABLE relayed_answers(id INTEGER PRIMARY KEY);
INSERT INTO jobs VALUES
 (3,1,'Draft review','PRIVATE job body','build',1,NULL,NULL,'queued',NULL,NULL,'PRIVATE/path',2,7),
 (4,2,'PRIVATE closed','','review',0,NULL,'done','request',NULL,NULL,NULL,NULL,NULL),
 (5,2,'PRIVATE external','','review',0,NULL,NULL,'external',NULL,NULL,NULL,NULL,NULL);
INSERT INTO job_after VALUES (3,4);
INSERT INTO asks VALUES
 (1,6,'','Which draft?',0,0,1,3,'PRIVATE choices'),
 (2,6,'PRIVATE command','PRIVATE reason',0,0,0,NULL,''),
 (2,7,'','PRIVATE answered',0,0,0,NULL,'');
INSERT INTO ask_answers VALUES (2,7,'PRIVATE answer');
"""

QUEUE = """
PRAGMA user_version=21;
CREATE TABLE notes(id INTEGER PRIMARY KEY, owner INTEGER, job INTEGER, origin TEXT, origin_from INTEGER,
                   origin_name TEXT, title TEXT, text TEXT, reason TEXT, created_at TEXT,
                   read_at TEXT, read_by INTEGER, promoted INTEGER);
CREATE TABLE job_links(job INTEGER, other INTEGER, kind TEXT, at TEXT, by INTEGER);
CREATE TABLE refused(id INTEGER PRIMARY KEY, target INTEGER, sender INTEGER, sender_name TEXT,
                     title TEXT, text TEXT, at TEXT, resent INTEGER, resent_kind TEXT);
INSERT INTO notes(owner,job,origin,title,text,read_at) VALUES
 (1,NULL,'handover','PRIVATE subject','PRIVATE body',NULL),
 (1,3,'queued','PRIVATE title','PRIVATE details',NULL),
 (2,NULL,'notice','PRIVATE read','PRIVATE read body','2026-01-01'),
 (2,NULL,'notice','PRIVATE notice','PRIVATE notice body',NULL);
INSERT INTO refused(target,title,text) VALUES (1,'PRIVATE refusal','PRIVATE reason');
INSERT INTO job_links VALUES (3,4,'possible_repeat','2026-01-01',1);
"""


class Live(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base / "Team #1 & 2"
        self.db = self.root / ".claude/session-roles/sessions.db"
        self.db.parent.mkdir(parents=True)
        with closing(sqlite3.connect(self.db)) as db:
            db.executescript(SCHEMA)
            db.executemany("INSERT INTO sessions VALUES (?,?,?,?,1)", [
                (1, "PRIVATE-id-1", "Review", str(self.root)),
                (2, "PRIVATE-id-2", "Design", str(self.root))])
            db.commit()
        self.pin = live.binding(self.root)

    def change(self, sql):
        with closing(sqlite3.connect(self.db)) as db:
            db.executescript(sql)

    def read(self, links="all"):
        return live.read(self.root, links=links, expected=self.pin)

    def refused(self):
        with self.assertRaises(snapshot.Unavailable) as result:
            self.read()
        self.assertNotIn(str(self.base), str(result.exception))
        return result.exception

    def undo(self, sql):
        # A restore reads again, so the next refusal is its own and not a leftover.
        self.change(sql)
        return self.read()

    def place(self, key, folder, present):
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("UPDATE sessions SET cwd=?, has_file=? WHERE id=?", (str(folder), present, key))
            db.commit()

    def test_brief_reads_only_visible_jobs_and_counts_without_titles_or_requests(self):
        token = start.identity(self.root)
        with patch.object(start, "linked_pin", return_value=self.pin), \
             patch.object(start.tools, "discover", side_effect=AssertionError), \
             patch.object(start.snapshot, "reader", side_effect=AssertionError):
            for upgrade in ("", QUEUE):
                if upgrade:
                    self.change(upgrade)
                before = self.db.read_bytes()
                with patch.object(live, "read", wraps=live.read) as read:
                    view = start.brief(self.root, token, ["j4", "j3", "j5"])
                    self.assertIs(read.call_args.kwargs["titles"], False)
                self.assertEqual(view["source"], "local-database")
                import hashlib
                expected = hashlib.sha256(str(self.root).lower().encode("utf-8")).hexdigest()[:16]
                self.assertEqual(view["folder_check"], expected)
                self.assertTrue(view["read_only"])
                self.assertIn("T", view["read_at"])
                self.assertEqual((view["visible_open_jobs"], view["unanswered_requests"]), (1, 2))
                self.assertEqual(view["without_visible_job_link"], 1)
                self.assertEqual(view["not_listed"], ["j4", "j5"])
                self.assertEqual(view["jobs"], [{"job": "j3", "recorded_owner": "Review",
                                                 "state": "Current", "linked_requests": 1}])
                self.assertEqual(view["other_open_jobs"], 0)
                output = json.dumps(view)
                for hidden in ("PRIVATE", "Draft review", "Which draft", "Question", "Plan ", "Home", self.pin,
                               str(self.root), token, "command", "approval"):
                    self.assertNotIn(hidden, output)
                self.assertEqual(self.db.read_bytes(), before)

    def test_brief_rechecks_each_read_and_never_guesses_when_a_job_disappears(self):
        token = start.identity(self.root)
        with patch.object(start, "linked_pin", return_value=self.pin):
            first = start.brief(self.root, token, [])
            self.assertEqual(first["jobs"][0]["linked_requests"], 1)
            self.change("UPDATE asks SET blocks=3 WHERE session=2 AND id=6; UPDATE jobs SET closed_at=NULL WHERE id=4")
            second = start.brief(self.root, token, [])
            self.assertEqual(second["jobs"][0], {"job": "j3", "recorded_owner": "Review",
                                                "state": "Held", "linked_requests": 2})
            self.assertEqual(second["without_visible_job_link"], 0)
            self.assertEqual(second["jobs"][1]["job"], "j4")
            self.change("UPDATE jobs SET closed_at='now' WHERE id=3")
            third = start.brief(self.root, token, ["j3"])
            self.assertEqual(third["not_listed"], ["j3"])
            self.assertFalse(third["jobs"])
            self.assertEqual(third["other_open_jobs"], 1)
            self.assertEqual(third["without_visible_job_link"], 2)
            self.assertNotIn("closed", json.dumps(third).lower())

    def test_brief_limits_output_and_prioritizes_current_then_requests(self):
        token = start.identity(self.root)
        self.change("".join(
            f"INSERT INTO jobs VALUES ({i},2,'PRIVATE name','sensitive','review',0,NULL,NULL,"
            "'log',NULL,NULL,NULL,NULL,NULL);" for i in range(6, 180)) +
            "UPDATE asks SET blocks=177 WHERE session=2 AND id=6;"
            "UPDATE sessions SET name='PRIVATE name' WHERE id=2;")
        with patch.object(start, "linked_pin", return_value=self.pin):
            row = start.brief(self.root, token, [])
            self.assertEqual(row["visible_open_jobs"], 175)
            self.assertEqual(row["other_open_jobs"], 169)
            self.assertEqual([j["job"] for j in row["jobs"]][:2], ["j3", "j177"])
            self.assertEqual(row["jobs"][1]["recorded_owner"], "Unknown")
            refs = ["j" + str(i) for i in range(30, 22, -1)]
            picked = start.brief(self.root, token, refs)
            self.assertEqual([j["job"] for j in picked["jobs"]], refs)
            for item in (row, picked):
                self.assertLess(len(json.dumps(item)), 1536)
                self.assertNotIn("PRIVATE", json.dumps(item))

    def test_brief_denies_invalid_requests_mismatched_folder_and_changed_link(self):
        token = start.identity(self.root)
        with patch.object(live, "read", side_effect=AssertionError), \
             patch.object(start, "linked_pin", return_value=self.pin):
            for bad in (["j1", "j1"], ["J3"], ["3"], ["j0"], ["j01"], ["j" + "1" * 20], ["j1\n"],
                        ["j\u0661"], ["../folder"], ["j" + str(i) for i in range(1, 10)]):
                with self.assertRaises(ValueError):
                    start.brief(self.root, token, bad)
            with self.assertRaises(ValueError):
                start.brief(self.root, "b" * 64, [])
        for sequence in ([None], [""], [self.pin, ""], [self.pin, self.pin, "c" * 64]):
            with patch.object(start, "linked_pin", side_effect=sequence), \
                 self.assertRaises(snapshot.Unavailable):
                start.brief(self.root, token, [])

    def test_brief_command_rechecks_the_folder_and_outputs_only_its_result(self):
        import io
        from contextlib import redirect_stdout
        token = start.identity(self.root)
        out = io.StringIO()
        args = ["brief", "j3", "--bound", token]
        with patch.object(Path, "cwd", return_value=self.root), \
             patch.object(start, "linked_pin", return_value=self.pin), redirect_stdout(out):
            self.assertEqual(start.main(args), 0)
        self.assertEqual(json.loads(out.getvalue())["jobs"][0]["job"], "j3")
        out = io.StringIO()
        with patch.object(Path, "cwd", return_value=self.root), \
             patch.object(start, "linked_pin", return_value=self.pin), \
             patch.object(start, "match", side_effect=[None, None, ValueError]), \
             self.assertRaises(ValueError), redirect_stdout(out):
            start.main(args)
        self.assertEqual(out.getvalue(), "")

    def test_upgrade_keeps_owner_keys_and_exposes_only_unread_counts(self):
        old = self.read()
        self.change(QUEUE)
        before = self.db.read_bytes(), self.db.stat().st_mtime_ns
        current = self.read()
        self.assertEqual(before, (self.db.read_bytes(), self.db.stat().st_mtime_ns))
        self.assertEqual(list(self.db.parent.iterdir()), [self.db])
        self.assertEqual([row["detail"] for row in current["sessions"]], ["2 unread notes", "1 unread note"])
        self.assertNotIn("PRIVATE", json.dumps(current))
        for row in current["sessions"]:
            row["detail"] = ""
        self.assertEqual(dict(current, at=old["at"]), old)

        self.change("""UPDATE sessions SET name='Review' WHERE id=2;
                       UPDATE notes SET read_at='2026-01-02' WHERE owner=1;
                       INSERT INTO sessions VALUES (3,'PRIVATE-id-3',NULL,'',0);
                       INSERT INTO notes(owner,origin) VALUES (3,'queued');""")
        fresh = self.read(False)
        self.assertEqual([row["detail"] for row in fresh["sessions"]], ["", "1 unread note"])
        self.assertEqual(fresh["open"], 2)

    def test_queue_version_and_shape_must_agree(self):
        for version in (21, 22, 23, 24, 25, 26):
            self.change(f"PRAGMA user_version={version}")
            self.refused()
            self.undo("PRAGMA user_version=20")
        self.change(QUEUE + "PRAGMA user_version=20;")
        self.refused()
        self.undo("PRAGMA user_version=21")
        self.change("ALTER TABLE notes RENAME COLUMN read_at TO unseen")
        self.refused()
        self.undo("ALTER TABLE notes RENAME COLUMN unseen TO read_at")
        self.change("DROP TABLE job_links")
        self.refused()
        self.undo("CREATE TABLE job_links(job INTEGER, other INTEGER, kind TEXT, at TEXT, by INTEGER)")
        self.change("ALTER TABLE refused RENAME TO hidden; CREATE VIEW refused AS SELECT * FROM hidden")
        self.refused()
        self.undo("DROP VIEW refused; ALTER TABLE hidden RENAME TO refused")

    def test_queue_rejects_invalid_owners_and_retains_binding(self):
        self.change(QUEUE)
        self.assertEqual(self.read()["open"], 2)
        with self.assertRaises(snapshot.Unavailable):
            live.read(self.root, expected="0" * 64)
        for value in ("NULL", "77", "'invalid'"):
            self.change(f"UPDATE notes SET owner={value} WHERE id=1")
            self.refused()

    def test_only_live_rows_and_no_disk_changes(self):
        saved = self.db.parent / "dashboard/board-data.js"
        saved.parent.mkdir()
        stale = dict(project=str(self.root), projectName="PRIVATE saved", generatedAt="2020-03-01T10:00:00Z",
                     sessions=[dict(id="old", name="PRIVATE old", asks=[dict(id=23, run="", why="PRIVATE ask")])],
                     askSummary={"open": 1})
        saved.write_text("window.__BOARD__=" + json.dumps({"board": stale}) + ";", encoding="ascii")
        self.assertEqual(snapshot.reader(self.root)()["needs"][0]["ref"], "a23")

        def disk():
            return [(p, p.stat().st_mtime_ns, p.read_bytes() if p.is_file() else None)
                    for p in sorted(self.root.rglob("*"))]
        before = disk()
        with patch.object(snapshot, "reader", side_effect=AssertionError):
            result = self.read()
            plain = self.read(False)
        self.assertEqual(before, disk())
        self.assertNotIn("PRIVATE", json.dumps(result))
        self.assertNotIn(str(self.root), str(result))
        self.assertNotIn("jobOwners", plain)
        self.assertEqual([s["title"] for s in result["sessions"]], ["Review", "Design"])
        self.assertTrue(all(s["state"] == "Unknown" for s in result["sessions"]))
        job, = result["jobs"]
        self.assertEqual((job["ref"], job["state"], job["detail"]), ("j3", "Current", "Build · Plan 2/7"))
        self.assertEqual(result["jobOwners"], {"j3": result["sessions"][0]["key"]})
        self.assertEqual(result["open"], 2)
        question, command = result["needs"]
        self.assertEqual(question["state"], "Later")
        self.assertEqual(command["title"], "Command request")
        self.assertEqual(result["requestJobs"], {question["key"]: "j3"})

    def test_untrusted_text_never_becomes_a_label(self):
        self.change("""UPDATE sessions SET name='PRIVATE_ACCOUNT_TOKEN' WHERE id=1;
                       UPDATE sessions SET name='PRIVATE-id-1' WHERE id=2;
                       UPDATE jobs SET title='PRIVATE run command', plan_done=80;
                       UPDATE asks SET why='PRIVATE response', at_pc=1;""")
        result = self.read()
        self.assertNotIn("PRIVATE", str(result))
        self.assertEqual(result["jobs"][0]["detail"], "Build")
        self.assertEqual(result["needs"][0]["state"], "At PC")

    def test_terminal_menu_does_not_switch_its_displayed_source_while_waiting(self):
        token = start.identity(self.root)
        for initial, replacement in ((self.pin, None), (None, self.pin), (self.pin, "e" * 64)):
            current = [initial]
            def choose(prompt):
                if current[0] == initial:
                    current[0] = replacement
                    return "j"
                return "q"
            with patch.object(start, "linked_pin", side_effect=lambda *_: current[0]), \
                 patch.object(start, "interactive", return_value=True), \
                 patch.object(start, "capabilities", return_value=(dict.fromkeys(start.LABELS, False), [])), \
                 patch("builtins.input", side_effect=choose), patch("builtins.print"), \
                 patch.object(start.cli, "main") as opened:
                self.assertEqual(start.menu(self.root, token), 0)
                opened.assert_not_called()

    def test_installer_checks_existing_identity_before_opening_an_image(self):
        with patch.object(Path, "cwd", return_value=self.root), patch.object(live, "_image") as reading:
            with self.assertRaises(ValueError):
                start.main(["database-binding", "--expected", "0" * 64])
            reading.assert_not_called()

    @unittest.skipUnless(os.name == "nt", "Windows installer link")
    def test_local_view_needs_an_independent_link_and_never_mixes_rows(self):
        token = start.identity(self.root)
        home = self.base / "Home"
        path = home / "AppData/Local/sinter/workspace/links" / (token + ".sha256")
        with patch.object(start.tools, "_folders", return_value=(home, home, home)), \
             patch.object(start.tools, "discover", return_value={}):
            with patch.object(live, "read", side_effect=AssertionError):
                empty = start.status(self.root, token)
                self.assertFalse(empty["linked"])
                self.assertIsNone(empty["local"])
            path.parent.mkdir(parents=True)
            path.write_text(self.pin, encoding="ascii")
            data = start.status(self.root, token)
            self.assertTrue(data["linked"])
            self.assertIsNone(data["board"])
            self.assertEqual(data["local"]["jobs"][0]["title"], "Draft review")
            self.assertNotIn("PRIVATE", json.dumps(data))
            self.assertNotIn(self.pin, json.dumps(data))
            self.change("UPDATE jobs SET title='C:/sensitive/folder';")
            result = start.status(self.root, token)
            self.assertNotIn("sensitive", json.dumps(result))
            self.assertEqual(result["local"]["jobs"][0]["title"], "Open job")
            self.change("UPDATE jobs SET closed_at='now' WHERE id=3")
            self.assertEqual(start.status(self.root, token)["local"]["jobs"], [])
            path.write_text("f" * 64, encoding="ascii")
            self.assertIsNone(start.status(self.root, token)["local"])
            path.write_text(self.pin + "\nextra", encoding="ascii")
            self.assertIsNone(start.status(self.root, token)["local"])
            with self.assertRaises(snapshot.Unavailable):
                start.live_reader(self.root, token, "all")()
            self.assertEqual(path.read_text(encoding="ascii"), self.pin + "\nextra")

    def test_incomplete_external_clearance_and_unknown_origin(self):
        for version in (20, 21):
            if version == 21:
                self.change(QUEUE)
            for value in ("origin='unknown'", "origin='external',cleared_at=''",
                          "origin='external',cleared_at='0000-01-01T00:00:00Z',cleared_by='coordinator'",
                          "origin='external',cleared_at='2026-01-01T00:00:00Z',cleared_by=NULL"):
                with self.subTest(version=version, value=value):
                    self.change(f"UPDATE jobs SET {value} WHERE id=5")
                    result = live.read(self.root, expected=self.pin, titles=True)
                    self.assertEqual([job["ref"] for job in result["jobs"]], ["j3"])

    def test_hidden_prerequisite_holds_without_identifying_it_or_spending_an_ask(self):
        self.change("""INSERT INTO job_after VALUES (3,5);
                       UPDATE asks SET blocks=5 WHERE session=1;
                       UPDATE jobs SET cleared_at='2026-02-01T00:00:00Z' WHERE id=5;""")
        for version in (20, 21):
            if version == 21:
                self.change(QUEUE)
            for by in (None, "coordinator", None):
                self.change("UPDATE jobs SET cleared_by=" + ("'coordinator'" if by else "NULL") + " WHERE id=5")
                before = self.db.read_bytes(), self.db.stat().st_mtime_ns
                for links in (False, True, "all"):
                    data = live.read(self.root, expected=self.pin, links=links, titles=True)
                    self.assertEqual(data["open"], 2)
                    self.assertEqual(data["jobs"][0]["state"], "Held")
                    self.assertEqual(len(data["jobs"]), 2 if by else 1)
                    if by:
                        self.assertIn("Blocks j5.", data["needs"][0]["detail"])
                    else:
                        self.assertNotIn("j5", json.dumps(data))
                        self.assertNotIn("PRIVATE", json.dumps(data))
                self.assertEqual(before, (self.db.read_bytes(), self.db.stat().st_mtime_ns))

    def test_uncleared_and_placeholder_owner(self):
        self.change("""INSERT INTO sessions VALUES (3,'PRIVATE-id-3',NULL,'',0);
                       UPDATE jobs SET owner=3, cleared_at='2026-01-01T00:00:00Z',
                           cleared_by='coordinator', set_aside='PRIVATE reason' WHERE id=5""")
        result = self.read()
        self.assertEqual(len(result["sessions"]), 2)
        self.assertEqual(result["jobs"][1]["state"], "Set aside")
        self.assertNotIn("j5", result["jobOwners"])
        self.assertNotIn("PRIVATE", str(result))

    def test_fresh_answers_reopen_and_hold(self):
        self.assertEqual(self.read()["open"], 2)
        self.change("INSERT INTO ask_answers VALUES (1,6,'PRIVATE'); UPDATE jobs SET closed_at=NULL WHERE id=4;")
        result = self.read()
        self.assertEqual(result["open"], 1)
        self.assertEqual(result["needs"][0]["source"], "Design")
        self.assertEqual([job["state"] for job in result["jobs"]], ["Held", "Review"])
        self.change("UPDATE jobs SET closed_at='done' WHERE id=3; DELETE FROM ask_answers WHERE id=6;"
                    "UPDATE asks SET turn=2,later=0 WHERE session=1;")
        result = self.read()
        self.assertEqual(result["needs"][0]["state"], "At PC")
        self.assertEqual(result["requestJobs"], {})
        self.assertEqual([job["ref"] for job in result["jobs"]], ["j4"])

    def test_no_unbound_first_read_or_replaced_file(self):
        with self.assertRaises(snapshot.Unavailable):
            live.read(self.root)
        copy = self.db.with_suffix(".copy")
        shutil.copyfile(self.db, copy)
        self.db.rename(self.db.with_suffix(".old"))
        copy.rename(self.db)
        self.refused()

    def test_root_replaced_even_when_same_db_moves_back(self):
        old = self.base / "old"
        self.root.rename(old)
        self.root.mkdir()
        (old / ".claude").rename(self.root / ".claude")
        self.refused()

    def test_other_project_and_missing_root_evidence(self):
        other = self.base / "other"
        shutil.copytree(self.root, other)
        with self.assertRaises(snapshot.Unavailable):
            live.read(other, expected=self.pin)
        with self.assertRaises(snapshot.Unavailable):
            live.read(other, expected=live.binding(other))
        self.change("UPDATE sessions SET cwd=''")
        self.refused()

    def test_invalid_image_and_wal_header(self):
        image = self.db.read_bytes()
        for bad in (bytes(len(image)), image[:18] + b"\x02\x02" + image[20:]):
            self.db.write_bytes(bad)
            self.refused()
            self.assertEqual(self.db.read_bytes(), bad)
            self.assertEqual(list(self.db.parent.iterdir()), [self.db])

    def test_malformed_links_and_unknown_schema(self):
        self.change("PRAGMA user_version=19")
        self.refused()
        self.undo("PRAGMA user_version=20")
        self.change("UPDATE jobs SET owner=77 WHERE id=3")
        self.refused()
        self.undo("UPDATE jobs SET owner=1 WHERE id=3")
        self.change("ALTER TABLE asks RENAME TO kept; CREATE VIEW asks AS SELECT * FROM jobs")
        self.refused()
        self.undo("DROP VIEW asks; ALTER TABLE kept RENAME TO asks")

    def test_reject_sidecars_and_missing_file(self):
        for suffix in ("-journal", "-wal", "-shm"):
            sidecar = self.db.with_name(self.db.name + suffix)
            sidecar.touch()
            self.refused()
            sidecar.unlink()
        self.db.unlink()
        self.refused()
        self.assertFalse(self.db.exists())

    def test_link_metadata_even_without_windows_link_privilege(self):
        original = Path.lstat
        for path, field, value in [
            (self.db, "st_nlink", 2),
            (self.db, "st_mode", stat.S_IFLNK),
            (self.db, "st_file_attributes", stat.FILE_ATTRIBUTE_REPARSE_POINT),
            (self.db.parent, "st_file_attributes", stat.FILE_ATTRIBUTE_REPARSE_POINT),
        ]:
            def altered(p):
                meta = original(p)
                if p != path:
                    return meta
                fake = SimpleNamespace()
                for key in ("st_mode", "st_nlink", "st_size", "st_mtime_ns", "st_ctime_ns",
                            "st_ino", "st_dev", "st_file_attributes", "st_birthtime_ns"):
                    if hasattr(meta, key):
                        setattr(fake, key, getattr(meta, key))
                setattr(fake, field, value)
                return fake
            with self.subTest(path=path, field=field), patch.object(Path, "lstat", altered):
                self.refused()

    @unittest.skipUnless(os.name == "posix", "Real link fixture requires POSIX")
    def test_links_even_to_original_file(self):
        second = self.base / "second"
        os.link(self.db, second)
        self.refused()
        second.unlink()
        moved = self.base / "moved"
        self.db.rename(moved)
        self.db.symlink_to(moved)
        self.refused()

    def test_bounds_and_changes_during_projection(self):
        with patch.object(live, "_MAX_BYTES", 1024):
            self.refused()
        with patch.object(live, "_SECONDS", 0):
            self.refused()
        with patch.object(live, "_LIMIT", 1):
            self.refused()
        project = live.projection.project

        def mutate(*args, **kwargs):
            self.change("UPDATE jobs SET plan_done=6 WHERE id=3")
            return project(*args, **kwargs)
        with patch.object(live.projection, "project", mutate):
            self.refused()
        self.assertIn("Plan 6/7", self.read()["jobs"][0]["detail"])

    def test_ended_rows_past_the_row_bound_never_block_a_read(self):
        # Ended rows stay in the store until a merge: one more than the bound, plus one present session.
        self.change("DELETE FROM asks WHERE session=2; UPDATE sessions SET has_file=0 WHERE id=2")
        with closing(sqlite3.connect(self.db)) as db:
            db.executemany("INSERT INTO sessions VALUES (?,?,?,?,0)",
                           [(key, f"PRIVATE-ended-{key}", "Build", str(self.root))
                            for key in range(3, 3 + live._LIMIT)])
            db.commit()
        result = self.read()
        self.assertEqual([row["title"] for row in result["sessions"]], ["Review"])
        self.assertEqual(result["open"], 1)

    def test_needed_rows_from_a_moved_project_read_in_any_folder(self):
        # A moved project keeps its old rows with the old folder. Rows the board needs read
        # wherever they ran; one recorded row in this folder is enough.
        previous = self.base / "previous name"
        self.change("DELETE FROM asks WHERE session=2; UPDATE jobs SET closed_at=NULL WHERE id=4;"
                    f"INSERT INTO sessions VALUES (3,'PRIVATE-id-3','Build','{previous}',1)")
        self.place(2, previous, present=0)
        result = self.read()
        self.assertEqual([row["title"] for row in result["sessions"]], ["Review"])
        self.assertEqual([job["ref"] for job in result["jobs"]], ["j3", "j4"])
        self.place(2, previous, present=1)
        result = self.read()
        # The recorded row nothing needs (3) stays out; the job owner is listed and labels its job.
        self.assertEqual([row["title"] for row in result["sessions"]], ["Review", "Design"])
        design = next(row["key"] for row in result["sessions"] if row["title"] == "Design")
        self.assertEqual(result["jobOwners"]["j4"], design)
        self.change("INSERT INTO asks VALUES (2,6,'','PRIVATE reason',0,0,0,NULL,'');"
                    "UPDATE jobs SET closed_at='done' WHERE id IN (4,5)")
        result = self.read()
        self.assertEqual([row["title"] for row in result["sessions"]], ["Review", "Design"])
        self.assertEqual([need["source"] for need in result["needs"]], ["Review", "Design"])
        # A cwd no path check accepts reads as another folder, never a refusal.
        self.place(2, str(self.root) + "\\..\\x" if os.name == "nt" else str(self.root) + "/../x", present=1)
        self.place(3, "bad\x07", present=1)
        self.assertEqual([row["title"] for row in self.read()["sessions"]], ["Review", "Design"])

    def test_recorded_rows_fill_the_room_newest_first(self):
        self.change("DELETE FROM asks; UPDATE jobs SET closed_at='done';"
                    f"INSERT INTO sessions VALUES (3,'PRIVATE-id-3','Build','{self.root}',1);"
                    f"INSERT INTO sessions VALUES (4,'PRIVATE-id-4','Docs','',1);"
                    f"INSERT INTO sessions VALUES (5,'PRIVATE-id-5','Tests','{self.base / 'old'}',1)")
        with patch.object(live, "_LIMIT", 3):
            # Row 5 is in another folder and needed by nothing: skipped, never counted.
            result = self.read()
        self.assertEqual([row["title"] for row in result["sessions"]], ["Design", "Build", "Docs"])
        self.change("UPDATE jobs SET closed_at=NULL WHERE id=3")
        with patch.object(live, "_LIMIT", 3):
            # Needed rows always stay; recorded rows take the room left.
            self.assertEqual([row["title"] for row in self.read()["sessions"]], ["Review", "Build", "Docs"])
        self.change("UPDATE jobs SET closed_at=NULL WHERE id IN (4,5);"
                    "INSERT INTO jobs(id,owner,stage,current,origin) VALUES (6,4,'build',0,'queued')")
        with patch.object(live, "_LIMIT", 3):
            self.read()
        with patch.object(live, "_LIMIT", 2):
            self.assertEqual(self.refused().reason, "row-bound")

    def test_malformed_has_file_refuses_even_beyond_the_cut(self):
        self.change("DELETE FROM asks; UPDATE jobs SET closed_at='done';"
                    f"INSERT INTO sessions VALUES (3,'PRIVATE-id-3','Build','{self.root}',1);"
                    f"INSERT INTO sessions VALUES (4,'PRIVATE-id-4','Docs','{self.root}',1)")
        # INTEGER affinity stores '1' and 1.0 as 1, so only these stay malformed.
        for value in ("2", "'yes'", "NULL", "1.5"):
            self.change(f"UPDATE sessions SET has_file={value}, cwd='{self.base / 'old'}' WHERE id=1")
            with patch.object(live, "_LIMIT", 2):
                self.assertIsNone(self.refused().reason, value)
        self.change("UPDATE sessions SET has_file=0 WHERE id=1")
        with patch.object(live, "_LIMIT", 2):
            self.assertEqual([row["title"] for row in self.read()["sessions"]], ["Build", "Docs"])

    def test_refusals_from_the_row_and_folder_checks_carry_a_fixed_reason(self):
        token = start.identity(self.root)
        self.place(1, self.base / "elsewhere", present=1)
        self.place(2, self.base / "elsewhere", present=1)
        error = self.refused()
        self.assertEqual(error.reason, "no-session-here")
        self.assertIn("Reason: no-session-here.", str(error))
        with patch.object(start, "linked_pin", return_value=self.pin), redirect_stderr(io.StringIO()) as shown:
            self.assertEqual(start.board_view(self.root, token, "jobs", "live", self.pin), 2)
        self.assertIn("Reason: no-session-here.", shown.getvalue())
        self.assertNotIn(str(self.base), shown.getvalue())
        self.assertEqual(start.refusal(error), start.REFUSAL + " Reason: no-session-here.")
        self.assertNotIn("other-folder", live._REASONS)
        self.place(1, self.root, present=1)
        self.read()
        with patch.object(live, "_LIMIT", 1):
            self.assertEqual(self.refused().reason, "row-bound")
        with self.assertRaises(snapshot.Unavailable) as other:
            live.read(self.root, expected="0" * 64)
        self.assertIsNone(other.exception.reason)
        self.assertEqual(start.refusal(other.exception), start.REFUSAL)
        self.assertEqual(start.refusal(ValueError("Unavailable")), start.REFUSAL)
        self.change("UPDATE sessions SET cwd=''")
        self.assertEqual(self.refused().reason, "no-session-here")

    def test_time_budget_counts_queries_and_not_a_slow_disk(self):
        clock = [1000.0]

        def slow(step):
            def wrapped(*args):
                clock[0] += 5 * live._SECONDS  # a slow disk or a scan on open
                return step(*args)
            return wrapped
        with patch.object(live, "monotonic", lambda: clock[0]), \
             patch.object(live, "_inspect", slow(live._inspect)), patch.object(live, "_image", slow(live._image)):
            self.assertEqual(self.read()["open"], 2)

    def test_time_budget_cuts_the_recorded_row_walk(self):
        # Thousands of recorded rows elsewhere, none kept: the walk visits them all unless cut.
        old = str(self.base / "old")
        with closing(sqlite3.connect(self.db)) as db:
            db.executemany("INSERT INTO sessions VALUES (?,?,'Build',?,1)",
                           [(key, f"PRIVATE-old-{key}", old) for key in range(3, 3003)])
            db.commit()
        clock, compared = [1000.0], [0]
        here = live._here

        def slow_here(cwd, root):
            compared[0] += 1
            clock[0] += live._SECONDS / 50  # each comparison takes a fiftieth of the budget
            return here(cwd, root)
        with patch.object(live, "monotonic", lambda: clock[0]), patch.object(live, "_here", slow_here):
            self.assertIsNone(self.refused().reason)
        # The progress handler stops the cursor soon after the deadline, not the final check.
        self.assertLess(compared[0], 500)
        self.read()

    @unittest.skipUnless(os.name == "nt", "Windows installer link")
    def test_status_tells_a_missing_link_from_a_broken_one(self):
        token = start.identity(self.root)
        home = self.base / "Home"
        path = home / "AppData/Local/sinter/workspace/links" / (token + ".sha256")
        with patch.object(start.tools, "_folders", return_value=(home, home, home)), \
             patch.object(start.tools, "discover", return_value={}):
            data = start.status(self.root, token)
            self.assertEqual((data["linkState"], data["linked"]), ("none", False))
            path.parent.mkdir(parents=True)
            path.write_text(self.pin, encoding="ascii")
            data = start.status(self.root, token)
            self.assertEqual((data["linkState"], data["linked"]), ("ok", True))
            self.assertEqual(data["local"]["open"], 2)
            self.change("DELETE FROM jobs; DELETE FROM asks")
            data = start.status(self.root, token)
            self.assertEqual((data["linkState"], data["local"]["open"]), ("ok", 0))
            path.write_text(self.pin + "\nextra", encoding="ascii")
            data = start.status(self.root, token)
            # linked keeps its old meaning; only linkState tells a broken link from an empty list.
            self.assertEqual((data["linkState"], data["linked"], data["local"]), ("broken", True, None))

    @unittest.skipUnless(os.name == "nt", "Windows installer link")
    def test_a_link_that_fails_after_its_lstat_reads_as_broken(self):
        token = start.identity(self.root)
        home = self.base / "Home"
        path = home / "AppData/Local/sinter/workspace/links" / (token + ".sha256")
        path.parent.mkdir(parents=True)
        path.write_text(self.pin, encoding="ascii")
        resolve = Path.resolve

        def vanished(self_path, *args, **kwargs):
            if self_path == path:
                raise FileNotFoundError
            return resolve(self_path, *args, **kwargs)
        with patch.object(start.tools, "_folders", return_value=(home, home, home)), \
             patch.object(start.tools, "discover", return_value={}), patch.object(Path, "resolve", vanished):
            data = start.status(self.root, token)
        self.assertEqual((data["linkState"], data["linked"]), ("broken", True))

    @unittest.skipUnless(os.name == "nt", "Windows installer link")
    def test_status_local_reason_is_only_a_code_from_the_closed_set(self):
        token = start.identity(self.root)
        home = self.base / "Home"
        path = home / "AppData/Local/sinter/workspace/links" / (token + ".sha256")
        with patch.object(start.tools, "_folders", return_value=(home, home, home)), \
             patch.object(start.tools, "discover", return_value={}):
            self.assertIsNone(start.status(self.root, token)["localReason"])  # no link
            path.parent.mkdir(parents=True)
            path.write_text(self.pin, encoding="ascii")
            self.assertIsNone(start.status(self.root, token)["localReason"])  # read fine
            for reason in sorted(live._REASONS):
                with patch.object(live, "read", side_effect=snapshot.Unavailable("x", reason)):
                    data = start.status(self.root, token)
                self.assertEqual((data["localReason"], data["local"], data["linkState"]), (reason, None, "ok"))
            for reason in ("x; DROP", "C:/private/path", "", None, ["row-bound"]):
                with patch.object(live, "read", side_effect=snapshot.Unavailable("row-bound", reason)):
                    self.assertIsNone(start.status(self.root, token)["localReason"])
            path.write_text(self.pin + "\nextra", encoding="ascii")
            data = start.status(self.root, token)
            self.assertEqual((data["linkState"], data["localReason"]), ("broken", None))

    def test_refusal_names_only_a_reason_from_the_closed_set(self):
        self.assertEqual(start.refusal(snapshot.Unavailable("x", "row-bound")), start.REFUSAL + " Reason: row-bound.")
        for reason in ("C:\\private\\path", "other-folder", "", None):
            self.assertEqual(start.refusal(snapshot.Unavailable("x", reason)), start.REFUSAL)


if __name__ == "__main__":
    unittest.main()
