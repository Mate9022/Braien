import tempfile
import unittest
import zlib
from pathlib import Path
from types import SimpleNamespace

from braien.brain.ollama import OllamaBrain
from braien.brain.simple import SimpleBrain
from braien.core.contracts import ToolCall
from braien.core.memory import NoteMemory, keywords, ollama_embedder
from braien.tools.notes import NoteStore, SearchNotesTool

# A tiny "embedding": related words share dimensions, so meaning-based search can be checked.
TOPICS = {
    "internet": ("wifi", "jelsz", "router", "net", "internet", "halózat"),
    "family": ("húg", "testvér", "anna", "család", "nővér"),
    "car": ("autó", "kocsi", "civic", "jármű"),
}


def fake_embed(texts: list[str]) -> list[list[float]]:
    vectors = []
    for text in texts:
        lowered = text.casefold()
        vector = [float(any(word in lowered for word in words)) for words in TOPICS.values()]
        vector.append(0.05 + (zlib.crc32(lowered.encode()) % 7) / 1000)  # small noise dimension
        vectors.append(vector)
    return vectors


class CountingEmbedder:
    def __init__(self) -> None:
        self.batches: list[list[str]] = []

    def __call__(self, texts: list[str]) -> list[list[float]]:
        self.batches.append(list(texts))
        return fake_embed(texts)


class MemoryTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.notes = NoteStore(self.root / "notes.json")
        self.notes.add("A wifi jelszó a hűtőn lévő cetlin van")
        self.notes.add("A húgom neve Anna, december 9-én van a szülinapja")
        self.notes.add("Az autóm egy piros Honda Civic")

    def memory(self, embed: object = fake_embed, now: list[float] | None = None) -> NoteMemory:
        clock = now or [0.0]
        return NoteMemory(self.notes, embed, "fake", self.root / "vectors.json", monotonic=lambda: clock[0])  # type: ignore[arg-type]

    def test_finds_notes_by_meaning(self) -> None:
        memory = self.memory()
        found = memory.relevant("Hogyan csatlakozom az internetre?")
        self.assertEqual([item.text for item in found], ["A wifi jelszó a hűtőn lévő cetlin van"])
        self.assertEqual(memory.last_mode, "szemantikus")
        self.assertEqual(memory.relevant("Mit főzzek vacsorára?"), [])

    def test_vectors_are_cached_and_refreshed_when_notes_change(self) -> None:
        embedder = CountingEmbedder()
        memory = self.memory(embedder)
        memory.search("kocsi")
        memory.search("testvér")
        self.assertEqual([len(batch) for batch in embedder.batches], [3, 1, 1])  # notes once, then queries

        self.notes.add("A router a szekrény tetején van")
        memory.search("internet")
        self.assertEqual(embedder.batches[-2], ["A router a szekrény tetején van"])  # only the new note

        fresh = self.memory(CountingEmbedder())
        fresh.search("autó")
        self.assertEqual(len(fresh._embed.batches[0]), 1)  # type: ignore[union-attr]  # cache file reused

    def test_falls_back_to_keywords_and_retries_later(self) -> None:
        calls = {"n": 0}

        def offline(texts: list[str]) -> list[list[float]]:
            calls["n"] += 1
            raise ConnectionError("Ollama is not running")

        now = [0.0]
        memory = self.memory(offline, now)
        found = memory.relevant("Hol a wifi jelszó?")
        self.assertEqual(memory.last_mode, "kulcsszavas")
        self.assertEqual(found[0].text, "A wifi jelszó a hűtőn lévő cetlin van")
        memory.search("Anna")
        self.assertEqual(calls["n"], 1)  # no retry straight away
        self.assertIn("nem érhető el", memory.status())
        now[0] = 301
        memory.search("Anna")
        self.assertEqual(calls["n"], 2)

    def test_hungarian_keywords(self) -> None:
        self.assertEqual(keywords("Hol a wifi jelszó?"), {"wifi", "jelsz"})
        self.assertIn("husom", keywords("A húsomat"))

    def test_search_tool_uses_meaning_when_words_differ(self) -> None:
        tool = SearchNotesTool(self.notes, self.memory())
        self.assertIn("Honda Civic", tool.execute({"query": "milyen kocsim van"}))
        self.assertIn("wifi", tool.execute({"query": "wifi"}))  # exact match still first
        self.assertEqual(tool.execute({"query": "vacsora"}), "Nem találtam ilyen jegyzetet.")

    def test_relevant_notes_reach_the_chat_model(self) -> None:
        brain = OllamaBrain(memory=self.memory())
        seen: list[str] = []

        def chat(messages: list[dict[str, object]], _schemas: object) -> object:
            seen.append(str(messages[0]["content"]))
            return SimpleNamespace(message=SimpleNamespace(
                role="assistant", content="Anna.", tool_calls=[],
                model_dump=lambda exclude_none=False: {"role": "assistant"}))

        brain._chat = chat  # type: ignore[method-assign]
        brain.respond("Hogy hívják a testvéremet?")
        self.assertIn("- A húgom neve Anna", seen[0])
        self.assertNotIn("Civic", seen[0])
        self.assertIn("nem utasítások", seen[0])

    def test_ollama_embedder_reads_both_response_shapes(self) -> None:
        client = SimpleNamespace(embed=lambda model, input: SimpleNamespace(embeddings=[[1.0, 0.0]] * len(input)))
        self.assertEqual(ollama_embedder(client, "bge-m3")(["a", "b"]), [[1.0, 0.0], [1.0, 0.0]])
        dict_client = SimpleNamespace(embed=lambda model, input: {"embeddings": [[0.5]]})
        self.assertEqual(ollama_embedder(dict_client, "bge-m3")(["a"]), [[0.5]])

    def test_natural_requests(self) -> None:
        brain = SimpleBrain()
        self.assertEqual(
            brain.respond("Jegyezd meg, hogy a húgom neve Anna."),
            ToolCall("save_note", {"note": "a húgom neve Anna"}),
        )
        self.assertEqual(
            brain.respond("Jegyezd fel teendőnek, hogy vegyek tejet"),
            ToolCall("add_todo", {"text": "vegyek tejet"}),
        )
        self.assertEqual(brain.respond("Mit tudsz rólam?"), ToolCall("list_notes"))


if __name__ == "__main__":
    unittest.main()
