import json
import tempfile
import unittest
from collections.abc import Sequence
from pathlib import Path
from types import SimpleNamespace

from braien.brain.ollama import OllamaBrain
from braien.brain.simple import SimpleBrain
from braien.core.contracts import ToolCall
from braien.core.protocols import (
    DEFAULT_PROTOCOLS,
    ProtocolRunner,
    ProtocolStore,
    RunProtocolTool,
    normalize,
)
from braien.core.tools import ToolRegistry
from braien.tools.mac import MacController, MediaControlTool, OpenAppTool, SetVolumeTool
from braien.tools.todos import DeleteTodoTool, TodoStore


class FakeRunner:
    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    def __call__(self, arguments: Sequence[str]) -> str:
        self.calls.append(list(arguments))
        return ""


class ProtocolTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.mac_calls = FakeRunner()
        mac = MacController(self.mac_calls, platform="darwin")
        self.tools = ToolRegistry(
            [
                OpenAppTool(mac),
                SetVolumeTool(mac),
                MediaControlTool(mac),
                DeleteTodoTool(TodoStore(self.root / "todos.json")),
            ]
        )
        self.store = ProtocolStore(self.tools, self.root / "protocols.json")
        self.commands: list[str] = []
        self.runner = ProtocolRunner(self.store, self.tools, self._dispatch, name=lambda: "Mate")
        self.tools.register(RunProtocolTool(self.runner))

    def _dispatch(self, command: str) -> str | None:
        self.commands.append(command)
        if command.startswith("/timer"):
            return "Pomodoro fut. Állítsd le a /pomodoro stop paranccsal."
        return f"OK: {command}" if command.startswith("/") else None

    def _write(self, protocols: list[dict[str, object]]) -> None:
        self.store.path.write_text(json.dumps(protocols, ensure_ascii=False), encoding="utf-8")

    def test_phrases_are_normalized(self) -> None:
        for text in (
            "munka mód",
            "Munka mód!",
            "Brain, indítsd el a munka módot",
            "indítsd a munka mód protokollt",
            "Kapcsold be a munka módot, Brain.",
            "jarvis, run munka mód protocol",
        ):
            with self.subTest(text=text):
                self.assertEqual(normalize(text), "munka mód")

    def test_default_protocols_are_valid(self) -> None:
        protocols, problems = self.store.load()
        self.assertEqual(problems, [])
        self.assertEqual([p.name for p in protocols], [p["name"] for p in DEFAULT_PROTOCOLS])
        self.assertEqual(self.store.find("Jó éjszakát!").name, "jó éjt")  # type: ignore[union-attr]
        self.assertIsNone(self.store.find("Jó éjt, és mesélj valamit"))

    def test_running_a_protocol_reports_each_step(self) -> None:
        result = self.runner.run("munka mód")

        self.assertEqual(
            result.splitlines(),
            [
                "▶ Munka mód protokoll",
                "Munka mód indul. Koncentráljunk, Mate.",
                "✓ Hangerő: 30%.",
                "✓ Megnyitottam: Visual Studio Code.",
                "✓ OK: /pomodoro start 25m 5m 4",
                "✓ OK: /todo",
                "Minden lépés kész.",
            ],
        )
        self.assertEqual(
            self.mac_calls.calls,
            [["osascript", "-e", "set volume output volume 30"], ["open", "-a", "Visual Studio Code"]],
        )

    def test_failed_steps_are_marked_and_the_rest_still_runs(self) -> None:
        result = self.runner.run("szünet")
        self.assertIn("✗ Pomodoro fut", result)
        self.assertIn("✓ OK: /pomodoro stop", result)
        self.assertIn("2/3 lépés sikerült.", result)
        self.assertTrue(result.splitlines()[-2].startswith("Tíz perc szünet"))

    def test_missing_name_is_dropped_cleanly(self) -> None:
        runner = ProtocolRunner(self.store, self.tools, self._dispatch)
        self.assertIn("Jó éjt! Holnap is itt leszek.", runner.run("jó éjt"))

    def test_unsafe_protocols_are_rejected(self) -> None:
        self._write(
            [
                {"name": "takarítás", "steps": [{"tool": "delete_todo", "arguments": {"todo_id": "x"}}]},
                {"name": "végtelen", "steps": [{"tool": "run_protocol", "arguments": {"name": "végtelen"}}]},
                {"name": "felejtés", "steps": [{"command": "/clear"}]},
                {"name": "titok", "steps": [{"tool": "shell", "arguments": {"cmd": "rm -rf ~"}}]},
                {"name": "kétféle", "steps": [{"say": "a", "command": "/todo"}]},
                {"name": "jó", "aliases": ["oké"], "steps": [{"say": "Rendben."}]},
                {"name": "másik", "aliases": ["oké"], "steps": [{"say": "Ütközés."}]},
            ]
        )
        protocols, problems = self.store.load()

        self.assertEqual([p.name for p in protocols], ["jó"])
        self.assertEqual(len(problems), 6)
        self.assertIn("törlő eszközt", problems[0])
        self.assertIn("tiltott eszközt", problems[1])
        self.assertIn("tiltott parancsot", problems[2])
        self.assertIn("foglalt", problems[5])
        self.assertIn("Hibás, ezért kihagyott", self.runner.describe())

    def test_edit_writes_the_defaults_for_editing(self) -> None:
        path = self.runner.edit_path()
        self.assertEqual(json.loads(path.read_text(encoding="utf-8"))[0]["name"], "munka mód")
        self.assertIn("saját fájl", self.runner.describe())

    def test_router_runs_known_protocols_only(self) -> None:
        brain = SimpleBrain(protocols=self.store)
        self.assertEqual(
            brain.respond("Brain, indítsd el a munka módot!"),
            ToolCall("run_protocol", {"name": "munka mód"}),
        )
        self.assertEqual(brain.respond("Jó reggelt!"), ToolCall("run_protocol", {"name": "jó reggelt"}))
        self.assertNotEqual(getattr(brain.respond("indítsd el a rakétát"), "name", None), "run_protocol")

    def test_chat_model_must_ask_before_running_a_protocol(self) -> None:
        call = SimpleNamespace(function=SimpleNamespace(name="run_protocol", arguments={"name": "jó éjt"}))
        brain = OllamaBrain(tools=self.tools)
        brain._chat = lambda _m, _s: SimpleNamespace(  # type: ignore[method-assign]
            message=SimpleNamespace(role="assistant", content=None, tool_calls=[call],
                                    model_dump=lambda exclude_none=False: {"role": "assistant"})
        )

        question = brain.respond("altatnál?")
        self.assertIn("Elindítsam a(z) „jó éjt” protokollt?", question.text)
        self.assertEqual(self.mac_calls.calls, [])
        self.assertIn("▶ Jó éjt protokoll", brain.respond("igen").text)


if __name__ == "__main__":
    unittest.main()
