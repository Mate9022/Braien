import unittest
from datetime import date

from braien.brain.simple import SimpleBrain
from braien.core.contracts import ToolCall
from braien.tools.countdown import CountdownTool, easter, resolve_target


TODAY = date(2026, 12, 2)


class CountdownTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tool = CountdownTool(lambda: TODAY)

    def test_easter_dates(self) -> None:
        self.assertEqual(easter(2024), date(2024, 3, 31))
        self.assertEqual(easter(2025), date(2025, 4, 20))
        self.assertEqual(easter(2026), date(2026, 4, 5))
        self.assertEqual(easter(2027), date(2027, 3, 28))

    def test_holidays_with_hungarian_suffixes(self) -> None:
        self.assertEqual(resolve_target("karácsonyig", TODAY)[1], date(2026, 12, 24))
        self.assertEqual(resolve_target("Húsvétig", TODAY)[1], date(2027, 3, 28))
        self.assertEqual(resolve_target("pünkösd", TODAY)[1], date(2027, 5, 16))
        self.assertEqual(resolve_target("anyák napjáig", TODAY)[1], date(2027, 5, 2))
        # Already passed this year, so next year's date is used.
        self.assertEqual(resolve_target("augusztus 20", TODAY)[1], date(2027, 8, 20))

    def test_written_dates(self) -> None:
        self.assertEqual(resolve_target("2027-06-15-ig", TODAY)[1], date(2027, 6, 15))
        self.assertEqual(resolve_target("június 15-ig", TODAY)[1], date(2027, 6, 15))
        self.assertEqual(resolve_target("dec. 31.", TODAY)[1], date(2026, 12, 31))
        with self.assertRaises(ValueError):
            resolve_target("a fizetés", TODAY)

    def test_friendly_answer(self) -> None:
        self.assertEqual(
            self.tool.execute({"target": "karácsony"}),
            "Karácsonyig még 22 nap van (2026. december 24., csütörtök) – 3 hét és 1 nap.",
        )
        self.assertIn("holnap", self.tool.execute({"target": "2026-12-03"}))
        self.assertTrue(self.tool.execute({"target": "2026-12-02"}).startswith("Ma van!"))
        self.assertIn("már elmúlt", self.tool.execute({"target": "2026-11-30"}))

    def test_natural_questions_route_to_the_tool(self) -> None:
        brain = SimpleBrain()
        self.assertEqual(
            brain.respond("Hány nap van még karácsonyig?"),
            ToolCall("countdown", {"target": "karácsonyig"}),
        )
        self.assertEqual(
            brain.respond("Hány nap múlva lesz húsvét?"),
            ToolCall("countdown", {"target": "húsvét"}),
        )
        self.assertEqual(
            brain.respond("How many days until Christmas?"),
            ToolCall("countdown", {"target": "christmas"}),
        )
        # Unknown targets are left for the chat model.
        self.assertNotIsInstance(brain.respond("Mennyi van még a fizetésig?"), ToolCall)


if __name__ == "__main__":
    unittest.main()
