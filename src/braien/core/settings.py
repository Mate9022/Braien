"""Small, validated app settings stored next to Brain's other data (settings.json)."""

import json
import re
import threading
from datetime import datetime, time
from pathlib import Path

from braien.core.storage import data_path, write_json_atomic


DEFAULTS: dict[str, object] = {
    "proactive": True,  # may Brain speak up on its own?
    "quiet_start": "22:00",  # quiet hours: no proactive messages
    "quiet_end": "07:00",
    "muted_until": None,  # "ne zavarj" until this ISO time
    "sit_minutes": 60,  # remind to stand up after this much active time (0: off)
    "battery_warn": 20,  # warn when the battery drops to this percent (0: off)
    "habit_evening": "20:00",  # evening nudge for habits not done yet ("": off)
    "weather_location": None,  # {"name", "latitude", "longitude"}; None: no weather lookups
    "calendar_source": "",  # an .ics URL or file path; "": no calendar
    "meeting_warn_minutes": 10,  # heads-up before a calendar event (0: off)
    "home_assistant_url": "",  # e.g. http://homeassistant.local:8123; the token stays in BRAIEN_HA_TOKEN
}
_CLOCK = re.compile(r"^([01]?\d|2[0-3])(?::([0-5]\d))?$")


def parse_clock(value: str) -> str:
    """Accept "22", "7:30" or "07:30" and return "HH:MM"."""
    match = _CLOCK.fullmatch(value.strip())
    if not match:
        raise ValueError("Az időpontot így add meg: 22:00 vagy 7.")
    return f"{int(match.group(1)):02d}:{match.group(2) or '00'}"


def clock_time(value: str) -> time:
    hour, minute = parse_clock(value).split(":")
    return time(int(hour), int(minute))


def default_settings_path() -> Path:
    return data_path("settings.json", "BRAIEN_SETTINGS_PATH")


class SettingsStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or default_settings_path()
        self._lock = threading.Lock()

    def read(self) -> dict[str, object]:
        settings = dict(DEFAULTS)
        with self._lock:
            if not self.path.exists():
                return settings
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return settings
        if isinstance(data, dict):
            for key, value in data.items():
                if key in DEFAULTS:
                    try:
                        settings[key] = self._validate(key, value)
                    except ValueError:
                        continue
        return settings

    def get(self, key: str) -> object:
        return self.read()[key]

    def set(self, key: str, value: object) -> object:
        if key not in DEFAULTS:
            raise ValueError(f"Ismeretlen beállítás: {key}")
        clean = self._validate(key, value)
        with self._lock:
            current: dict[str, object] = {}
            if self.path.exists():
                try:
                    loaded = json.loads(self.path.read_text(encoding="utf-8"))
                    current = loaded if isinstance(loaded, dict) else {}
                except (OSError, ValueError):
                    current = {}
            current[key] = clean
            write_json_atomic(self.path, current)
        return clean

    @staticmethod
    def _validate(key: str, value: object) -> object:
        if key == "proactive":
            if not isinstance(value, bool):
                raise ValueError("Igen/nem érték kell.")
            return value
        if key in {"quiet_start", "quiet_end"}:
            if not isinstance(value, str):
                raise ValueError("Időpont kell.")
            return parse_clock(value)
        if key == "habit_evening":
            if value in ("", None):
                return ""
            if not isinstance(value, str):
                raise ValueError("Időpont kell.")
            return parse_clock(value)
        if key == "muted_until":
            if value is None:
                return None
            if not isinstance(value, str):
                raise ValueError("Időpont kell.")
            datetime.fromisoformat(value)
            return value
        if key == "sit_minutes":
            if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 600:
                raise ValueError("0 és 600 perc között.")
            return value
        if key == "weather_location":
            if value is None:
                return None
            if not (
                isinstance(value, dict)
                and isinstance(value.get("name"), str)
                and isinstance(value.get("latitude"), (int, float))
                and isinstance(value.get("longitude"), (int, float))
                and -90 <= value["latitude"] <= 90
                and -180 <= value["longitude"] <= 180
            ):
                raise ValueError("Érvénytelen helyszín.")
            return {
                "name": value["name"],
                "latitude": float(value["latitude"]),
                "longitude": float(value["longitude"]),
            }
        if key == "calendar_source":
            if not isinstance(value, str) or len(value) > 2000:
                raise ValueError("A naptár forrása egy .ics link vagy fájl legyen.")
            return value.strip()
        if key == "home_assistant_url":
            if not isinstance(value, str) or len(value) > 300:
                raise ValueError("Érvénytelen cím.")
            return value.strip()
        if key == "meeting_warn_minutes":
            if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 120:
                raise ValueError("0 és 120 perc között.")
            return value
        if key == "battery_warn":
            if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 90:
                raise ValueError("0 és 90 százalék között.")
            return value
        raise ValueError(f"Ismeretlen beállítás: {key}")
