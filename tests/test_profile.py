import tempfile
import unittest
from pathlib import Path

from braien.brain.simple import SimpleBrain
from braien.core.application import Assistant
from braien.core.tools import ToolRegistry
from braien.tools.profile import (
    ForgetPreferenceTool,
    GetProfileTool,
    ProfileStore,
    SetPreferenceTool,
)


class ProfileStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.store = ProfileStore(Path(self.temporary_directory.name) / "profile.json")

    def test_preferences_persist_and_shape_the_model_context(self) -> None:
        self.store.set("név", "Máté")
        self.store.set("style", "röviden")
        self.store.set("nyelv", "angolul")
        reopened = ProfileStore(self.store.path)

        self.assertEqual(reopened.read(), {
            "name": "Máté",
            "response_style": "concise",
            "language": "English",
        })
        prompt = reopened.prompt_instructions()
        self.assertIn("Máté", prompt)
        self.assertIn("tömör válaszokat kér", prompt)
        self.assertIn("English", prompt)

    def test_preferences_can_be_forgotten(self) -> None:
        self.store.set("name", "Mate")
        self.store.set("style", "detailed")

        self.assertTrue(self.store.forget("name"))
        self.assertTrue(self.store.forget("all"))
        self.assertEqual(self.store.read(), {})

    def test_rejects_unknown_or_unbounded_preferences(self) -> None:
        with self.assertRaises(ValueError):
            self.store.set("address", "home")
        with self.assertRaises(ValueError):
            self.store.set("name", "x" * 41)
        with self.assertRaises(ValueError):
            SetPreferenceTool(self.store).execute({"key": "language", "value": "Klingon"})

    def test_explicit_natural_language_updates_saved_name(self) -> None:
        tools = ToolRegistry(
            [
                SetPreferenceTool(self.store),
                GetProfileTool(self.store),
                ForgetPreferenceTool(self.store),
            ]
        )
        assistant = Assistant(SimpleBrain(), tools)

        answer = assistant.respond("Ezentúl szólíts Maténak.")

        self.assertIn("Maté", answer.text)
        self.assertEqual(self.store.read()["name"], "Maté")


if __name__ == "__main__":
    unittest.main()
