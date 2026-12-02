"""A small deterministic router in front of the local chat brain."""

import re

from braien.core.contracts import AssistantResponse, Brain, BrainResult, ToolCall
from braien.core.commands import HELP_TEXT
from braien.core.focus_timer import MAX_TIMER_SECONDS
from braien.core.when import find_when
from braien.tools.reminders import MAX_REMINDER_SECONDS


_TODO_MARKER = re.compile(
    r"(?:teendőként|teendőnek|teendőlistára|teendők közé|a teendőim közé|"
    r"to[- ]?do(?: list)?|task)\s*:?[\s,]*(?:hogy\s+|that\s+)?(.+)",
    re.IGNORECASE,
)
_HABIT_ADD = re.compile(
    r"(?:adj hozzá|vegyél fel|vedd fel|rögzítsd|kövesd|track)\s+"
    r"(?:(?:nekem|egy|a|az)\s+)*(?:új\s+)?szokás(?:t|nak|ként)?\s*[:,-]?\s*"
    r"(?:hogy\s+)?(.+)",
    re.IGNORECASE,
)
_HABIT_COMPLETE = re.compile(
    r"(?:jelöld(?: meg)?|pipáld ki|mark)\s+(?:késznek\s+)?(?:a\s+)?"
    r"szokást\s+([a-f0-9]{8})\b",
    re.IGNORECASE,
)
_TIMER_COMPONENT = re.compile(
    r"(\d+)\s*(days?|d|hours?|hrs?|h|minutes?|mins?|m|seconds?|secs?|s|"
    r"napos|nap|órás|óra|ó|perces|perc|másodperces|másodperc|mp)\b",
    re.IGNORECASE,
)
_CONVERSION_REQUEST = re.compile(
    r"(?:convert|váltsd át|mennyi(?:t)?(?: jelent)?)\s+"
    r"([-+]?\d+(?:[.,]\d+)?)\s*([a-záéíóöőúüű°/-]+)\s+"
    r"(?:(?:to|into|ból|ből|ban|ben|ba|be|ra|re)\s+)?"
    r"([a-záéíóöőúüű°/]+)",
    re.IGNORECASE,
)
# The name itself must be capitalised in the original message, so phrases such as
# "hívj meg" or "hívj fel anyát" are never mistaken for a new form of address.
_PROFILE_NAME_REQUEST = re.compile(
    r"(?i:szólíts|hívj|nevezz)(?:\s+(?i:engem))?\s+"
    r"([A-ZÁÉÍÓÖŐÚÜŰ][\wáéíóöőúüű-]*?)(?:nak|nek)?[\s.!?]*$",
)
_WORLD_TIME_REQUEST = re.compile(
    r"(?:mennyi az idő|hány óra van|what time is it|time in)\s+(?:in\s+)?(.+)$",
    re.IGNORECASE,
)
_CITY_TIMEZONES = {
    "budapest": "Europe/Budapest",
    "london": "Europe/London",
    "parizs": "Europe/Paris",
    "párizs": "Europe/Paris",
    "paris": "Europe/Paris",
    "berlin": "Europe/Berlin",
    "bécs": "Europe/Vienna",
    "vienna": "Europe/Vienna",
    "róma": "Europe/Rome",
    "rome": "Europe/Rome",
    "madrid": "Europe/Madrid",
    "lisszabon": "Europe/Lisbon",
    "lisbon": "Europe/Lisbon",
    "athén": "Europe/Athens",
    "athens": "Europe/Athens",
    "isztambul": "Europe/Istanbul",
    "istanbul": "Europe/Istanbul",
    "moszkva": "Europe/Moscow",
    "moscow": "Europe/Moscow",
    "kolozsvár": "Europe/Bucharest",
    "bukarest": "Europe/Bucharest",
    "new york": "America/New_York",
    "washington": "America/New_York",
    "toronto": "America/Toronto",
    "chicago": "America/Chicago",
    "los angeles": "America/Los_Angeles",
    "san francisco": "America/Los_Angeles",
    "mexikóváros": "America/Mexico_City",
    "são paulo": "America/Sao_Paulo",
    "sao paulo": "America/Sao_Paulo",
    "tokió": "Asia/Tokyo",
    "tokio": "Asia/Tokyo",
    "tokyo": "Asia/Tokyo",
    "peking": "Asia/Shanghai",
    "beijing": "Asia/Shanghai",
    "sanghaj": "Asia/Shanghai",
    "shanghai": "Asia/Shanghai",
    "szöul": "Asia/Seoul",
    "seoul": "Asia/Seoul",
    "szingapúr": "Asia/Singapore",
    "singapore": "Asia/Singapore",
    "delhi": "Asia/Kolkata",
    "új-delhi": "Asia/Kolkata",
    "mumbai": "Asia/Kolkata",
    "bangkok": "Asia/Bangkok",
    "dubai": "Asia/Dubai",
    "sydney": "Australia/Sydney",
    "melbourne": "Australia/Melbourne",
    "auckland": "Pacific/Auckland",
}


def _timezone_for_place(place: str) -> str | None:
    """Map a city (optionally with a Hungarian -ban/-ben suffix) or IANA zone to a zone name."""
    cleaned = place.strip(" ?!.,")
    if "/" in cleaned and " " not in cleaned:
        return cleaned
    key = cleaned.casefold()
    candidates = [key]
    for suffix in ("ban", "ben", "-ban", "-ben"):
        if key.endswith(suffix):
            stem = key[: -len(suffix)].rstrip("-").strip()
            candidates.append(stem)
            # Hungarian lengthens a final vowel before a suffix: Moszkva -> Moszkvában.
            if stem.endswith("á"):
                candidates.append(stem[:-1] + "a")
            elif stem.endswith("é"):
                candidates.append(stem[:-1] + "e")
    for candidate in candidates:
        if candidate in _CITY_TIMEZONES:
            return _CITY_TIMEZONES[candidate]
    return None


def _duration_from_text(message: str, maximum: int) -> tuple[int | None, list[re.Match[str]]]:
    matches = list(_TIMER_COMPONENT.finditer(message))
    if not matches:
        return None, matches
    factors = {"d": 86400, "h": 3600, "m": 60, "s": 1}
    duration = 0
    seen: set[str] = set()
    for match in matches:
        amount, raw_unit = match.groups()
        unit = raw_unit.casefold()
        if unit in {"d", "day", "days"} or unit.startswith("nap"):
            compact_unit = "d"
        elif unit in {"h", "hr", "hrs", "hour", "hours"} or unit.startswith("óra") or unit == "ó":
            compact_unit = "h"
        elif unit in {"m", "min", "mins", "minute", "minutes"} or unit.startswith("perc"):
            compact_unit = "m"
        else:
            compact_unit = "s"
        if compact_unit in seen:
            return None, matches
        seen.add(compact_unit)
        duration += int(amount) * factors[compact_unit]
    if not 1 <= duration <= maximum:
        return None, matches
    return duration, matches


_REMINDER_SEPARATOR = re.compile(r",|\bhogy\b|\bto\b", re.IGNORECASE)
_REMINDER_VERB = re.compile(r"\b(?:emlékeztess|emlekeztess)(?:\s+engem)?\b|\bremind me\b", re.IGNORECASE)
_REMINDER_LEADING_FILLER = re.compile(
    r"^(?:(?:hogy|to|múlva|mulva|majd|on|at)\b\s*,?\s*|[,.:;!?-]\s*)+",
    re.IGNORECASE,
)


def _absolute_reminder(message: str) -> BrainResult | None:
    """Route "Emlékeztess holnap 9-kor, hogy ..." to add_reminder with a ``when`` phrase."""
    separator = _REMINDER_SEPARATOR.search(message)
    regions = [message[: separator.start()]] if separator else []
    regions.append(message)
    try:
        found = next(
            (result for region in regions if (result := find_when(region)) is not None),
            None,
        )
    except ValueError as error:
        return AssistantResponse(f"Nem állítottam be az emlékeztetőt: {error}")
    if found is None:
        return None
    when_text = message[found.start : found.end].strip()
    rest = f"{message[: found.start]} {message[found.end :]}"
    rest = _REMINDER_VERB.sub(" ", rest, count=1)
    rest = re.sub(r"\s+", " ", rest).strip()
    rest = _REMINDER_LEADING_FILLER.sub("", rest).strip(" ,.!?")
    if not rest:
        return None
    return ToolCall("add_reminder", {"when": when_text, "text": rest})


class SimpleBrain:
    def __init__(self, fallback: Brain | None = None) -> None:
        self._fallback = fallback

    def respond(self, message: str) -> BrainResult:
        command = message.strip().casefold().rstrip(" ?!.,")
        if command in {"help", "segítség", "súgó"}:
            return AssistantResponse(HELP_TEXT)
        if any(phrase in command for phrase in ("beállításaim", "profile", "profil")) and any(
            phrase in command for phrase in ("mik", "mutasd", "listázd", "settings", "preferences")
        ):
            return ToolCall("get_profile")
        name_request = _PROFILE_NAME_REQUEST.search(message.strip())
        if name_request:
            name = name_request.group(1).strip()
            if name:
                return ToolCall("set_preference", {"key": "name", "value": name.title()})
        permanent = any(phrase in command for phrase in ("mostantól", "ezentúl", "alapból", "always", "from now on"))
        if permanent and any(phrase in command for phrase in ("röviden", "tömören", "concise", "brief")):
            return ToolCall("set_preference", {"key": "response_style", "value": "concise"})
        if permanent and any(phrase in command for phrase in ("részletesen", "detailed")):
            return ToolCall("set_preference", {"key": "response_style", "value": "detailed"})
        if permanent and any(phrase in command for phrase in ("angolul", "english")):
            return ToolCall("set_preference", {"key": "language", "value": "English"})
        if permanent and any(phrase in command for phrase in ("magyarul", "hungarian")):
            return ToolCall("set_preference", {"key": "language", "value": "Hungarian"})
        world_time = _WORLD_TIME_REQUEST.search(message.strip().rstrip(" ?!.,"))
        if world_time:
            timezone_name = _timezone_for_place(world_time.group(1))
            # Unknown words such as "most" fall through to the local-time check below.
            if timezone_name is not None:
                return ToolCall("world_time", {"timezone": timezone_name})
        time_requests = (
            "pontos idő",
            "mennyi az idő",
            "hány óra van",
            "what time is it",
            "what's the time",
            "current time",
        )
        if command == "idő" or any(phrase in command for phrase in time_requests):
            return ToolCall("local_time")
        date_requests = (
            "milyen dátum van",
            "mi a mai dátum",
            "mai dátum",
            "hanyadika van",
            "what is the date",
            "what's the date",
            "today's date",
            "what day is it",
        )
        if any(phrase in command for phrase in date_requests):
            return ToolCall("current_date")
        if any(phrase in command for phrase in ("emlékeztetőim", "emlekeztetoim", "my reminders")) and any(
            phrase in command for phrase in ("mutasd", "mik", "listázd", "show", "what are")
        ):
            return ToolCall("list_reminders")
        if any(phrase in command for phrase in ("emlékeztess", "emlekeztess", "remind me")):
            absolute = _absolute_reminder(message.strip())
            if absolute is not None:
                return absolute
            delay, duration_matches = _duration_from_text(message, MAX_REMINDER_SECONDS)
            if delay is not None and duration_matches:
                reminder_text = message[duration_matches[-1].end() :].strip()
                reminder_text = re.sub(
                    r"^(?:(?:múlva|mulva|később|kesobb|hogy|to)\s*,?\s*)+",
                    "",
                    reminder_text,
                    flags=re.IGNORECASE,
                ).strip(" ,.!?")
                if reminder_text:
                    return ToolCall(
                        "add_reminder",
                        {"delay_seconds": delay, "text": reminder_text},
                    )
        habit_complete = _HABIT_COMPLETE.search(command)
        if habit_complete:
            return ToolCall("complete_habit", {"habit_id": habit_complete.group(1)})
        if any(phrase in command for phrase in ("szokásaim", "szokasaim", "szokáslista", "habits")) and any(
            phrase in command for phrase in ("mutasd", "mik", "listázd", "show", "what are")
        ):
            return ToolCall("list_habits")
        habit_add = _HABIT_ADD.search(message)
        if habit_add:
            name = habit_add.group(1).strip().rstrip(".!? ")
            if name:
                return ToolCall("add_habit", {"name": name})
        conversion = _CONVERSION_REQUEST.search(message)
        if conversion:
            value, from_unit, to_unit = conversion.groups()
            return ToolCall(
                "convert_units",
                {"value": value.replace(",", "."), "from_unit": from_unit, "to_unit": to_unit},
            )
        todo_add = _TODO_MARKER.search(message)
        if todo_add and any(
            phrase in command
            for phrase in (
                "írd fel",
                "írj fel",
                "vegyél fel",
                "add hozzá",
                "add to",
                "add ",
                "write down",
            )
        ):
            todo_text = todo_add.group(1).strip().rstrip(".!? ")
            if todo_text:
                return ToolCall("add_todo", {"text": todo_text})

        if any(
            phrase in command
            for phrase in ("teendőim", "teendőlista", "feladataim", "todo list", "my tasks")
        ) and any(phrase in command for phrase in ("mutasd", "mik", "listázd", "show", "what are")):
            include_completed = any(phrase in command for phrase in ("kész", "befejezett", "completed"))
            return ToolCall("list_todos", {"include_completed": include_completed})

        timer_mentioned = any(
            phrase in command for phrase in ("időzítő", "időzítőt", "visszaszámlál", "timer", "countdown")
        )
        timer_requested = any(
            phrase in command
            for phrase in ("indíts", "indits", "állíts be", "allits be", "kezdj", "start", "set ")
        )
        if timer_mentioned and timer_requested:
            seconds, _ = _duration_from_text(message, MAX_TIMER_SECONDS)
            if seconds is not None:
                return ToolCall("start_timer", {"duration_seconds": seconds, "label": "fókusz"})
        if not command:
            return AssistantResponse("Nem hallottam parancsot.")
        if self._fallback is not None:
            return self._fallback.respond(message)
        return AssistantResponse(f"Ezt még nem tudom: {message.strip()}")

    def clear_history(self) -> None:
        if self._fallback is not None:
            self._fallback.clear_history()
