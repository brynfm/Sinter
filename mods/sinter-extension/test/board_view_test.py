"""Focused synthetic checks for the terminal view."""
import copy
import inspect
import re
import unicodedata
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "workspace"))
from board_viewer import view
from board_viewer.projection import project


SGR = re.compile(r"\x1b\[(?:0|(?:1;)?38;2;\d+;\d+;\d+;48;2;\d+;\d+;\d+|48;2;\d+;\d+;\d+)m")
THEMES = ("sinter", "dark", "light", "orbit", "sw", "lightside", "darkside", "plain")


def row(title, source, state, detail, ref=""):
    return dict(key="UNPRINTABLE-" + title, title=title, source=source, state=state, detail=detail, ref=ref)


def sample():
    return {
        "version": 1, "name": "Ridge", "at": "2026-12-12T18:19:50+01:00", "open": 1,
        "sessions": [
            row("Review", "Claude Code", "At PC", "Check the return distance."),
            row("Design", "Pi", "Idle", "The summit is marked at 1,840 m. The route labels are ready for review."),
            row("Build", "Codex", "Working", "Adjusting route labels."),
            row("Export", "Antigravity CLI", "Idle", "Elevation export ready."),
        ],
        "needs": [row("Show the return distance?", "Review", "At PC", "Use the short version.", "a1")],
        "jobs": [row("Compare trail profiles", "Design", "Review", "Inspect the gallery.", "j1")],
    }


def frame(data=None, **options):
    defaults = dict(section="sessions", selected=1, width=80, height=24, theme="plain",
                    query=None, detail=False, banner="Demo", interactive=True)
    return view.render(sample() if data is None else data, **(defaults | options))


def visible(text):
    return SGR.sub("", text)


def cells(text):
    return sum(2 if unicodedata.east_asian_width(c) in "WF" or ord(c) >= 0x1F000 else 1 for c in text)


class ViewTests(unittest.TestCase):
    def check_frame(self, text, width, height, colored):
        self.assertTrue(text)
        self.assertFalse(text.endswith("\n"))
        self.assertLessEqual(len(text.split("\n")), height)
        for line in text.split("\n"):
            if colored:
                self.assertTrue(line.endswith("\x1b[0m"))
            else:
                self.assertNotIn("\x1b", line)
            clean = visible(line)
            self.assertNotIn("\x1b", clean)
            self.assertLessEqual(cells(clean), width, clean)
            self.assertFalse(any(unicodedata.category(ch).startswith("C") for ch in clean))

    def test_signature_and_purity(self):
        self.assertEqual(list(inspect.signature(view.render).parameters),
                         "data section selected width height theme query detail banner interactive filtered navigation".split())
        self.assertIsNone(inspect.signature(view.render).parameters["filtered"].default)
        self.assertIsNone(inspect.signature(view.render).parameters["navigation"].default)
        self.assertEqual(frame(), frame(navigation=None))
        self.assertEqual(frame(), frame(filtered=""))
        data = sample()
        pristine = copy.deepcopy(data)
        self.assertEqual(frame(data), frame(data))
        self.assertEqual(data, pristine)

    def test_eighty_column_view(self):
        output = frame()
        for phrase in ("SINTER", "Ridge", "Demo", "2026-12-12 17:19:50 UTC", "1 Roles 4",
                       "2 Needs you 1", "3 Jobs 1", "Claude Code", "Antigravity CLI", "> Design",
                       "Pi / Idle", "2/4", "1,840 m", "j/k", "Enter detail", "/ filter",
                       "Tab next", "r refresh", "t theme", "q quit"):
            self.assertIn(phrase, output)
        self.assertNotIn("UNPRINTABLE", output)

    def test_snapshot_has_no_shortcuts(self):
        for theme in THEMES:
            text = visible(frame(theme=theme, interactive=False, width=120, height=32))
            self.assertIn("Roles 4", text)
            for key in ("1 Roles", "j/k", "Enter detail", "q quit", "Tab next", "/ filter"):
                self.assertNotIn(key, text)

    def test_all_themes_have_fixed_sgr_and_same_content(self):
        frames = {t: frame(theme=t, section="jobs", selected=0) for t in THEMES}
        self.assertEqual(len(set(frames.values())), len(THEMES))
        for theme, output in frames.items():
            self.check_frame(output, 80, 24, theme != "plain")
            self.assertIn("j1  Compare trail", visible(output))
            self.assertIn("Inspect the gallery.", visible(output))
        self.assertEqual(frame(theme="bad\x1b[2J"), frame(theme="plain"))

    def test_both_ends_and_middle_of_scrolled_list(self):
        data = sample()
        data["jobs"] = [row("Work %03d" % n, "Design", "Review", "Note %03d" % n, "j%d" % n)
                        for n in range(140)]
        for width, height in ((20, 6), (42, 10), (80, 24), (120, 32), (220, 75)):
            for n in (0, 1, 59, 138, 139):
                text = frame(data, section="jobs", selected=n, width=width, height=height)
                self.check_frame(text, width, height, False)
                self.assertEqual(len(re.findall(r"^> ", text, re.M)), 1)
                self.assertIn("> j%d  Work %03d" % (n, n), text)
                self.assertIn(f"{n + 1}/140", text)
                if width >= 80:
                    self.assertIn("Note %03d" % n, text)
                if n > 70:
                    self.assertNotIn("Work 000", text)

    def test_filtered_rows_already_selected_and_query_tail_visible(self):
        data = sample()
        data["sessions"] = [data["sessions"][2]]
        text = frame(data, selected=0, query="x" * 200 + "LAST")
        self.assertIn("LAST", text)
        self.assertIn("> Build", text)
        self.assertIn("Enter apply", text)
        self.assertIn("Esc clear", text)
        self.assertIn("Backspace", text)
        self.assertNotIn("q quit", text)
        self.assertIn("Filter", frame(query=""))

    def test_question_summary_is_independent_of_projected_rows(self):
        data = sample()
        data["open"] = 7
        text = frame(data, section="needs", selected=0)
        self.assertIn("Needs you 7", text)
        self.assertIn("> a1", text)
        self.assertIn("1/1", text)
        for section in ("sessions", "needs", "jobs"):
            data[section] = []
            empty = frame(data, section=section, selected=0)
            self.assertIn("0/0", empty)
            self.assertNotIn("> ", empty)
            self.assertIn("No matches.", frame(data, section=section, query="missing"))
        self.assertIn("7 more: see the board page", frame(data, section="needs"))

    def test_rows_and_the_last_line_add_up_to_the_count(self):
        data = sample() | {"open": 3}
        for width in (42, 80, 120):
            self.assertIn("2 more: see the board page", frame(data, section="needs", selected=0, width=width, height=24))
        self.assertNotIn("more: see", frame(data, section="needs", selected=0, filtered="a1"))
        self.assertNotIn("more: see", frame(data | {"open": 1}, section="needs", selected=0))
        stored = frame(data | {"local": True}, section="needs", selected=0, width=120)  # a database read
        self.assertIn("Recorded requests 1", stored)
        self.assertNotIn("Needs you", stored)
        self.assertNotIn("more: see", stored)

    def test_applied_filter_retains_published_total_and_matched_position(self):
        data = sample()
        data["open"] = 17
        for width, height in ((20, 6), (35, 7), (36, 8), (80, 24), (120, 32)):
            text = frame(data, width=width, height=height, section="needs", selected=0,
                         filtered="distance", banner="Saved")
            self.check_frame(text, width, height, False)
            for label in ("Saved", "2026-12-12 17:19", "17 open", "1/1", "distance",
                          "Filter", "Esc clear", "> a1"):
                self.assertIn(label, text)
            if width >= 80:
                self.assertIn("1 match", text)
                self.assertNotIn("1 matches", text)
            self.assertNotIn("Enter apply", text)

    def test_no_matches_including_positive_summary_at_smallest_size(self):
        data = sample()
        data["open"] = 7
        for section in ("needs", "jobs", "sessions"):
            data[section] = []
            for width in (20, 35, 36, 55, 56, 80, 120, 220):
                text = frame(data, section=section, selected=0, filtered="missing", banner="Sample",
                             width=width, height=6, theme="sw")
                self.check_frame(text, width, 6, True)
                plain = visible(text)
                for phrase in ("Sample", "2026-12-12", "missing", "Esc clear", "No matches.", "0/0"):
                    self.assertIn(phrase, plain)
                self.assertNotIn("No question", plain)
                if width >= 80:
                    self.assertIn("Needs you 7 open", plain)
                    self.assertIn("0 matches", plain)

    def test_edit_supersedes_applied_filter_and_snapshot_omits_shortcuts(self):
        for query in ("editing", ""):
            text = frame(filtered="previous", query=query)
            self.assertNotIn("previous", text)
            self.assertIn(query, text)
            self.assertIn("Enter apply", text)
            self.assertIn("Backspace", text)
            self.assertEqual(text.count("Esc clear"), 1)
            self.assertNotIn("q quit", text)
        for width in (20, 80):
            text = frame(filtered="distance", interactive=False, width=width, height=6)
            self.assertIn("distance", text)
            self.assertNotIn("Esc", text)
            self.assertNotIn("Enter", text)

    def test_applied_filter_bounds_and_safe_tail(self):
        for w in range(20, 221):
            output = frame(width=w, height=6, filtered="\x1b]52;c;PAYLOAD\x07" + "山🧭" * 16 + "\u202eEND",
                           theme="orbit", detail=True)
            self.check_frame(output, w, 6, True)
            plain = visible(output)
            self.assertNotIn("PAYLOAD", plain)
            self.assertIn("END", plain)
            self.assertIn("Esc clear", plain)
            self.assertIn("> Design", plain)

    def test_detail_toggle_wraps_a_long_single_word(self):
        data = sample()
        data["sessions"][1]["detail"] = "a" * 178 + " END"
        for width in (54, 80, 120):
            self.assertNotIn("END", frame(data, width=width))
            expanded = frame(data, width=width, detail=True)
            self.assertIn("END", expanded)
            self.assertIn("Enter less", expanded)
            self.check_frame(expanded, width, 24, False)

    def test_request_detail_says_to_answer_in_the_asking_chat(self):
        line = "Answer in Review's chat."
        for width in (54, 80, 120):
            expanded = frame(section="needs", selected=0, width=width, detail=True)
            self.assertIn(line, expanded)
            self.assertIn("Use the short version.", expanded)
            self.check_frame(expanded, width, 24, False)
        self.assertNotIn(line, frame(section="needs", selected=0))
        self.assertNotIn("Answer in", frame(selected=0, detail=True))
        data = sample()
        data["needs"][0]["source"] = ""
        self.assertIn("Answer in the chat that asked.", frame(data, section="needs", selected=0, detail=True))

    def test_long_asking_role_keeps_the_whole_answer_line(self):
        data = sample()
        data["needs"][0]["source"] = "Release Notes And Migration Review Board"
        expanded = frame(data, section="needs", selected=0, width=54, detail=True)
        self.assertIn("Answer in Release Notes And Migration Review Board's chat.", " ".join(expanded.split()))
        self.assertIn("Use the short version.", expanded)
        self.check_frame(expanded, 54, 24, False)

    def test_plan_count_is_whole_or_absent_without_displacing_job_titles(self):
        job = dict(id=4, title="Map", stage="build", current=True, held=True, closedAt=None,
                   owner=dict(id="owner", name="Team"), plan=dict(done=123456, total=999999, file="PRIVATE"))
        data = project(dict(projectName="Ridge", generatedAt="2026-12-12T18:19:50Z", askSummary={"open": 0},
                            sessions=[dict(id="owner", name="Team")], jobs=[job]), links=True)
        count = "Plan 123456/999999"
        for section in ("sessions", "jobs"):
            for width, height in ((20, 6), (20, 24), (26, 12), (35, 14), (79, 18), (80, 24), (120, 32)):
                text = frame(data, section=section, selected=0, detail=True, width=width, height=height, theme="sw")
                self.check_frame(text, width, height, True)
                plain = visible(text)
                self.assertNotRegex(plain.replace(count, ""), r"Plan|123|999|PRIVATE")
                if width >= 79 or (section == "jobs" and (width, height) == (20, 24)):
                    self.assertIn("j4  Map", plain)
                    self.assertEqual(plain.count(count), 1)
        self.assertIn(count, frame(data, section="jobs", selected=0))
        self.assertIn("Held", frame(data, section="jobs", selected=0))
        data["jobs"][0]["title"] = "Mountain path 山 " * 10
        for width in (20, 80, 120):
            text = frame(data, selected=0, width=width, detail=True)
            self.assertIn("j4  Mountain", text)
            self.assertNotIn("Plan", text)

    def test_expanded_jobs_fit_all_widths_and_use_only_opaque_links(self):
        data = sample()
        session = data["sessions"][1]
        data["jobs"] = [row("Unlinked", session["title"], "Current", "", "j1")]
        data["jobs"].extend(row("Trail 山 🧭 " * 15, "Old name", "Held", "", f"j{i}") for i in range(2, 8))
        data["jobs"].append(row("Now\x1b]52;c;HIDDEN\x07", "Old name", "Current", "", "j8"))
        self.assertNotIn("j1", frame(data, detail=True))
        data["jobOwners"] = {f"j{i}": session["key"] for i in range(2, 9)}
        pristine = copy.deepcopy(data)
        for w in range(20, 221):
            for height in (6 + w % 8, 24):
                text = frame(data, detail=True, width=w, height=height, theme="sw")
                self.check_frame(text, w, height, True)
                plain = visible(text)
                for hidden in ("Unlinked", "HIDDEN", "UNPRINTABLE", "j7"):
                    self.assertNotIn(hidden, plain)
                if height == 24:
                    self.assertIn("j8", plain)
                    self.assertIn("Now", plain)
                    self.assertIn("j2", plain)
        self.assertNotIn("j8", frame(data, detail=False))
        self.assertNotIn("j8", frame(data, selected=0, detail=True))
        self.assertEqual(pristine, data)

    def test_no_control_payloads_or_opaque_session_identifiers(self):
        evil = ("\x1b[31m\x1b[2J\x1b]52;c;PAYLOAD\x07\x9d8;;URL\x9c"
                "\x1bPsecret\x1b\\\n\r\t\b\x00\u202e\u2066\u2028\u2029\udfff")
        data = sample()
        data["name"] = evil + "Ridge"
        data["at"] = evil + "Snapshot"
        data["open"] = evil
        data["sessions"] = [row(evil + "Safe", evil + "Pi", evil + "Idle", evil + "Still here", "private-id")]
        for theme in THEMES:
            result = frame(data, selected=0, theme=theme, banner=evil + "Demo", query=evil + "OK")
            self.check_frame(result, 80, 24, theme != "plain")
            text = visible(result)
            for bad in ("PAYLOAD", "URL", "secret", "private-id", "UNPRINTABLE", "\u2028", "\u2029"):
                self.assertNotIn(bad, text)
            self.assertIn("Still here", text)
            self.assertIn("> Safe", text)

    def test_compact_filter_and_empty_states(self):
        for width in (20, 21, 22, 32, 34, 45, 56, 80):
            for height in (6, 7, 12):
                for query in ("", None):
                    data = sample()
                    data["needs"] = []
                    output = frame(data, section="needs", selected=0, width=width, height=height,
                                   theme="orbit", detail=True, query=query)
                    self.check_frame(output, width, height, True)
                    self.assertIn("Enter apply" if query == "" else "j/k", visible(output))

    def test_cell_budgets_with_unicode_at_each_width_and_height(self):
        data = sample()
        wide = "山道 🧭 🚶🏽‍♀️ e\u0301 中 " * 5
        data["name"] = wide
        data["sessions"] = [row(wide, wide, wide, wide)]
        # Cover each dimension and all layout transitions without a Cartesian sweep.
        sizes = [(w, 6 + w % 12) for w in range(20, 221)]
        sizes += [(w, h) for h in range(6, 76) for w in (20, 79, 80, 120)]
        for index, (width, height) in enumerate(sizes):
            theme = THEMES[index % len(THEMES)]
            text = frame(data, width=width, height=height, selected=0, theme=theme,
                         query=wide if index % 3 else None, banner=wide,
                         detail=index % 2 == 0, interactive=index % 5 != 0)
            self.check_frame(text, width, height, theme != "plain")
            self.assertIn("> ", visible(text))
            self.assertIn("山", visible(text))


if __name__ == "__main__":
    unittest.main()
