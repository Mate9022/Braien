import tempfile
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from braien.brain.simple import SimpleBrain
from braien.core.commands import CommandDispatcher
from braien.core.contracts import ToolCall
from braien.core.settings import SettingsStore
from braien.core.tools import ToolRegistry
from braien.tools.weather import GEOCODING_URL, WeatherService, WeatherTool, describe_code

GEOCODE = {
    "results": [
        {"name": "Budapest", "latitude": 47.498, "longitude": 19.04, "country": "Magyarország",
         "timezone": "Europe/Budapest"}
    ]
}
FORECAST = {
    "current": {"time": "2026-12-02T11:00", "interval": 900, "temperature_2m": 3.4,
                "apparent_temperature": -0.6, "weather_code": 3},
    "daily": {"time": ["2026-12-02", "2026-12-03"], "temperature_2m_max": [5.2, 1.0],
              "temperature_2m_min": [-1.4, -4.6], "precipitation_probability_max": [70, 10],
              "weather_code": [61, 71]},
}


class FakeWeb:
    def __init__(self) -> None:
        self.urls: list[str] = []

    def __call__(self, url: str) -> object:
        self.urls.append(url)
        return GEOCODE if url.startswith(GEOCODING_URL) else FORECAST


class WeatherTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.settings = SettingsStore(Path(temporary.name) / "settings.json")
        self.web = FakeWeb()
        self.service = WeatherService(self.settings, self.web)

    def test_nothing_is_fetched_without_a_location(self) -> None:
        self.assertIn("/weather set Budapest", WeatherTool(self.service).execute({}))
        self.assertEqual(self.web.urls, [])

    def test_set_location_and_summary(self) -> None:
        self.assertIn("Budapest (Magyarország)", self.service.set_location("Budapest"))
        self.assertEqual(self.settings.get("weather_location")["latitude"], 47.498)  # type: ignore[index]

        text = WeatherTool(self.service).execute({})

        self.assertEqual(
            text,
            "Budapest: most 3 °C, borult (érzésre -1 °C). Ma -1 °C és 5 °C között, gyenge eső. "
            "Az eső esélye 70%, érdemes esernyőt vinni.",
        )
        query = parse_qs(urlparse(self.web.urls[-1]).query)
        self.assertEqual(query["latitude"], ["47.498"])
        self.assertEqual(query["timezone"], ["auto"])
        self.assertIn("weather_code", query["current"][0])

    def test_tomorrow(self) -> None:
        self.service.set_location("Budapest")
        self.assertEqual(
            WeatherTool(self.service).execute({"day": "tomorrow"}),
            "Budapest, holnap: -5 °C és 1 °C között, gyenge havazás.",
        )
        self.assertIn("forecast_days=2", self.web.urls[-1])

    def test_unknown_place(self) -> None:
        service = WeatherService(self.settings, lambda _url: {"generationtime_ms": 0.1})
        with self.assertRaisesRegex(ValueError, "Nem találtam"):
            service.set_location("Nincsilyenfalva")

    def test_codes(self) -> None:
        self.assertEqual(describe_code(95), "zivatar")
        self.assertEqual(describe_code(1234), "ismeretlen időjárás")

    def test_commands_and_router(self) -> None:
        tools = ToolRegistry([WeatherTool(self.service)])
        commands = CommandDispatcher(tools, lambda: None, "m", lambda: False, settings=self.settings,
                                     weather=self.service)
        self.assertIn("Elmentettem", commands.dispatch("/weather set Budapest"))
        self.assertIn("Budapest: most", commands.dispatch("/weather"))
        self.assertIn("Töröltem", commands.dispatch("/weather off"))
        self.assertIsNone(self.settings.get("weather_location"))

        brain = SimpleBrain()
        for message in ("Milyen idő lesz ma?", "Esni fog?", "Milyen az időjárás?"):
            with self.subTest(message=message):
                self.assertEqual(brain.respond(message), ToolCall("weather"))
        self.assertEqual(brain.respond("Milyen idő lesz holnap?"), ToolCall("weather", {"day": "tomorrow"}))
        self.assertEqual(brain.respond("Mi a programom holnap?"), ToolCall("calendar_events", {"day": "tomorrow"}))
        self.assertEqual(brain.respond("Mennyi az idő?"), ToolCall("local_time"))


if __name__ == "__main__":
    unittest.main()
