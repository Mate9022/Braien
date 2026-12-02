"""Persistent local habit tracking with daily check-ins and streaks."""

import json
import os
import sys
from collections.abc import Mapping
from datetime import date, datetime, timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

MAX_HABIT_NAME_LENGTH = 120
MAX_STORED_HABITS = 100


def default_habits_path() -> Path:
    configured = os.environ.get("BRAIEN_HABITS_PATH")
    if configured:
        return Path(configured).expanduser()
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Brain" / "habits.json"
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home()))
        return base / "Brain" / "habits.json"
    base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return base / "brain" / "habits.json"


class HabitStore:
    """Stores habit names and the local calendar days they were completed."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or default_habits_path()

    def read(self) -> list[dict[str, object]]:
        if not self.path.exists():
            return []
        data = json.loads(self.path.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            raise ValueError("A szokáslista fájlformátuma nem megfelelő.")
        habits: list[dict[str, object]] = []
        for item in data:
            if not (
                isinstance(item, dict)
                and isinstance(item.get("id"), str)
                and isinstance(item.get("created_at"), str)
                and isinstance(item.get("name"), str)
                and isinstance(item.get("completed_days"), list)
            ):
                continue
            completed_days = sorted(
                {
                    value
                    for value in item["completed_days"]
                    if isinstance(value, str) and self._is_day(value)
                }
            )
            habits.append(
                {
                    "id": item["id"],
                    "created_at": item["created_at"],
                    "name": item["name"],
                    "completed_days": completed_days,
                }
            )
        return habits

    def add(self, name: str) -> dict[str, object]:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Üres szokást nem veszek fel.")
        if len(clean_name) > MAX_HABIT_NAME_LENGTH:
            raise ValueError(f"A szokás neve legfeljebb {MAX_HABIT_NAME_LENGTH} karakter lehet.")
        habits = self.read()
        if any(str(habit["name"]).casefold() == clean_name.casefold() for habit in habits):
            raise ValueError("Ez a szokás már szerepel a listában.")
        habit: dict[str, object] = {
            "id": uuid4().hex[:8],
            "created_at": datetime.now().astimezone().isoformat(timespec="minutes"),
            "name": clean_name,
            "completed_days": [],
        }
        self._write([*habits, habit][-MAX_STORED_HABITS:])
        return habit

    def list_habits(self, today: date | None = None) -> list[dict[str, object]]:
        day = today or date.today()
        return [self._with_progress(habit, day) for habit in self.read()]

    def check_in(
        self, habit_id: str, day: date | None = None
    ) -> tuple[dict[str, object], bool] | None:
        completed_on = day or date.today()
        if completed_on > date.today():
            raise ValueError("Jövőbeli napot nem lehet teljesítettnek jelölni.")
        day_text = completed_on.isoformat()
        habits = self.read()
        for habit in habits:
            if habit["id"] != habit_id:
                continue
            completed_days = list(habit["completed_days"])
            if day_text in completed_days:
                return self._with_progress(habit, completed_on), True
            completed_days.append(day_text)
            habit["completed_days"] = sorted(completed_days)
            self._write(habits)
            return self._with_progress(habit, completed_on), False
        return None

    def delete(self, habit_id: str) -> bool:
        habits = self.read()
        remaining = [habit for habit in habits if habit["id"] != habit_id]
        if len(remaining) == len(habits):
            return False
        self._write(remaining)
        return True

    @classmethod
    def _with_progress(cls, habit: dict[str, object], today: date) -> dict[str, object]:
        completed_days = set(habit["completed_days"])
        anchor = today if today.isoformat() in completed_days else today - timedelta(days=1)
        streak = 0
        while anchor.isoformat() in completed_days:
            streak += 1
            anchor -= timedelta(days=1)
        return {
            **habit,
            "done_today": today.isoformat() in completed_days,
            "streak": streak,
        }

    @staticmethod
    def _is_day(value: str) -> bool:
        try:
            return date.fromisoformat(value).isoformat() == value
        except ValueError:
            return False

    def _write(self, habits: list[dict[str, object]]) -> None:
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
                json.dump(habits, temporary, ensure_ascii=False, indent=2)
                temporary.write("\n")
            temporary_path.replace(self.path)
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)


class AddHabitTool:
    name = "add_habit"
    description = (
        "Hozzáad egy szokást a helyi követőlistához. Csak akkor használd, ha a "
        "felhasználó kifejezetten kéri egy szokás követését."
    )
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {
            "name": {
                "type": "string",
                "description": "A rövid szokásnév, például napi séta.",
                "maxLength": MAX_HABIT_NAME_LENGTH,
            }
        },
        "required": ["name"],
        "additionalProperties": False,
    }

    def __init__(self, store: HabitStore | None = None) -> None:
        self._store = store or HabitStore()

    def execute(self, arguments: Mapping[str, object]) -> str:
        name = arguments.get("name")
        if not isinstance(name, str):
            raise ValueError("A szokás neve hiányzik.")
        habit = self._store.add(name)
        return f"Felvettem a szokások közé: {habit['name']} (azonosító: {habit['id']})."


class ListHabitsTool:
    name = "list_habits"
    description = "Felsorolja a követett szokásokat, a mai állapotot és a jelenlegi sorozatot."
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {},
        "additionalProperties": False,
    }

    def __init__(self, store: HabitStore | None = None) -> None:
        self._store = store or HabitStore()

    def execute(self, arguments: Mapping[str, object]) -> str:
        habits = self._store.list_habits()
        if not habits:
            return "Még nincs követett szokás. Hozz létre egyet a /habit add paranccsal."
        rows = [
            f"{'✓' if habit['done_today'] else '○'} {habit['id']} | {habit['name']} | "
            f"{habit['streak']} napos sorozat"
            for habit in habits[-30:]
        ]
        return "Szokások (mai állapot):\n" + "\n".join(rows)


class CompleteHabitTool:
    name = "complete_habit"
    description = "A megadott azonosítójú szokást mára teljesítettnek jelöli."
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {"habit_id": {"type": "string"}},
        "required": ["habit_id"],
        "additionalProperties": False,
    }

    def __init__(self, store: HabitStore | None = None) -> None:
        self._store = store or HabitStore()

    def execute(self, arguments: Mapping[str, object]) -> str:
        habit_id = arguments.get("habit_id")
        if not isinstance(habit_id, str) or not habit_id.strip():
            raise ValueError("A szokás azonosítója hiányzik.")
        result = self._store.check_in(habit_id.strip())
        if result is None:
            return "Nem találtam ilyen szokást."
        habit, already_done = result
        if already_done:
            return f"A „{habit['name']}” szokást ma már kipipáltad."
        return f"Szép! Kipipáltam: {habit['name']} ({habit['streak']} napos sorozat)."


class DeleteHabitTool:
    name = "delete_habit"
    description = "Törli a felhasználó által azonosítóval megadott követett szokást."
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {"habit_id": {"type": "string"}},
        "required": ["habit_id"],
        "additionalProperties": False,
    }

    def __init__(self, store: HabitStore | None = None) -> None:
        self._store = store or HabitStore()

    def execute(self, arguments: Mapping[str, object]) -> str:
        habit_id = arguments.get("habit_id")
        if not isinstance(habit_id, str) or not habit_id.strip():
            raise ValueError("A szokás azonosítója hiányzik.")
        if not self._store.delete(habit_id.strip()):
            return "Nem találtam ilyen szokást."
        return f"Töröltem a(z) {habit_id} azonosítójú szokást."
