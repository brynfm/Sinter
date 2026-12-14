"""End-to-end tests. Fixtures are isolated and no account or live board is required."""

from contextlib import redirect_stdout, redirect_stderr
from copy import deepcopy
from hashlib import sha256
from io import BytesIO, StringIO, TextIOWrapper
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "workspace"))
from board_viewer import cli, demo, keyboard, snapshot, timestamps


def saved(root, **replacements):
    board = dict(projectName="Ridge", project=str(root), generatedAt="2026-12-12T12:24:00Z",
                 sessions=[dict(id="base", name="Climb", status={"doing": "Ready."})],
                 askSummary={"open": 0})
    return {"board": board | replacements, "error": None, "usage": "PRIVATE_UNUSED_FIELD"}


def publish(root, data=None):
    file = root.joinpath(*snapshot.PARTS)
    file.parent.mkdir(parents=True, exist_ok=True)
    payload = saved(root) if data is None else data
    if isinstance(payload, dict):
        payload = ("window.__BOARD__ = " + json.dumps(payload) + ";\n").encode()
    file.write_bytes(payload)
    return file


def invoke(*args):
    out, error = StringIO(), StringIO()
    with redirect_stdout(out), redirect_stderr(error):
        try:
            code = cli.main(args)
        except SystemExit as exc:
            code = exc.code
    return code, out.getvalue(), error.getvalue()


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        context = TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(context.cleanup)
        self.container = Path(context.name).resolve()
        self.root = self.container / "North" / "Ridge"
        self.other = self.container / "South" / "Ridge"

    def test_identical_workspace_names_use_exact_root_only(self):
        publish(self.root)
        publish(self.other, saved(self.other, projectName="Elsewhere"))
        self.assertEqual(snapshot.load(self.other)["name"], "Elsewhere")
        self.assertEqual(snapshot.load(self.root)["name"], "Ridge")
        publish(self.other, saved(self.root))
        with self.assertRaises(snapshot.Unavailable):
            snapshot.load(self.other)
        for bad in (self.root / ".claude", self.root.parent, self.root / ".." / "Ridge"):
            with self.assertRaises(snapshot.Unavailable):
                snapshot.load(bad)

    def test_failed_refresh_cannot_rebind_another_workspace_at_same_path(self):
        publish(self.root)
        read = snapshot.reader(self.root)
        self.assertEqual(read()["name"], "Ridge")
        self.root.rename(self.root.parent / "OldRidge")  # fixtures only
        publish(self.root, saved(self.root, projectName="Unrelated"))
        with self.assertRaises(snapshot.Unavailable):
            read()
        self.assertEqual(snapshot.reader(self.root)()["name"], "Unrelated")

    def test_republish_in_place_and_by_replacement(self):
        file = publish(self.root)
        read = snapshot.reader(self.root)
        publish(self.root, saved(self.root, projectName="New"))
        self.assertEqual(read()["name"], "New")
        other = publish(self.other, saved(self.root, projectName="Next"))
        other.replace(file)
        self.assertEqual(read()["name"], "Next")

    def test_unsafe_envelope_or_encoding(self):
        valid = publish(self.root).read_bytes()
        invalid = (b"", b"\xff", b"/* header */" + valid, valid + b"alert('no')", valid + valid,
                   valid.replace(b"null", b"NaN"), valid.replace(b"null", b"1e400"),
                   valid.replace(b'"board":', b'"board":{}, "board":'),
                   valid.replace(b'"open":', b'"open":1, "open":'),
                   valid.replace(b"null", b"false"), valid.replace(b"null", b'"PRIVATE"'),
                   b"window.__BOARD__ = [];", b"window.__BOARD__ = null;",
                   b"window.__BOARD__ = " + b"[" * 5000 + b"]" * 5000 + b";")
        for raw in invalid:
            publish(self.root, raw)
            with self.assertRaises(snapshot.Unavailable):
                snapshot.load(self.root)

    def test_size_type_link_and_midread_change(self):
        f = publish(self.root)
        with patch.object(snapshot, "MAX_BYTES", 10):
            with self.assertRaises(snapshot.Unavailable):
                snapshot.load(self.root)
        with patch.object(snapshot.os, "fstat", return_value=self.root.stat()):
            with self.assertRaises(snapshot.Unavailable):
                snapshot.load(self.root)
        alias = self.container / "alias.js"
        alias.hardlink_to(f)
        with self.assertRaises(snapshot.Unavailable):
            snapshot.load(self.root)

    def test_reparse_and_remote_locations_rejected(self):
        with self.assertRaises(ValueError):
            fake = type("Fake", (), {"st_mode": 0o100644, "st_file_attributes": 0x400})
            snapshot._identity(fake())
        for name in ("//server/path", "\\\\server\\dir", "./x/../x", "line\nbreak", ""):
            with self.assertRaises(ValueError):
                snapshot._local(name)

    @unittest.skipUnless(os.name == "posix", "POSIX fixture")
    def test_parent_symlink_rejected(self):
        publish(self.root)
        self.other.parent.mkdir()
        self.other.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(snapshot.Unavailable):
            snapshot.load(self.other)

    def test_clock_and_project_must_be_well_formed(self):
        for stamp in ("2026-12-12", "2026-12-12T12:00:00", "2026-12-12T25:30:00Z",
                      "2026-12-12T12:00:00+00:70", "2026-12-12T06:00:00-24:00",
                      "2026-12-12T06:00:00ZZ", "2026-12-12T06:00:00.1234567Z",
                      "2026-12-12T06:00:00+00:00Z", "2026-02-29T00:00:00Z", 2, None):
            publish(self.root, saved(self.root, generatedAt=stamp))
            with self.assertRaises(snapshot.Unavailable):
                snapshot.load(self.root)
        for name in ("./Ridge", "Ridge", "not-a-directory", None, [], 5):
            publish(self.root, saved(self.root, project=name))
            with self.assertRaises(snapshot.Unavailable):
                snapshot.load(self.root)

    def test_utc_on_python_310_through_decode_projection_age_and_view(self):
        # A modern interpreter would accept Z directly and mask a missed conversion.
        original = timestamps.datetime.fromisoformat
        for suffix, expected in [("Z", "+00:00"), (".1Z", ".100000+00:00"),
                                 (".12345Z", ".123450+00:00"), (".123456Z", ".123456+00:00"),
                                 ("+01:00", "+01:00")]:
            stamp = "2026-12-12T12:24:00"
            publish(self.root, saved(self.root, generatedAt=stamp + suffix))
            with self.subTest(suffix=suffix), patch.object(timestamps, "datetime") as clock:
                clock.fromisoformat.side_effect = original
                code, out, err = invoke("--project", str(self.root), "--plain")
                self.assertEqual((code, err), (0, ""))
                self.assertIn("11:24" if suffix == "+01:00" else "12:24", out)
                self.assertIn("UTC", out)
                self.assertEqual([c.args[0] for c in clock.fromisoformat.call_args_list],
                                 [stamp + expected] * 4)

    @unittest.skipUnless(os.name == "nt", "Windows path forms")
    def test_all_relative_windows_components_checked_before_read(self):
        with patch.object(snapshot, "_walk", side_effect=AssertionError):
            for part in (".. ", "tmp.", "cache:alt", "NUL.txt", "COM1", "LPT2", "aux"):
                for root in (part, part + "/Project", "C:/workspace/" + part + "/Project"):
                    with self.assertRaises(snapshot.Unavailable):
                        snapshot.reader(root)

    def test_closed_and_stale_snapshot_labels(self):
        for stamp, tag in [("2000-01-01T01:55:59+01:00", "Saved"), ("2099-01-01T00:00:00Z", "Clock mismatch")]:
            file = publish(self.root, saved(self.root, generatedAt=stamp))
            before = file.stat()
            code, out, err = invoke("--project", str(self.root), "--plain")
            self.assertEqual((code, err), (0, ""))
            self.assertIn(tag, out)
            self.assertNotIn("PRIVATE", out)
            self.assertNotIn(str(self.root), out)
            self.assertEqual(file.stat().st_mtime_ns, before.st_mtime_ns)

    def test_plain_json_and_fail_closed(self):
        self.assertEqual(invoke("--project", str(self.root))[:2], (2, ""))
        publish(self.root)
        code, out, err = invoke("--project", str(self.root), "--json")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(json.loads(out), {"demo": False, **snapshot.load(self.root)})
        self.assertNotIn("PRIVATE", out)
        self.assertNotIn(str(self.root), out)
        publish(self.root, saved(self.other))
        code, out, err = invoke("--project", str(self.root), "--json")
        self.assertEqual((code, out), (2, ""))
        self.assertNotIn(str(self.root), err)
        self.assertNotIn("PRIVATE", err)
        self.assertNotIn("Summit", err)

    def test_invisible_marks_cannot_restore_identifiers_in_display(self):
        ref = "12345678-1234-1234-1234-123456789012"
        for mark in ("\u034f", "\ufe0f", "\u20dd", "\x1b[0m"):
            value = "ref_" + ref[:6] + mark + ref[6:]
            publish(self.root, saved(self.root, sessions=[dict(id="fake", name="Crew", status={"doing": value})]))
            row = snapshot.load(self.root)["sessions"][0]
            self.assertEqual(row["detail"], "")
            for mode in ("--plain", "--json"):
                code, out, _ = invoke("--project", str(self.root), mode)
                self.assertEqual(code, 0)
                self.assertNotIn("ref_", out)

    def test_unknown_activity_is_not_idle(self):
        publish(self.root, saved(self.root, coordinator=dict(id="co", state=None, running=True),
                                 sessions=[dict(id="a"), dict(id="b", state=None, isBusy=False)],
                                 piSessions=[dict(id="missing-busy", status=None)]))
        self.assertEqual([r["state"] for r in snapshot.load(self.root)["sessions"]], ["Unknown"] * 4)

    def test_saved_clearance_filters_before_counts_owner_links_and_block_details(self):
        stamp = "2024-02-29T12:00:00Z"
        job = dict(id=7, title="Bridge", current=False, closedAt=None, held=True,
                   stage="build", owner={"id": "base", "name": "Climb"})
        ask = dict(id=1, run="", why="Which route?", blocks=8)
        for fields in ({"origin": "external"}, {"origin": "unknown"}, {"origin": None},
                       {"origin": "queued", "clearedAt": stamp}, {"clearedAt": stamp},
                       {"origin": "next", "clearedBy": "coordinator"},
                       {"cleared_at": stamp, "cleared_by": "coordinator"},
                       {"origin": "external", "clearedAt": stamp, "cleared_by": None},
                       {"origin": "external", "clearedAt": "2026-02-29T12:00:00Z"},
                       {"origin": "external", "clearedAt": "2026-01-01 12:00:00Z"},
                       {"origin": "external", "clearedAt": stamp, "clearedBy": None},
                       {"origin": "external", "clearedAt": stamp, "clearedBy": "other"}):
            hidden = dict(job, id=8, title="PRIVATE", current=True, held=False, **fields)
            source = saved(self.root, jobs=[job, hidden], askSummary={"open": 1}, sessions=[
                dict(id="base", name="Climb", asks=[ask], status=dict(currentJob=8, doing="PRIVATE"))],
                notRunning=[dict(id="away", currentJob=8, doing="PRIVATE")])
            publish(self.root, source)
            for flags in ((), ("--links",), ("--links", "all")):
                code, text, err = invoke("--project", str(self.root), "--json", *flags)
                self.assertEqual((code, err), (0, ""))
                data = json.loads(text)
                self.assertEqual([(j["ref"], j["state"]) for j in data["jobs"]], [("j7", "Held")])
                self.assertEqual((data["open"], len(data["needs"])), (1, 1))
                self.assertNotIn("PRIVATE", text)
                self.assertNotIn("j8", text)

    def test_saved_legacy_and_cleared_jobs_keep_their_links(self):
        job = dict(title="Bridge", current=False, closedAt=None, stage="build",
                   owner={"id": "base", "name": "Climb"})
        origins = [{}, {"origin": "next"}, {"origin": "queued", "clearedAt": None},
                   {"origin": "external", "clearedAt": "2024-02-29T12:00:00Z"}]
        jobs = [dict(job, id=i, **fields) for i, fields in enumerate(origins, 1)]
        publish(self.root, saved(self.root, jobs=jobs, askSummary={"open": 1}, sessions=[
            dict(id="base", name="Climb", asks=[dict(id=1, run="", why="Which route?", blocks=4)])]))
        data = snapshot.reader(self.root, links="all")()
        self.assertEqual(list(data["jobOwners"]), ["j1", "j2", "j3", "j4"])
        self.assertEqual(data["requestJobs"], {data["needs"][0]["key"]: "j4"})

    def test_current_held_job_leads_the_three_expanded_jobs(self):
        jobs = [dict(id=i, title=f"Trail {i}", current=i == 4, held=i in (3, 4),
                     closedAt=None, stage="build", owner={"id": "base", "name": "Climb"})
                for i in range(1, 5)]
        publish(self.root, saved(self.root, jobs=jobs))
        opts = ("--project", str(self.root), "--json")
        normal = json.loads(invoke(*opts)[1])
        linked = json.loads(invoke(*opts, "--links")[1])
        self.assertEqual(linked.pop("jobOwners"), {f"j{i}": normal["sessions"][0]["key"] for i in range(1, 5)})
        self.assertEqual(linked, normal)
        self.assertEqual([row["state"] for row in normal["jobs"]], ["Build", "Build", "Held", "Held"])
        self.assertEqual(set(normal["jobs"][3]), {"key", "ref", "title", "source", "state", "detail"})
        load = snapshot.reader(self.root, links=True)
        state = cli.Board(load())
        state.step("enter", load)
        for width in (20, 79, 80, 120):
            frame = state.frame(width, 24, True, False)
            self.assertIn("j4  Trail 4", frame)
            self.assertLess(frame.index("j4"), frame.index("j1"))
            self.assertIn("j2  Trail 2", frame)
            self.assertNotIn("j3  Trail 3", frame)

    def test_saved_links_follow_refresh_without_retargeting_on_filter(self):
        source = saved(self.root, jobs=[dict(id=7, title="Bridge", current=True, closedAt=None,
                                           stage="build", owner={"id": "base", "name": "Old role"})])
        publish(self.root, source)
        opts = ("--project", str(self.root), "--json")
        code, text, err = invoke(*opts, "--links")
        self.assertEqual((code, err), (0, ""))
        data = json.loads(text)
        key = data["sessions"][0]["key"]
        self.assertEqual(data["jobOwners"], {"j7": key})
        self.assertNotIn("jobOwners", json.loads(invoke(*opts)[1]))
        load = snapshot.reader(self.root, links=True)
        state = cli.Board(load(), query="Climb")
        state.step("enter", load)
        self.assertIn("Bridge", state.frame(80, 24, True, False))
        source["board"]["piSessions"] = [dict(id="base", name="Other", busy=False)]
        publish(self.root, source)
        state.step("r", load)
        self.assertEqual(len(state.rows()), 1)
        self.assertEqual(state.rows()[0]["key"], key)
        self.assertTrue(state.detail)
        self.assertNotIn("Bridge", state.frame(80, 24, True, False))


class TerminalTests(unittest.TestCase):
    def setUp(self):
        self.b = cli.Board(demo.sample(), sample=True)

    def test_demo_json_wire_compatibility(self):
        code, text, err = invoke("--demo", "--json")
        self.assertEqual((code, err), (0, ""))
        # The v1 demo before optional links, including its final newline.
        self.assertEqual(sha256(text.encode()).hexdigest(),
                         "3d53c984be2add227380b1bd3353b0f5c69bf40b1576d83e693f386ff17fb259")
        self.assertNotIn("jobOwners", json.loads(text))
        code, text, err = invoke("--demo", "--json", "--links")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(sha256(text.encode()).hexdigest(),
                         "c8722a64e7eaf1cc31f1395df73e3c17693fb80aab04479069a07a60f806ace9")

    def test_published_plan_through_jobs_and_enter_preserves_json(self):
        root = Path.cwd() / "Synthetic" / "Ridge"
        job = dict(id=2, title="Summit", stage="build", current=True, closedAt=None,
                   owner={"id": "base", "name": "Climb"})

        def reader(path, *, links):
            payload = "window.__BOARD__ = " + json.dumps(saved(root, jobs=[job])) + ";\n"
            return lambda: snapshot.decode(payload.encode(), root, links=links)

        with patch.object(cli, "reader", reader):
            original = invoke("--json")
            self.assertEqual(original[0], 0)
            job["plan"] = {"done": 0, "total": 7, "file": "PRIVATE", "task": 345}
            self.assertEqual(invoke("--json"), original)
            linked = invoke("--json", "--links")[1]
            self.assertEqual(json.loads(linked)["jobs"][0]["detail"], "Build · Plan 0/7")
            self.assertNotIn("PRIVATE", linked)
            self.assertIn("Plan 0/7", invoke("--view", "jobs", "--plain", "--width", "80", "--height", "24")[1])
            state = cli.Board(reader(None, links=True)())
            state.step("enter", None)
            self.assertIn("j2  Summit  Plan 0/7", state.frame(80, 24, True, False))

    def test_links_opt_in_only_and_unchanged_needs(self):
        for args in (("--links",), ("--demo", "--links"), ("--links", "--plain"),
                     ("--demo", "--json", "--links", "--find", "Pi")):
            self.assertEqual(invoke(*args)[:2], (2, ""))
        code, text, err = invoke("--demo", "--json", "--links")
        self.assertEqual((code, err), (0, ""))
        data = json.loads(text)
        owners = data.pop("jobOwners")
        self.assertEqual(data, json.loads(invoke("--demo", "--json")[1]))
        self.assertEqual(len(owners), 6)
        design = next(r for r in data["sessions"] if r["source"] == "Pi")
        self.assertEqual([ref for ref, key in owners.items() if key == design["key"]], ["j39", "j41"])

    def test_enter_uses_shared_display_projection(self):
        keys = iter(["enter", "q"])
        with patch.object(keyboard, "console", return_value=keyboard.nullcontext(lambda: next(keys))), \
             patch.dict(os.environ, {"NO_COLOR": "1"}):
            code, out, err = invoke("--demo")
        self.assertEqual((code, err), (0, ""))
        before, after = out.split(keyboard._CLEAR)[1:]
        self.assertNotIn("j39", before)
        self.assertIn("Open jobs", after)
        self.assertIn("j39  Label the three water stops", after)
        self.assertIn("j41  Add a short route for families", after)
        self.assertNotIn("j40", after)

    def test_demo_is_isolated_and_noninteractive_no_color(self):
        with patch.object(cli, "reader", side_effect=AssertionError):
            code, out, err = invoke("--demo", "--theme", "sw")
            self.assertEqual((code, err), (0, ""))
            self.assertIn("Demo", out)
            self.assertIn("Codex", out)
            self.assertNotIn("\x1b", out)
            self.assertNotIn("quit", out)
            self.assertTrue(json.loads(invoke("--demo", "--json")[1])["demo"])

    def test_find_and_empty(self):
        code, out, _ = invoke("--demo", "--view", "jobs", "--find", "OFFLINE")
        self.assertEqual(code, 0)
        self.assertIn("j40", out)
        self.assertNotIn("j38", out)
        self.assertIn("No matches", invoke("--demo", "--find", "unrelated")[1])
        self.assertNotIn("Summit", self.b.frame(15, 6, True, True))

    def test_normalized_filter_and_empty_spaces(self):
        self.assertEqual(invoke("--demo", "--find", "   "), invoke("--demo"))
        for term in ("j42", "  j42 ", "\u034fj42"):
            code, out, _ = invoke("--demo", "--view", "jobs", "--find", term)
            self.assertEqual(code, 0)
            self.assertIn("Publish the field", out)
        b = self.b
        b.data["sessions"][0]["title"] = "Cafe\u0301 North"
        for key in ["/", *" Café   North   ", "enter"]:
            b.step(key, demo.sample)
        self.assertEqual(b.query, "Café North")
        self.assertEqual(len(b.rows()), 1)
        b.step("/", demo.sample)
        for _ in range(12):
            b.step("back", demo.sample)
        for key in [" ", " ", "enter"]:
            b.step(key, demo.sample)
        self.assertFalse(b.query)
        self.assertEqual(len(b.rows()), 6)

    def test_redirected_unicode_is_utf8_even_if_the_shell_uses_cp1252(self):
        raw = BytesIO()
        with TextIOWrapper(raw, encoding="cp1252") as stream:
            cli.write_plain("高原 🗺", stream)
            self.assertEqual(raw.getvalue(), "高原 🗺\n".encode())
            self.assertEqual(stream.encoding, "cp1252")

    def test_complete_filter_uses_match_state_on_all_sections(self):
        for section in cli.SECTIONS:
            b = cli.Board(demo.sample(), section=section, sample=True, query="xyz")
            for width in (25, 45, 90):
                frame = b.frame(width, 14, True, False)
                self.assertIn("No matches", frame)
                self.assertIn("xyz", frame)
                b.step("esc", demo.sample)
                self.assertTrue(b.rows())
                b.query = "xyz"

    def test_invalid_args_never_echo_unsafe_values(self):
        for flag in (["--demo", "--project", "."], ["--demo", "--json", "--plain"],
                     ["--demo", "--find", "\x1b[35m"], ["--demo", "--theme", "\x1b[2J"],
                     ["--json", "--find", "unused"], ["--width", "19"], ["--height", "999"]):
            code, out, err = invoke(*flag)
            self.assertEqual((code, out), (2, ""))
            self.assertNotIn("\x1b", err)

    def test_all_links_opt_in_keeps_both_previous_wire_formats(self):
        original = invoke("--demo", "--json")
        linked = invoke("--demo", "--json", "--links")
        self.assertEqual(invoke("--demo", "--json", "--links", "owners"), linked)
        self.assertEqual(sha256(linked[1].strip().encode()).hexdigest(),
                         "398146a360c3d126b31d01a3431a30fa2b5b2d638b35f8af594e3bf7daf5059d")
        code, text, err = invoke("--demo", "--json", "--links", "all")
        self.assertEqual((code, err), (0, ""))
        data = json.loads(text)
        a8, a4 = data["needs"]
        self.assertEqual(data.pop("requestJobs"), {a8["key"]: "j42", a4["key"]: "j38"})
        self.assertEqual(data, json.loads(linked[1]))
        del data["jobOwners"]
        self.assertEqual(data, json.loads(original[1]))
        for args in (("--demo", "--links", "all"), ("--demo", "--json", "--links", "bad")):
            self.assertEqual(invoke(*args)[:2], (2, ""))

    def test_request_job_owner_round_trip_restores_filter_and_details(self):
        b = cli.Board(demo.sample(links="all"), "needs", sample=True)
        for key in (*"/a8", "enter", "enter"):
            b.step(key, None)
        request = b.frame(108, 26, True, False)
        self.assertIn("o sender", request)
        self.assertIn("b job", request)
        b.step("b", None)
        self.assertEqual((b.section, b.rows()[b.index]["ref"], b.query, b.detail), ("jobs", "j42", "", True))
        job = b.frame(108, 26, True, False)
        for hint in ("Esc back to Needs", "o owner", "Publish the field guide"):
            self.assertIn(hint, job)
        b.step("o", None)
        self.assertEqual((b.section, b.rows()[b.index]["title"]), ("sessions", "Export"))
        b.step("esc", None)
        self.assertEqual(b.frame(108, 26, True, False), job)
        b.step("esc", None)
        self.assertEqual(b.frame(108, 26, True, False), request)
        b.step("o", None)
        self.assertEqual(b.rows()[b.index]["title"], "Coordinator")

    def test_request_jump_never_guesses_from_text_or_ambiguous_rows(self):
        for failure in ("old", "missing", "key", "alias", "duplicate", "closed", "bad", "mismatch"):
            with self.subTest(failure=failure):
                data = demo.sample(links="all")
                key = data["needs"][0]["key"]
                job = data["jobs"][4]
                if failure == "old":
                    del data["requestJobs"]
                elif failure == "missing":
                    del data["requestJobs"][key]
                elif failure == "key":
                    data["needs"][0]["ref"] = "a4"
                elif failure == "alias":
                    data["needs"].append(data["needs"][0].copy())
                elif failure == "duplicate":
                    data["jobs"].append(job.copy())
                elif failure == "closed":
                    data["jobs"].remove(job)
                elif failure == "bad":
                    data["requestJobs"][key] = ["j42"]
                else:
                    job["key"] = "j43"
                b = cli.Board(data, "needs", sample=True)
                self.assertNotIn("b job", b.frame(100, 24, True, False))
                b.step("b", None)
                self.assertEqual((b.section, b.index), ("needs", 0))

    def test_request_history_ends_on_refresh_section_or_filter(self):
        for depth in (1, 2):
            for key in ("r", "tab", "1", "3", "/"):
                b = cli.Board(demo.sample(links="all"), "needs", sample=True)
                b.step("b", None)
                if depth == 2:
                    b.step("o", None)
                b.step(key, lambda: demo.sample(links="all"))
                if key == "/":
                    b.step("b", None)
                    self.assertEqual(b.query, "b")
                    b.step("enter", None)
                section = b.section
                self.assertNotIn("Esc back", b.frame(90, 24, True, False))
                b.step("esc", None)
                self.assertEqual(b.section, section)

    def test_request_jumps_fit_small_panes_and_unresolved_owner(self):
        for width in (20, 21, 25, 32, 34, 35, 36, 56, 79, 80, 100):
            for height in (6, 8, 24):
                b = cli.Board(demo.sample(links="all"), "needs", sample=True, query="a8")
                for key in ("b", "o", "esc", "esc"):
                    screen = b.frame(width, height, True, False)
                    self.assertIn("> ", screen)
                    self.assertTrue(all(len(line) <= width for line in screen.splitlines()), (width, screen))
                    self.assertLessEqual(len(screen.splitlines()), height)
                    if b.section != "needs":
                        self.assertIn("Esc back", screen)
                    b.step(key, None)
        b = cli.Board(demo.sample(links="all"), "needs", sample=True)
        del b.data["jobOwners"]["j42"]
        b.step("b", None)
        b.step("o", None)
        self.assertEqual((b.section, b.rows()[b.index]["ref"]), ("jobs", "j42"))
        self.assertNotIn("o owner", b.frame(80, 24, True, False))
        b.step("esc", None)
        self.assertEqual((b.section, b.index), ("needs", 0))

    def test_owner_jump_uses_exact_job_and_restores_filtered_selection(self):
        b = cli.Board(demo.sample(links=True), "jobs", sample=True)
        for key in (*"/route", "enter", "end", "enter"):
            b.step(key, demo.sample)
        self.assertEqual((b.index, b.rows()[b.index]["ref"]), (1, "j41"))
        self.assertIn("o owner", b.frame(100, 24, True, False))
        b.step("o", demo.sample)
        self.assertEqual((b.section, b.query, b.detail), ("sessions", "", True))
        self.assertEqual(b.rows()[b.index]["title"], "Design")
        screen = b.frame(100, 24, True, False)
        for value in ("Esc back to Jobs", "j39", "j41"):
            self.assertIn(value, screen)
        b.step("t", demo.sample)
        b.step("esc", demo.sample)
        self.assertEqual((b.section, b.query, b.index, b.detail, b.theme), ("jobs", "route", 1, True, "dark"))
        self.assertEqual(b.rows()[b.index]["ref"], "j41")
        b.step("esc", demo.sample)
        self.assertEqual((b.query, b.detail), ("", False))

    def test_owner_jump_request_sender_can_differ_from_blocked_job_owner(self):
        b = cli.Board(demo.sample(links=True), "needs", sample=True)
        self.assertEqual(b.rows()[0]["ref"], "a8")
        self.assertIn("o sender", b.frame(80, 24, True, False))
        b.step("o", demo.sample)
        self.assertEqual(b.rows()[b.index]["title"], "Coordinator")
        self.assertIn("Esc back to Needs", b.frame(80, 24, True, False))
        b.step("esc", demo.sample)
        self.assertEqual((b.section, b.index, b.detail), ("needs", 0, False))
        b.step("3", demo.sample)
        for key in (*"/j42", "enter", "o"):
            b.step(key, demo.sample)
        self.assertEqual(b.rows()[b.index]["title"], "Export")

    def test_owner_jump_never_guesses_by_label(self):
        for section, key in (("jobs", "o owner"), ("needs", "o sender")):
            for problem in ("unknown", "ambiguous", "broken"):
                with self.subTest(section=section, problem=problem):
                    data = demo.sample(links=True)
                    b = cli.Board(data, section, sample=True)
                    row = b.rows()[0]
                    owner = next(s for s in data["sessions"] if s["title"] == row["source"])
                    if problem == "unknown":
                        data["sessions"].remove(owner)
                    elif problem == "ambiguous":
                        data["sessions"].append(owner.copy())
                    elif section == "jobs":
                        data["jobOwners"][row["ref"]] = ""
                    else:
                        row["key"] = owner["key"] + ":a99"
                    data["sessions"][0]["title"] = row["source"]
                    self.assertNotIn(key, b.frame(80, 24, True, False))
                    b.step("o", demo.sample)
                    self.assertEqual((b.section, b.index, b.detail), (section, 0, False))

    def test_owner_jump_handles_duplicate_names_and_unresolved_owners(self):
        data = demo.sample(links=True)
        first, second = data["sessions"][:2]
        first["title"] = second["title"] = "Same name"
        b = cli.Board(data, "jobs", sample=True, query="j38")
        job = b.rows()[0]
        job["source"] = first["title"]
        b.step("o", demo.sample)
        self.assertIs(b.rows()[b.index], second)
        b.step("esc", demo.sample)
        # Even an exact display name with a unique visible job cannot repair a missing link.
        del data["jobOwners"]["j38"]
        self.assertNotIn("o owner", b.frame(80, 15, True, False))
        b.step("o", demo.sample)
        self.assertEqual((b.section, b.query), ("jobs", "j38"))
        b.step("/", demo.sample)
        b.step("o", demo.sample)
        self.assertEqual(b.query, "j38o")
        b.step("enter", demo.sample)
        b.step("o", demo.sample)
        self.assertEqual(b.rows(), [])
        self.assertIn("No matches", b.frame(80, 15, True, False))

    def test_owner_jump_cancelled_by_reload_section_or_new_filter(self):
        for key in ("r", "tab", "1", "3", "/"):
            b = cli.Board(demo.sample(links=True), "jobs", sample=True)
            b.step("o", demo.sample)
            self.assertEqual(b.section, "sessions")
            b.step(key, lambda: demo.sample(links=True))
            if key == "/":
                b.step("o", demo.sample)
                self.assertEqual(b.query, "o")
                b.step("enter", demo.sample)
            self.assertNotIn("Esc back", b.frame(80, 24, True, False))
            section = b.section
            b.step("esc", demo.sample)
            self.assertEqual(b.section, section)

    def test_owner_jump_hints_fit_and_never_hide_the_selection(self):
        for section, hint in (("jobs", "o owner"), ("needs", "o sender")):
            for width in (20, 21, 25, 32, 34, 35, 36, 56, 79, 80, 100):
                for height in (6, 24):
                    with self.subTest(section=section, width=width, height=height):
                        b = cli.Board(demo.sample(links=True), section, sample=True, query="o")
                        self.assertNotIn(hint, b.frame(width, height, False, False))
                        for action in (hint, "Esc back"):
                            screen = b.frame(width, height, True, False)
                            self.assertIn(action, screen)
                            self.assertIn("> ", screen)
                            if b.query:
                                self.assertIn("Esc clear", screen)
                            self.assertLessEqual(len(screen.splitlines()), height)
                            self.assertTrue(all(len(line) <= width for line in screen.splitlines()))
                            b.step("o", demo.sample)

    def test_keyboard_sections_selection_and_filters(self):
        b = self.b
        for key in ("3", "j", "j", "enter", "t"):
            self.assertTrue(b.step(key, demo.sample))
        self.assertEqual((b.section, b.index, b.detail, b.theme), ("jobs", 2, True, "dark"))
        self.assertIn("j40", b.frame(100, 24, True, False))
        for key in (*"/offline?", "back", "enter"):
            b.step(key, demo.sample)
        self.assertEqual([r["ref"] for r in b.rows()], ["j40"])
        for key in ("esc", "end", "k", "down", "pagedown"):
            b.step(key, demo.sample)
        self.assertEqual(b.index, 5)
        for key in ("home", "up", "pageup", "tab", "2"):
            b.step(key, demo.sample)
        self.assertEqual((b.section, b.index), ("needs", 0))
        for key in ("/", "q", "\x1b", "esc"):
            self.assertTrue(b.step(key, demo.sample))
        self.assertEqual(b.query, "")
        self.assertFalse(b.step("q", demo.sample))

    def test_refresh_anchors_by_key_then_resets_when_removed(self):
        b = self.b
        b.step("j", demo.sample)
        b.step("enter", demo.sample)
        previous = b.data["sessions"][b.index]
        reordered = deepcopy(b.data)
        reordered["sessions"].reverse()
        b.step("r", lambda: reordered)
        self.assertEqual(b.rows()[b.index], previous)
        removed = deepcopy(reordered)
        removed["sessions"].remove(previous)
        b.step("r", lambda: removed)
        self.assertEqual(b.index, 0)
        self.assertFalse(b.detail)

    def test_simulated_interactive_uses_same_code_and_restores_screen(self):
        keys = iter(["3", "j", "enter", "r", "2", "q"])
        with patch.object(keyboard, "console", return_value=keyboard.nullcontext(lambda: next(keys))), \
             patch.dict(os.environ, {"NO_COLOR": "1"}):
            code, out, err = invoke("--demo")
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.startswith(keyboard._BEGIN) and out.endswith(keyboard._END))
        self.assertIn("j39", out)
        self.assertIn("Command request", out)
        self.assertNotIn("38;2;", out)

    def _resize(self, steps):
        size = (105, 24)
        script = iter(steps)
        calls = []

        def read():
            nonlocal size
            size, key = next(script)  # A pane can resize while input waits.
            return key

        def load():
            calls.append("read")
            return demo.sample(links=True)

        with patch.object(cli, "reader", return_value=load), patch.dict(os.environ, {"NO_COLOR": "1"}), \
             patch.object(cli, "dimensions", side_effect=lambda *_: size), \
             patch.object(keyboard, "console", return_value=keyboard.nullcontext(read)):
            code, out, err = invoke()
        self.assertEqual((code, err, calls), (0, "", ["read"]))
        self.assertTrue(out.endswith(keyboard._END))
        return out.removesuffix(keyboard._END).split(keyboard._CLEAR)[1:]

    def test_idle_resizes_preserve_filter_without_reloading_or_repainting_unchanged_frames(self):
        normal, small = (105, 24), (14, 5)
        frames = self._resize([(normal, "/"), (normal, "q"), (normal, None), (normal, None),
                               (small, None), (small, "r"), (small, "j"), (small, None),
                               (normal, None), (normal, "enter"), (normal, "q")])
        self.assertEqual(len(frames), 6)
        self.assertIn("Resize", frames[3])
        self.assertEqual(frames[2], frames[4])
        self.assertIn("Filter  q", frames[-1])

    def test_live_dimensions_prefer_the_terminal_over_stale_shell_values(self):
        with patch.dict(os.environ, {"COLUMNS": "108", "LINES": "26"}), \
             patch.object(os, "get_terminal_size", return_value=os.terminal_size((19, 5))):
            self.assertEqual(cli.dimensions(cli.options(["--demo"]), True), (18, 5))
            self.assertEqual(cli.dimensions(cli.options(["--demo"]), False), (100, 24))

    def test_tiny_terminal_can_quit_even_while_filtering(self):
        for small in ((12, 24), (80, 4)):
            with self.subTest(size=small):
                frames = self._resize([((80, 24), "/"), (small, None), (small, "q")])
                self.assertIn("Resize", frames[-1])

    def test_resize_during_input_cannot_swallow_quit_or_trigger_hidden_refresh(self):
        normal, small = (105, 24), (19, 5)
        self.assertEqual(len(self._resize([(normal, "/"), (small, "q"), (small, "quit")])), 2)
        self.assertEqual(len(self._resize([(small, "r"), (small, "q")])), 2)
        self.assertEqual(len(self._resize([(normal, "/"), (small, None), (normal, "q")])), 3)

    def test_no_fallback_on_refresh_error(self):
        state = iter((demo.sample(), snapshot.Unavailable("No longer available.")))
        def load():
            obj = next(state)
            if isinstance(obj, Exception):
                raise obj
            return obj
        with patch.object(cli, "reader", return_value=load), \
             patch.object(keyboard, "console", return_value=keyboard.nullcontext(lambda: "r")):
            code, out, err = invoke()
        self.assertEqual(code, 2)
        self.assertEqual(out.count(keyboard._CLEAR), 1)
        self.assertTrue(out.endswith(keyboard._END))
        self.assertIn("No longer available.", err)


if __name__ == "__main__":
    unittest.main()
