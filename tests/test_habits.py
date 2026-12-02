import json
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from braien.tools.habits import (
    AddHabitTool,
    CompleteHabitTool,
    DeleteHabitTool,
    HabitStatsTool,
    HabitStore,
    ListHabitsTool,
)


class HabitStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.store = HabitStore(Path(self.temporary_directory.name) / "habits.json")

    def test_habits_persist_and_duplicate_names_are_rejected(self) -> None:
        habit = self.store.add("Napi séta")
        reopened = HabitStore(self.store.path)

        self.assertEqual(reopened.list_habits()[0]["name"], "Napi séta")
        with self.assertRaisesRegex(ValueError, "már szerepel"):
            reopened.add(" napi SÉTA ")

    def test_check_ins_are_idempotent_and_build_consecutive_streaks(self) -> None:
        habit = self.store.add("Olvasás")
        habit_id = str(habit["id"])
        today = date.today()

        self.store.check_in(habit_id, today - timedelta(days=2))
        self.store.check_in(habit_id, today - timedelta(days=1))
        first_today = self.store.check_in(habit_id, today)
        second_today = self.store.check_in(habit_id, today)

        self.assertEqual(first_today[0]["streak"], 3)
        self.assertFalse(first_today[1])
        self.assertTrue(second_today[1])
        self.assertEqual(len(self.store.read()[0]["completed_days"]), 3)

    def test_missed_day_breaks_streak_but_yesterday_counts_until_today(self) -> None:
        habit = self.store.add("Nyújtás")
        habit_id = str(habit["id"])
        today = date.today()
        self.store.check_in(habit_id, today - timedelta(days=3))
        self.store.check_in(habit_id, today - timedelta(days=1))

        self.assertEqual(self.store.list_habits(today)[0]["streak"], 1)
        self.assertFalse(self.store.list_habits(today)[0]["done_today"])

    def test_future_check_in_is_rejected(self) -> None:
        habit = self.store.add("Meditáció")

        with self.assertRaisesRegex(ValueError, "Jövőbeli"):
            self.store.check_in(str(habit["id"]), date.today() + timedelta(days=1))

    def test_tools_can_add_list_complete_and_delete(self) -> None:
        result = AddHabitTool(self.store).execute({"name": "Vízivás"})
        habit_id = result.rsplit(" ", 1)[-1].rstrip(".).")

        self.assertIn("Vízivás", ListHabitsTool(self.store).execute({}))
        self.assertIn("Kipipáltam", CompleteHabitTool(self.store).execute({"habit_id": habit_id}))
        self.assertIn("ma már kipipáltad", CompleteHabitTool(self.store).execute({"habit_id": habit_id}))
        self.assertIn("Töröltem", DeleteHabitTool(self.store).execute({"habit_id": habit_id}))


    def _backdate(self, habit_id: str, created_days_ago: int, done_days_ago: list[int]) -> None:
        data = json.loads(self.store.path.read_text(encoding="utf-8"))
        today = date.today()
        for item in data:
            if item["id"] == habit_id:
                item["created_at"] = (today - timedelta(days=created_days_ago)).isoformat() + "T08:00"
                item["completed_days"] = sorted(
                    (today - timedelta(days=offset)).isoformat() for offset in done_days_ago
                )
        self.store.path.write_text(json.dumps(data), encoding="utf-8")

    def test_stats_show_week_record_and_monthly_rate(self) -> None:
        habit = self.store.add("Napi séta")
        self._backdate(str(habit["id"]), 20, [0, 1, 2, 4, 5, 6, 7, 8, 9, 15])

        stats = self.store.stats()[0]
        self.assertEqual(stats["week"], [True, True, True, False, True, True, True])
        self.assertEqual(stats["streak"], 3)
        self.assertEqual(stats["longest_streak"], 6)
        self.assertEqual((stats["month_done"], stats["month_days"]), (10, 21))

        text = HabitStatsTool(self.store).execute({})
        self.assertIn("■■■□■■■  Napi séta", text)
        self.assertIn("rekord: 6", text)
        self.assertIn("21 napból 10 (48%)", text)

    def test_yesterday_can_be_checked_in_and_joins_the_streak(self) -> None:
        habit = self.store.add("Olvasás")
        habit_id = str(habit["id"])
        CompleteHabitTool(self.store).execute({"habit_id": habit_id})

        result = CompleteHabitTool(self.store).execute({"habit_id": habit_id, "yesterday": True})

        self.assertIn("Pótoltam a tegnapit", result)
        self.assertIn("2 napos sorozat", result)
        self.assertIn("tegnapra már", CompleteHabitTool(self.store).execute({"habit_id": habit_id, "yesterday": True}))

if __name__ == "__main__":
    unittest.main()
