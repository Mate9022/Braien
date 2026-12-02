"""Read today's and tomorrow's events from an iCalendar (.ics) link or file.

Google Calendar and iCloud both offer a private "iCal" address for a calendar;
`/calendar set <link>` stores it locally. A downloaded .ics file works too.
The parser understands time zones, all-day events, cancelled events, moved
occurrences (RECURRENCE-ID), EXDATE, and the common RRULE forms (DAILY, WEEKLY
with BYDAY, MONTHLY, YEARLY, with INTERVAL, COUNT and UNTIL).
"""

import re
import time as clock
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, tzinfo
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from braien.core.proactive import Notice
from braien.core.settings import SettingsStore


FetchText = Callable[[str], str]
MAX_OCCURRENCES = 5000
CACHE_SECONDS = 600
_WEEKDAYS = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}
_HU_DAY_NAMES = ("hétfő", "kedd", "szerda", "csütörtök", "péntek", "szombat", "vasárnap")


@dataclass(frozen=True)
class CalendarEvent:
    title: str
    start: datetime
    end: datetime
    all_day: bool = False
    location: str = ""


# --- Parsing -------------------------------------------------------------------


def _unfold(text: str) -> list[str]:
    lines: list[str] = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if raw[:1] in {" ", "\t"} and lines:
            lines[-1] += raw[1:]
        elif raw:
            lines.append(raw)
    return lines


def _unescape(value: str) -> str:
    return (
        value.replace("\\n", " ").replace("\\N", " ").replace("\\,", ",").replace("\\;", ";").replace("\\\\", "\\")
    )


def _split_property(line: str) -> tuple[str, dict[str, str], str]:
    head, _, value = line.partition(":")
    name, *params = head.split(";")
    parameters: dict[str, str] = {}
    for param in params:
        key, _, param_value = param.partition("=")
        parameters[key.upper()] = param_value.strip('"')
    return name.upper(), parameters, value


def _zone(parameters: Mapping[str, str], local: tzinfo) -> tzinfo:
    tzid = parameters.get("TZID")
    if not tzid:
        return local
    try:
        return ZoneInfo(tzid)
    except (ZoneInfoNotFoundError, ValueError):
        return local  # e.g. Outlook's "W. Europe Standard Time": assume the computer's zone


def _parse_moment(value: str, parameters: Mapping[str, str], local: tzinfo) -> tuple[datetime, bool]:
    """(start, all_day). All-day dates become midnight in the local zone."""
    value = value.strip()
    if parameters.get("VALUE", "").upper() == "DATE" or re.fullmatch(r"\d{8}", value):
        day = datetime.strptime(value[:8], "%Y%m%d")
        return day.replace(tzinfo=local), True
    if value.endswith("Z"):
        moment = datetime.strptime(value[:-1], "%Y%m%dT%H%M%S").replace(tzinfo=ZoneInfo("UTC"))
        return moment.astimezone(local), False
    return datetime.strptime(value[:15], "%Y%m%dT%H%M%S").replace(tzinfo=_zone(parameters, local)), False


def _parse_rrule(value: str) -> dict[str, str]:
    return {
        key.upper(): item
        for key, _, item in (part.partition("=") for part in value.split(";"))
        if key
    }


def _add_months(moment: datetime, months: int) -> datetime | None:
    month_index = moment.month - 1 + months
    year, month = moment.year + month_index // 12, month_index % 12 + 1
    try:
        return moment.replace(year=year, month=month)
    except ValueError:
        return None  # e.g. the 31st in a 30-day month: skipped, as RFC 5545 says


def _occurrences(start: datetime, rule: Mapping[str, str], until_limit: datetime) -> list[datetime]:
    """Start times of a recurring event, from ``start`` up to ``until_limit``."""
    freq = rule.get("FREQ", "").upper()
    interval = max(1, int(rule.get("INTERVAL", "1") or 1))
    count = int(rule["COUNT"]) if rule.get("COUNT", "").isdigit() else None
    until: datetime | None = None
    if rule.get("UNTIL"):
        raw = rule["UNTIL"]
        if raw.endswith("Z"):
            until = datetime.strptime(raw[:-1][:15], "%Y%m%dT%H%M%S").replace(tzinfo=ZoneInfo("UTC"))
        elif "T" in raw:
            until = datetime.strptime(raw[:15], "%Y%m%dT%H%M%S").replace(tzinfo=start.tzinfo)
        else:
            until = datetime.strptime(raw[:8], "%Y%m%d").replace(tzinfo=start.tzinfo) + timedelta(days=1, seconds=-1)
    limit = min(until_limit, until) if until else until_limit
    results: list[datetime] = []

    def accept(moment: datetime) -> bool:
        """Record one occurrence; False once the series is over."""
        if moment > limit or (count is not None and len(results) >= count):
            return False
        results.append(moment)
        return True

    if freq == "WEEKLY":
        days = sorted(
            {_WEEKDAYS[code[-2:]] for code in rule.get("BYDAY", "").split(",") if code[-2:] in _WEEKDAYS}
        ) or [start.weekday()]
        week = start - timedelta(days=start.weekday())
        for _ in range(MAX_OCCURRENCES):
            for weekday in days:
                moment = week + timedelta(days=weekday)
                if moment < start:
                    continue
                if not accept(moment):
                    return results
            week += timedelta(weeks=interval)
        return results
    first_step = 0
    if freq == "DAILY" and count is None and until_limit - start > timedelta(days=2):
        # Jump close to the requested range instead of walking through years of history.
        first_step = max(0, (until_limit - start).days // interval - 2)
    for step in range(first_step, first_step + MAX_OCCURRENCES):
        if freq == "DAILY":
            moment: datetime | None = start + timedelta(days=step * interval)
        elif freq == "MONTHLY":
            moment = _add_months(start, step * interval)
        elif freq == "YEARLY":
            moment = _add_months(start, 12 * step * interval)
        else:
            return [start]  # an unsupported rule: show at least the first occurrence
        if moment is None:
            continue
        if not accept(moment):
            break
    return results


def parse_events(
    text: str,
    range_start: datetime,
    range_end: datetime,
    local: tzinfo | None = None,
) -> list[CalendarEvent]:
    """Events that overlap [range_start, range_end), sorted by start time."""
    local = local or range_start.tzinfo or datetime.now().astimezone().tzinfo
    assert local is not None
    raw_events: list[dict[str, object]] = []
    current: dict[str, object] | None = None
    for line in _unfold(text):
        upper = line.upper()
        if upper == "BEGIN:VEVENT":
            current = {"exdates": []}
            continue
        if upper == "END:VEVENT":
            if current is not None:
                raw_events.append(current)
            current = None
            continue
        if current is None:
            continue
        name, parameters, value = _split_property(line)
        try:
            if name in {"DTSTART", "DTEND", "RECURRENCE-ID"}:
                current[name] = _parse_moment(value, parameters, local)
            elif name == "EXDATE":
                for item in value.split(","):
                    current["exdates"].append(_parse_moment(item, parameters, local)[0])  # type: ignore[union-attr]
            elif name in {"SUMMARY", "LOCATION", "UID", "STATUS", "RRULE"}:
                current[name] = _unescape(value) if name in {"SUMMARY", "LOCATION"} else value
            elif name == "DURATION":
                current[name] = value
        except ValueError:
            continue  # one malformed line never hides the rest of the calendar

    moved: set[tuple[str, datetime]] = set()
    for event in raw_events:
        if "RECURRENCE-ID" in event and "UID" in event:
            moved.add((str(event["UID"]), event["RECURRENCE-ID"][0]))  # type: ignore[index]

    found: list[CalendarEvent] = []
    for event in raw_events:
        if "DTSTART" not in event or str(event.get("STATUS", "")).upper() == "CANCELLED":
            continue
        start, all_day = event["DTSTART"]  # type: ignore[misc]
        if "DTEND" in event:
            length = event["DTEND"][0] - start  # type: ignore[index]
        elif "DURATION" in event:
            length = _parse_duration(str(event["DURATION"]))
        else:
            length = timedelta(days=1) if all_day else timedelta(0)
        starts = (
            _occurrences(start, _parse_rrule(str(event["RRULE"])), range_end)
            if "RRULE" in event and "RECURRENCE-ID" not in event
            else [start]
        )
        excluded = {moment for moment in event["exdates"]}  # type: ignore[union-attr]
        uid = str(event.get("UID", ""))
        for occurrence in starts:
            if occurrence in excluded or ("RECURRENCE-ID" not in event and (uid, occurrence) in moved):
                continue
            end = occurrence + length
            if end > range_start and occurrence < range_end or (length == timedelta(0) and range_start <= occurrence < range_end):
                found.append(
                    CalendarEvent(
                        title=str(event.get("SUMMARY", "(cím nélkül)")) or "(cím nélkül)",
                        start=occurrence,
                        end=end,
                        all_day=all_day,
                        location=str(event.get("LOCATION", "")),
                    )
                )
    return sorted(found, key=lambda item: (not item.all_day, item.start, item.title))


def _parse_duration(value: str) -> timedelta:
    match = re.fullmatch(r"([+-])?P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?", value.strip())
    if not match:
        return timedelta(0)
    sign, weeks, days, hours, minutes, seconds = match.groups()
    total = timedelta(
        weeks=int(weeks or 0), days=int(days or 0), hours=int(hours or 0),
        minutes=int(minutes or 0), seconds=int(seconds or 0),
    )
    return -total if sign == "-" else total


# --- Fetching ------------------------------------------------------------------


def fetch_text(source: str) -> str:
    if source.startswith(("http://", "https://", "webcal://")):
        url = "https://" + source.removeprefix("webcal://") if source.startswith("webcal://") else source
        request = urllib.request.Request(url, headers={"User-Agent": "Braien/0.1"})
        try:
            with urllib.request.urlopen(request, timeout=15) as response:
                return response.read().decode("utf-8", errors="replace")
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            raise ValueError("Most nem érem el a naptárat.") from error
    path = Path(source).expanduser()
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError as error:
        raise ValueError(f"Nem tudom megnyitni a naptárfájlt: {path}") from error


def mask_source(source: str) -> str:
    """Hide the private part of a calendar link when showing it."""
    if source.startswith(("http://", "https://", "webcal://")):
        host = re.sub(r"^[a-z]+://", "", source).split("/", 1)[0]
        return f"{host}/… (privát link)"
    return source


class CalendarService:
    def __init__(
        self,
        settings: SettingsStore,
        fetch: FetchText = fetch_text,
        monotonic: Callable[[], float] = clock.monotonic,
    ) -> None:
        self._settings = settings
        self._fetch = fetch
        self._monotonic = monotonic
        self._cache: tuple[str, float, str] | None = None  # (source, fetched at, text)

    def source(self) -> str:
        return str(self._settings.get("calendar_source") or "")

    def set_source(self, source: str) -> str:
        clean = source.strip().strip('"')
        if not clean:
            raise ValueError("Add meg az .ics linket vagy fájlt.")
        text = self._fetch(clean)
        if "BEGIN:VCALENDAR" not in text.upper():
            raise ValueError("Ez nem iCalendar (.ics) tartalom.")
        self._settings.set("calendar_source", clean)
        self._cache = (clean, self._monotonic(), text)
        return f"Beállítottam a naptárat: {mask_source(clean)}."

    def clear(self) -> None:
        self._settings.set("calendar_source", "")
        self._cache = None

    def events(self, start: datetime, end: datetime) -> list[CalendarEvent]:
        source = self.source()
        if not source:
            raise ValueError("Még nincs naptár. Állítsd be így: /calendar set <iCal link vagy .ics fájl>")
        now = self._monotonic()
        if self._cache is None or self._cache[0] != source or now - self._cache[1] > CACHE_SECONDS:
            self._cache = (source, now, self._fetch(source))
        return parse_events(self._cache[2], start, end)

    def day(self, day: date, local: tzinfo | None = None) -> list[CalendarEvent]:
        zone = local or datetime.now().astimezone().tzinfo
        start = datetime.combine(day, time(0), tzinfo=zone)
        return self.events(start, start + timedelta(days=1))


def describe_events(events: list[CalendarEvent], label: str) -> str:
    if not events:
        return f"{label} nincs naptári eseményed."
    rows = []
    for event in events:
        when = "egész nap" if event.all_day else f"{event.start:%H:%M}–{event.end:%H:%M}"
        where = f" ({event.location})" if event.location else ""
        rows.append(f"• {when} {event.title}{where}")
    return f"{label}:\n" + "\n".join(rows)


class CalendarTool:
    name = "calendar_events"
    description = "Felsorolja a felhasználó mai vagy holnapi naptári eseményeit."
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {"day": {"type": "string", "enum": ["today", "tomorrow"]}},
        "additionalProperties": False,
    }

    def __init__(self, service: CalendarService, today: Callable[[], date] = date.today) -> None:
        self._service = service
        self._today = today

    def execute(self, arguments: Mapping[str, object]) -> str:
        tomorrow = arguments.get("day") == "tomorrow"
        day = self._today() + timedelta(days=1 if tomorrow else 0)
        try:
            events = self._service.day(day)
        except ValueError as error:
            return str(error)
        label = f"Holnap ({_HU_DAY_NAMES[day.weekday()]})" if tomorrow else "Ma"
        return describe_events(events, label)


class MeetingSensor:
    """Proactive heads-up a few minutes before a calendar event starts."""

    def __init__(self, settings: SettingsStore, service: CalendarService) -> None:
        self._settings = settings
        self._service = service
        self._warned: set[tuple[str, datetime]] = set()

    def check(self, now: datetime) -> list[Notice]:
        minutes = int(self._settings.get("meeting_warn_minutes"))  # type: ignore[arg-type]
        if minutes <= 0 or not self._service.source():
            return []
        try:
            events = self._service.events(now, now + timedelta(minutes=minutes))
        except ValueError:
            return []  # offline or a broken link: stay quiet
        notices = []
        for event in events:
            key = (event.title, event.start)
            if event.all_day or event.start <= now or key in self._warned:
                continue
            self._warned.add(key)
            left = max(1, round((event.start - now).total_seconds() / 60))
            where = f" ({event.location})" if event.location else ""
            notices.append(Notice(f"meeting-{event.start.isoformat()}", f"{left} perc múlva: {event.title}{where}."))
        return notices
