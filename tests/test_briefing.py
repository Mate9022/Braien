import unittest
from dataclasses import dataclass
from datetime import date, datetime
from zoneinfo import ZoneInfo

from braien.brain.simple import SimpleBrain
from braien.core.briefing import Briefing, BriefingTool
from braien.core.contracts import ToolCall

BUD = ZoneInfo("Europe/Budapest")
MORNING = datetime(2026, 12, 2, 7, 30, tzinfo=BUD)


@dataclass
class Event:
    title: str
    start: datetime
    end: datetime
    all_day: bool = False


class FakeWeather:
    def __init__(self, located: bool = True, broken: bool = False) -> None:
        self.located, self.broken = located, broken

    def location(self) -> dict[str, object] | None:
        return {"name": "Budapest"} if self.located else None

    def summary(self, tomorrow: bool = False) -> str:
        if self.broken:
            raise ValueError("offline")
        return "Budapest: most 3 °C, borult."


class FakeCalendar:
    def __init__(self, events: list[Event]) -> None:
        self.events = events

    def source(self) -> str:
        return "x.ics"

    def day(self, day: date, local: object = None) -> list[Event]:
        return self.events


def at(hour: int, minute: int = 0) -> datetime:
    return MORNING.replace(hour=hour, minute=minute)


class BriefingTests(unittest.TestCase):
    def test_full_morning(self) -> None:
        briefing = Briefing(
            address=lambda: "uram",
            todos=lambda: [{"text": "tej", "done": False}, {"text": "kész", "done": True},
                           {"text": "posta", "done": False}],
            reminders=lambda: [
                {"text": "gyógyszer", "due_at": at(14, 30).isoformat()},
                {"text": "holnapi", "due_at": datetime(2026, 12, 3, 9, tzinfo=BUD).isoformat()},
            ],
            habits=lambda: [{"name": "napi séta", "done_today": False}, {"name": "olvasás", "done_today": True}],
            weather=FakeWeather(),
            calendar=FakeCalendar([
                Event("Anya szülinapja", at(0), at(23, 59), all_day=True),
                Event("Csapatmegbeszélés", at(9), at(9, 30)),
                Event("Fogorvos", at(14), at(14, 45)),
            ]),
            clock=lambda: MORNING,
        )

        self.assertEqual(
            briefing.build().splitlines(),
            [
                "Jó reggelt, uram!",
                "Budapest: most 3 °C, borult.",
                "Ma egész nap: Anya szülinapja.",
                "2 esemény vár még ma: 09:00 Csapatmegbeszélés, 14:00 Fogorvos.",
                "2 nyitott teendőd van: tej, posta.",
                "Mai emlékeztetők: 14:30 gyógyszer.",
                "Szokások mára: napi séta.",
                "Szép napot!",
            ],
        )

    def test_empty_day_without_weather_or_calendar(self) -> None:
        briefing = Briefing(lambda: None, lambda: [], lambda: [], lambda: [], clock=lambda: MORNING)
        self.assertEqual(
            briefing.build(), "Jó reggelt!\nMára nincs semmi a listán. Szép, nyugodt napot!"
        )

    def test_missing_location_is_skipped_and_errors_are_short(self) -> None:
        quiet = Briefing(lambda: None, lambda: [], lambda: [], lambda: [], weather=FakeWeather(located=False),
                         calendar=FakeCalendar([]), clock=lambda: MORNING)
        self.assertNotIn("Budapest", quiet.build())
        self.assertIn("A naptárad ma szabad.", quiet.build())

        broken = Briefing(lambda: None, lambda: [], lambda: [], lambda: [], weather=FakeWeather(broken=True),
                          clock=lambda: MORNING)
        self.assertIn("Az időjárást most nem értem el.", BriefingTool(broken).execute({}))

    def test_long_lists_are_shortened_and_past_events_dropped(self) -> None:
        briefing = Briefing(
            lambda: None,
            lambda: [{"text": f"t{n}", "done": False} for n in range(6)],
            lambda: [],
            lambda: [{"name": "séta", "done_today": True}],
            calendar=FakeCalendar([Event("Reggeli futás", at(6), at(7))]),
            clock=lambda: MORNING,
        )
        lines = briefing.build().splitlines()
        self.assertIn("6 nyitott teendőd van: t0, t1, t2 és még 3.", lines)
        self.assertIn("A naptárad ma szabad.", lines)
        self.assertIn("Minden szokásod kipipálva mára. Szép!", lines)

    def test_natural_requests(self) -> None:
        brain = SimpleBrain()
        for message in ("Mi vár ma rám?", "Kérek egy reggeli beszámolót", "Brief me"):
            with self.subTest(message=message):
                self.assertEqual(brain.respond(message), ToolCall("briefing"))


if __name__ == "__main__":
    unittest.main()
