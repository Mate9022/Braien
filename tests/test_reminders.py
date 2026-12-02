import tempfile
import threading
import unittest
from pathlib import Path

from braien.tools.reminders import (
    AddReminderTool,
    CancelReminderTool,
    ListRemindersTool,
    ReminderService,
    ReminderStore,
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

if __name__ == "__main__":
    unittest.main()
