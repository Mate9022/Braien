import unittest
from collections.abc import Sequence

from braien.tools.mac import (
    MacController,
    MediaControlTool,
    OpenAppTool,
    RunShortcutTool,
    SetVolumeTool,
)


class FakeRunner:
    def __init__(self, fail: bool = False) -> None:
        self.calls: list[list[str]] = []
        self.fail = fail

    def __call__(self, arguments: Sequence[str]) -> str:
        self.calls.append(list(arguments))
        if self.fail:
            raise ValueError("Unable to find application")
        return ""


class MacControllerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.runner = FakeRunner()
        self.mac = MacController(self.runner, platform="darwin")

    def test_open_app_uses_a_fixed_command_without_a_shell(self) -> None:
        self.assertEqual(OpenAppTool(self.mac).execute({"app": "Visual Studio Code"}), "Megnyitottam: Visual Studio Code.")
        self.assertEqual(self.runner.calls, [["open", "-a", "Visual Studio Code"]])

    def test_dangerous_app_names_are_rejected_before_running(self) -> None:
        for name in ("Safari; rm -rf ~", "$(reboot)", "a\nb", "", "x" * 61):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.mac.open_app(name)
        self.assertEqual(self.runner.calls, [])

    def test_missing_app_gives_a_friendly_error(self) -> None:
        mac = MacController(FakeRunner(fail=True), platform="darwin")
        with self.assertRaisesRegex(ValueError, "Nem találtam ilyen alkalmazást"):
            mac.open_app("Nincsilyen")

    def test_volume(self) -> None:
        self.assertEqual(SetVolumeTool(self.mac).execute({"level": 30}), "Hangerő: 30%.")
        self.assertEqual(self.runner.calls[-1], ["osascript", "-e", "set volume output volume 30"])
        for level in (-1, 101, True):
            with self.subTest(level=level), self.assertRaises(ValueError):
                self.mac.set_volume(level)  # type: ignore[arg-type]

    def test_media_only_talks_to_a_running_player(self) -> None:
        result = MediaControlTool(self.mac).execute({"action": "pause", "player": "Spotify"})
        self.assertIn("Megállítottam", result)
        script = self.runner.calls[-1][2]
        self.assertEqual(
            script, 'if application "Spotify" is running then tell application "Spotify" to pause'
        )
        with self.assertRaises(ValueError):
            self.mac.media("pause", 'Music" to quit --')
        with self.assertRaises(ValueError):
            self.mac.media("format disk")

    def test_shortcuts(self) -> None:
        self.assertIn("Ne zavarjanak", RunShortcutTool(self.mac).execute({"name": "Ne zavarjanak"}))
        self.assertEqual(self.runner.calls[-1], ["shortcuts", "run", "Ne zavarjanak"])
        with self.assertRaises(ValueError):
            self.mac.run_shortcut('bad"name')

    def test_other_platforms_are_refused(self) -> None:
        linux = MacController(self.runner, platform="linux")
        with self.assertRaisesRegex(ValueError, "csak macOS-en"):
            linux.set_volume(10)
        self.assertEqual(self.runner.calls, [])



class MacCommandTests(unittest.TestCase):
    def test_slash_commands_build_the_right_tool_calls(self) -> None:
        from braien.core.commands import CommandDispatcher
        from braien.core.tools import ToolRegistry

        runner = FakeRunner()
        mac = MacController(runner, platform="darwin")
        tools = ToolRegistry([OpenAppTool(mac), SetVolumeTool(mac), MediaControlTool(mac), RunShortcutTool(mac)])
        commands = CommandDispatcher(tools, lambda: None, "m", lambda: False)

        self.assertEqual(commands.dispatch("/volume 40%"), "Hangerő: 40%.")
        self.assertIn("Használat", commands.dispatch("/volume hangos"))
        self.assertIn("Spotify", commands.dispatch("/music next spotify"))
        self.assertIn("Használat", commands.dispatch("/music táncolj"))
        self.assertEqual(commands.dispatch("/open Notes"), "Megnyitottam: Notes.")
        self.assertIn("Fókusz", commands.dispatch("/shortcut Fókusz"))
        self.assertEqual(commands.dispatch("/protocol"), "A protokollok nem érhetők el.")
        self.assertEqual(
            runner.calls[-1], ["shortcuts", "run", "Fókusz"]
        )


if __name__ == "__main__":
    unittest.main()
