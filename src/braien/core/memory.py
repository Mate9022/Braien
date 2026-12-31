"""Long-term memory: find saved notes by meaning, not only by exact words.

Notes are embedded with a local Ollama embedding model (``bge-m3`` by default,
which understands Hungarian) and the vectors are cached next to the notes. When
the model is missing or Ollama is not running, a keyword search with rough
Hungarian stemming takes over, so memory keeps working, just less cleverly.
"""

import hashlib
import json
import logging
import math
import re
import time as clock
import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from braien.core.storage import data_path, write_json_atomic
from braien.tools.notes import NoteStore


Embedder = Callable[[list[str]], Sequence[Sequence[float]]]
_LOGGER = logging.getLogger(__name__)
RETRY_AFTER_FAILURE_SECONDS = 300
SEMANTIC_THRESHOLD = 0.45
KEYWORD_THRESHOLD = 0.5
_STOPWORDS = {
    "a", "az", "egy", "és", "is", "hogy", "van", "volt", "lesz", "nem", "de", "mi", "mit", "mik",
    "hol", "ki", "kit", "mikor", "hogyan", "miért", "melyik", "ez", "azt", "ezt", "meg", "el",
    "fel", "le", "be", "ki", "rá", "már", "még", "csak", "nekem", "engem", "én", "te", "tudod",
    "tudsz", "the", "is", "of", "to", "and", "what", "where", "my", "me", "you", "do",
}


@dataclass(frozen=True)
class Memory:
    note_id: str
    text: str
    score: float


def _plain(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def keywords(text: str) -> set[str]:
    """Rough stems: accents removed, Hungarian suffixes cut by keeping the first 5 letters."""
    words = re.findall(r"[^\W\d_]+|\d+", _plain(text))
    return {word[:5] for word in words if word not in {_plain(stop) for stop in _STOPWORDS} and len(word) >= 3}


def cosine(first: Sequence[float], second: Sequence[float]) -> float:
    dot = sum(a * b for a, b in zip(first, second))
    norm = math.sqrt(sum(a * a for a in first)) * math.sqrt(sum(b * b for b in second))
    return dot / norm if norm else 0.0


def default_vectors_path() -> Path:
    return data_path("note_vectors.json", "BRAIEN_VECTORS_PATH")


class NoteMemory:
    def __init__(
        self,
        notes: NoteStore,
        embed: Embedder | None = None,
        model_name: str = "",
        cache_path: Path | None = None,
        monotonic: Callable[[], float] = clock.monotonic,
    ) -> None:
        self._notes = notes
        self._embed = embed
        self._model = model_name
        self._cache_path = cache_path or default_vectors_path()
        self._monotonic = monotonic
        self._failed_at: float | None = None
        self.last_mode = "kulcsszavas"

    # --- public ------------------------------------------------------------------

    def search(self, query: str, limit: int = 5) -> list[Memory]:
        """Best matching notes, best first (both modes, no threshold)."""
        notes = self._notes.read()
        if not notes or not query.strip():
            return []
        ranked = self._semantic(query, notes)
        if ranked is None:
            ranked = self._keyword(query, notes)
        return ranked[:limit]

    def relevant(self, query: str, limit: int = 3) -> list[Memory]:
        """Only notes that are clearly related, for adding to the chat model's context."""
        results = self.search(query, limit)
        threshold = SEMANTIC_THRESHOLD if self.last_mode == "szemantikus" else KEYWORD_THRESHOLD
        return [memory for memory in results if memory.score >= threshold]

    def status(self) -> str:
        if self._embed is None:
            return "kulcsszavas (nincs beágyazó modell beállítva)"
        if not self._semantic_available():
            return f"kulcsszavas (a(z) {self._model} modell most nem érhető el)"
        return f"jelentés szerinti ({self._model})"

    # --- internals ---------------------------------------------------------------

    def _semantic_available(self) -> bool:
        if self._embed is None:
            return False
        return self._failed_at is None or self._monotonic() - self._failed_at > RETRY_AFTER_FAILURE_SECONDS

    def _semantic(self, query: str, notes: list[dict[str, str]]) -> list[Memory] | None:
        if not self._semantic_available():
            return None
        assert self._embed is not None
        try:
            vectors = self._note_vectors(notes)
            query_vector = list(self._embed([query])[0])
        except Exception as error:  # Ollama down, model missing, unexpected answer
            _LOGGER.info("Jelentés szerinti keresés kikapcsolva egy időre: %s", error)
            self._failed_at = self._monotonic()
            return None
        self._failed_at = None
        self.last_mode = "szemantikus"
        ranked = [
            Memory(note["id"], note["text"], cosine(query_vector, vectors[note["id"]]))
            for note in notes
            if note["id"] in vectors
        ]
        return sorted(ranked, key=lambda memory: memory.score, reverse=True)

    def _keyword(self, query: str, notes: list[dict[str, str]]) -> list[Memory]:
        self.last_mode = "kulcsszavas"
        wanted = keywords(query)
        if not wanted:
            return []
        ranked = []
        for note in notes:
            found = keywords(note["text"])
            score = len(wanted & found) / len(wanted)
            if score > 0:
                ranked.append(Memory(note["id"], note["text"], score))
        return sorted(ranked, key=lambda memory: memory.score, reverse=True)

    def _note_vectors(self, notes: list[dict[str, str]]) -> dict[str, list[float]]:
        cache = self._load_cache()
        wanted: dict[str, list[float]] = {}
        missing: list[dict[str, str]] = []
        for note in notes:
            key = self._key(note)
            if key in cache:
                wanted[note["id"]] = cache[key]
            else:
                missing.append(note)
        if missing:
            fresh = self._embed([note["text"] for note in missing])  # type: ignore[misc]
            if len(fresh) != len(missing):
                raise ValueError("A beágyazó modell nem adott vektort minden jegyzethez.")
            for note, vector in zip(missing, fresh):
                wanted[note["id"]] = list(vector)
            current_keys = {self._key(note) for note in notes}
            kept = {key: value for key, value in cache.items() if key in current_keys}
            kept.update({self._key(note): wanted[note["id"]] for note in missing})
            write_json_atomic(self._cache_path, {"model": self._model, "vectors": kept})
        return wanted

    def _load_cache(self) -> dict[str, list[float]]:
        try:
            data = json.loads(self._cache_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(data, dict) or data.get("model") != self._model or not isinstance(data.get("vectors"), dict):
            return {}  # another model's vectors are not comparable
        return {key: value for key, value in data["vectors"].items() if isinstance(value, list)}

    def _key(self, note: dict[str, str]) -> str:
        digest = hashlib.sha1(note["text"].encode("utf-8")).hexdigest()[:12]
        return f"{note['id']}:{digest}"


def ollama_embedder(client: object, model: str) -> Embedder:
    """Wrap an ``ollama.Client`` so it returns plain lists of vectors."""

    def embed(texts: list[str]) -> Sequence[Sequence[float]]:
        response = client.embed(model=model, input=texts)  # type: ignore[attr-defined]
        vectors = getattr(response, "embeddings", None)
        if vectors is None and isinstance(response, dict):
            vectors = response.get("embeddings")
        if not isinstance(vectors, (list, tuple)):
            raise ValueError("Váratlan válasz a beágyazó modelltől.")
        return vectors

    return embed
