"""Terminal starter with synthetic input, a fictional home and a disposable folder writer."""
from contextlib import redirect_stdout
from hashlib import sha256
import io
import os
from pathlib import Path
import shutil
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

WORKSPACE = Path(__file__).resolve().parents[1] / "workspace"
sys.path.insert(0, str(WORKSPACE))
import starter_menu as starter


def fixture(base):
    """Only a test checkout needs the planner sources staged like the installed layout."""
    if (WORKSPACE / "starters").is_dir():
        shutil.copytree(WORKSPACE / "starters", base)
        return
    skills = WORKSPACE.parents[2] / "skills"
    for skill, files in (("new-project", ["project_folder.py", "project_templates.py"]),
                         ("stacks", ["stacks_rules.py", "stacks.py", "INDEX.md"])):
        (base / skill).mkdir(parents=True)
        for name in files:
            shutil.copyfile(skills / skill / "skill" / name, base / skill / name)
    shutil.copytree(skills / "stacks/skill/stacks", base / "stacks/stacks")


class Menu(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.top = Path(temp.name).resolve()
        self.root, self.parent = self.top / "bound", self.top / "projects"
        self.root.mkdir()
        self.parent.mkdir()
        self.base = self.top / "kit/starters"
        fixture(self.base)
        home = self.top / "fictional"
        home.mkdir()
        self.use(patch.dict(os.environ, {"HOME": str(home), "USERPROFILE": str(home),
                                         "CLAUDE_CONFIG_DIR": str(home / "config")}, clear=True))
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(self.root)
        self.use(patch.object(starter, "_BASE", self.base))
        self.loader = starter._load
        self.kit = self.loader()
        self.use(patch.object(starter, "_load", return_value=self.kit))
        self.calls = []
        original = self.kit.request

        def record(args, env):
            self.assertEqual(set(vars(args)), {"template", "name", "parent", "coordinator", "apply", "json", "inspect"})
            self.assertFalse(args.inspect or args.json)
            self.calls.append(args)
            return original(args, env)

        self.use(patch.object(self.kit, "request", record))
        # Never invoke a real destination check or writer from a checkout test. Exercise
        # actual catalog, brief, request, token transport and verification of the new note.
        self.use(patch.object(self.kit.project_folder, "preview", self.preview))
        self.use(patch.object(self.kit.project_folder, "create", self.create))
        self.steps = ["2", "2", "orbit7", str(self.parent), "CREATE orbit7"]
        self.dest = self.parent / "orbit7"
        self.output = io.StringIO()

    def use(self, mock):
        self.addCleanup(mock.stop)
        return mock.start()

    def preview(self, parent, name, body):
        self.assertEqual(parent, self.parent)
        if (parent / name).exists():
            raise FileExistsError()
        return sha256(str(parent / name).encode() + body).hexdigest()

    def create(self, parent, name, body, token):
        if self.preview(parent, name, body) != token:
            raise ValueError("changed synthetic source")
        dest = parent / name
        dest.mkdir()
        (dest / self.kit.FILE).write_bytes(body)
        return dest

    def run_menu(self, steps=None, check=lambda: None, before=None):
        answers = iter(self.steps if steps is None else steps)

        def answer(prompt):
            if before:
                before(prompt)
            return next(answers)

        with patch("builtins.input", side_effect=answer), redirect_stdout(self.output):
            starter.menu(check)
        return self.output.getvalue()

    def test_trusted_siblings_only_and_import_state_restored(self):
        before = sys.path[:]
        foreign = object()
        with patch.dict(sys.modules, {"project_folder": foreign, "stacks": foreign}):
            kit = self.loader()
            self.assertIsNot(kit.project_folder, foreign)
            self.assertIsNot(kit.stacks, foreign)
            self.assertEqual(Path(kit.__file__).parent, self.base / "new-project")
            self.assertIs(sys.modules["project_folder"], foreign)
            self.assertIs(sys.modules["stacks"], foreign)
            self.assertEqual(sys.path, before)
            with patch.object(starter, "_BASE", self.top / "missing"):
                with self.assertRaises(OSError):
                    self.loader()
        self.assertEqual(sys.path, before)

    def test_workspace_moves_before_creation(self):
        def changed(prompt):
            if prompt.startswith("Type CREATE"):
                os.chdir(self.top)
        with self.assertRaises(ValueError):
            self.run_menu(before=changed)
        self.assertFalse(self.dest.exists())

    def test_lost_binding_after_creation_reports_uncertainty(self):
        def check():
            if self.dest.exists():
                raise ValueError("binding lost")
        with self.assertRaisesRegex(ValueError, "binding lost"):
            self.run_menu(check=check)
        self.assertIn("Inspect the reviewed destination", self.output.getvalue())
        self.assertNotIn(self.kit.PROMPT, self.output.getvalue())
        self.assertEqual(sum(bool(a.apply) for a in self.calls), 1)

    def test_success(self):
        def reviewed(prompt):
            if prompt.startswith("Type CREATE"):
                output = self.output.getvalue()
                self.assertIn(str(self.dest), output)
                self.assertIn("Write only SINTER-START.md", output)
                self.assertIn("No trust", output)
                self.assertNotIn(self.kit.PROMPT, output)
                self.assertFalse(self.dest.exists())

        output = self.run_menu(before=reviewed)
        self.assertEqual(len(self.kit.catalog(os.environ)[0]), 12)
        self.assertIn("12  Media production", output)
        self.assertIn("At the first checkable result", output)
        self.assertIn("Created  " + str(self.dest), output)
        self.assertEqual(output.count(self.kit.PROMPT), 1)
        self.assertNotIn(self.calls[-1].apply, output)
        self.assertEqual([a.template for a in self.calls], [None, "website", "website"])
        self.assertEqual([p.name for p in self.dest.iterdir()], [self.kit.FILE])
        self.assertIn("Coordinator preference " + chr(96) + "codex", (self.dest / self.kit.FILE).read_text(encoding="utf8"))
        self.assertEqual(Path.cwd(), self.root)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_choose_later_and_empty_project(self):
        self.steps[:2] = ["1", "1"]
        self.assertIn(self.kit.PROMPT, self.run_menu())
        self.assertEqual(self.calls[-1].coordinator, "choose")

    def test_game_requires_a_coordinator_choice_and_enter_cancels(self):
        cards, _ = self.kit.catalog(os.environ)
        game = str(next(i for i, card in enumerate(cards, 1) if card.id == "game"))
        prompts = []
        self.assertIn("Cancelled.", self.run_menu([game, ""], before=prompts.append))
        self.assertEqual([p.strip() for p in prompts], ["Template number", "Preference number"])
        self.assertEqual([a.template for a in self.calls], [None])
        for choice in ("choose", "codex"):
            number = str(list(self.kit.HARNESS).index(choice) + 1)
            self.run_menu([game, number, *self.steps[2:4], ""])
            self.assertEqual((self.calls[-1].template, self.calls[-1].coordinator), ("game", choice))
        self.assertFalse(any(a.apply for a in self.calls))
        self.assertFalse(self.dest.exists())

    def test_cancel_at_every_prompt(self):
        for i in range(5):
            for cancel in ("", "Back"):
                self.assertIn("Cancelled.", self.run_menu(self.steps[:i] + [cancel]))
        self.run_menu(self.steps[:4] + ["yes"])
        self.assertFalse(any(a.apply for a in self.calls))
        self.assertFalse(self.dest.exists())

    def test_invalid_choices_and_parent(self):
        for i, bad in [(0, "0"), (0, "13"), (1, "-1"), (1, "6"), (2, "../x"), (2, "A"),
                       (3, "relative"), (3, "//server/folder"), (3, str(self.root)), (3, str(self.parent / "..")),
                       (3, str(self.parent) + "\x1b[31m"), (3, str(self.parent) + "\u202e")]:
            self.run_menu(self.steps[:i] + [bad])
        self.assertNotIn("\x1b", self.output.getvalue())
        self.assertNotIn("\u202e", self.output.getvalue())
        self.assertFalse(any(a.name for a in self.calls))

    def test_duplicate_or_late_collision(self):
        def race(prompt):
            if prompt.startswith("Type CREATE"):
                self.dest.mkdir()
        self.assertIn("already exists", self.run_menu(before=race))
        self.run_menu(self.steps[:4])
        self.assertEqual(list(self.dest.iterdir()), [])
        self.assertNotIn(self.kit.PROMPT, self.output.getvalue())

    def test_stale_organization_body_rejected(self):
        file = self.top / "fictional-stack.md"
        file.write_text("hidden", encoding="utf8")
        row = SimpleNamespace(name="fictional", kind="stack", org=True, status="tried", path=file)
        state = SimpleNamespace(note=None, warnings=[], visible=[row], hidden=set())
        self.use(patch.object(self.kit.stacks, "org_state", return_value=state))
        self.use(patch.object(self.kit.stacks, "show", side_effect=lambda *_: (0, file.read_text(encoding="utf8"), "")))
        self.steps[0] = "3"  # empty, game, synthetic organization stack

        def change(prompt):
            if prompt.startswith("Type CREATE"):
                file.write_text("hidden-changed", encoding="utf8")
        output = self.run_menu(before=change)
        self.assertFalse(self.dest.exists())
        self.assertNotIn("hidden", output)
        self.assertNotIn(self.kit.PROMPT, output)
        self.assertEqual(self.calls[-1].template, "stack-fictional")

    def test_lost_binding_before_apply(self):
        check = Mock(return_value=None)
        def lose(prompt):
            if prompt.startswith("Type CREATE"):
                check.side_effect = ValueError("lost binding")
        with self.assertRaisesRegex(ValueError, "lost binding"):
            self.run_menu(check=check, before=lose)
        self.assertFalse(any(a.apply for a in self.calls))
        self.assertFalse(self.dest.exists())
        with self.assertRaises(ValueError):
            self.run_menu(check=lambda: False)

    def test_partial_creation_is_not_success(self):
        def partial(*args):
            self.dest.mkdir()
            raise self.kit.project_folder.PartialCreation(self.dest)
        with patch.object(self.kit.project_folder, "create", partial):
            output = self.run_menu()
        self.assertIn("Inspect the reviewed destination", output)
        self.assertNotIn(self.kit.PROMPT, output)
        self.assertNotIn("Created  ", output)
        self.assertTrue(self.dest.is_dir())
        self.assertEqual(sum(bool(a.apply) for a in self.calls), 1)


if __name__ == "__main__":
    unittest.main()
