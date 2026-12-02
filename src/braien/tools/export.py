"""Export everything Brain stores into one readable Markdown file."""

import os
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path

from braien.core.storage import data_directory
from braien.core.when import describe_due, describe_repeat
from braien.tools.habits import HabitStore
from braien.tools.notes import NoteStore
from braien.tools.profile import ProfileStore
from braien.tools.reminders import ReminderService
from braien.tools.todos import TodoStore


_PROFILE_LABELS = {"name": "Megszólítás", "response_style": "Válaszstílus", "language": "Nyelv"}


def default_export_directory() -> Path:
    configured = os.environ.get("BRAIEN_EXPORT_DIR")
    if configured:
        return Path(configured).expanduser()
    desktop = Path.home() / "Desktop"
    return desktop if desktop.is_dir() else data_directory() / "exports"


def _escape(text: object) -> str:
    """Keep user text from breaking the Markdown list structure."""
    return str(text).replace("\r", " ").replace("\n", " ").strip()


def build_markdown(
    now: datetime,
    profile: ProfileStore,
    todos: TodoStore,
    habits: HabitStore,
    reminders: ReminderService,
    notes: NoteStore,
) -> str:
    lines = [f"# Brain – adataim ({now:%Y-%m-%d %H:%M})", ""]

    saved_profile = profile.read()
    lines.append("## Profil")
    if saved_profile:
        lines += [f"- {_PROFILE_LABELS.get(key, key)}: {_escape(value)}" for key, value in saved_profile.items()]
    else:
        lines.append("_Nincs elmentett beállítás._")
    lines.append("")

    all_todos = todos.list_todos(include_completed=True)
    open_todos = [todo for todo in all_todos if not todo["done"]]
    done_todos = [todo for todo in all_todos if todo["done"]]
    lines.append(f"## Teendők ({len(open_todos)} nyitott, {len(done_todos)} kész)")
    lines += [f"- [ ] {_escape(todo['text'])}" for todo in open_todos]
    lines += [f"- [x] {_escape(todo['text'])}" for todo in done_todos]
    if not all_todos:
        lines.append("_Üres a teendőlista._")
    lines.append("")

    habit_stats = habits.stats(now.date())
    lines.append("## Szokások")
    for habit in habit_stats:
        week = "".join("■" if done else "□" for done in habit["week"])  # type: ignore[union-attr]
        lines.append(
            f"- **{_escape(habit['name'])}** {week} – sorozat: {habit['streak']}, "
            f"rekord: {habit['longest_streak']}, összesen {len(habit['completed_days'])} nap"  # type: ignore[arg-type]
        )
    if not habit_stats:
        lines.append("_Nincs követett szokás._")
    lines.append("")

    pending = reminders.pending()
    lines.append("## Emlékeztetők")
    for item in pending:
        due = datetime.fromisoformat(item["due_at"])
        repeat = item.get("repeat")
        when = f"{describe_repeat(repeat, due)} {due:%H:%M}" if repeat else describe_due(due, now)
        lines.append(f"- {when}: {_escape(item['text'])}")
    if not pending:
        lines.append("_Nincs függőben lévő emlékeztető._")
    lines.append("")

    saved_notes = notes.read()
    lines.append("## Jegyzetek")
    lines += [f"- {note['created_at'][:10]}: {_escape(note['text'])}" for note in saved_notes]
    if not saved_notes:
        lines.append("_Nincs jegyzet._")
    lines.append("")
    return "\n".join(lines)


class ExportDataTool:
    name = "export_data"
    description = (
        "Egyetlen Markdown-fájlba menti a profilt, a teendőket, a szokásokat, az "
        "emlékeztetőket és a jegyzeteket. Csak kifejezett kérésre használd."
    )
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {},
        "additionalProperties": False,
    }

    def __init__(
        self,
        profile: ProfileStore,
        todos: TodoStore,
        habits: HabitStore,
        reminders: ReminderService,
        notes: NoteStore,
        directory: Callable[[], Path] = default_export_directory,
    ) -> None:
        self._stores = (profile, todos, habits, reminders, notes)
        self._directory = directory

    def execute(self, arguments: Mapping[str, object]) -> str:
        now = datetime.now().astimezone()
        content = build_markdown(now, *self._stores)
        directory = self._directory()
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"brain-export-{now:%Y-%m-%d-%H%M}.md"
        counter = 2
        while path.exists():
            path = directory / f"brain-export-{now:%Y-%m-%d-%H%M}-{counter}.md"
            counter += 1
        path.write_text(content, encoding="utf-8")
        return f"Kimentettem minden adatot ide: {path}"
