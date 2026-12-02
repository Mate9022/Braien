import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from braien.core.when import describe_due, describe_repeat, find_schedule, find_when, next_occurrence


# Wednesday, 2 December 2026, 11:05 in Budapest.
NOW = datetime(2026, 12, 2, 11, 5, tzinfo=ZoneInfo("Europe/Budapest"))


def due(text: str) -> datetime:
    found = find_when(text, NOW)
    assert found is not None, text
    return found.due


class FindWhenTests(unittest.TestCase):
    def test_days_and_clock_times(self) -> None:
        self.assertEqual(due("holnap 9-kor"), datetime(2026, 12, 3, 9, 0, tzinfo=NOW.tzinfo))
        self.assertEqual(due("pénteken 14:30-kor"), datetime(2026, 12, 4, 14, 30, tzinfo=NOW.tzinfo))
        self.assertEqual(due("ma este 8-kor"), datetime(2026, 12, 2, 20, 0, tzinfo=NOW.tzinfo))
        self.assertEqual(due("délben"), datetime(2026, 12, 2, 12, 0, tzinfo=NOW.tzinfo))
        self.assertEqual(due("éjfélkor"), datetime(2026, 12, 3, 0, 0, tzinfo=NOW.tzinfo))
        self.assertEqual(due("hétfőn"), datetime(2026, 12, 7, 9, 0, tzinfo=NOW.tzinfo))

    def test_everyday_hungarian_afternoon_hours(self) -> None:
        self.assertEqual(due("ma 2-kor").hour, 14)
        self.assertEqual(due("holnap 3-kor").hour, 15)
        # Already past at 11:05, so "9-kor" today means the evening.
        self.assertEqual(due("ma 9-kor"), datetime(2026, 12, 2, 21, 0, tzinfo=NOW.tzinfo))

    def test_same_weekday_that_already_passed_moves_to_next_week(self) -> None:
        self.assertEqual(due("szerdán 10-kor"), datetime(2026, 12, 9, 10, 0, tzinfo=NOW.tzinfo))
        self.assertEqual(due("szerdán 12-kor"), datetime(2026, 12, 2, 12, 0, tzinfo=NOW.tzinfo))

    def test_english_forms(self) -> None:
        self.assertEqual(due("tomorrow at 9"), datetime(2026, 12, 3, 9, 0, tzinfo=NOW.tzinfo))
        self.assertEqual(due("friday 6pm"), datetime(2026, 12, 4, 18, 0, tzinfo=NOW.tzinfo))

    def test_relative_delays_and_plain_numbers_are_not_clock_times(self) -> None:
        for text in ("10 perc múlva", "2 óra múlva", "vegyél 5 tojást"):
            with self.subTest(text=text):
                self.assertIsNone(find_when(text, NOW))

    def test_past_time_today_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            find_when("ma délelőtt 10-kor", NOW)

    def test_description_is_friendly(self) -> None:
        self.assertEqual(describe_due(due("holnap 9-kor"), NOW), "holnap 09:00")
        self.assertEqual(describe_due(due("pénteken 14:30-kor"), NOW), "péntek (dec. 4.) 14:30")
        self.assertEqual(describe_due(due("szerdán 10-kor"), NOW), "dec. 9. (szerda) 10:00")


class ScheduleTests(unittest.TestCase):
    def test_repeating_phrases(self) -> None:
        cases = {
            "minden nap 8-kor": ("daily", datetime(2026, 12, 3, 8, 0, tzinfo=NOW.tzinfo)),
            "minden reggel 7-kor": ("daily", datetime(2026, 12, 3, 7, 0, tzinfo=NOW.tzinfo)),
            "minden hétfőn 9-kor": ("weekly", datetime(2026, 12, 7, 9, 0, tzinfo=NOW.tzinfo)),
            "hétköznaponként 7:30": ("weekdays", datetime(2026, 12, 3, 7, 30, tzinfo=NOW.tzinfo)),
            "every day at 8": ("daily", datetime(2026, 12, 3, 8, 0, tzinfo=NOW.tzinfo)),
            "holnap 9-kor": (None, datetime(2026, 12, 3, 9, 0, tzinfo=NOW.tzinfo)),
        }
        for text, (repeat, first) in cases.items():
            with self.subTest(text=text):
                schedule = find_schedule(text, NOW)
                assert schedule is not None
                self.assertEqual((schedule.repeat, schedule.due), (repeat, first))

    def test_minden_without_a_day_or_time_is_not_a_schedule(self) -> None:
        self.assertIsNone(find_schedule("minden rendben", NOW))

    def test_next_occurrence_skips_weekends_and_missed_days(self) -> None:
        friday = datetime(2026, 12, 4, 7, 30, tzinfo=NOW.tzinfo)
        self.assertEqual(
            next_occurrence(friday, "weekdays", friday),
            datetime(2026, 12, 7, 7, 30, tzinfo=NOW.tzinfo),
        )
        long_ago = datetime(2026, 11, 20, 8, 0, tzinfo=NOW.tzinfo)
        self.assertEqual(
            next_occurrence(long_ago, "daily", NOW),
            datetime(2026, 12, 3, 8, 0, tzinfo=NOW.tzinfo),
        )
        self.assertEqual(
            next_occurrence(datetime(2026, 11, 30, 9, 0, tzinfo=NOW.tzinfo), "weekly", NOW),
            datetime(2026, 12, 7, 9, 0, tzinfo=NOW.tzinfo),
        )

    def test_repeat_description(self) -> None:
        monday = datetime(2026, 12, 7, 9, 0, tzinfo=NOW.tzinfo)
        self.assertEqual(describe_repeat("weekly", monday), "minden hétfőn")
        self.assertEqual(describe_repeat("daily", monday), "naponta")


if __name__ == "__main__":
    unittest.main()
