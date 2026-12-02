"""Ollama tool for starting an explicitly requested focus timer."""

from collections.abc import Mapping

from braien.core.focus_timer import FocusTimer, MAX_TIMER_SECONDS, format_duration


class StartTimerTool:
    name = "start_timer"
    description = (
        "Elindít egy helyi fókuszidőzítőt, ha a felhasználó kifejezetten időzítőt "
        "vagy visszaszámlálást kér. A megadott időt másodpercben add át."
    )
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {
            "duration_seconds": {
                "type": "integer",
                "minimum": 1,
                "maximum": MAX_TIMER_SECONDS,
            },
            "label": {"type": "string", "maxLength": 80},
        },
        "required": ["duration_seconds"],
        "additionalProperties": False,
    }

    def __init__(self, timer: FocusTimer) -> None:
        self._timer = timer

    def execute(self, arguments: Mapping[str, object]) -> str:
        seconds = arguments.get("duration_seconds")
        if not isinstance(seconds, int) or isinstance(seconds, bool):
            raise ValueError("Az időtartam másodpercben megadott egész szám legyen.")
        label = arguments.get("label", "fókusz")
        if not isinstance(label, str):
            raise ValueError("Az időzítő neve szöveg legyen.")
        clean_label = label.strip()[:80] or "fókusz"
        self._timer.start(seconds, clean_label)
        return (
            f"Elindítottam a(z) {format_duration(seconds)} időzítőt: {clean_label}. "
            "A visszaszámlálás a program futása alatt értesít, ha lejár."
        )
