"""Explicitly requested notes stored on the local computer."""

import json
import os
import sys
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4


MAX_NOTE_LENGTH = 2_000
MAX_STORED_NOTES = 200
NOTES_DIRECTORY = "Application Support/Brain" if sys.platform == "darwin" else "Brain"


def default_notes_path() -> Path:
    configured = os.environ.get("BRAIEN_NOTES_PATH")
    if configured:
        return Path(configured).expanduser()
    if sys.platform == "darwin":
        return Path.home() / "Library" / NOTES_DIRECTORY / "notes.json"
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home()))
        return base / NOTES_DIRECTORY / "notes.json"
    base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return base / "brain" / "notes.json"


class NoteStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or default_notes_path()

    def read(self) -> list[dict[str, str]]:
        if not self.path.exists():
            return []
        data = json.loads(self.path.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            raise ValueError("A jegyzetfájl formátuma nem megfelelő.")
        return [
            item
            for item in data
            if isinstance(item, dict)
            and isinstance(item.get("id"), str)
            and isinstance(item.get("created_at"), str)
            and isinstance(item.get("text"), str)
        ]

    def add(self, text: str) -> dict[str, str]:
        note_text = text.strip()
        if not note_text:
            raise ValueError("Üres jegyzetet nem mentek el.")
        if len(note_text) > MAX_NOTE_LENGTH:
            raise ValueError(f"A jegyzet legfeljebb {MAX_NOTE_LENGTH} karakter lehet.")

        note = {
            "id": uuid4().hex[:8],
            "created_at": datetime.now().astimezone().isoformat(timespec="minutes"),
            "text": note_text,
        }
        notes = [*self.read(), note][-MAX_STORED_NOTES:]
        self._write(notes)
        return note

    def search(self, query: str) -> list[dict[str, str]]:
        needle = query.strip().casefold()
        if not needle:
            raise ValueError("Írj be keresendő szót vagy kifejezést.")
        return [note for note in self.read() if needle in note["text"].casefold()]

    def delete(self, note_id: str) -> bool:
        notes = self.read()
        remaining = [note for note in notes if note["id"] != note_id]
        if len(remaining) == len(notes):
            return False
        self._write(remaining)
        return True

    def _write(self, notes: list[dict[str, str]]) -> None:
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
                json.dump(notes, temporary, ensure_ascii=False, indent=2)
                temporary.write("\n")
            temporary_path.replace(self.path)
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)


class SaveNoteTool:
    name = "save_note"
    description = (
        "Elment egy rövid jegyzetet helyben. Csak akkor használd, ha a felhasználó "
        "kifejezetten kéri, hogy jegyezz meg, ments el vagy írj fel valamit."
    )
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {
            "note": {
                "type": "string",
                "description": "A felhasználó által kért jegyzet szövege.",
                "maxLength": MAX_NOTE_LENGTH,
            }
        },
        "required": ["note"],
        "additionalProperties": False,
    }

    def __init__(self, store: NoteStore | None = None) -> None:
        self._store = store or NoteStore()

    def execute(self, arguments: Mapping[str, object]) -> str:
        note_text = arguments.get("note")
        if not isinstance(note_text, str):
            raise ValueError("A jegyzet szövege hiányzik.")
        note = self._store.add(note_text)
        return f"Elmentettem a jegyzetet (azonosító: {note['id']})."


class ListNotesTool:
    name = "list_notes"
    description = "Visszaadja a legutóbbi helyben elmentett jegyzeteket."
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {},
        "additionalProperties": False,
    }

    def __init__(self, store: NoteStore | None = None) -> None:
        self._store = store or NoteStore()

    def execute(self, arguments: Mapping[str, object]) -> str:
        notes = self._store.read()[-20:]
        if not notes:
            return "Nincs még elmentett jegyzet."
        lines = [
            f"{note['id']} | {note['created_at'][:10]} | {note['text']}"
            for note in notes
        ]
        return "A legutóbbi jegyzetek:\n" + "\n".join(lines)


class SearchNotesTool:
    name = "search_notes"
    description = "Megkeresi a helyben mentett jegyzeteket egy szó vagy kifejezés alapján."
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Keresendő szó vagy kifejezés."}
        },
        "required": ["query"],
        "additionalProperties": False,
    }

    def __init__(self, store: NoteStore | None = None) -> None:
        self._store = store or NoteStore()

    def execute(self, arguments: Mapping[str, object]) -> str:
        query = arguments.get("query")
        if not isinstance(query, str):
            raise ValueError("A keresőkifejezés hiányzik.")
        matches = self._store.search(query)
        if not matches:
            return "Nem találtam ilyen jegyzetet."
        return "Találatok:\n" + "\n".join(
            f"{note['id']} | {note['created_at'][:10]} | {note['text']}"
            for note in matches[-20:]
        )


class DeleteNoteTool:
    name = "delete_note"
    description = (
        "Töröl egy jegyzetet az azonosítója alapján. Csak akkor használd, ha a "
        "felhasználó kifejezetten kéri egy egyértelműen azonosított jegyzet törlését."
    )
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {"note_id": {"type": "string", "description": "A jegyzet azonosítója."}},
        "required": ["note_id"],
        "additionalProperties": False,
    }

    def __init__(self, store: NoteStore | None = None) -> None:
        self._store = store or NoteStore()

    def execute(self, arguments: Mapping[str, object]) -> str:
        note_id = arguments.get("note_id")
        if not isinstance(note_id, str) or not note_id.strip():
            raise ValueError("A jegyzet azonosítója hiányzik.")
        if not self._store.delete(note_id.strip()):
            return "Nem találtam ilyen azonosítójú jegyzetet."
        return f"Töröltem a(z) {note_id} azonosítójú jegyzetet."
