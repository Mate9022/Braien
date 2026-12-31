import unittest

from braien.core.commands import HELP_TEXT
from braien.core.contracts import AssistantResponse, ToolCall
from braien.brain.simple import SimpleBrain


class SimpleBrainTests(unittest.TestCase):
    def test_natural_date_questions_use_local_date_tool(self) -> None:
        brain = SimpleBrain()
        self.assertEqual(brain.respond("Milyen dátum van ma?"), ToolCall("current_date"))
        self.assertEqual(brain.respond("What is the date today?"), ToolCall("current_date"))

    def test_explicit_todo_and_timer_requests_use_local_tools(self) -> None:
        brain = SimpleBrain()

        self.assertEqual(
            brain.respond("Írd fel teendőnek, hogy holnap hívjam fel a fogorvost."),
            ToolCall("add_todo", {"text": "holnap hívjam fel a fogorvost"}),
        )
        self.assertEqual(
            brain.respond("Mutasd a teendőimet."),
            ToolCall("list_todos", {"include_completed": False}),
        )
        self.assertEqual(
            brain.respond("Indíts egy 20 másodperces fókuszidőzítőt."),
            ToolCall("start_timer", {"duration_seconds": 20, "label": "fókusz"}),
        )

    def test_natural_unit_conversion_uses_the_conversion_tool(self) -> None:
        self.assertEqual(
            SimpleBrain().respond("Váltsd át 5 km-t mérföldre."),
            ToolCall("convert_units", {"value": "5", "from_unit": "km-t", "to_unit": "mérföldre"}),
        )

    def test_world_time_question_uses_the_requested_timezone(self) -> None:
        self.assertEqual(
            SimpleBrain().respond("Mennyi az idő Londonban?"),
            ToolCall("world_time", {"timezone": "Europe/London"}),
        )

    def test_natural_reminder_request_keeps_its_message(self) -> None:
        self.assertEqual(
            SimpleBrain().respond("Emlékeztess 10 perc múlva, hogy igyak vizet."),
            ToolCall("add_reminder", {"delay_seconds": 600, "text": "igyak vizet"}),
        )

    def test_reminder_at_a_specific_time_keeps_the_phrase_and_message(self) -> None:
        brain = SimpleBrain()
        self.assertEqual(
            brain.respond("Emlékeztess holnap 9-kor, hogy hívjam fel anyát."),
            ToolCall("add_reminder", {"when": "holnap 9-kor", "text": "hívjam fel anyát"}),
        )
        self.assertEqual(
            brain.respond("Emlékeztess, hogy pénteken 14:30-kor adjam le a beadandót"),
            ToolCall("add_reminder", {"when": "pénteken 14:30-kor", "text": "adjam le a beadandót"}),
        )
        self.assertEqual(
            brain.respond("Remind me tomorrow at 9 to call mom"),
            ToolCall("add_reminder", {"when": "tomorrow at 9", "text": "call mom"}),
        )

    def test_repeating_reminders_and_snooze(self) -> None:
        brain = SimpleBrain()
        self.assertEqual(
            brain.respond("Emlékeztess minden nap 8-kor, hogy vegyem be a vitamint"),
            ToolCall(
                "add_reminder",
                {"when": "minden nap 8-kor", "text": "vegyem be a vitamint", "repeat": "daily"},
            ),
        )
        self.assertEqual(brain.respond("szundi"), ToolCall("snooze_reminder", {"delay_seconds": 600}))
        self.assertEqual(
            brain.respond("Szundi még 15 percet"),
            ToolCall("snooze_reminder", {"delay_seconds": 900}),
        )

    def test_habit_stats_question(self) -> None:
        self.assertEqual(SimpleBrain().respond("Hogy állok a szokásaimmal?"), ToolCall("habit_stats"))

    def test_explicit_habit_requests_use_local_tools(self) -> None:
        brain = SimpleBrain()

        self.assertEqual(
            brain.respond("Adj hozzá egy szokást: napi séta."),
            ToolCall("add_habit", {"name": "napi séta"}),
        )
        self.assertEqual(
            brain.respond("Mutasd a szokásaimat."),
            ToolCall("list_habits"),
        )
        self.assertEqual(
            brain.respond("Jelöld késznek a szokást a1b2c3d4."),
            ToolCall("complete_habit", {"habit_id": "a1b2c3d4"}),
        )
        self.assertEqual(
            SimpleBrain().respond("Remind me in 2 hours to stretch."),
            ToolCall("add_reminder", {"delay_seconds": 7200, "text": "stretch"}),
        )

    def test_explicit_profile_requests_use_local_preference_tools(self) -> None:
        brain = SimpleBrain()

        self.assertEqual(
            brain.respond("Ezentúl szólíts Maténak."),
            ToolCall("set_preference", {"key": "name", "value": "Maté"}),
        )
        self.assertEqual(
            brain.respond("Mostantól válaszolj tömören."),
            ToolCall("set_preference", {"key": "response_style", "value": "concise"}),
        )
        self.assertEqual(
            brain.respond("Mutasd a profilomat."),
            ToolCall("get_profile"),
        )

    def test_local_time_question_with_extra_word_is_not_a_timezone(self) -> None:
        brain = SimpleBrain()
        self.assertEqual(brain.respond("Mennyi az idő most?"), ToolCall("local_time"))
        self.assertEqual(brain.respond("Hány óra van most"), ToolCall("local_time"))

    def test_world_time_understands_hungarian_city_forms_and_iana_zones(self) -> None:
        brain = SimpleBrain()
        self.assertEqual(
            brain.respond("Mennyi az idő Tokióban?"),
            ToolCall("world_time", {"timezone": "Asia/Tokyo"}),
        )
        self.assertEqual(
            brain.respond("Hány óra van Moszkvában?"),
            ToolCall("world_time", {"timezone": "Europe/Moscow"}),
        )
        self.assertEqual(
            brain.respond("Mennyi az idő Asia/Tokyo"),
            ToolCall("world_time", {"timezone": "Asia/Tokyo"}),
        )

    def test_ordinary_phrases_with_hivj_do_not_change_the_name(self) -> None:
        brain = SimpleBrain()
        for message in ("hívj meg", "hívj anyának", "Hívj fel anyát"):
            with self.subTest(message=message):
                result = brain.respond(message)
                self.assertNotEqual(getattr(result, "name", None), "set_preference")

    def test_help_mentions_the_new_commands(self) -> None:
        response = SimpleBrain().respond("help")
        self.assertIsInstance(response, AssistantResponse)
        self.assertEqual(response.text, HELP_TEXT)
        self.assertIn("/remember", response.text)


if __name__ == "__main__":
    unittest.main()
