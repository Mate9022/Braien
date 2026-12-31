import queue
import unittest

from braien.core.focus_timer import FocusTimer
from braien.core.pomodoro import PomodoroSession


class PomodoroTests(unittest.TestCase):
    def test_pomodoro_automatically_alternates_focus_and_break(self) -> None:
        updates: queue.Queue[str] = queue.Queue()
        timer = FocusTimer()
        session = PomodoroSession(timer, updates.put)
        self.addCleanup(session.stop)

        session.start(work_seconds=1, break_seconds=1, cycles=2)
        first = updates.get(timeout=2)
        second = updates.get(timeout=2)
        third = updates.get(timeout=2)

        self.assertIn("szünet", first)
        self.assertIn("fókuszszakasz", second)
        self.assertIn("minden fókuszciklus kész", third)
        self.assertIsNone(session.status())

    def test_pomodoro_can_be_stopped_and_prevents_timer_overlap(self) -> None:
        timer = FocusTimer()
        session = PomodoroSession(timer)
        self.addCleanup(session.stop)
        session.start(work_seconds=120, break_seconds=30, cycles=2)

        self.assertIsNotNone(session.status())
        with self.assertRaisesRegex(ValueError, "Már fut"):
            timer.start(60, "másik")
        self.assertTrue(session.stop())
        self.assertIsNone(session.status())

    def test_pomodoro_rejects_invalid_cycle_counts(self) -> None:
        session = PomodoroSession(FocusTimer())
        with self.assertRaises(ValueError):
            session.start(cycles=13)


if __name__ == "__main__":
    unittest.main()
