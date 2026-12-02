import tempfile
import unittest
from collections.abc import Mapping
from pathlib import Path

from braien.brain.simple import SimpleBrain
from braien.core.commands import CommandDispatcher
from braien.core.contracts import ToolCall
from braien.core.settings import SettingsStore
from braien.core.tools import ToolRegistry
from braien.tools.home import HomeAssistant, HomeControlTool, HomeStatusTool

STATES = [
    {"entity_id": "light.nappali", "state": "off", "attributes": {"friendly_name": "Nappali lámpa"}},
    {"entity_id": "light.konyha", "state": "on", "attributes": {"friendly_name": "Konyha lámpa"}},
    {"entity_id": "switch.kavefozo", "state": "off", "attributes": {"friendly_name": "Kávéfőző"}},
    {"entity_id": "cover.haloszoba", "state": "closed",
     "attributes": {"friendly_name": "Hálószoba redőny", "device_class": "shutter"}},
    {"entity_id": "cover.garazs", "state": "closed",
     "attributes": {"friendly_name": "Garázskapu", "device_class": "garage"}},
    {"entity_id": "lock.bejarati_ajto", "state": "locked", "attributes": {"friendly_name": "Bejárati ajtó zár"}},
    {"entity_id": "scene.mozi", "state": "scening", "attributes": {"friendly_name": "Mozi"}},
    {"entity_id": "sensor.nappali_homerseklet", "state": "21.5",
     "attributes": {"friendly_name": "Nappali hőmérséklet", "unit_of_measurement": "°C"}},
]


class FakeHA:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, Mapping[str, object] | None]] = []

    def __call__(self, method: str, url: str, token: str, body: Mapping[str, object] | None) -> object:
        assert token == "secret-token"
        self.calls.append((method, url, body))
        if url.endswith("/api/"):
            return {"message": "API running."}
        if url.endswith("/api/states"):
            return STATES
        return []

    @property
    def posts(self) -> list[tuple[str, Mapping[str, object] | None]]:
        return [(url.split("/api/services/")[1], body) for method, url, body in self.calls if method == "POST"]


class HomeTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.settings = SettingsStore(Path(temporary.name) / "settings.json")
        self.fake = FakeHA()
        self.token: str | None = "secret-token"
        self.home = HomeAssistant(self.settings, self.fake, token=lambda: self.token)
        self.control = HomeControlTool(self.home)

    def connect(self) -> None:
        self.assertIn("Kapcsolódtam", self.home.set_url("http://ha.local:8123/"))

    def test_setup_requires_url_and_token(self) -> None:
        self.assertIn("/home set", self.control.execute({"target": "lámpa", "action": "on"}))
        self.token = None
        self.assertIn("BRAIEN_HA_TOKEN", self.home.set_url("http://ha.local:8123"))
        self.assertEqual(self.settings.get("home_assistant_url"), "http://ha.local:8123")
        with self.assertRaises(ValueError):
            self.home.set_url("ha.local")

    def test_hungarian_names_find_the_right_device(self) -> None:
        self.connect()
        self.assertEqual(self.control.execute({"target": "villanyt a nappaliban", "action": "off"}),
                         "Kikapcsoltam: Nappali lámpa.")
        self.assertEqual(self.control.execute({"target": "kávéfőzőt", "action": "on"}), "Bekapcsoltam: Kávéfőző.")
        self.assertEqual(self.control.execute({"target": "hálószoba redőnyt", "action": "open"}),
                         "Kinyitottam: Hálószoba redőny.")
        self.assertEqual(
            self.fake.posts,
            [
                ("light/turn_off", {"entity_id": "light.nappali"}),
                ("switch/turn_on", {"entity_id": "switch.kavefozo"}),
                ("cover/open_cover", {"entity_id": "cover.haloszoba"}),
            ],
        )

    def test_ambiguous_names_ask_back(self) -> None:
        self.connect()
        answer = self.control.execute({"target": "lámpát", "action": "on"})
        self.assertIn("Több eszköz is illik rá", answer)
        self.assertIn("Nappali lámpa", answer)
        self.assertEqual(self.fake.posts, [])

    def test_locks_alarms_and_garage_doors_are_never_touched(self) -> None:
        self.connect()
        for target, action in (("bejárati ajtó zár", "off"), ("garázskaput", "open")):
            with self.subTest(target=target):
                self.assertIn("Biztonsági okból", self.control.execute({"target": target, "action": action}))
        self.assertEqual(self.fake.posts, [])

    def test_scene_brightness_and_status(self) -> None:
        self.connect()
        self.assertEqual(self.control.execute({"target": "mozi jelenetet", "action": "on"}), "Elindítottam: Mozi.")
        self.assertEqual(
            self.control.execute({"target": "nappali lámpa", "action": "on", "brightness": 40}),
            "Nappali lámpa: fényerő 40%.",
        )
        self.assertEqual(self.fake.posts[-1], ("light/turn_on", {"entity_id": "light.nappali", "brightness_pct": 40}))
        self.assertIn("csak lámpánál", self.control.execute({"target": "kávéfőző", "action": "on", "brightness": 50}))

        status = HomeStatusTool(self.home)
        self.assertEqual(status.execute({"target": "nappali hőmérséklet"}), "Nappali hőmérséklet: 21.5 °C.")
        self.assertEqual(status.execute({}), "Be van kapcsolva: Konyha lámpa.")

    def test_states_are_cached_briefly(self) -> None:
        self.connect()
        self.home.status("konyha lámpa")
        self.home.status("kávéfőző")
        self.assertEqual(sum(url.endswith("/api/states") for _, url, _ in self.fake.calls), 1)

    def test_commands(self) -> None:
        commands = CommandDispatcher(
            ToolRegistry([self.control, HomeStatusTool(self.home)]), lambda: None, "m", lambda: False,
            settings=self.settings, home=self.home,
        )
        self.assertIn("Kapcsolódtam", commands.dispatch("/home set http://ha.local:8123"))
        self.assertIn("• Nappali lámpa (light): off", commands.dispatch("/home list"))
        self.assertNotIn("zár", commands.dispatch("/home list"))
        self.assertEqual(commands.dispatch("/home off konyha lámpa"), "Kikapcsoltam: Konyha lámpa.")
        self.assertEqual(commands.dispatch("/home scene mozi"), "Elindítottam: Mozi.")


class HomeRoutingTests(unittest.TestCase):
    def test_phrases_when_home_assistant_is_set_up(self) -> None:
        brain = SimpleBrain(home_ready=lambda: True)
        cases = {
            "Kapcsold le a villanyt a nappaliban!": {"target": "villanyt a nappaliban", "action": "off"},
            "kapcsold fel a konyhai lámpát": {"target": "konyhai lámpát", "action": "on"},
            "Húzd fel a hálószoba redőnyt": {"target": "hálószoba redőnyt", "action": "open"},
            "Engedd le a redőnyt": {"target": "redőnyt", "action": "close"},
            "Indítsd a mozi jelenetet": {"target": "mozi jelenetet", "action": "on"},
            "Állítsd a nappali lámpát 40%-ra": {"target": "nappali lámpát", "action": "on", "brightness": 40},
        }
        for message, arguments in cases.items():
            with self.subTest(message=message):
                self.assertEqual(brain.respond(message), ToolCall("home_control", arguments))
        self.assertEqual(brain.respond("Mi van bekapcsolva?"), ToolCall("home_status"))

    def test_without_home_assistant_the_phrases_go_to_the_chat_model(self) -> None:
        brain = SimpleBrain()
        self.assertNotIsInstance(brain.respond("Kapcsold le a villanyt"), ToolCall)

    def test_other_features_still_win(self) -> None:
        brain = SimpleBrain(home_ready=lambda: True)
        self.assertEqual(
            brain.respond("Kapcsold be a Jarvis módot"),
            ToolCall("set_preference", {"key": "persona", "value": "jarvis"}),
        )


if __name__ == "__main__":
    unittest.main()
