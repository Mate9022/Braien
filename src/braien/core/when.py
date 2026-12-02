"""Understands absolute Hungarian (and simple English) points in time.

Examples: "holnap 9-kor", "pénteken 14:30-kor", "ma délután 3-kor", "délben",
"14:30", "tomorrow at 9", "friday 6pm". Relative delays ("10 perc múlva") are
handled elsewhere; this module only deals with clock times and day names.
"""

import re
from dataclasses import dataclass
from datetime import datetime, timedelta


DEFAULT_HOUR = 9

_DAY = re.compile(
    r"\b(holnapután|holnap|ma|today|tomorrow|"
    r"hétfőn|hétfő|kedden|kedd|szerdán|szerda|csütörtökön|csütörtök|"
    r"pénteken|péntek|szombaton|szombat|vasárnap|"
    r"monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b",
    re.IGNORECASE,
)
_SPECIAL_TIME = re.compile(r"\b(délben|délkor|éjfélkor|éjfél|noon|midnight)\b", re.IGNORECASE)
_CLOCK = re.compile(
    r"\b(?:(?P<part>reggel|délelőtt|délután|este|éjjel|"
    r"in the morning|in the afternoon|in the evening)\s+)?"
    r"(?P<at>at\s+)?"
    r"(?P<hour>\d{1,2})(?:[:.](?P<minute>\d{2}))?"
    r"(?:\s*(?P<ampm>am|pm))?"
    r"(?P<suffix>-?kor\b|\s*órakor\b)?",
    re.IGNORECASE,
)
_RELATIVE_OFFSETS = {"ma": 0, "today": 0, "holnap": 1, "tomorrow": 1, "holnapután": 2}
_WEEKDAY_PREFIXES = (
    ("hétf", 0), ("kedd", 1), ("szerd", 2), ("csüt", 3), ("pént", 4), ("szomb", 5), ("vasár", 6),
    ("mon", 0), ("tue", 1), ("wed", 2), ("thu", 3), ("fri", 4), ("sat", 5), ("sun", 6),
)
_PM_PARTS = {"délután", "este", "in the afternoon", "in the evening"}
_HU_WEEKDAYS = ("hétfő", "kedd", "szerda", "csütörtök", "péntek", "szombat", "vasárnap")
_HU_MONTHS = (
    "jan.", "febr.", "márc.", "ápr.", "máj.", "jún.",
    "júl.", "aug.", "szept.", "okt.", "nov.", "dec.",
)


@dataclass(frozen=True)
class When:
    """A resolved point in time and the span of text that described it."""

    due: datetime
    start: int
    end: int


def _weekday(word: str) -> int | None:
    lowered = word.casefold()
    for prefix, weekday in _WEEKDAY_PREFIXES:
        if lowered.startswith(prefix):
            return weekday
    return None


def _clock_from_match(match: re.Match[str]) -> tuple[int, int, bool] | None:
    """Return (hour, minute, ambiguous); ambiguous means no am/pm or part of day was given."""
    hour = int(match.group("hour"))
    minute = int(match.group("minute") or 0)
    has_marker = bool(
        match.group("minute") or match.group("suffix") or match.group("ampm") or match.group("at")
    )
    if not has_marker:
        return None  # a bare number such as "5" is not a clock time
    part = (match.group("part") or "").casefold()
    ampm = (match.group("ampm") or "").casefold()
    ambiguous = not part and not ampm and hour < 12
    if ambiguous and 1 <= hour <= 6:
        # In everyday Hungarian "3-kor" means 15:00, not 03:00.
        hour += 12
        ambiguous = False
    if ampm == "pm" or part in _PM_PARTS:
        if hour < 12:
            hour += 12
    elif ampm == "am" and hour == 12:
        hour = 0
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError("Érvénytelen időpont.")
    return hour, minute, ambiguous


def find_when(text: str, now: datetime | None = None) -> When | None:
    """Find a day and/or clock time in ``text``.

    Returns ``None`` when the text names neither. Raises ``ValueError`` when the
    text names a time that cannot be used (for example "ma 8-kor" at 10 o'clock).
    """
    now = now or datetime.now().astimezone()
    day_match = _DAY.search(text)
    special_match = _SPECIAL_TIME.search(text)
    clock: tuple[int, int] | None = None
    clock_span: tuple[int, int] | None = None
    ambiguous = False
    if special_match:
        word = special_match.group(1).casefold()
        clock = (12, 0) if word in {"délben", "délkor", "noon"} else (0, 0)
        clock_span = special_match.span()
    else:
        for match in _CLOCK.finditer(text):
            resolved = _clock_from_match(match)
            if resolved is not None:
                clock = resolved[:2]
                ambiguous = resolved[2]
                clock_span = match.span()
                break
    if day_match is None and clock is None:
        return None

    hour, minute = clock if clock is not None else (DEFAULT_HOUR, 0)
    base = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    today_only = day_match is None or day_match.group(1).casefold() in {"ma", "today"}
    if ambiguous and today_only and base <= now < base + timedelta(hours=12):
        base += timedelta(hours=12)  # "ma 9-kor" said at 11:00 means 21:00 today

    if day_match is None:
        due = base if base > now else base + timedelta(days=1)
        if clock == (0, 0) and special_match is not None:
            due = base + timedelta(days=1) if base <= now else base
    else:
        word = day_match.group(1).casefold()
        if word in _RELATIVE_OFFSETS:
            due = base + timedelta(days=_RELATIVE_OFFSETS[word])
            if due <= now:
                raise ValueError("Ez az időpont már elmúlt.")
        else:
            weekday = _weekday(word)
            assert weekday is not None
            offset = (weekday - now.weekday()) % 7
            due = base + timedelta(days=offset)
            if due <= now:
                due += timedelta(days=7)

    spans = [span for span in (day_match.span() if day_match else None, clock_span) if span]
    start = min(span[0] for span in spans)
    end = max(span[1] for span in spans)
    return When(due=due, start=start, end=end)


def describe_due(due: datetime, now: datetime | None = None) -> str:
    """Short Hungarian description such as "ma 14:30", "holnap 09:00", "dec. 4. (péntek) 10:00"."""
    now = now or datetime.now().astimezone()
    days = (due.date() - now.date()).days
    if days == 0:
        prefix = "ma"
    elif days == 1:
        prefix = "holnap"
    elif 2 <= days <= 6:
        prefix = f"{_HU_WEEKDAYS[due.weekday()]} ({_HU_MONTHS[due.month - 1]} {due.day}.)"
    else:
        prefix = f"{_HU_MONTHS[due.month - 1]} {due.day}. ({_HU_WEEKDAYS[due.weekday()]})"
    return f"{prefix} {due:%H:%M}"
