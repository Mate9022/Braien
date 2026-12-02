"""Persistent local reminders with a lightweight background scheduler."""

import json
import logging
import os
import re
import sys
import threading
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4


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
    configured = os.environ.get("BRAIEN_REMINDERS_PATH")
    if configured:
        return Path(configured).expanduser()
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Brain" / "reminders.json"
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home()))
        return base / "Brain" / "reminders.json"
    base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return base / "brain" / "reminders.json"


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
            ]

    def add(self, delay_seconds: int, text: str) -> dict[str, str | None]:
        if isinstance(delay_seconds, bool) or not 1 <= delay_seconds <= MAX_REMINDER_SECONDS:
            raise ValueError("Az emlékeztető 1 másodperc és 30 nap közötti lehet.")
        clean_text = text.strip()
        if not clean_text:
            raise ValueError("Az emlékeztető szövege hiányzik.")
        if len(clean_text) > MAX_REMINDER_TEXT:
            raise ValueError(f"Az emlékeztető legfeljebb {MAX_REMINDER_TEXT} karakter lehet.")

        now = datetime.now().astimezone()
        reminder: dict[str, str | None] = {
            "id": uuid4().hex[:8],
            "created_at": now.isoformat(timespec="seconds"),
            "due_at": (now + timedelta(seconds=delay_seconds)).isoformat(timespec="seconds"),
            "text": clean_text,
            "fired_at": None,
        }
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
                if datetime.fromisoformat(item["due_at"]) <= now:
                    item["fired_at"] = now.isoformat(timespec="seconds")
                    due.append({key: value for key, value in item.items() if isinstance(value, str)})
            if due:
                self._write(reminders)
        return due

    def _write(self, reminders: list[dict[str, object]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path: Path | None = None
        try:
            with NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self.path.parent,
                suffix=".tmp",
                delete=False,
            ) as temporary:
                temporary_path = Path(temporary.name)
                json.dump(reminders, temporary, ensure_ascii=False, indent=2)
                temporary.write("\n")
            temporary_path.replace(self.path)
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)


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

    def add(self, delay_seconds: int, text: str) -> dict[str, str | None]:
        reminder = self.store.add(delay_seconds, text)
        self._wake.set()
        return reminder

    def pending(self) -> list[dict[str, str]]:
        return self.store.list_pending()

    def cancel(self, reminder_id: str) -> bool:
        return self.store.cancel(reminder_id)

    def _run(self) -> None:
        while not self._stop.is_set():
            for reminder in self.store.mark_due():
                if self._stop.is_set():
                    break
                try:
                    self._on_reminder(reminder["text"])
                except Exception:
                    _LOGGER.exception("Az emlékeztető értesítése nem sikerült.")
            self._wake.wait(self._interval_seconds)
            self._wake.clear()


class AddReminderTool:
    name = "add_reminder"
    description = (
        "Időzített, helyben tárolt emlékeztetőt hoz létre. Csak akkor használd, ha "
        "a felhasználó kifejezetten emlékeztetőt kér."
    )
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {
            "delay_seconds": {"type": "integer", "minimum": 1, "maximum": MAX_REMINDER_SECONDS},
            "text": {"type": "string", "maxLength": MAX_REMINDER_TEXT},
        },
        "required": ["delay_seconds", "text"],
        "additionalProperties": False,
    }

    def __init__(self, service: ReminderService) -> None:
        self._service = service

    def execute(self, arguments: Mapping[str, object]) -> str:
        delay = arguments.get("delay_seconds")
        text = arguments.get("text")
        if not isinstance(delay, int) or isinstance(delay, bool) or not isinstance(text, str):
            raise ValueError("Az időtartam egész másodperc, a szöveg pedig karakterlánc legyen.")
        reminder = self._service.add(delay, text)
        due = datetime.fromisoformat(str(reminder["due_at"]))
        return (
            f"Beállítottam az emlékeztetőt {due:%H:%M}-ra: {reminder['text']} "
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
            f"{item['id']} | {datetime.fromisoformat(item['due_at']):%Y-%m-%d %H:%M} | {item['text']}"
            for item in reminders[-30:]
        ]
        return "Emlékeztetők:\n" + "\n".join(rows)


class CancelReminderTool:
    name = "cancel_reminder"
    description = "Törli a felhasználó által azonosítóval kért emlékeztetőt."
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {"reminder_id": {"type": "string"}},
        "required": ["reminder_id"],
        "additionalProperties": False,
    }

    def __init__(self, service: ReminderService) -> None:
        self._service = service

    def execute(self, arguments: Mapping[str, object]) -> str:
        reminder_id = arguments.get("reminder_id")
        if not isinstance(reminder_id, str) or not reminder_id.strip():
            raise ValueError("Az emlékeztető azonosítója hiányzik.")
        if not self._service.cancel(reminder_id.strip()):
            return "Nem találtam ilyen aktív emlékeztetőt."
        return f"Töröltem a(z) {reminder_id} azonosítójú emlékeztetőt."
