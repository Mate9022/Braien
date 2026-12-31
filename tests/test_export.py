import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from braien.brain.simple import SimpleBrain
from braien.core.contracts import ToolCall
from braien.tools.export import ExportDataTool, build_markdown
from braien.tools.habits import HabitStore
from braien.tools.notes import NoteStore
from braien.tools.profile import ProfileStore
from braien.tools.reminders import ReminderService, ReminderStore
from braien.tools.todos import TodoStore


class ExportTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.profile = ProfileStore(self.root / "profile.json")
        self.todos = TodoStore(self.root / "todos.json")
        self.habits = HabitStore(self.root / "habits.json")
        self.reminders = ReminderService(ReminderStore(self.root / "reminders.json"))
        self.notes = NoteStore(self.root / "notes.json")

    def test_markdown_contains_every_section(self) -> None:
        self.profile.set("name", "Mate")
        done = self.todos.add("tejet venni")
        self.todos.complete(str(done["id"]))
        self.todos.add("fogorvos\nhívása")
        self.habits.add("Napi séta")
        self.reminders.add(3600, "igyál vizet")
        self.reminders.add(3600, "vitamin", repeat="daily")
        self.notes.add("A wifi jelszó a hűtőn van")

        text = build_markdown(
            datetime.now().astimezone(), self.profile, self.todos, self.habits, self.reminders, self.notes
        )

        self.assertIn("- Megszólítás: Mate", text)
        self.assertIn("## Teendők (1 nyitott, 1 kész)", text)
        self.assertIn("- [ ] fogorvos hívása", text)  # newline flattened
        self.assertIn("- [x] tejet venni", text)
        self.assertIn("**Napi séta** □□□□□□□", text)
        self.assertIn("igyál vizet", text)
        self.assertIn("naponta", text)
        self.assertIn("A wifi jelszó a hűtőn van", text)

    def test_empty_export_and_file_written(self) -> None:
        out = self.root / "exports"
        tool = ExportDataTool(
            self.profile, self.todos, self.habits, self.reminders, self.notes, lambda: out
        )
        first = tool.execute({})
        second = tool.execute({})

        files = sorted(out.glob("brain-export-*.md"))
        self.assertEqual(len(files), 2)  # a second export never overwrites the first
        self.assertIn(str(files[0]), first + second)
        content = files[0].read_text(encoding="utf-8")
        self.assertIn("_Üres a teendőlista._", content)
        self.assertIn("_Nincs jegyzet._", content)

    def test_natural_request(self) -> None:
        self.assertEqual(SimpleBrain().respond("Exportáld az adataimat"), ToolCall("export_data"))


if __name__ == "__main__":
    unittest.main()
