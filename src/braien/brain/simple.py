"""A small deterministic router in front of the local chat brain."""

import re
from datetime import date
from collections.abc import Callable
from typing import Protocol

from braien.core.contracts import AssistantResponse, Brain, BrainResult, ToolCall
from braien.core.commands import HELP_TEXT
from braien.core.focus_timer import MAX_TIMER_SECONDS
from braien.core.when import find_schedule
from braien.tools.chance import split_options
from braien.tools.countdown import resolve_target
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
    r"napot|napos|nap|órát|órás|óra|ó|percet|perces|perc|"
    r"másodpercet|másodperces|másodperc|mp)\b",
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
        elif unit in {"h", "hr", "hrs", "hour", "hours"} or unit.startswith(("óra", "órá")) or unit == "ó":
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


_COUNTDOWN = re.compile(
    r"hány nap múlva (?:lesz|van|jön) (?:a |az )?(.+)$|"
    r"(?:hány nap (?:van )?(?:még )?|mennyi (?:idő )?van (?:még )?|meddig kell várni |"
    r"how many days (?:are )?(?:there )?(?:left )?(?:until|till) |days (?:until|till) )(.+)$",
)
_SNOOZE = re.compile(r"(?:szundi|szundizz|snooze)(?:\s+(?:még\s+)?(.+?))?(?:\s+(?:múlva|mulva))?")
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
            (result for region in regions if (result := find_schedule(region)) is not None),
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
    arguments: dict[str, object] = {"when": when_text, "text": rest}
    if found.repeat is not None:
        arguments["repeat"] = found.repeat
    return ToolCall("add_reminder", arguments)


_HU_SMALL_NUMBERS = {"egy": 1, "két": 2, "kettő": 2, "három": 3, "négy": 4, "öt": 5, "hat": 6,
                     "a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5}
_COIN_PHRASES = ("fej vagy írás", "fej vagy iras", "dobj fel egy érmét", "dobj fel egy pénzt",
                 "pénzfeldobás", "penzfeldobas", "flip a coin", "heads or tails", "toss a coin")
_DICE_REQUEST = re.compile(r"\b(?:dobj|roll)\b.*?(?:kockával|kockaval|dobókockával|dice|die|\b\d*d\d+\b)")
_DICE_COUNT = re.compile(
    r"\b(\d+|egy|két|kettő|három|négy|öt|hat|a|an|one|two|three|four|five)\s+"
    r"(?:\d+\s*oldalú\s+|\d+-sided\s+)?(?:dobó)?(?:kockával|kockaval|dice|die)\b"
)
_DICE_SIDES = re.compile(r"(\d+)\s*(?:oldalú|-sided)|\bd(\d+)\b")
_DICE_NOTATION = re.compile(r"\b(\d+)d(\d+)\b")
_CHOOSE = re.compile(
    r"\b(?:válassz|valassz|döntsd el|melyiket válasszam|mit válasszak|choose|pick one)\b"
    r"(?:\s+(?:te|helyettem|nekem|közülük|kozuluk|between|from)\b)*\s*:?\s*",
    re.IGNORECASE,
)


def _chance_request(message: str, command: str) -> ToolCall | None:
    if any(phrase in command for phrase in _COIN_PHRASES):
        return ToolCall("flip_coin")
    if _DICE_REQUEST.search(command):
        notation = _DICE_NOTATION.search(command)
        if notation:
            return ToolCall("roll_dice", {"count": int(notation.group(1)), "sides": int(notation.group(2))})
        arguments: dict[str, object] = {}
        count = _DICE_COUNT.search(command)
        if count:
            word = count.group(1)
            arguments["count"] = int(word) if word.isdecimal() else _HU_SMALL_NUMBERS[word]
        sides = _DICE_SIDES.search(command)
        if sides:
            arguments["sides"] = int(sides.group(1) or sides.group(2))
        return ToolCall("roll_dice", arguments)
    if any(word in command for word in ("szám", "number")) and any(
        word in command for word in ("mondj", "sorsolj", "véletlen", "random", "pick", "give me")
    ):
        numbers = re.findall(r"-?\d+", command)
        if len(numbers) == 2:
            return ToolCall("random_number", {"minimum": int(numbers[0]), "maximum": int(numbers[1])})
    choose = _CHOOSE.search(message)
    if choose:
        after = message[choose.end() :]
        before = message[: choose.start()]
        for candidate in (after, before):
            text = candidate
            if re.search(r"\bbetween\b", choose.group(0), re.IGNORECASE):
                text = re.sub(r"\s+and\s+", ", ", text, flags=re.IGNORECASE)
            options = split_options(text)
            if len(options) >= 2:
                return ToolCall("choose_option", {"options": options})
    return None


_MUTE = re.compile(r"^(?:kérlek\s+)?ne zavarj(?:\s+(?:most|egy kicsit|kérlek))*(?:\s+(.+))?$")
_MUTE_AMOUNT = re.compile(r"(\d+|egy|két|három|fél)\s*(óra|órá|perc)")
_PERSONA_JARVIS = re.compile(
    r"(?:legyél|légy|viselkedj|beszélj|válaszolj)\b[^.!?]{0,20}?\bjarvis\b(?!\s*(?:nélkül|helyett))|"
    r"(?:kapcsold be|indítsd)\s+a\s+jarvis(?:-|\s+)(?:stílust|személyiséget|módot)|be like jarvis"
)
_PERSONA_DEFAULT = re.compile(
    r"(?:legyél|légy)\s+(?:újra\s+)?(?:a\s+)?(?:régi|önmagad|normál|normális)|"
    r"(?:kapcsold ki|ne legyél)\s+(?:a\s+)?jarvis|stop being jarvis"
)
_WEATHER_PHRASES = (
    "milyen idő", "milyen az idő", "milyen időjárás", "időjárás", "idojaras",
    "esni fog", "kell esernyő", "kell-e esernyő", "hány fok van", "hány fok lesz",
    "what's the weather", "what is the weather", "weather today", "will it rain",
)
_REMEMBER = re.compile(
    r"^(?:brain,?\s+)?(?:jegyezd meg|jegyezd fel|jegyezz fel|jegyezz meg|emlékezz rá|remember that|remember)"
    r"\s*[:,]?\s*(?:hogy\s+)?(.+)$",
    re.IGNORECASE,
)
_WHAT_DO_YOU_KNOW = ("mit tudsz rólam", "mire emlékszel", "mit jegyeztél meg", "what do you know about me")
_HOME_SWITCH = re.compile(r"^(?:kérlek\s+)?(?:kapcsold|kapcsolj|kapcsoljad)\s+(fel|be|le|ki)\s+(?:a\s+|az\s+)?(.+)$")
_HOME_OPEN = re.compile(r"^(?:kérlek\s+)?(?:nyisd ki|nyisd fel|húzd fel)\s+(?:a\s+|az\s+)?(.+)$")
_HOME_CLOSE = re.compile(r"^(?:kérlek\s+)?(?:csukd be|húzd le|engedd le)\s+(?:a\s+|az\s+)?(.+)$")
_HOME_DIM = re.compile(
    r"^(?:állítsd|tedd|vedd)\s+(?:a\s+|az\s+)?(.+?)\s+(?:fényerejét\s+)?(\d{1,3})\s*(?:%|százalék)\w*(?:-ra|-re|ra|re)?$"
)
_HOME_SCENE = re.compile(r"^(?:indítsd|indítsd el|kapcsold be|jöhet)\s+(?:a\s+|az\s+)?(.+?\s+(?:jelenetet|jelenet|hangulatot))$")
_HOME_OVERVIEW = ("mi van bekapcsolva", "mi ég", "milyen lámpák égnek", "what's on at home")
_BRIEFING_PHRASES = (
    "mi vár ma rám", "mi vár rám ma", "mi vár ma", "napi összefoglaló", "reggeli beszámoló",
    "foglald össze a napom", "foglald össze a mai napot", "brief me", "daily briefing", "what's my day",
)
_CALENDAR_PHRASES = (
    "programom", "naptár", "naptar", "meetingem", "megbeszélésem", "találkozóm van",
    "what's on my calendar", "my calendar", "meetings today", "my schedule",
)
_UNMUTE = ("zavarhatsz", "szólhatsz újra", "újra szólhatsz", "beszélhetsz újra", "vége a csendnek")


def _mute_minutes(rest: str | None) -> int | None:
    if not rest:
        return 60
    match = _MUTE_AMOUNT.search(rest)
    if not match:
        return None
    word, unit = match.groups()
    amount = {"egy": 1, "két": 2, "három": 3, "fél": 0.5}.get(word) or float(word)
    minutes = int(amount * (60 if unit.startswith("ór") else 1))
    return minutes if 1 <= minutes <= 24 * 60 else None


class ProtocolFinder(Protocol):
    def find(self, text: str) -> object | None: ...


def _home_request(command: str) -> ToolCall | None:
    """Smart-home phrases such as "kapcsold le a villanyt a nappaliban"."""
    scene = _HOME_SCENE.match(command)
    if scene:
        return ToolCall("home_control", {"target": scene.group(1), "action": "on"})
    dim = _HOME_DIM.match(command)
    if dim and 1 <= int(dim.group(2)) <= 100:
        target = re.sub(r"\s+fényerejét$", "", dim.group(1))
        return ToolCall("home_control", {"target": target, "action": "on", "brightness": int(dim.group(2))})
    switch = _HOME_SWITCH.match(command)
    if switch:
        action = "on" if switch.group(1) in {"fel", "be"} else "off"
        return ToolCall("home_control", {"target": switch.group(2), "action": action})
    opened = _HOME_OPEN.match(command)
    if opened:
        return ToolCall("home_control", {"target": opened.group(1), "action": "open"})
    closed = _HOME_CLOSE.match(command)
    if closed:
        return ToolCall("home_control", {"target": closed.group(1), "action": "close"})
    if any(phrase in command for phrase in _HOME_OVERVIEW):
        return ToolCall("home_status")
    return None


class SimpleBrain:
    def __init__(
        self,
        fallback: Brain | None = None,
        protocols: ProtocolFinder | None = None,
        home_ready: Callable[[], bool] = lambda: False,
    ) -> None:
        self._fallback = fallback
        self._protocols = protocols
        self._home_ready = home_ready

    def respond(self, message: str) -> BrainResult:
        command = message.strip().casefold().rstrip(" ?!.,")
        if command in {"help", "segítség", "súgó"}:
            return AssistantResponse(HELP_TEXT)
        if self._protocols is not None:
            protocol = self._protocols.find(message)
            if protocol is not None:
                return ToolCall("run_protocol", {"name": getattr(protocol, "name")})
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
        # The "turn it off" phrases are checked first: "ne legyél Jarvis" also names Jarvis.
        if _PERSONA_DEFAULT.search(command):
            return ToolCall("set_preference", {"key": "persona", "value": "default"})
        if _PERSONA_JARVIS.search(command):
            return ToolCall("set_preference", {"key": "persona", "value": "jarvis"})
        mute = _MUTE.fullmatch(command)
        if mute:
            minutes = _mute_minutes(mute.group(1))
            if minutes is not None:
                return ToolCall("mute_notifications", {"minutes": minutes})
        if any(phrase in command for phrase in _UNMUTE):
            return ToolCall("unmute_notifications")
        if any(phrase in command for phrase in _BRIEFING_PHRASES):
            return ToolCall("briefing")
        if any(phrase in command for phrase in _WEATHER_PHRASES) and not command.startswith("/"):
            if "holnap" in command or "tomorrow" in command:
                return ToolCall("weather", {"day": "tomorrow"})
            return ToolCall("weather")
        if any(phrase in command for phrase in _CALENDAR_PHRASES) and not any(
            verb in command for verb in ("állítsd", "add hozzá", "vegyél fel", "írd be", "set ")
        ):
            tomorrow = "holnap" in command or "tomorrow" in command
            return ToolCall("calendar_events", {"day": "tomorrow" if tomorrow else "today"})
        countdown = _COUNTDOWN.search(command)
        if countdown:
            target = (countdown.group(1) or countdown.group(2)).strip()
            try:
                resolve_target(target, date.today())
            except ValueError:
                pass  # not a date we know; let the chat model answer
            else:
                return ToolCall("countdown", {"target": target})
        if any(word in command for word in ("exportáld", "exportald", "export")) and any(
            word in command for word in ("adat", "mindent", "everything", "my data", "jegyzet", "teendő")
        ):
            return ToolCall("export_data")
        chance = _chance_request(message.strip(), command)
        if chance is not None:
            return chance
        snooze = _SNOOZE.fullmatch(command)
        if snooze:
            delay = 600
            if snooze.group(1):
                parsed, _ = _duration_from_text(snooze.group(1), 24 * 60 * 60)
                if parsed is None:
                    return AssistantResponse("A szundi 1 másodperc és 24 óra közötti lehet.")
                delay = parsed
            return ToolCall("snooze_reminder", {"delay_seconds": delay})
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
        if any(phrase in command for phrase in ("szokás", "szokas", "habit")) and any(
            phrase in command
            for phrase in ("statisztik", "hogy állok", "hogyan állok", "hogy haladok", "stats", "how am i doing")
        ):
            return ToolCall("habit_stats")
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
                "jegyezd fel",
                "jegyezz fel",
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

        if ("képernyő" in command or "screen" in command) and not command.startswith(
            ("kapcsold", "zárd", "lock", "turn")
        ):
            return ToolCall("look_at_screen", {"question": message.strip()})
        if self._home_ready():
            home = _home_request(command)
            if home is not None:
                return home
        remember = _REMEMBER.match(message.strip())
        if remember and not _TODO_MARKER.search(message):
            note = remember.group(1).strip().rstrip(".!")
            if len(note) >= 3:
                return ToolCall("save_note", {"note": note})
        if any(phrase in command for phrase in _WHAT_DO_YOU_KNOW):
            return ToolCall("list_notes")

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
