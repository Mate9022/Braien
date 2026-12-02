import tempfile
import json
import threading
from datetime import datetime, timedelta
import unittest
from pathlib import Path

from braien.tools.reminders import (
    AddReminderTool,
    CancelReminderTool,
    ListRemindersTool,
    ReminderService,
    ReminderStore,
    SnoozeReminderTool,
    parse_reminder_delay,
)


class ReminderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.store = ReminderStore(Path(self.temporary_directory.name) / "reminders.json")
        self.service = ReminderService(self.store, interval_seconds=0.05)
        self.addCleanup(self.service.stop)

    def test_parses_common_reminder_delays(self) -> None:
        self.assertEqual(parse_reminder_delay("20m"), 1200)
        self.assertEqual(parse_reminder_delay("1d2h"), 93600)
        self.assertEqual(parse_reminder_delay("3"), 180)

    def test_rejects_invalid_or_too_long_delays(self) -> None:
        for value in ("", "0s", "1m1m", "noon", "31d"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_reminder_delay(value)

    def test_reminders_persist_and_can_be_cancelled(self) -> None:
        reminder = self.service.add(120, "igyál vizet")
        reopened = ReminderStore(self.store.path)

        self.assertEqual(reopened.list_pending()[0]["text"], "igyál vizet")
        self.assertTrue(reopened.cancel(str(reminder["id"])))
        self.assertEqual(reopened.list_pending(), [])

    def test_service_notifies_when_a_reminder_is_due(self) -> None:
        notified = threading.Event()
        messages: list[str] = []
        service = ReminderService(
            self.store,
            lambda text: (messages.append(text), notified.set()),
            interval_seconds=0.05,
        )
        service.start()
        self.addCleanup(service.stop)
        service.add(1, "ideje nyújtózni")

        self.assertTrue(notified.wait(timeout=2.0))
        self.assertEqual(messages, ["ideje nyújtózni"])
        self.assertEqual(service.pending(), [])

    def test_reminder_tools_share_the_service(self) -> None:
        result = AddReminderTool(self.service).execute(
            {"delay_seconds": 90, "text": "állj fel"}
        )
        reminder_id = result.rsplit(" ", 1)[-1].rstrip(").")

        self.assertIn("állj fel", ListRemindersTool(self.service).execute({}))
        self.assertIn(
            "Töröltem",
            CancelReminderTool(self.service).execute({"reminder_id": reminder_id}),
        )

    def test_reminder_at_a_specific_time(self) -> None:
        result = AddReminderTool(self.service).execute(
            {"when": "holnap 9-kor", "text": "hívd fel anyát"}
        )
        self.assertIn("holnap 09:00", result)
        pending = self.service.pending()
        self.assertEqual(pending[0]["text"], "hívd fel anyát")
        self.assertIn("T09:00:00", pending[0]["due_at"])

    def test_unknown_time_phrase_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            AddReminderTool(self.service).execute({"when": "valamikor", "text": "x"})

    def _make_overdue(self, reminder_id: str) -> None:
        data = json.loads(self.store.path.read_text(encoding="utf-8"))
        for item in data:
            if item["id"] == reminder_id:
                past = datetime.now().astimezone() - timedelta(minutes=1)
                item["due_at"] = past.isoformat(timespec="seconds")
        self.store.path.write_text(json.dumps(data), encoding="utf-8")

    def test_repeating_reminder_fires_and_moves_to_the_next_day(self) -> None:
        reminder = self.store.add(60, "vitamin", repeat="daily")
        self._make_overdue(str(reminder["id"]))

        fired = self.store.mark_due()

        self.assertEqual([item["text"] for item in fired], ["vitamin"])
        pending = self.store.list_pending()
        self.assertEqual(len(pending), 1)
        next_due = datetime.fromisoformat(pending[0]["due_at"])
        self.assertGreater(next_due, datetime.now().astimezone() + timedelta(hours=23))
        self.assertEqual(self.store.mark_due(), [])

    def test_repeating_reminder_tool_reports_the_schedule(self) -> None:
        result = AddReminderTool(self.service).execute(
            {"when": "minden hétfőn 9-kor", "repeat": "weekly", "text": "heti jelentés"}
        )
        self.assertIn("minden hétfőn 09:00-kor", result)
        self.assertIn("minden hétfőn", ListRemindersTool(self.service).execute({}))
        with self.assertRaises(ValueError):
            AddReminderTool(self.service).execute({"when": "holnap 9-kor", "repeat": "yearly", "text": "x"})

    def test_snooze_repeats_the_last_delivered_reminder(self) -> None:
        notified = threading.Event()
        service = ReminderService(self.store, lambda _text: notified.set(), interval_seconds=0.05)
        service.start()
        self.addCleanup(service.stop)
        with self.assertRaises(ValueError):
            service.snooze(60)

        service.add(1, "állj fel")
        self.assertTrue(notified.wait(timeout=2.0))
        result = SnoozeReminderTool(service).execute({"delay_seconds": 300})

        self.assertIn("állj fel", result)
        self.assertEqual([item["text"] for item in service.pending()], ["állj fel"])

if __name__ == "__main__":
    unittest.main()
