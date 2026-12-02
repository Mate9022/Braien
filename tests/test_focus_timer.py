import threading
import unittest

from braien.core.focus_timer import FocusTimer, format_duration, parse_duration
from braien.tools.timer import StartTimerTool


class FocusTimerTests(unittest.TestCase):
    def test_parses_common_timer_formats(self) -> None:
        self.assertEqual(parse_duration("25m"), 1500)
        self.assertEqual(parse_duration("1h20m"), 4800)
        self.assertEqual(parse_duration("90s"), 90)
        self.assertEqual(parse_duration("5"), 300)

    def test_rejects_invalid_or_excessive_durations(self) -> None:
        for value in ("", "0s", "1m1m", "today", "9h"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_duration(value)

    def test_formats_duration_in_readable_units(self) -> None:
        self.assertEqual(format_duration(3661), "1 óra 1 perc 1 mp")
        self.assertEqual(format_duration(0), "0 mp")

    def test_timer_can_be_started_checked_and_cancelled(self) -> None:
        timer = FocusTimer()
        timer.start(120, "szünet")
        status = timer.status()

        self.assertEqual(status[0], "szünet")
        self.assertGreater(status[1], 0)
        self.assertTrue(timer.cancel())
        self.assertIsNone(timer.status())
        self.assertFalse(timer.cancel())

    def test_timer_notifies_when_it_expires(self) -> None:
        notified = threading.Event()
        labels: list[str] = []
        timer = FocusTimer(lambda label: (labels.append(label), notified.set()))
        timer.start(1, "tea")

        self.assertTrue(notified.wait(timeout=2.0))
        self.assertEqual(labels, ["tea"])
        self.assertIsNone(timer.status())

    def test_timer_tool_starts_named_focus_session(self) -> None:
        timer = FocusTimer()
        response = StartTimerTool(timer).execute(
            {"duration_seconds": 120, "label": "olvasás"}
        )
        self.addCleanup(timer.cancel)

        self.assertIn("2 perc", response)
        self.assertEqual(timer.status()[0], "olvasás")


if __name__ == "__main__":
    unittest.main()
