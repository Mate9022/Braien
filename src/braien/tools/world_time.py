"""Current local time in an IANA time zone, using the system time-zone database."""

from collections.abc import Mapping
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def current_time_in(timezone_name: str) -> str:
    zone_name = timezone_name.strip()
    if not zone_name:
        raise ValueError("Adj meg egy időzónát, például Europe/Budapest.")
    try:
        zone = ZoneInfo(zone_name)
    except (ZoneInfoNotFoundError, ValueError) as error:
        raise ValueError(f"Nem ismert időzóna: {zone_name}.") from error
    local_now = datetime.now(zone)
    return f"{zone_name}: {local_now:%Y-%m-%d %H:%M:%S} {local_now.tzname()}"


class WorldTimeTool:
    name = "world_time"
    description = (
        "Megadja az aktuális helyi időt egy IANA időzónában, például "
        "Europe/Budapest vagy America/New_York."
    )
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {"timezone": {"type": "string", "maxLength": 80}},
        "required": ["timezone"],
        "additionalProperties": False,
    }

    def execute(self, arguments: Mapping[str, object]) -> str:
        timezone_name = arguments.get("timezone")
        if not isinstance(timezone_name, str):
            raise ValueError("Az időzóna neve szöveg legyen.")
        return current_time_in(timezone_name)
