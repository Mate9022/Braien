"""Persistent local habit tracking with daily check-ins and streaks."""

import json
from collections.abc import Mapping
from datetime import date, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from braien.core.storage import data_path, write_json_atomic


MAX_HABIT_NAME_LENGTH = 120
MAX_STORED_HABITS = 100


def _longest_run(days: set[date]) -> int:
    longest = 0
    for value in days:
        if value - timedelta(days=1) in days:
            continue  # only start counting at the first day of a run
        length = 1
        while value + timedelta(days=length) in days:
            length += 1
        longest = max(longest, length)
    return longest


def default_habits_path() -> Path:
    return data_path("habits.json", "BRAIEN_HABITS_PATH")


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

    def stats(self, today: date | None = None, days: int = 7) -> list[dict[str, object]]:
        """Per-habit history for the last ``days`` days plus record and 30-day rate."""
        day = today or date.today()
        result: list[dict[str, object]] = []
        for habit in self.list_habits(day):
            completed = {date.fromisoformat(value) for value in habit["completed_days"]}  # type: ignore[union-attr]
            window = [day - timedelta(days=offset) for offset in range(days - 1, -1, -1)]
            created = date.fromisoformat(str(habit["created_at"])[:10])
            span_start = max(created, day - timedelta(days=29))
            span_days = (day - span_start).days + 1
            done_in_span = sum(1 for value in completed if span_start <= value <= day)
            result.append(
                {
                    **habit,
                    "week": [value in completed for value in window],
                    "longest_streak": _longest_run(completed),
                    "month_done": done_in_span,
                    "month_days": span_days,
                }
            )
        return result

    @staticmethod
    def _is_day(value: str) -> bool:
        try:
            return date.fromisoformat(value).isoformat() == value
        except ValueError:
            return False

    def _write(self, habits: list[dict[str, object]]) -> None:
        write_json_atomic(self.path, habits)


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
        "properties": {
            "habit_id": {"type": "string"},
            "yesterday": {
                "type": "boolean",
                "description": "Igaz, ha a felhasználó a tegnapi teljesítést pótolja.",
            },
        },
        "required": ["habit_id"],
        "additionalProperties": False,
    }

    def __init__(self, store: HabitStore | None = None) -> None:
        self._store = store or HabitStore()

    def execute(self, arguments: Mapping[str, object]) -> str:
        habit_id = arguments.get("habit_id")
        if not isinstance(habit_id, str) or not habit_id.strip():
            raise ValueError("A szokás azonosítója hiányzik.")
        yesterday = arguments.get("yesterday") is True
        day = date.today() - timedelta(days=1) if yesterday else None
        result = self._store.check_in(habit_id.strip(), day)
        if result is None:
            return "Nem találtam ilyen szokást."
        habit, already_done = result
        when = "tegnapra" if yesterday else "ma"
        if already_done:
            return f"A „{habit['name']}” szokást {when} már kipipáltad."
        if yesterday:
            current = next(
                (item for item in self._store.list_habits() if item["id"] == habit["id"]), habit
            )
            return f"Pótoltam a tegnapit: {habit['name']} ({current['streak']} napos sorozat)."
        return f"Szép! Kipipáltam: {habit['name']} ({habit['streak']} napos sorozat)."


class DeleteHabitTool:
    name = "delete_habit"
    requires_confirmation = True
    description = "Törli a felhasználó által azonosítóval megadott követett szokást."
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {"habit_id": {"type": "string"}},
        "required": ["habit_id"],
        "additionalProperties": False,
    }

    def __init__(self, store: HabitStore | None = None) -> None:
        self._store = store or HabitStore()

    def confirmation_question(self, arguments: Mapping[str, object]) -> str:
        habit_id = str(arguments.get("habit_id", "")).strip()
        match = next((item for item in self._store.read() if item.get("id") == habit_id), None)
        if match is None:
            return f"Nem látok {habit_id} azonosítójú szokást. Próbáljam meg mégis törölni? (igen/nem)"
        return f"Biztosan törlöm ezt a szokást a teljes előzményével: „{match.get('name')}”? (igen/nem)"

    def execute(self, arguments: Mapping[str, object]) -> str:
        habit_id = arguments.get("habit_id")
        if not isinstance(habit_id, str) or not habit_id.strip():
            raise ValueError("A szokás azonosítója hiányzik.")
        if not self._store.delete(habit_id.strip()):
            return "Nem találtam ilyen szokást."
        return f"Töröltem a(z) {habit_id} azonosítójú szokást."


class HabitStatsTool:
    name = "habit_stats"
    description = (
        "Megmutatja a szokások elmúlt 7 napját, az aktuális és a leghosszabb sorozatot, "
        "valamint az utolsó 30 nap teljesítési arányát."
    )
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {},
        "additionalProperties": False,
    }

    def __init__(self, store: HabitStore | None = None) -> None:
        self._store = store or HabitStore()

    def execute(self, arguments: Mapping[str, object]) -> str:
        habits = self._store.stats()
        if not habits:
            return "Még nincs követett szokás. Hozz létre egyet a /habit add paranccsal."
        rows = []
        for habit in habits[-30:]:
            week = "".join("■" if done else "□" for done in habit["week"])  # type: ignore[union-attr]
            done, total = int(habit["month_done"]), int(habit["month_days"])  # type: ignore[arg-type]
            rows.append(
                f"{week}  {habit['name']} – sorozat: {habit['streak']}, "
                f"rekord: {habit['longest_streak']}, "
                f"{total} napból {done} ({round(100 * done / total)}%)"
            )
        return "Szokások az elmúlt 7 napban (jobb szélen a mai nap):\n" + "\n".join(rows)
