"""Persistent local reminders with a lightweight background scheduler."""

import json
import logging
import re
import threading
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta
from pathlib import Path
from uuid import uuid4

from braien.core.storage import data_path, write_json_atomic
from braien.core.when import REPEATS, describe_due, describe_repeat, find_when, next_occurrence


MAX_REMINDER_SECONDS = 30 * 24 * 60 * 60
MAX_REMINDER_TEXT = 500
MAX_REMINDERS = 300
_LOGGER = logging.getLogger(__name__)
_DURATION_TOKEN = re.compile(r"(\d+)(d|h|m|s)")


def parse_reminder_delay(value: str) -> int:
    raw = value.strip().casefold()
    if raw.isdecimal():
        seconds = int(raw) * 60
    else:
        compact = re.sub(r"\s+", "", raw)
        matches = list(_DURATION_TOKEN.finditer(compact))
        if not matches or "".join(match.group(0) for match in matches) != compact:
            raise ValueError("Használj például 20m, 2h vagy 1d formátumot.")
        factors = {"d": 86400, "h": 3600, "m": 60, "s": 1}
        seen: set[str] = set()
        seconds = 0
        for match in matches:
            amount, unit = match.groups()
            if unit in seen:
                raise ValueError("Egy időegységet csak egyszer adj meg, például 1d2h.")
            seen.add(unit)
            seconds += int(amount) * factors[unit]
    if not 1 <= seconds <= MAX_REMINDER_SECONDS:
        raise ValueError("Az emlékeztető 1 másodperc és 30 nap közötti lehet.")
    return seconds


def default_reminders_path() -> Path:
    return data_path("reminders.json", "BRAIEN_REMINDERS_PATH")


class ReminderStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or default_reminders_path()
        self._lock = threading.RLock()

    def read(self) -> list[dict[str, str]]:
        with self._lock:
            if not self.path.exists():
                return []
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, list):
                raise ValueError("Az emlékeztetőfájl formátuma nem megfelelő.")
            return [
                item
                for item in data
                if isinstance(item, dict)
                and isinstance(item.get("id"), str)
                and isinstance(item.get("text"), str)
                and isinstance(item.get("due_at"), str)
                and isinstance(item.get("created_at"), str)
                and (item.get("fired_at") is None or isinstance(item.get("fired_at"), str))
                and (item.get("repeat") is None or item.get("repeat") in REPEATS)
            ]

    def add(
        self,
        delay_seconds: int | None,
        text: str,
        due_at: datetime | None = None,
        repeat: str | None = None,
    ) -> dict[str, str | None]:
        if repeat is not None and repeat not in REPEATS:
            raise ValueError("Az ismétlés értéke daily, weekdays vagy weekly lehet.")
        now = datetime.now().astimezone()
        if due_at is not None:
            if due_at.tzinfo is None:
                due_at = due_at.astimezone()
            delay_seconds = int((due_at - now).total_seconds())
            if delay_seconds < 1:
                raise ValueError("Ez az időpont már elmúlt.")
        if (
            delay_seconds is None
            or isinstance(delay_seconds, bool)
            or not 1 <= delay_seconds <= MAX_REMINDER_SECONDS
        ):
            raise ValueError("Az emlékeztető 1 másodperc és 30 nap közötti lehet.")
        clean_text = text.strip()
        if not clean_text:
            raise ValueError("Az emlékeztető szövege hiányzik.")
        if len(clean_text) > MAX_REMINDER_TEXT:
            raise ValueError(f"Az emlékeztető legfeljebb {MAX_REMINDER_TEXT} karakter lehet.")

        due = due_at if due_at is not None else now + timedelta(seconds=delay_seconds)
        if repeat == "weekdays":
            while due.weekday() >= 5:
                due += timedelta(days=1)
        reminder: dict[str, str | None] = {
            "id": uuid4().hex[:8],
            "created_at": now.isoformat(timespec="seconds"),
            "due_at": due.isoformat(timespec="seconds"),
            "text": clean_text,
            "fired_at": None,
        }
        if repeat is not None:
            reminder["repeat"] = repeat
        with self._lock:
            reminders = [*self.read(), reminder]
            pending = [item for item in reminders if item.get("fired_at") is None]
            fired = [item for item in reminders if item.get("fired_at") is not None]
            self._write([*fired[-MAX_REMINDERS:], *pending[-MAX_REMINDERS:]])
        return reminder

    def list_pending(self) -> list[dict[str, str]]:
        now = datetime.now().astimezone()
        return [
            item
            for item in self.read()
            if item.get("fired_at") is None and datetime.fromisoformat(item["due_at"]) > now
        ]

    def cancel(self, reminder_id: str) -> bool:
        with self._lock:
            reminders = self.read()
            remaining = [
                item
                for item in reminders
                if not (item["id"] == reminder_id and item.get("fired_at") is None)
            ]
            if len(remaining) == len(reminders):
                return False
            self._write(remaining)
            return True

    def mark_due(self) -> list[dict[str, str]]:
        now = datetime.now().astimezone()
        due: list[dict[str, str]] = []
        with self._lock:
            reminders = self.read()
            for item in reminders:
                if item.get("fired_at") is not None:
                    continue
                scheduled = datetime.fromisoformat(item["due_at"])
                if scheduled <= now:
                    due.append({key: value for key, value in item.items() if isinstance(value, str)})
                    repeat = item.get("repeat")
                    if isinstance(repeat, str):
                        # Repeating reminders stay pending and move to their next occurrence.
                        following = next_occurrence(scheduled, repeat, now)
                        item["due_at"] = following.isoformat(timespec="seconds")
                        item["last_fired_at"] = now.isoformat(timespec="seconds")
                    else:
                        item["fired_at"] = now.isoformat(timespec="seconds")
            if due:
                self._write(reminders)
        return due

    def _write(self, reminders: list[dict[str, object]]) -> None:
        write_json_atomic(self.path, reminders)


class ReminderService:
    def __init__(
        self,
        store: ReminderStore | None = None,
        on_reminder: Callable[[str], None] | None = None,
        interval_seconds: float = 0.5,
    ) -> None:
        if interval_seconds <= 0:
            raise ValueError("Az ellenőrzési időköz legyen pozitív.")
        self.store = store or ReminderStore()
        self._on_reminder = on_reminder or (lambda _text: None)
        self._interval_seconds = interval_seconds
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None
        self.last_fired: dict[str, str] | None = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run,
            name="brain-reminders",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=2.0)
        self._thread = None

    def add(
        self,
        delay_seconds: int | None,
        text: str,
        due_at: datetime | None = None,
        repeat: str | None = None,
    ) -> dict[str, str | None]:
        reminder = self.store.add(delay_seconds, text, due_at=due_at, repeat=repeat)
        self._wake.set()
        return reminder

    def pending(self) -> list[dict[str, str]]:
        return self.store.list_pending()

    def cancel(self, reminder_id: str) -> bool:
        return self.store.cancel(reminder_id)

    def snooze(self, delay_seconds: int = 600) -> dict[str, str | None]:
        """Remind again about the most recently delivered reminder."""
        if self.last_fired is None:
            raise ValueError("Még nem jelzett emlékeztető, nincs mit szundiztatni.")
        return self.add(delay_seconds, self.last_fired["text"])

    def _run(self) -> None:
        while not self._stop.is_set():
            for reminder in self.store.mark_due():
                if self._stop.is_set():
                    break
                self.last_fired = reminder
                try:
                    self._on_reminder(reminder["text"])
                except Exception:
                    _LOGGER.exception("Az emlékeztető értesítése nem sikerült.")
            self._wake.wait(self._interval_seconds)
            self._wake.clear()


def _schedule_text(reminder: Mapping[str, object]) -> str:
    due = datetime.fromisoformat(str(reminder["due_at"]))
    repeat = reminder.get("repeat")
    if isinstance(repeat, str):
        return f"{describe_repeat(repeat, due)} {due:%H:%M}-kor · következő: {describe_due(due)}"
    return f"{describe_due(due)}-kor"


def resolve_when(value: str, repeating: bool = False) -> datetime:
    """Turn "holnap 9-kor", "pénteken 14:30" or an ISO timestamp into a local datetime."""
    raw = value.strip()
    if not raw:
        raise ValueError("Az időpont hiányzik.")
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        found = find_when(raw, prefer_later_today=not repeating)
        if found is None:
            raise ValueError(
                "Nem értettem az időpontot. Például: holnap 9-kor, pénteken 14:30-kor."
            ) from None
        return found.due
    return parsed if parsed.tzinfo is not None else parsed.astimezone()


class AddReminderTool:
    name = "add_reminder"
    description = (
        "Időzített, helyben tárolt emlékeztetőt hoz létre. Csak akkor használd, ha "
        "a felhasználó kifejezetten emlékeztetőt kér. Relatív időnél (például "
        "'10 perc múlva') a delay_seconds mezőt add meg másodpercben; konkrét "
        "időpontnál a when mezőbe másold be a felhasználó szavait, például "
        "'holnap 9-kor' vagy 'pénteken 14:30-kor'."
    )
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {
            "delay_seconds": {"type": "integer", "minimum": 1, "maximum": MAX_REMINDER_SECONDS},
            "when": {
                "type": "string",
                "maxLength": 80,
                "description": "Konkrét időpont szövegesen, például 'holnap 9-kor'.",
            },
            "repeat": {
                "type": "string",
                "enum": list(REPEATS),
                "description": "Ismétlés: daily (naponta), weekdays (hétköznap), weekly (hetente).",
            },
            "text": {"type": "string", "maxLength": MAX_REMINDER_TEXT},
        },
        "required": ["text"],
        "additionalProperties": False,
    }

    def __init__(self, service: ReminderService) -> None:
        self._service = service

    def execute(self, arguments: Mapping[str, object]) -> str:
        delay = arguments.get("delay_seconds")
        when = arguments.get("when")
        text = arguments.get("text")
        if not isinstance(text, str):
            raise ValueError("Az emlékeztető szövege hiányzik.")
        repeat = arguments.get("repeat")
        if repeat is not None and repeat not in REPEATS:
            raise ValueError("Az ismétlés értéke daily, weekdays vagy weekly lehet.")
        if isinstance(when, str) and when.strip():
            reminder = self._service.add(
                None, text, due_at=resolve_when(when, repeating=repeat is not None), repeat=repeat
            )
        elif isinstance(delay, int) and not isinstance(delay, bool):
            reminder = self._service.add(delay, text, repeat=repeat)
        else:
            raise ValueError("Adj meg időtartamot (delay_seconds) vagy időpontot (when).")
        return (
            f"Beállítottam: {_schedule_text(reminder)} – {reminder['text']} "
            f"(azonosító: {reminder['id']})."
        )


class ListRemindersTool:
    name = "list_reminders"
    description = "Felsorolja a még le nem járt, helyben tárolt emlékeztetőket."
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {},
        "additionalProperties": False,
    }

    def __init__(self, service: ReminderService) -> None:
        self._service = service

    def execute(self, arguments: Mapping[str, object]) -> str:
        reminders = self._service.pending()
        if not reminders:
            return "Nincs függőben lévő emlékeztető."
        rows = [
            f"{item['id']} | {_schedule_text(item)} | {item['text']}"
            for item in reminders[-30:]
        ]
        return "Emlékeztetők:\n" + "\n".join(rows)


class CancelReminderTool:
    name = "cancel_reminder"
    requires_confirmation = True
    description = "Törli a felhasználó által azonosítóval kért emlékeztetőt."
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {"reminder_id": {"type": "string"}},
        "required": ["reminder_id"],
        "additionalProperties": False,
    }

    def __init__(self, service: ReminderService) -> None:
        self._service = service

    def confirmation_question(self, arguments: Mapping[str, object]) -> str:
        reminder_id = str(arguments.get("reminder_id", "")).strip()
        match = next((item for item in self._service.pending() if item["id"] == reminder_id), None)
        if match is None:
            return f"Nem látok {reminder_id} azonosítójú emlékeztetőt. Próbáljam meg mégis törölni? (igen/nem)"
        return f"Biztosan törlöm ezt az emlékeztetőt: „{match['text']}”? (igen/nem)"

    def execute(self, arguments: Mapping[str, object]) -> str:
        reminder_id = arguments.get("reminder_id")
        if not isinstance(reminder_id, str) or not reminder_id.strip():
            raise ValueError("Az emlékeztető azonosítója hiányzik.")
        if not self._service.cancel(reminder_id.strip()):
            return "Nem találtam ilyen aktív emlékeztetőt."
        return f"Töröltem a(z) {reminder_id} azonosítójú emlékeztetőt."


class SnoozeReminderTool:
    name = "snooze_reminder"
    description = (
        "Újra emlékeztet a legutóbb jelzett emlékeztetőre a megadott idő múlva "
        "(alapból 10 perc). Csak akkor használd, ha a felhasználó szundit kér."
    )
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {
            "delay_seconds": {"type": "integer", "minimum": 1, "maximum": 24 * 60 * 60},
        },
        "additionalProperties": False,
    }

    def __init__(self, service: ReminderService) -> None:
        self._service = service

    def execute(self, arguments: Mapping[str, object]) -> str:
        delay = arguments.get("delay_seconds", 600)
        if not isinstance(delay, int) or isinstance(delay, bool):
            raise ValueError("A szundi ideje egész másodperc legyen.")
        if self._service.last_fired is None:
            return "Még nem jelzett emlékeztető, nincs mit szundiztatni."
        reminder = self._service.snooze(delay)
        return f"Szundi: {_schedule_text(reminder)} újra szólok – {reminder['text']}."
