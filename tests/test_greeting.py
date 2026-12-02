import unittest
from datetime import datetime

from braien.core.greeting import startup_greeting


class GreetingTests(unittest.TestCase):
    def test_morning_greeting_lists_what_is_waiting(self) -> None:
        text = startup_greeting(
            datetime(2026, 12, 2, 8, 0), "Mate", open_todos=3, reminders_today=1, habits_left=2
        )
        self.assertEqual(
            text,
            "Jó reggelt, Mate! Ma 3 nyitott teendőd, 1 mai emlékeztetőd és "
            "2 kipipálatlan szokásod van. Részletek: /today.",
        )

    def test_empty_day_and_late_night(self) -> None:
        text = startup_greeting(datetime(2026, 12, 2, 1, 30))
        self.assertTrue(text.startswith("Még fent vagy? Szia!"))
        self.assertIn("tiszta lap", text)


if __name__ == "__main__":
    unittest.main()
