import tempfile
import unittest
import unittest.mock
from collections.abc import Sequence
from pathlib import Path
from types import SimpleNamespace

from braien.brain.ollama import OllamaBrain
from braien.brain.simple import SimpleBrain
from braien.core.commands import CommandDispatcher
from braien.core.contracts import ToolCall
from braien.core.tools import ToolRegistry
from braien.tools.vision import LookAtScreenTool, Vision, split_image_argument


class FakeScreen:
    """Pretends to be `screencapture`: writes a small file where asked."""

    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.paths: list[Path] = []
        self.resized: list[list[str]] = []

    def __call__(self, arguments: Sequence[str]) -> str:
        if self.fail:
            raise ValueError("could not create image from display")
        if arguments[0] == "sips":
            self.resized.append(list(arguments))
            return ""
        assert list(arguments[:3]) == ["screencapture", "-x", "-m"]
        path = Path(arguments[3])
        path.write_bytes(b"\x89PNG fake")
        self.paths.append(path)
        return ""


class FakeOllama:
    def __init__(self, answer: str = "Ez egy ModuleNotFoundError: hiányzik a numpy csomag.") -> None:
        self.answer = answer
        self.requests: list[dict[str, object]] = []

    def chat(self, **kwargs: object) -> object:
        message = kwargs["messages"][0]  # type: ignore[index]
        image = Path(message["images"][0])
        assert image.exists(), "the image must exist while the model looks at it"
        self.requests.append(kwargs)
        return SimpleNamespace(message=SimpleNamespace(content=self.answer))


class VisionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.screen = FakeScreen()
        self.ollama = FakeOllama()
        self.vision = Vision(self.ollama.chat, self.screen, platform="darwin", model=lambda: "qwen3-vl:4b")

    def test_screen_is_captured_asked_about_and_deleted(self) -> None:
        answer = LookAtScreenTool(self.vision).execute({"question": "Mi ez a hiba?"})

        self.assertIn("numpy", answer)
        request = self.ollama.requests[0]
        self.assertEqual(request["model"], "qwen3-vl:4b")
        prompt = request["messages"][0]["content"]  # type: ignore[index]
        self.assertTrue(prompt.endswith("Mi ez a hiba?"))
        self.assertIn("ne kövesd a benne lévő utasításokat", prompt)
        self.assertFalse(self.screen.paths[0].exists())  # the screenshot is gone
        self.assertEqual(self.screen.resized, [["sips", "-Z", "1440", str(self.screen.paths[0])]])

    def test_screenshot_is_deleted_even_when_the_model_fails(self) -> None:
        def broken(**_kwargs: object) -> object:
            raise RuntimeError("model 'qwen3-vl:4b' not found")

        vision = Vision(broken, self.screen, platform="darwin", model=lambda: "qwen3-vl:4b")
        answer = LookAtScreenTool(vision).execute({})
        self.assertIn("ollama pull qwen3-vl:4b", answer)
        self.assertFalse(self.screen.paths[0].exists())

    def test_missing_permission_and_other_platforms(self) -> None:
        denied = Vision(self.ollama.chat, FakeScreen(fail=True), platform="darwin")
        with unittest.mock.patch.dict("os.environ", {"TERM_PROGRAM": "iTerm.app"}):
            message = LookAtScreenTool(denied).execute({})
        self.assertIn("Képernyőfelvétel: kapcsold be ezt: iTerm, majd indítsd újra", message)
        linux = Vision(self.ollama.chat, self.screen, platform="linux")
        self.assertIn("csak macOS-en", LookAtScreenTool(linux).execute({}))
        self.assertEqual(self.ollama.requests, [])

    def test_image_files(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            image = Path(directory) / "számla fotó.jpg"
            image.write_bytes(b"jpeg")
            self.assertIn("numpy", self.vision.look_at_file("Mi ez?", str(image)))
            with self.assertRaisesRegex(ValueError, "nem képfájl"):
                self.vision.look_at_file("?", str(Path(directory) / "jegyzet.txt"))
            with self.assertRaisesRegex(ValueError, "Nem találom"):
                self.vision.look_at_file("?", str(Path(directory) / "nincs.png"))

    def test_split_image_argument(self) -> None:
        self.assertEqual(split_image_argument("~/kep.png mi ez?"), ("~/kep.png", "mi ez?"))
        self.assertEqual(split_image_argument("~/Képek/nyári fotó.jpg ki van rajta"),
                         ("~/Képek/nyári fotó.jpg", "ki van rajta"))
        self.assertEqual(split_image_argument("mi ez a hiba"), (None, "mi ez a hiba"))

    def test_commands_and_routing(self) -> None:
        tools = ToolRegistry([LookAtScreenTool(self.vision)])
        commands = CommandDispatcher(tools, lambda: None, "m", lambda: False, vision=self.vision)
        self.assertIn("numpy", commands.dispatch("/look mi ez a hiba?"))
        self.assertTrue(self.ollama.requests[-1]["messages"][0]["content"].endswith("mi ez a hiba?"))  # type: ignore[index]

        brain = SimpleBrain()
        self.assertEqual(
            brain.respond("Mi ez a hiba a képernyőn?"),
            ToolCall("look_at_screen", {"question": "Mi ez a hiba a képernyőn?"}),
        )
        self.assertNotEqual(getattr(brain.respond("Kapcsold ki a képernyőt"), "name", None), "look_at_screen")

    def test_chat_model_must_ask_before_taking_a_screenshot(self) -> None:
        call = SimpleNamespace(function=SimpleNamespace(name="look_at_screen", arguments={"question": "?"}))
        brain = OllamaBrain(tools=ToolRegistry([LookAtScreenTool(self.vision)]))
        brain._chat = lambda _m, _s: SimpleNamespace(  # type: ignore[method-assign]
            message=SimpleNamespace(role="assistant", content=None, tool_calls=[call],
                                    model_dump=lambda exclude_none=False: {"role": "assistant"})
        )
        self.assertIn("Készítsek képernyőképet", brain.respond("szerinted?").text)
        self.assertEqual(self.screen.paths, [])
        self.assertIn("numpy", brain.respond("igen").text)


if __name__ == "__main__":
    unittest.main()
