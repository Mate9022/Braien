import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from braien.brain.simple import SimpleBrain
from braien.core.contracts import ToolCall
from braien.core.greeting import startup_greeting
from braien.tools.profile import GetProfileTool, ProfileStore, SetPreferenceTool


class PersonaTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.profile = ProfileStore(Path(temporary.name) / "profile.json")

    def test_jarvis_persona_changes_prompt_and_address(self) -> None:
        self.profile.set("name", "Mate")
        self.assertEqual(self.profile.address(), "Mate")

        reply = SetPreferenceTool(self.profile).execute({"key": "persona", "value": "Jarvis"})
        self.assertIn("uram", reply)
        self.assertEqual(self.profile.address(), "uram")
        self.assertIn("JARVIS-stílusban", self.profile.prompt_instructions())
        self.assertIn("Személyiség: jarvis", GetProfileTool(self.profile).execute({}))
        self.assertEqual(
            startup_greeting(datetime(2026, 12, 2, 8, 0), self.profile.address()),
            "Jó reggelt, uram! Mára tiszta lap: nincs nyitott teendő vagy emlékeztető.",
        )

        self.profile.set("persona", "alap")
        self.assertEqual(self.profile.address(), "Mate")
        self.assertNotIn("JARVIS", self.profile.prompt_instructions())

    def test_unknown_persona_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            self.profile.set("persona", "terminator")

    def test_natural_requests(self) -> None:
        brain = SimpleBrain()
        for message in ("Legyél olyan, mint Jarvis!", "Viselkedj úgy, mint a Jarvis", "Kapcsold be a Jarvis módot"):
            with self.subTest(message=message):
                self.assertEqual(
                    brain.respond(message), ToolCall("set_preference", {"key": "persona", "value": "jarvis"})
                )
        for message in ("Legyél újra a régi", "Ne legyél Jarvis", "Kapcsold ki a Jarvis módot"):
            with self.subTest(message=message):
                self.assertEqual(
                    brain.respond(message), ToolCall("set_preference", {"key": "persona", "value": "default"})
                )
        self.assertNotIsInstance(brain.respond("Mesélj a Jarvisról"), ToolCall)


if __name__ == "__main__":
    unittest.main()
