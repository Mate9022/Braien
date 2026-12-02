"""Days left until a holiday or a date, e.g. "Hány nap van még karácsonyig?"."""

import re
from collections.abc import Callable, Mapping
from datetime import date, timedelta


_MONTHS = {
    "jan": 1, "febr": 2, "feb": 2, "márc": 3, "marc": 3, "mar": 3, "ápr": 4, "apr": 4,
    "máj": 5, "maj": 5, "may": 5, "jún": 6, "jun": 6, "júl": 7, "jul": 7, "aug": 8,
    "szept": 9, "sep": 9, "okt": 10, "oct": 10, "nov": 11, "dec": 12,
}
_HU_MONTH_NAMES = (
    "január", "február", "március", "április", "május", "június",
    "július", "augusztus", "szeptember", "október", "november", "december",
)
_HU_WEEKDAYS = ("hétfő", "kedd", "szerda", "csütörtök", "péntek", "szombat", "vasárnap")


def easter(year: int) -> date:
    """Western (Gregorian) Easter Sunday, using the anonymous Gregorian algorithm."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    el = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * el) // 451
    month, day = divmod(h + el - 7 * m + 114, 31)
    return date(year, month, day + 1)


def _first_sunday_of_may(year: int) -> date:
    first = date(year, 5, 1)
    return first + timedelta(days=(6 - first.weekday()) % 7)


# name -> (display name with -ig suffix, date for a given year)
_EVENTS: dict[str, tuple[str, Callable[[int], date]]] = {
    "karácsony": ("Karácsonyig", lambda y: date(y, 12, 24)),
    "szenteste": ("Szentestéig", lambda y: date(y, 12, 24)),
    "christmas": ("Karácsonyig", lambda y: date(y, 12, 24)),
    "szilveszter": ("Szilveszterig", lambda y: date(y, 12, 31)),
    "újév": ("Újévig", lambda y: date(y, 1, 1)),
    "új év": ("Újévig", lambda y: date(y, 1, 1)),
    "new year": ("Újévig", lambda y: date(y, 1, 1)),
    "mikulás": ("Mikulásig", lambda y: date(y, 12, 6)),
    "valentin-nap": ("Valentin-napig", lambda y: date(y, 2, 14)),
    "valentin nap": ("Valentin-napig", lambda y: date(y, 2, 14)),
    "valentin": ("Valentin-napig", lambda y: date(y, 2, 14)),
    "március 15": ("Március 15-ig", lambda y: date(y, 3, 15)),
    "húsvét": ("Húsvétig", easter),
    "easter": ("Húsvétig", easter),
    "pünkösd": ("Pünkösdig", lambda y: easter(y) + timedelta(days=49)),
    "anyák napja": ("Anyák napjáig", _first_sunday_of_may),
    "augusztus 20": ("Augusztus 20-ig", lambda y: date(y, 8, 20)),
    "október 23": ("Október 23-ig", lambda y: date(y, 10, 23)),
    "halloween": ("Halloweenig", lambda y: date(y, 10, 31)),
}
# Hungarian suffixed forms that do not simply end in -ig on the base word.
_ALIASES = {
    "karácsonyig": "karácsony", "szentestéig": "szenteste", "szilveszterig": "szilveszter",
    "újévig": "újév", "mikulásig": "mikulás", "húsvétig": "húsvét", "pünkösdig": "pünkösd",
    "anyák napjáig": "anyák napja", "valentin-napig": "valentin-nap", "valentinig": "valentin",
    "halloweenig": "halloween",
}
_ISO_DATE = re.compile(r"(\d{4})[-.](\d{1,2})[-.](\d{1,2})\.?")
_MONTH_DAY = re.compile(r"([a-záéíóöőúüű]+)\.?\s*(\d{1,2})\.?", re.IGNORECASE)


def _clean(target: str) -> str:
    cleaned = re.sub(r"\s+", " ", target.strip().casefold()).strip(" ?!.,")
    cleaned = re.sub(r"^(?:a|az|the)\s+", "", cleaned)
    return cleaned


def resolve_target(target: str, today: date) -> tuple[str, date]:
    """Return (label with -ig suffix, next date) for a holiday name or a written date."""
    cleaned = _clean(target)
    if not cleaned:
        raise ValueError("Add meg, meddig számoljak vissza (például karácsony vagy 2027-06-15).")
    key = _ALIASES.get(cleaned, cleaned)
    if key not in _EVENTS and key.endswith("-ig"):
        key = key[:-3]
    if key not in _EVENTS and key.endswith("ig") and key[:-2] in _EVENTS:
        key = key[:-2]
    if key in _EVENTS:
        label, for_year = _EVENTS[key]
        when = for_year(today.year)
        if when < today:
            when = for_year(today.year + 1)
        return label, when

    without_suffix = re.sub(r"(?:-?ig)$", "", cleaned)
    iso = _ISO_DATE.fullmatch(without_suffix)
    if iso:
        year, month, day = (int(part) for part in iso.groups())
        when = date(year, month, day)
        return f"{when:%Y-%m-%d}-ig", when
    month_day = _MONTH_DAY.fullmatch(without_suffix)
    if month_day:
        name, day_text = month_day.groups()
        month = next(
            (number for prefix, number in _MONTHS.items() if name.casefold().startswith(prefix)),
            None,
        )
        if month is not None:
            when = date(today.year, month, int(day_text))
            if when < today:
                when = date(today.year + 1, month, int(day_text))
            return f"{_HU_MONTH_NAMES[month - 1].capitalize()} {when.day}-ig", when
    raise ValueError(f"Nem ismerem ezt a dátumot: {target.strip()}. Írd így: 2027-06-15.")


def describe_countdown(label: str, when: date, today: date) -> str:
    days = (when - today).days
    pretty = f"{when.year}. {_HU_MONTH_NAMES[when.month - 1]} {when.day}., {_HU_WEEKDAYS[when.weekday()]}"
    if days == 0:
        return f"Ma van! ({pretty})"
    if days < 0:
        return f"{pretty} már elmúlt, {-days} napja volt."
    weeks, rest = divmod(days, 7)
    extra = ""
    if weeks:
        extra = f" – {weeks} hét" + (f" és {rest} nap" if rest else "")
    if days == 1:
        return f"{label} már csak 1 nap van: holnap ({pretty})!"
    return f"{label} még {days} nap van ({pretty}){extra}."


class CountdownTool:
    name = "countdown"
    description = (
        "Megmondja, hány nap van még egy ünnepig vagy dátumig, például karácsony, "
        "szilveszter, húsvét, pünkösd, augusztus 20 vagy 2027-06-15."
    )
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {"target": {"type": "string", "maxLength": 60}},
        "required": ["target"],
        "additionalProperties": False,
    }

    def __init__(self, today: Callable[[], date] = date.today) -> None:
        self._today = today

    def execute(self, arguments: Mapping[str, object]) -> str:
        target = arguments.get("target")
        if not isinstance(target, str):
            raise ValueError("Add meg, meddig számoljak vissza.")
        today = self._today()
        label, when = resolve_target(target, today)
        return describe_countdown(label, when, today)
