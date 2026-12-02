"""The morning briefing: one short, spoken-friendly summary of the day ahead."""

from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from typing import Protocol

from braien.core.greeting import salutation
from braien.core.when import describe_due


class _Weather(Protocol):
    def location(self) -> Mapping[str, object] | None: ...

    def summary(self, tomorrow: bool = False) -> str: ...


class _Calendar(Protocol):
    def source(self) -> str: ...

    def day(self, day: object, local: object = None) -> Sequence[object]: ...


def _listing(items: Sequence[str], limit: int = 3) -> str:
    shown = list(items[:limit])
    rest = len(items) - len(shown)
    text = ", ".join(shown)
    return f"{text} és még {rest}" if rest > 0 else text


class Briefing:
    def __init__(
        self,
        address: Callable[[], str | None],
        todos: Callable[[], Sequence[Mapping[str, object]]],
        reminders: Callable[[], Sequence[Mapping[str, str]]],
        habits: Callable[[], Sequence[Mapping[str, object]]],
        weather: _Weather | None = None,
        calendar: _Calendar | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now().astimezone(),
    ) -> None:
        self._address = address
        self._todos = todos
        self._reminders = reminders
        self._habits = habits
        self._weather = weather
        self._calendar = calendar
        self._clock = clock

    def build(self) -> str:
        now = self._clock()
        name = self._address()
        lines = [salutation(now.hour) + (f", {name}" if name else "") + "!"]
        lines += self._weather_line()
        lines += self._calendar_lines(now)
        lines += self._todo_lines()
        lines += self._reminder_lines(now)
        lines += self._habit_lines()
        if len(lines) == 1:
            lines.append("Mára nincs semmi a listán. Szép, nyugodt napot!")
        else:
            lines.append("Szép napot!")
        return "\n".join(lines)

    def _weather_line(self) -> list[str]:
        if self._weather is None or self._weather.location() is None:
            return []
        try:
            return [self._weather.summary()]
        except ValueError:
            return ["Az időjárást most nem értem el."]

    def _calendar_lines(self, now: datetime) -> list[str]:
        if self._calendar is None or not self._calendar.source():
            return []
        try:
            events = list(self._calendar.day(now.date(), now.tzinfo))
        except ValueError:
            return ["A naptáradat most nem értem el."]
        all_day = [str(getattr(event, "title")) for event in events if getattr(event, "all_day")]
        upcoming = [event for event in events if not getattr(event, "all_day") and getattr(event, "end") > now]
        lines = []
        if all_day:
            lines.append(f"Ma egész nap: {_listing(all_day)}.")
        if upcoming:
            timed = [f"{getattr(event, 'start'):%H:%M} {getattr(event, 'title')}" for event in upcoming]
            count = len(upcoming)
            lines.append(f"{count} esemény vár még ma: {_listing(timed, 4)}.")
        elif not all_day:
            lines.append("A naptárad ma szabad.")
        return lines

    def _todo_lines(self) -> list[str]:
        try:
            open_todos = [str(todo["text"]) for todo in self._todos() if not todo.get("done")]
        except (OSError, ValueError):
            return []
        if not open_todos:
            return []
        return [f"{len(open_todos)} nyitott teendőd van: {_listing(open_todos)}."]

    def _reminder_lines(self, now: datetime) -> list[str]:
        try:
            today = [
                item
                for item in self._reminders()
                if datetime.fromisoformat(item["due_at"]).date() == now.date()
            ]
        except (OSError, ValueError, KeyError):
            return []
        if not today:
            return []
        listed = [f"{describe_due(datetime.fromisoformat(item['due_at']), now)[3:]} {item['text']}" for item in today]
        return [f"Mai emlékeztetők: {_listing(listed)}."]

    def _habit_lines(self) -> list[str]:
        try:
            habits = list(self._habits())
        except (OSError, ValueError):
            return []
        left = [str(habit["name"]) for habit in habits if not habit.get("done_today")]
        if not left:
            return ["Minden szokásod kipipálva mára. Szép!"] if habits else []
        return [f"Szokások mára: {_listing(left)}."]


class BriefingTool:
    name = "briefing"
    description = (
        "Napi összefoglaló: időjárás, mai események, teendők, emlékeztetők és szokások. "
        "Akkor használd, ha a felhasználó azt kérdezi, mi vár rá ma."
    )
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {},
        "additionalProperties": False,
    }

    def __init__(self, briefing: Briefing) -> None:
        self._briefing = briefing

    def execute(self, arguments: Mapping[str, object]) -> str:
        return self._briefing.build()
