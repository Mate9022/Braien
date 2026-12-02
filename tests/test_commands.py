import tempfile
import unittest
from pathlib import Path
import re

from braien.core.commands import CommandDispatcher
from braien.core.focus_timer import FocusTimer
from braien.core.pomodoro import PomodoroSession
from braien.core.tools import ToolRegistry
from braien.tools.calculator import CalculatorTool
from braien.tools.conversions import ConvertUnitsTool
from braien.tools.current_date import CurrentDateTool
from braien.tools.habits import (
    AddHabitTool,
    CompleteHabitTool,
    DeleteHabitTool,
    HabitStatsTool,
    HabitStore,
    ListHabitsTool,
)
from braien.tools.local_time import LocalTimeTool
from braien.tools.notes import DeleteNoteTool, ListNotesTool, NoteStore, SaveNoteTool, SearchNotesTool
from braien.tools.profile import ForgetPreferenceTool, GetProfileTool, ProfileStore, SetPreferenceTool
from braien.tools.reminders import (
    AddReminderTool,
    CancelReminderTool,
    ListRemindersTool,
    ReminderService,
    ReminderStore,
    SnoozeReminderTool,
)
from braien.tools.timer import StartTimerTool
from braien.tools.todos import (
    AddTodoTool,
    CompleteTodoTool,
    DeleteTodoTool,
    ListTodosTool,
    TodoStore,
)
from braien.tools.world_time import WorldTimeTool


class CommandDispatcherTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        store = NoteStore(Path(self.temporary_directory.name) / "notes.json")
        todos = TodoStore(Path(self.temporary_directory.name) / "todos.json")
        habits = HabitStore(Path(self.temporary_directory.name) / "habits.json")
        profile = ProfileStore(Path(self.temporary_directory.name) / "profile.json")
        self.reminders = ReminderService(
            ReminderStore(Path(self.temporary_directory.name) / "reminders.json")
        )
        self.timer = FocusTimer()
        self.pomodoro = PomodoroSession(self.timer)
        self.tools = ToolRegistry(
            [
                LocalTimeTool(),
                CurrentDateTool(),
                WorldTimeTool(),
                CalculatorTool(),
                ConvertUnitsTool(),
                SaveNoteTool(store),
                ListNotesTool(store),
                SearchNotesTool(store),
                DeleteNoteTool(store),
                AddTodoTool(todos),
                ListTodosTool(todos),
                CompleteTodoTool(todos),
                DeleteTodoTool(todos),
                AddHabitTool(habits),
                ListHabitsTool(habits),
                CompleteHabitTool(habits),
                DeleteHabitTool(habits),
                HabitStatsTool(habits),
                StartTimerTool(self.timer),
                GetProfileTool(profile),
                SetPreferenceTool(profile),
                ForgetPreferenceTool(profile),
                AddReminderTool(self.reminders),
                ListRemindersTool(self.reminders),
                CancelReminderTool(self.reminders),
                SnoozeReminderTool(self.reminders),
            ]
        )
        self.clear_count = 0

        def clear_history() -> None:
            self.clear_count += 1

        self.dispatcher = CommandDispatcher(
            self.tools,
            clear_history,
            model="qwen3.5:2b",
            voice_enabled=lambda: True,
            timer=self.timer,
            pomodoro=self.pomodoro,
            diagnostics=lambda: "Minden rendben.",
            reminders=self.reminders,
        )
        self.addCleanup(self.timer.cancel)

    def test_local_clock_and_date_commands(self) -> None:
        self.assertRegex(self.dispatcher.dispatch("/time"), r"Most \d{2}:\d{2} van\.")
        self.assertIn("Ma ", self.dispatcher.dispatch("/date"))

    def test_calculator_and_usage_help(self) -> None:
        self.assertEqual(self.dispatcher.dispatch("/calc (23 + 19) * 2"), "(23 + 19) * 2 = 84")
        self.assertIn("Használat", self.dispatcher.dispatch("/calc"))

    def test_convert_and_daily_brief_commands(self) -> None:
        self.assertEqual(self.dispatcher.dispatch("/convert 5 km mi"), "5 km = 3.1069 mi")
        brief = self.dispatcher.dispatch("/today")
        self.assertIn("Mai áttekintés", brief)
        self.assertIn("Helyi idő", brief)

    def test_world_time_command_handles_multiple_zones(self) -> None:
        result = self.dispatcher.dispatch("/worldtime Europe/Budapest America/New_York")

        self.assertIn("Europe/Budapest:", result)
        self.assertIn("America/New_York:", result)

    def test_notes_can_be_saved_searched_listed_and_deleted(self) -> None:
        saved = self.dispatcher.dispatch("/remember pénteken találkozó")
        note_id = saved.rsplit(" ", 1)[-1].rstrip(").")

        self.assertIn(note_id, self.dispatcher.dispatch("/find PÉNTEKEN"))
        self.assertIn("pénteken találkozó", self.dispatcher.dispatch("/notes"))
        self.assertIn("Töröltem", self.dispatcher.dispatch(f"/delete {note_id}"))
        self.assertIn("Nincs még", self.dispatcher.dispatch("/notes"))

    def test_clear_status_help_and_unknown_commands(self) -> None:
        help_text = self.dispatcher.dispatch("/help")
        self.assertIn("/calc", help_text)
        self.assertIn("/todo", help_text)
        self.assertIn("/habit", help_text)
        self.assertIn("/timer", help_text)
        self.assertIn("/pomodoro", help_text)
        self.assertIn("/doctor", help_text)
        self.assertIn("/profile", help_text)
        self.assertIn("/remind", help_text)
        self.assertEqual(self.dispatcher.dispatch("/doctor"), "Minden rendben.")
        self.assertEqual(self.dispatcher.dispatch("/clear"), "Töröltem a beszélgetés előzményeit.")
        self.assertEqual(self.clear_count, 1)
        self.assertIn("qwen3.5:2b", self.dispatcher.dispatch("/status"))
        self.assertIn("bekapcsolva", self.dispatcher.dispatch("/status"))
        self.assertIsNone(self.dispatcher.dispatch("hello there"))

    def test_todo_commands_add_list_complete_and_delete(self) -> None:
        added = self.dispatcher.dispatch("/todo add hívd fel Annát")
        todo_id = re.search(r"azonosító: ([a-f0-9]+)", added).group(1)

        self.assertIn("hívd fel Annát", self.dispatcher.dispatch("/todo"))
        self.assertIn("Készre jelöltem", self.dispatcher.dispatch(f"/todo done {todo_id}"))
        self.assertIn("Nincs nyitott", self.dispatcher.dispatch("/todo"))
        self.assertIn("✓", self.dispatcher.dispatch("/todo all"))
        self.assertIn("Töröltem", self.dispatcher.dispatch(f"/todo delete {todo_id}"))

    def test_habit_commands_add_list_check_in_and_delete(self) -> None:
        added = self.dispatcher.dispatch("/habit add napi séta")
        habit_id = re.search(r"azonosító: ([a-f0-9]+)", added).group(1)

        self.assertIn("napi séta", self.dispatcher.dispatch("/habit"))
        self.assertIn("Kipipáltam", self.dispatcher.dispatch(f"/habit done {habit_id}"))
        self.assertIn("1 napos sorozat", self.dispatcher.dispatch("/habit list"))
        self.assertIn("ma már kipipáltad", self.dispatcher.dispatch(f"/habit done {habit_id}"))
        self.assertIn("Töröltem", self.dispatcher.dispatch(f"/habit delete {habit_id}"))

    def test_daily_brief_includes_habits_when_the_user_tracks_them(self) -> None:
        added = self.dispatcher.dispatch("/habit add olvasás")

        self.assertIn("azonosító", added)
        self.assertIn("Szokások (mai állapot)", self.dispatcher.dispatch("/today"))

    def test_focus_timer_commands_start_report_and_stop(self) -> None:
        self.assertIn("1 óra 20 perc", self.dispatcher.dispatch("/timer 1h20m"))
        self.assertIn("van hátra", self.dispatcher.dispatch("/timer status"))
        self.assertIn("Már fut", self.dispatcher.dispatch("/timer 5m"))
        self.assertEqual(self.dispatcher.dispatch("/timer stop"), "Leállítottam az időzítőt.")
        self.assertIn("Használj például", self.dispatcher.dispatch("/timer someday"))

    def test_pomodoro_commands_start_report_and_stop(self) -> None:
        started = self.dispatcher.dispatch("/pomodoro start 25m 5m 3")

        self.assertIn("3 ciklus", started)
        self.assertIn("Pomodoro: fókusz 1/3", self.dispatcher.dispatch("/pomodoro status"))
        self.assertIn("Pomodoro fut", self.dispatcher.dispatch("/timer 3m"))
        self.assertEqual(
            self.dispatcher.dispatch("/pomodoro stop"),
            "Leállítottam a Pomodoro-menetet.",
        )

    def test_profile_commands_store_show_and_forget_preferences(self) -> None:
        self.assertIn("Mate", self.dispatcher.dispatch("/profile name Mate"))
        self.assertIn("Megszólítás: Mate", self.dispatcher.dispatch("/profile"))
        self.assertIn("concise", self.dispatcher.dispatch("/profile style röviden"))
        self.assertIn("Töröltem", self.dispatcher.dispatch("/profile forget name"))

    def test_reminder_commands_add_list_and_cancel(self) -> None:
        added = self.dispatcher.dispatch("/remind 20m igyál vizet")
        reminder_id = re.search(r"azonosító: ([a-f0-9]+)", added).group(1)

        self.assertIn("igyál vizet", self.dispatcher.dispatch("/reminders"))
        self.assertIn("Töröltem", self.dispatcher.dispatch(f"/reminders cancel {reminder_id}"))
        self.assertIn("Nincs függőben", self.dispatcher.dispatch("/reminders"))


    def test_remind_command_accepts_a_clock_time(self) -> None:
        added = self.dispatcher.dispatch("/remind holnap 9:00 hívd fel anyát")
        self.assertIn("holnap 09:00", added)
        self.assertIn("hívd fel anyát", self.dispatcher.dispatch("/reminders"))
        self.assertIn("Nem állítottam be", self.dispatcher.dispatch("/remind valamikor x"))

    def test_remind_command_accepts_a_repeating_schedule_and_snooze_needs_a_fired_reminder(self) -> None:
        added = self.dispatcher.dispatch("/remind minden nap 8:00 vitamin")
        self.assertIn("naponta 08:00-kor", added)
        self.assertIn("Még nem jelzett", self.dispatcher.dispatch("/snooze"))

    def test_habit_stats_and_yesterday_commands(self) -> None:
        added = self.dispatcher.dispatch("/habit add olvasás")
        habit_id = re.search(r"azonosító: ([a-f0-9]+)", added).group(1)
        self.assertIn("Pótoltam", self.dispatcher.dispatch(f"/habit done {habit_id} tegnap"))
        self.assertIn("□  olvasás", self.dispatcher.dispatch("/habit stats"))
        self.assertIn("Használat", self.dispatcher.dispatch(f"/habit done {habit_id} holnap"))

if __name__ == "__main__":
    unittest.main()
