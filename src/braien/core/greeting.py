"""A short, personal greeting that Brain prints when it starts."""

from datetime import datetime


def _salutation(hour: int) -> str:
    if 5 <= hour < 10:
        return "Jó reggelt"
    if 10 <= hour < 18:
        return "Szia"
    if 18 <= hour < 23:
        return "Jó estét"
    return "Még fent vagy? Szia"


def _count(amount: int, noun: str) -> str:
    return f"{amount} {noun}"


def startup_greeting(
    now: datetime,
    name: str | None = None,
    open_todos: int = 0,
    reminders_today: int = 0,
    habits_left: int = 0,
) -> str:
    """Build a one-glance summary of the day, e.g. for "brain" at launch."""
    greeting = _salutation(now.hour) + (f", {name}" if name else "") + "!"
    items = []
    if open_todos:
        items.append(_count(open_todos, "nyitott teendőd"))
    if reminders_today:
        items.append(_count(reminders_today, "mai emlékeztetőd"))
    if habits_left:
        items.append(_count(habits_left, "kipipálatlan szokásod"))
    if not items:
        summary = "Mára tiszta lap: nincs nyitott teendő vagy emlékeztető."
    else:
        listed = items[0] if len(items) == 1 else ", ".join(items[:-1]) + " és " + items[-1]
        summary = f"Ma {listed} van. Részletek: /today."
    return f"{greeting} {summary}"
