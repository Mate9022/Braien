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

    def test_help_mentions_the_new_commands(self) -> None:
        response = SimpleBrain().respond("help")
        self.assertIsInstance(response, AssistantResponse)
        self.assertEqual(response.text, HELP_TEXT)
        self.assertIn("/remember", response.text)


if __name__ == "__main__":
    unittest.main()
