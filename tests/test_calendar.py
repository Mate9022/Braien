import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from braien.tools.calendar_feed import (
    CalendarService,
    CalendarTool,
    MeetingSensor,
    describe_events,
    mask_source,
    parse_events,
)
from braien.core.settings import SettingsStore

BUD = ZoneInfo("Europe/Budapest")

ICS = """BEGIN:VCALENDAR\r
VERSION:2.0\r
PRODID:-//Test//EN\r
BEGIN:VEVENT\r
UID:standup\r
SUMMARY:Csapatmegbeszélés\r
LOCATION:Zoom\r
DTSTART;TZID=Europe/Budapest:20261102T090000\r
DTEND;TZID=Europe/Budapest:20261102T093000\r
RRULE:FREQ=WEEKLY;BYDAY=MO,WE,FR\r
EXDATE;TZID=Europe/Budapest:20261204T090000\r
END:VEVENT\r
BEGIN:VEVENT\r
UID:standup\r
RECURRENCE-ID;TZID=Europe/Budapest:20261202T090000\r
SUMMARY:Csapatmegbeszélés (később)\r
DTSTART;TZID=Europe/Budapest:20261202T110000\r
DTEND;TZID=Europe/Budapest:20261202T113000\r
END:VEVENT\r
BEGIN:VEVENT\r
UID:dentist\r
SUMMARY:Fogorvos\\, kontroll\r
DTSTART:20261202T130000Z\r
DTEND:20261202T134500Z\r
END:VEVENT\r
BEGIN:VEVENT\r
UID:birthday\r
SUMMARY:Anya szülinapja\r
DTSTART;VALUE=DATE:20261202\r
DTEND;VALUE=DATE:20261203\r
END:VEVENT\r
BEGIN:VEVENT\r
UID:cancelled\r
SUMMARY:Elmaradt edzés\r
STATUS:CANCELLED\r
DTSTART;TZID=Europe/Budapest:20261202T180000\r
DTEND;TZID=Europe/Budapest:20261202T190000\r
END:VEVENT\r
BEGIN:VEVENT\r
UID:long-\r
 folded\r
SUMMARY:Hosszú\r
  sor\r
DTSTART;TZID=Europe/Budapest:20261203T150000\r
DURATION:PT1H30M\r
END:VEVENT\r
BEGIN:VEVENT\r
UID:monthly\r
SUMMARY:Lakbér\r
DTSTART;VALUE=DATE:20260131\r
RRULE:FREQ=MONTHLY;COUNT=12\r
END:VEVENT\r
BEGIN:VEVENT\r
UID:daily\r
SUMMARY:Vitamin\r
DTSTART;TZID=Europe/Budapest:20200101T080000\r
DURATION:PT5M\r
RRULE:FREQ=DAILY\r
END:VEVENT\r
END:VCALENDAR\r
"""


def day(year: int, month: int, number: int) -> tuple[datetime, datetime]:
    start = datetime(year, month, number, tzinfo=BUD)
    return start, start + timedelta(days=1)


def titles(events: list) -> list[str]:
    return [f"{'egész nap' if e.all_day else e.start.strftime('%H:%M')} {e.title}" for e in events]


class ParserTests(unittest.TestCase):
    def test_a_busy_wednesday(self) -> None:
        events = parse_events(ICS, *day(2026, 12, 2))
        self.assertEqual(
            titles(events),
            [
                "egész nap Anya szülinapja",
                "08:00 Vitamin",
                "11:00 Csapatmegbeszélés (később)",  # moved occurrence replaces the 09:00 one
                "14:00 Fogorvos, kontroll",  # 13:00 UTC is 14:00 in Budapest
            ],
        )
        self.assertEqual(events[2].location, "")

    def test_weekly_rule_exdate_and_folded_lines(self) -> None:
        self.assertEqual(titles(parse_events(ICS, *day(2026, 11, 30)))[1:], ["09:00 Csapatmegbeszélés"])
        self.assertEqual(titles(parse_events(ICS, *day(2026, 12, 4))), ["08:00 Vitamin"])  # EXDATE
        thursday = parse_events(ICS, *day(2026, 12, 3))
        self.assertIn("15:00 Hosszú sor", titles(thursday))
        self.assertEqual(thursday[-1].end.strftime("%H:%M"), "16:30")

    def test_daylight_saving_time_keeps_the_wall_clock(self) -> None:
        summer = parse_events(ICS, *day(2026, 10, 2))  # Friday, before the clocks change
        winter = parse_events(ICS, *day(2026, 11, 2))
        self.assertIn("09:00 Csapatmegbeszélés", titles(winter))
        self.assertEqual(titles(summer), ["08:00 Vitamin"])  # the meeting series starts in November

    def test_monthly_rule_skips_short_months_and_stops_after_count(self) -> None:
        self.assertEqual(titles(parse_events(ICS, *day(2026, 3, 31)))[0], "egész nap Lakbér")
        self.assertNotIn("egész nap Lakbér", titles(parse_events(ICS, *day(2026, 4, 30))))
        # Months without a 31st are skipped and do not count (RFC 5545), so the 12th rent is in August 2027.
        self.assertIn("egész nap Lakbér", titles(parse_events(ICS, *day(2027, 8, 31))))
        self.assertNotIn("egész nap Lakbér", titles(parse_events(ICS, *day(2027, 10, 31))))

    def test_old_daily_series_still_shows_today(self) -> None:
        self.assertIn("08:00 Vitamin", titles(parse_events(ICS, *day(2040, 6, 1))))

    def test_description_and_masking(self) -> None:
        events = parse_events(ICS, *day(2026, 12, 2))
        text = describe_events(events, "Ma")
        self.assertIn("• egész nap Anya szülinapja", text)
        self.assertIn("• 14:00–14:45 Fogorvos, kontroll", text)
        self.assertEqual(describe_events([], "Holnap"), "Holnap nincs naptári eseményed.")
        self.assertEqual(
            mask_source("https://calendar.google.com/calendar/ical/x%40gmail.com/private-abc/basic.ics"),
            "calendar.google.com/… (privát link)",
        )


class ServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.settings = SettingsStore(Path(temporary.name) / "settings.json")
        self.fetches: list[str] = []
        self.time = [0.0]

        def fetch(source: str) -> str:
            self.fetches.append(source)
            return ICS

        self.service = CalendarService(self.settings, fetch, monotonic=lambda: self.time[0])

    def test_set_source_validates_and_caches(self) -> None:
        bad = CalendarService(self.settings, lambda _s: "<html>login</html>")
        with self.assertRaisesRegex(ValueError, "nem iCalendar"):
            bad.set_source("https://example.com/x")
        self.assertEqual(self.settings.get("calendar_source"), "")

        self.service.set_source("webcal://example.com/private.ics")
        self.service.day(date(2026, 12, 2), BUD)
        self.service.day(date(2026, 12, 3), BUD)
        self.assertEqual(len(self.fetches), 1)  # cached
        self.time[0] = 601
        self.service.day(date(2026, 12, 2), BUD)
        self.assertEqual(len(self.fetches), 2)

    def test_tool_without_a_calendar_explains_how_to_add_one(self) -> None:
        self.assertIn("/calendar set", CalendarTool(self.service).execute({}))

    def test_tool_lists_tomorrow(self) -> None:
        self.service.set_source("/tmp/naptar.ics")
        text = CalendarTool(self.service, today=lambda: date(2026, 12, 2)).execute({"day": "tomorrow"})
        self.assertTrue(text.startswith("Holnap (csütörtök):"))
        self.assertIn("Hosszú sor", text)

    def test_meeting_heads_up_once(self) -> None:
        self.service.set_source("/tmp/naptar.ics")
        sensor = MeetingSensor(self.settings, self.service)
        before = datetime(2026, 12, 2, 10, 52, tzinfo=BUD)

        notices = sensor.check(before)
        self.assertEqual([n.text for n in notices], ["8 perc múlva: Csapatmegbeszélés (később)."])
        self.assertEqual(sensor.check(before + timedelta(minutes=2)), [])
        self.assertEqual(sensor.check(datetime(2026, 12, 2, 7, 0, tzinfo=BUD)), [])

        self.settings.set("meeting_warn_minutes", 0)
        self.assertEqual(MeetingSensor(self.settings, self.service).check(before), [])


if __name__ == "__main__":
    unittest.main()
