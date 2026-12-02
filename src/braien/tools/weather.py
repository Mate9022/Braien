"""Weather from Open-Meteo (free, no API key).

This is the only part of Brain that talks to the internet on its own, and only
after the user has set a location with ``/weather set Budapest``. Only the
coordinates are sent; nothing about the user or the conversation.
"""

import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping

from braien.core.settings import SettingsStore


FetchJson = Callable[[str], object]

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"

# WMO weather interpretation codes, as documented by Open-Meteo.
WEATHER_CODES = {
    0: "derült",
    1: "többnyire derült",
    2: "részben felhős",
    3: "borult",
    45: "köd",
    48: "zúzmarás köd",
    51: "gyenge szitálás",
    53: "szitálás",
    55: "erős szitálás",
    56: "gyenge ónos szitálás",
    57: "erős ónos szitálás",
    61: "gyenge eső",
    63: "eső",
    65: "erős eső",
    66: "gyenge ónos eső",
    67: "erős ónos eső",
    71: "gyenge havazás",
    73: "havazás",
    75: "erős havazás",
    77: "hódara",
    80: "gyenge zápor",
    81: "zápor",
    82: "heves zápor",
    85: "gyenge hózápor",
    86: "erős hózápor",
    95: "zivatar",
    96: "zivatar jégesővel",
    97: "erős zivatar",
    99: "zivatar erős jégesővel",
}


def fetch_json(url: str) -> object:
    request = urllib.request.Request(url, headers={"User-Agent": "Braien/0.1"})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise ValueError("Most nem érem el az időjárás-szolgáltatást.") from error
    except json.JSONDecodeError as error:
        raise ValueError("Érthetetlen választ kaptam az időjárás-szolgáltatástól.") from error


def describe_code(code: object) -> str:
    return WEATHER_CODES.get(code, "ismeretlen időjárás") if isinstance(code, int) else "ismeretlen időjárás"


def _degrees(value: object) -> str:
    if not isinstance(value, (int, float)):
        return "?"
    rounded = round(value)
    return f"{0 if rounded == 0 else rounded} °C"


class WeatherService:
    def __init__(self, settings: SettingsStore, fetch: FetchJson = fetch_json) -> None:
        self._settings = settings
        self._fetch = fetch

    def location(self) -> Mapping[str, object] | None:
        location = self._settings.get("weather_location")
        return location if isinstance(location, dict) else None

    def set_location(self, place: str) -> str:
        name = place.strip()
        if not name or len(name) > 80:
            raise ValueError("Add meg a település nevét, például: /weather set Budapest")
        query = urllib.parse.urlencode({"name": name, "count": 1, "language": "hu", "format": "json"})
        data = self._fetch(f"{GEOCODING_URL}?{query}")
        results = data.get("results") if isinstance(data, dict) else None
        if not isinstance(results, list) or not results or not isinstance(results[0], dict):
            raise ValueError(f"Nem találtam ilyen települést: {name}.")
        first = results[0]
        label = str(first.get("name", name))
        region = first.get("country")
        stored = self._settings.set(
            "weather_location",
            {"name": label, "latitude": first.get("latitude"), "longitude": first.get("longitude")},
        )
        assert isinstance(stored, dict)
        where = f"{label} ({region})" if isinstance(region, str) else label
        return f"Elmentettem a helyszínt: {where}. Az időjáráshoz csak a koordinátákat küldöm el."

    def forecast(self, day_index: int = 0) -> dict[str, object]:
        location = self.location()
        if location is None:
            raise ValueError("Még nincs helyszín. Állítsd be így: /weather set Budapest")
        query = urllib.parse.urlencode(
            {
                "latitude": location["latitude"],
                "longitude": location["longitude"],
                "current": "temperature_2m,apparent_temperature,weather_code",
                "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code",
                "timezone": "auto",
                "forecast_days": day_index + 1,
            }
        )
        data = self._fetch(f"{FORECAST_URL}?{query}")
        if not isinstance(data, dict) or not isinstance(data.get("current"), dict):
            raise ValueError("Érthetetlen választ kaptam az időjárás-szolgáltatástól.")
        daily = data.get("daily") if isinstance(data.get("daily"), dict) else {}

        def first(key: str) -> object:
            values = daily.get(key)  # type: ignore[union-attr]
            return values[day_index] if isinstance(values, list) and len(values) > day_index else None

        current = data["current"]
        return {
            "place": location["name"],
            "now": current.get("temperature_2m"),
            "feels": current.get("apparent_temperature"),
            "now_code": current.get("weather_code"),
            "high": first("temperature_2m_max"),
            "low": first("temperature_2m_min"),
            "rain": first("precipitation_probability_max"),
            "day_code": first("weather_code"),
        }

    def summary(self, tomorrow: bool = False) -> str:
        if tomorrow:
            weather = self.forecast(day_index=1)
            if weather["high"] is None:
                raise ValueError("Nem kaptam holnapi előrejelzést.")
            text = (
                f"{weather['place']}, holnap: {_degrees(weather['low'])} és {_degrees(weather['high'])} "
                f"között, {describe_code(weather['day_code'])}."
            )
            rain = weather["rain"]
            if isinstance(rain, (int, float)) and rain >= 40:
                text += f" Az eső esélye {round(rain)}%."
            return text
        weather = self.forecast()
        text = (
            f"{weather['place']}: most {_degrees(weather['now'])}, "
            f"{describe_code(weather['now_code'])}"
        )
        feels = weather["feels"]
        now = weather["now"]
        if isinstance(feels, (int, float)) and isinstance(now, (int, float)) and abs(feels - now) >= 3:
            text += f" (érzésre {_degrees(feels)})"
        text += "."
        if weather["high"] is not None:
            text += (
                f" Ma {_degrees(weather['low'])} és {_degrees(weather['high'])} között, "
                f"{describe_code(weather['day_code'])}."
            )
        rain = weather["rain"]
        if isinstance(rain, (int, float)) and rain >= 40:
            text += f" Az eső esélye {round(rain)}%, érdemes esernyőt vinni."
        return text


class WeatherTool:
    name = "weather"
    description = "Megmondja a mai vagy holnapi időjárást a felhasználó beállított helyszínén (Open-Meteo)."
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {"day": {"type": "string", "enum": ["today", "tomorrow"]}},
        "additionalProperties": False,
    }

    def __init__(self, service: WeatherService) -> None:
        self._service = service

    def execute(self, arguments: Mapping[str, object]) -> str:
        try:
            return self._service.summary(tomorrow=arguments.get("day") == "tomorrow")
        except ValueError as error:
            return str(error)
