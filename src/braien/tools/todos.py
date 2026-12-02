"""A small persistent to-do list stored locally as JSON."""

import json
import os
import sys
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

from braien.tools.notes import default_notes_path


MAX_TODO_LENGTH = 500
MAX_STORED_TODOS = 500


def default_todos_path() -> Path:
    configured = os.environ.get("BRAIEN_TODOS_PATH")
    if configured:
        return Path(configured).expanduser()
    if sys.platform == "darwin":
        return default_notes_path().with_name("todos.json")
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home()))
        return base / "Brain" / "todos.json"
    base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return base / "brain" / "todos.json"


class TodoStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or default_todos_path()

    def read(self) -> list[dict[str, object]]:
        if not self.path.exists():
            return []
        data = json.loads(self.path.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            raise ValueError("A teendőlista fájlformátuma nem megfelelő.")
        return [
            item
            for item in data
            if isinstance(item, dict)
            and isinstance(item.get("id"), str)
            and isinstance(item.get("created_at"), str)
            and isinstance(item.get("text"), str)
            and isinstance(item.get("done"), bool)
        ]

    def add(self, text: str) -> dict[str, object]:
        todo_text = text.strip()
        if not todo_text:
            raise ValueError("Üres teendőt nem veszek fel.")
        if len(todo_text) > MAX_TODO_LENGTH:
            raise ValueError(f"A teendő legfeljebb {MAX_TODO_LENGTH} karakter lehet.")

        todo: dict[str, object] = {
            "id": uuid4().hex[:8],
            "created_at": datetime.now().astimezone().isoformat(timespec="minutes"),
            "text": todo_text,
            "done": False,
        }
        todos = [*self.read(), todo][-MAX_STORED_TODOS:]
        self._write(todos)
        return todo

    def list_todos(self, include_completed: bool = False) -> list[dict[str, object]]:
        todos = self.read()
        if include_completed:
            return todos
        return [todo for todo in todos if not todo["done"]]

    def complete(self, todo_id: str) -> dict[str, object] | None:
        todos = self.read()
        for todo in todos:
            if todo["id"] == todo_id and not todo["done"]:
                todo["done"] = True
                todo["completed_at"] = datetime.now().astimezone().isoformat(timespec="minutes")
                self._write(todos)
                return todo
        return None

    def delete(self, todo_id: str) -> bool:
        todos = self.read()
        remaining = [todo for todo in todos if todo["id"] != todo_id]
        if len(remaining) == len(todos):
            return False
        self._write(remaining)
        return True

    def _write(self, todos: list[dict[str, object]]) -> None:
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
                json.dump(todos, temporary, ensure_ascii=False, indent=2)
                temporary.write("\n")
            temporary_path.replace(self.path)
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)


class AddTodoTool:
    name = "add_todo"
    description = (
        "Felvesz egy teendőt a helyi listára. Csak akkor használd, ha a felhasználó "
        "kifejezetten kéri, hogy írj fel vagy adj hozzá egy teendőt."
    )
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {
            "text": {
                "type": "string",
                "description": "A felhasználó által kért teendő rövid leírása.",
                "maxLength": MAX_TODO_LENGTH,
            }
        },
        "required": ["text"],
        "additionalProperties": False,
    }

    def __init__(self, store: TodoStore | None = None) -> None:
        self._store = store or TodoStore()

    def execute(self, arguments: Mapping[str, object]) -> str:
        text = arguments.get("text")
        if not isinstance(text, str):
            raise ValueError("A teendő leírása hiányzik.")
        todo = self._store.add(text)
        return f"Felírtam: {todo['text']} (azonosító: {todo['id']})."


class ListTodosTool:
    name = "list_todos"
    description = "Felsorolja a még nyitott helyi teendőket."
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {"include_completed": {"type": "boolean"}},
        "additionalProperties": False,
    }

    def __init__(self, store: TodoStore | None = None) -> None:
        self._store = store or TodoStore()

    def execute(self, arguments: Mapping[str, object]) -> str:
        include_completed = arguments.get("include_completed", False)
        if not isinstance(include_completed, bool):
            raise ValueError("A kész teendők megjelenítéséhez logikai érték szükséges.")
        todos = self._store.list_todos(include_completed=include_completed)
        if not todos:
            return "Nincs nyitott teendő." if not include_completed else "Üres a teendőlista."
        title = "Teendők:" if include_completed else "Nyitott teendők:"
        rows = [
            f"{'✓' if todo['done'] else '○'} {todo['id']} | {todo['text']}"
            for todo in todos[-30:]
        ]
        return title + "\n" + "\n".join(rows)


class CompleteTodoTool:
    name = "complete_todo"
    description = "Készre jelöl egy teendőt annak azonosítója alapján."
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {"todo_id": {"type": "string"}},
        "required": ["todo_id"],
        "additionalProperties": False,
    }

    def __init__(self, store: TodoStore | None = None) -> None:
        self._store = store or TodoStore()

    def execute(self, arguments: Mapping[str, object]) -> str:
        todo_id = arguments.get("todo_id")
        if not isinstance(todo_id, str) or not todo_id.strip():
            raise ValueError("A teendő azonosítója hiányzik.")
        todo = self._store.complete(todo_id.strip())
        if todo is None:
            return "Nem találtam ilyen nyitott teendőt."
        return f"Készre jelöltem: {todo['text']}"


class DeleteTodoTool:
    name = "delete_todo"
    description = (
        "Töröl egy teendőt. Csak akkor használd, ha a felhasználó kifejezetten "
        "kéri egy egyértelműen azonosított teendő törlését."
    )
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {"todo_id": {"type": "string"}},
        "required": ["todo_id"],
        "additionalProperties": False,
    }

    def __init__(self, store: TodoStore | None = None) -> None:
        self._store = store or TodoStore()

    def execute(self, arguments: Mapping[str, object]) -> str:
        todo_id = arguments.get("todo_id")
        if not isinstance(todo_id, str) or not todo_id.strip():
            raise ValueError("A teendő azonosítója hiányzik.")
        if not self._store.delete(todo_id.strip()):
            return "Nem találtam ilyen azonosítójú teendőt."
        return f"Töröltem a(z) {todo_id} azonosítójú teendőt."
