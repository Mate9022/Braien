import threading
import time
import unittest
from types import SimpleNamespace

from braien.brain.ollama import OllamaBrain
from braien.core.contracts import VoiceEmotion
from braien.core.tools import ToolRegistry
from braien.speech.streaming import SentenceSplitter, SpeechQueue, ToneFilter
from braien.tools.local_time import LocalTimeTool


def chunk(content: str = "", tool_calls: list[object] | None = None) -> SimpleNamespace:
    return SimpleNamespace(message=SimpleNamespace(content=content, tool_calls=tool_calls or []))


class FakeClient:
    def __init__(self, *turns: list[SimpleNamespace]) -> None:
        self.turns = list(turns)
        self.calls: list[dict[str, object]] = []

    def chat(self, **kwargs: object) -> object:
        self.calls.append(kwargs)
        return iter(self.turns.pop(0))


class SplitterTests(unittest.TestCase):
    def test_sentences_come_out_as_soon_as_they_end(self) -> None:
        splitter = SentenceSplitter()
        self.assertEqual(splitter.feed("Szia! Ma szép napunk"), [])  # "Szia!" is too short alone
        self.assertEqual(splitter.feed(" van. Mit"), ["Szia! Ma szép napunk van."])
        self.assertEqual(splitter.feed(" szeretnél csinálni?"), [])
        self.assertEqual(splitter.flush(), "Mit szeretnél csinálni?")

    def test_dates_numbers_and_abbreviations_are_not_sentence_ends(self) -> None:
        splitter = SentenceSplitter()
        text = "Karácsony 2026. december 24., csütörtök lesz, pl. ünnepi vacsorával. Az ára 3.5 euró. "
        self.assertEqual(
            splitter.feed(text),
            [
                "Karácsony 2026. december 24., csütörtök lesz, pl. ünnepi vacsorával.",
                "Az ára 3.5 euró.",
            ],
        )

    def test_new_lines_end_a_sentence(self) -> None:
        splitter = SentenceSplitter()
        self.assertEqual(splitter.feed("Teendők:\n- tej\n"), ["Teendők:", "- tej"])


class ToneFilterTests(unittest.TestCase):
    def test_marker_split_across_chunks_is_hidden_and_remembered(self) -> None:
        tone = ToneFilter()
        shown = "".join(tone.feed(part) for part in ["[[to", "ne:play", "ful]]\n", "Ha, ", "jó!"])
        shown += tone.flush()
        self.assertEqual(shown.strip(), "Ha, jó!")
        self.assertEqual(tone.emotion, VoiceEmotion.PLAYFUL)

    def test_ordinary_brackets_are_not_held_back(self) -> None:
        tone = ToneFilter()
        self.assertEqual(tone.feed("Lista [1] kész"), "Lista [1] kész")
        self.assertEqual(tone.feed(" és ["), " és ")
        self.assertEqual(tone.feed("x]"), "[x]")


class StreamingBrainTests(unittest.TestCase):
    def test_answer_arrives_in_pieces_and_tone_is_known_early(self) -> None:
        brain = OllamaBrain()
        brain._client = FakeClient([chunk("[[tone:cheerful]]"), chunk("Szuper "), chunk("hír!")])  # type: ignore[assignment]
        pieces: list[tuple[str, VoiceEmotion]] = []
        brain.on_text = lambda text, emotion: pieces.append((text, emotion))

        result = brain.respond("Felvettek az egyetemre!")

        self.assertEqual("".join(text for text, _ in pieces), "Szuper hír!")
        self.assertTrue(all(emotion is VoiceEmotion.CHEERFUL for _, emotion in pieces))
        self.assertTrue(result.streamed)
        self.assertEqual(result.text, "Szuper hír!")
        self.assertEqual(result.emotion, VoiceEmotion.CHEERFUL)
        self.assertTrue(brain._client.calls[0]["stream"])  # type: ignore[attr-defined]
        self.assertEqual(brain._client.calls[0]["keep_alive"], "30m")  # type: ignore[attr-defined]

    def test_warm_up_loads_the_model_without_a_prompt(self) -> None:
        requests: list[dict[str, object]] = []
        brain = OllamaBrain(model="qwen-test")
        brain._client = SimpleNamespace(generate=lambda **kwargs: requests.append(kwargs))  # type: ignore[assignment]
        self.assertTrue(brain.warm_up())
        self.assertEqual(requests, [{"model": "qwen-test", "keep_alive": "30m"}])

        def offline(**_kwargs: object) -> None:
            raise ConnectionError("not running")

        brain._client = SimpleNamespace(generate=offline)  # type: ignore[assignment]
        self.assertFalse(brain.warm_up())

    def test_tool_calls_in_a_stream_still_run(self) -> None:
        call = SimpleNamespace(function=SimpleNamespace(name="local_time", arguments={}))
        brain = OllamaBrain(tools=ToolRegistry([LocalTimeTool()]))
        brain._client = FakeClient([chunk(tool_calls=[call])], [chunk("Megnéztem.")])  # type: ignore[assignment]
        pieces: list[str] = []
        brain.on_text = lambda text, _emotion: pieces.append(text)

        result = brain.respond("Mennyi az idő?")

        self.assertEqual(result.text, "Megnéztem.")
        second_call_messages = brain._client.calls[1]["messages"]  # type: ignore[attr-defined]
        self.assertEqual(second_call_messages[-2]["tool_calls"][0]["function"]["name"], "local_time")
        self.assertEqual(second_call_messages[-1]["role"], "tool")
        self.assertEqual(pieces, ["Megnéztem."])

    def test_without_a_listener_nothing_is_streamed(self) -> None:
        brain = OllamaBrain()
        brain._chat = lambda _m, _s: SimpleNamespace(  # type: ignore[method-assign]
            message=SimpleNamespace(role="assistant", content="Szia!", tool_calls=[],
                                    model_dump=lambda exclude_none=False: {"role": "assistant"})
        )
        self.assertFalse(brain.respond("Szia").streamed)


class SpeechQueueTests(unittest.TestCase):
    def test_sentences_are_spoken_in_order_in_the_background(self) -> None:
        spoken: list[tuple[str, VoiceEmotion]] = []
        release = threading.Event()

        class SlowSpeaker:
            def speak(self, text: str, emotion: VoiceEmotion = VoiceEmotion.NEUTRAL) -> None:
                release.wait(1.0)
                spoken.append((text, emotion))

        speech = SpeechQueue(SlowSpeaker())
        self.addCleanup(speech.close)
        started = time.monotonic()
        speech.say("Első mondat.", VoiceEmotion.CHEERFUL)
        speech.say("Második mondat.")
        speech.say("   ")
        self.assertLess(time.monotonic() - started, 0.5)  # say() never blocks
        release.set()
        speech.wait()
        self.assertEqual(spoken, [("Első mondat.", VoiceEmotion.CHEERFUL), ("Második mondat.", VoiceEmotion.NEUTRAL)])

    def test_clear_drops_sentences_not_yet_started(self) -> None:
        spoken: list[str] = []
        gate = threading.Event()

        class GatedSpeaker:
            def speak(self, text: str, emotion: VoiceEmotion = VoiceEmotion.NEUTRAL) -> None:
                gate.wait(1.0)
                spoken.append(text)

        speech = SpeechQueue(GatedSpeaker())
        self.addCleanup(speech.close)
        speech.say("Ez már szól.")
        time.sleep(0.05)
        speech.say("Ez elmarad.")
        speech.clear()
        gate.set()
        speech.wait()
        self.assertEqual(spoken, ["Ez már szól."])


if __name__ == "__main__":
    unittest.main()
