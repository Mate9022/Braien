"""Local date tool with Hungarian formatting."""

from collections.abc import Mapping
from datetime import datetime


MONTHS = (
    "január",
    "február",
    "március",
    "április",
    "május",
    "június",
    "július",
    "augusztus",
    "szeptember",
    "október",
    "november",
    "december",
)
WEEKDAYS = (
    "hétfő",
    "kedd",
    "szerda",
    "csütörtök",
    "péntek",
    "szombat",
    "vasárnap",
)


class CurrentDateTool:
    name = "current_date"
    description = "Megadja a mai helyi dátumot magyarul."
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {},
        "additionalProperties": False,
    }

    def execute(self, arguments: Mapping[str, object]) -> str:
        today = datetime.now().astimezone()
        return (
            f"Ma {today.year}. {MONTHS[today.month - 1]} {today.day}., "
            f"{WEEKDAYS[today.weekday()]} van."
        )
