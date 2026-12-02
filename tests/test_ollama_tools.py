import unittest
import tempfile
from pathlib import Path
from types import SimpleNamespace

from braien.brain.ollama import OllamaBrain
from braien.core.contracts import VoiceEmotion
from braien.core.tools import ToolRegistry
from braien.tools.local_time import LocalTimeTool
from braien.tools.profile import ProfileStore


class FakeMessage:
    def __init__(self, content: str | None = None, tool_calls: list[object] | None = None) -> None:
        self.role = "assistant"
        self.content = content
        self.tool_calls = tool_calls or []

    def model_dump(self, exclude_none: bool = False) -> dict[str, object]:
        result: dict[str, object] = {"role": self.role, "tool_calls": self.tool_calls}
        if self.content is not None or not exclude_none:
            result["content"] = self.content
        return result


class OllamaToolLoopTests(unittest.TestCase):
    def test_diagnostics_report_local_model_status(self) -> None:
        brain = OllamaBrain(model="qwen-test")
        brain._client = SimpleNamespace(
            list=lambda: SimpleNamespace(models=[SimpleNamespace(model="qwen-test")])
        )  # type: ignore[assignment]

        report = brain.diagnostics()

        self.assertIn("Ollama szerver: elérhető", report)
        self.assertIn("Modell qwen-test: telepítve", report)

    def test_diagnostics_still_check_voice_when_ollama_is_offline(self) -> None:
        def offline() -> None:
            raise ConnectionError("not running")

        brain = OllamaBrain()
        brain._client = SimpleNamespace(list=offline)  # type: ignore[assignment]

        report = brain.diagnostics()

        self.assertIn("Ollama szerver: nem érhető el", report)
        self.assertIn("Piper csomag:", report)
        self.assertIn("Magyar hangmodell", report)

    def test_saved_profile_is_added_to_private_system_context(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            profile = ProfileStore(Path(directory) / "profile.json")
            profile.set("name", "Mate")
            brain = OllamaBrain(profile_store=profile)
            observed: list[list[dict[str, object]]] = []

            def chat(messages: list[dict[str, object]], _schemas: list[dict[str, object]]) -> object:
                observed.append(messages)
                return SimpleNamespace(message=FakeMessage("[[tone:neutral]]Szia!"))

            brain._chat = chat  # type: ignore[method-assign]
            brain.respond("Szia")

            self.assertIn("Mate", observed[0][0]["content"])

    def test_tool_result_is_sent_back_before_the_final_answer(self) -> None:
        tool_call = SimpleNamespace(
            function=SimpleNamespace(name="local_time", arguments={})
        )
        responses = [
            SimpleNamespace(message=FakeMessage(tool_calls=[tool_call])),
            SimpleNamespace(message=FakeMessage(content="Megnéztem a helyi időt.")),
        ]
        observed_messages: list[list[dict[str, object]]] = []

        def chat(messages: list[dict[str, object]], schemas: list[dict[str, object]]) -> object:
            observed_messages.append(messages)
            return responses.pop(0)

        brain = OllamaBrain(tools=ToolRegistry([LocalTimeTool()]))
        brain._chat = chat  # type: ignore[method-assign]

        result = brain.respond("Mennyi az idő?")

        self.assertEqual(result.text, "Megnéztem a helyi időt.")
        self.assertEqual(len(observed_messages), 2)
        tool_message = observed_messages[1][-1]
        self.assertEqual(tool_message["role"], "tool")
        self.assertRegex(tool_message["content"], r"Most \d{2}:\d{2} van\.")

    def test_hidden_tone_marker_is_returned_as_metadata(self) -> None:
        brain = OllamaBrain()
        result = brain._finish_turn(
            [],
            FakeMessage(content="Ha, ezen jót nevettem! [[tone:playful]]"),  # type: ignore[arg-type]
        )

        self.assertEqual(result.text, "Ha, ezen jót nevettem!")
        self.assertEqual(result.emotion, VoiceEmotion.PLAYFUL)
        self.assertEqual(brain._history[0][0]["content"], "Ha, ezen jót nevettem!")


if __name__ == "__main__":
    unittest.main()
