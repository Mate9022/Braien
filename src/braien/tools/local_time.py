"""Local clock tool."""

from collections.abc import Mapping
from datetime import datetime


class LocalTimeTool:
    name = "local_time"
    description = "Megadja az aktuális helyi időt."
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {},
        "additionalProperties": False,
    }

    def execute(self, arguments: Mapping[str, object]) -> str:
        now = datetime.now().astimezone().strftime("%H:%M")
        return f"Most {now} van."
