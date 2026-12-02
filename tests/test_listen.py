import math
import threading
import unittest
from collections.abc import Sequence

from braien.speech.listen import (
    FRAME_SAMPLES,
    WhisperTranscriber,
    whisper_devices,
    Segmenter,
    VoiceLoop,
    clean_transcript,
    rms,
    split_wake_phrase,
)

SILENCE = [0.0] * FRAME_SAMPLES


def tone(level: float = 0.2) -> list[float]:
    return [level * math.sin(index / 5) for index in range(FRAME_SAMPLES)]


def utterance(frames: int = 10, level: float = 0.2) -> list[list[float]]:
    """Speech followed by enough silence to end it."""
    return [tone(level)] * frames + [SILENCE] * 12


class FakeTranscriber:
    def __init__(self, *texts: str) -> None:
        self.texts = list(texts)
        self.heard: list[int] = []

    def transcribe(self, samples: Sequence[float]) -> str:
        self.heard.append(len(samples))
        return self.texts.pop(0) if self.texts else ""


class FakeWake:
    def __init__(self) -> None:
        self.fire_on: set[int] = set()
        self.count = 0

    def heard(self, frame: Sequence[float]) -> bool:
        self.count += 1
        return self.count in self.fire_on


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


class TextTests(unittest.TestCase):
    def test_wake_phrase_splitting(self) -> None:
        self.assertEqual(split_wake_phrase("Brain, mennyi az idő?"), "mennyi az idő")
        self.assertEqual(split_wake_phrase("Hé Brain! Indítsd el a munka módot."), "Indítsd el a munka módot")
        self.assertEqual(split_wake_phrase("Brájen mi a programom ma"), "mi a programom ma")
        # How Whisper actually wrote it on a MacBook:
        self.assertEqual(split_wake_phrase("Brian, mennyi az idő?"), "mennyi az idő")
        self.assertEqual(split_wake_phrase("Hej Brein, kapcsold le a zenét"), "kapcsold le a zenét")
        self.assertIsNone(split_wake_phrase("Brianna holnap jön"))
        self.assertEqual(split_wake_phrase("Hey Jarvis"), "")
        self.assertIsNone(split_wake_phrase("Brainstorming volt ma a munkában"))
        self.assertIsNone(split_wake_phrase("Szerintem a Brain jó név"))

    def test_whisper_hallucinations_are_dropped(self) -> None:
        for invented in (
            " Köszönöm a figyelmet! ", "Köszönöm, hogy megtaláltad!", "Köszönöm, hogy megnézted a videót.",
            "Köszönöm szépen, hogy meghallgattál!", "Köszönöm, hogy velünk voltatok.", "Iratkozz fel a csatornára!",
            # Recorded on a MacBook from a very quiet voice:
            "Köszönjük a fegytő? Köszönjük a fegytő? Köszönjük a fegytő? Jó, vallakában a legesztő?",
            "Köszönjük a figyelmet!",
        ):
            with self.subTest(invented=invented):
                self.assertEqual(clean_transcript(invented), "")
        self.assertEqual(clean_transcript("Köszönöm, Brain!"), "Köszönöm, Brain!")
        self.assertEqual(clean_transcript("Brian, mennyi az idő."), "Brian, mennyi az idő.")
        self.assertEqual(
            clean_transcript("Brain, igen. Igen. Kapcsold le a zenét."), "Brain, igen. Igen. Kapcsold le a zenét."
        )
        self.assertEqual(clean_transcript("Brain, köszönöm, hogy segítettél"), "Brain, köszönöm, hogy segítettél")
        self.assertEqual(clean_transcript("..."), "")
        self.assertEqual(clean_transcript("Mennyi az idő?"), "Mennyi az idő?")

    def test_rms(self) -> None:
        self.assertEqual(rms(SILENCE), 0.0)
        self.assertAlmostEqual(rms([0.5] * 10), 0.5)


class SegmenterTests(unittest.TestCase):
    def test_one_utterance_with_preroll(self) -> None:
        segmenter = Segmenter()
        results = [segmenter.feed(frame) for frame in [SILENCE] * 10 + utterance(10)]
        finished = [result for result in results if result is not None]
        self.assertEqual(len(finished), 1)
        # 3 frames of pre-roll (so the first syllable is kept) + 10 speech + 10 silence until the cut.
        self.assertEqual(len(finished[0]), (3 + 10 + 10) * FRAME_SAMPLES)

    def test_a_click_during_start_up_does_not_deafen_brain(self) -> None:
        segmenter = Segmenter()
        start_up = [SILENCE] * 5 + [tone(0.6)]  # one loud click in the room measurement
        spoken = [segmenter.feed(frame) for frame in start_up + utterance(10, level=0.15)]
        self.assertEqual(sum(result is not None for result in spoken), 1)

    def test_short_clicks_are_ignored(self) -> None:
        segmenter = Segmenter()
        results = [segmenter.feed(frame) for frame in [SILENCE] * 6 + [tone()] * 2 + [SILENCE] * 20]
        self.assertTrue(all(result is None for result in results))

    def test_background_noise_raises_the_bar(self) -> None:
        segmenter = Segmenter()
        noisy = [tone(0.02)] * 200  # a steady fan, above the base threshold, from the start
        results = [segmenter.feed(frame) for frame in noisy]
        self.assertTrue(all(result is None for result in results))
        # Real speech over the fan is still heard.
        spoken = [segmenter.feed(frame) for frame in [tone(0.3)] * 10 + [tone(0.02)] * 12]
        self.assertEqual(sum(result is not None for result in spoken), 1)

    def test_very_long_speech_is_cut(self) -> None:
        segmenter = Segmenter(max_ms=2000)
        results = [segmenter.feed(frame) for frame in [SILENCE] * 6 + [tone()] * 40]
        self.assertEqual(sum(result is not None for result in results), 1)


class VoiceLoopTests(unittest.TestCase):
    def setUp(self) -> None:
        self.commands: list[str] = []
        self.states: list[str] = []
        self.clock = Clock()
        self.speaking = False
        self.barge_ins = 0

    def loop(self, transcriber: FakeTranscriber, wake: FakeWake | None = None) -> VoiceLoop:
        def barge() -> None:
            self.barge_ins += 1

        segmenter = Segmenter()
        for _ in range(6):
            segmenter.feed(SILENCE)  # the start-up room measurement
        return VoiceLoop(
            transcriber,
            self.commands.append,
            wake=wake,
            is_speaking=lambda: self.speaking,
            on_barge_in=barge,
            on_state=self.states.append,
            segmenter=segmenter,
            clock_seconds=self.clock,
        )

    def feed(self, loop: VoiceLoop, frames: list[list[float]], seconds_per_frame: float = 0.08) -> None:
        for frame in frames:
            loop.process(frame)
            self.clock.now += seconds_per_frame

    def test_name_and_command_in_one_breath(self) -> None:
        loop = self.loop(FakeTranscriber("Brain, mennyi az idő?"))
        self.feed(loop, utterance())
        self.assertEqual(self.commands, ["mennyi az idő"])
        self.assertEqual(loop.state, "listening")  # follow-up window

    def test_follow_up_without_the_name_then_back_to_sleep(self) -> None:
        loop = self.loop(FakeTranscriber("Brain, mi a programom ma?", "És holnap?", "Ezt már nem neki mondom"))
        self.feed(loop, utterance())
        self.feed(loop, utterance())
        self.assertEqual(self.commands, ["mi a programom ma", "És holnap?"])
        self.feed(loop, [SILENCE] * 120)  # ~10 s of silence: the window closes
        self.assertEqual(loop.state, "sleeping")
        self.feed(loop, utterance())
        self.assertEqual(len(self.commands), 2)
        self.assertEqual(self.states, ["listening", "sleeping"])

    def test_name_alone_waits_for_the_request(self) -> None:
        loop = self.loop(FakeTranscriber("Brain?", "Indítsd el a munka módot"))
        self.feed(loop, utterance())
        self.assertEqual(self.commands, [])
        self.feed(loop, utterance())
        self.assertEqual(self.commands, ["Indítsd el a munka módot"])

    def test_people_talking_nearby_are_ignored(self) -> None:
        loop = self.loop(FakeTranscriber("Holnap megyünk a boltba", "Köszönöm a figyelmet"))
        self.feed(loop, utterance() + utterance())
        self.assertEqual(self.commands, [])

    def test_brains_own_voice_is_never_taken_as_a_command(self) -> None:
        transcriber = FakeTranscriber("Brain, ez a saját hangom", "Brain, mennyi az idő?")
        loop = self.loop(transcriber)
        self.speaking = True
        self.feed(loop, utterance())
        self.assertEqual(transcriber.heard, [])  # nothing was even transcribed
        self.speaking = False
        self.feed(loop, utterance())
        self.assertEqual(self.commands, ["Brain, ez a saját hangom".split(", ", 1)[1]])

    def test_wake_word_model_and_barge_in(self) -> None:
        wake = FakeWake()
        loop = self.loop(FakeTranscriber("Kapcsold le a zenét"), wake)
        wake.fire_on = {3}
        self.feed(loop, [SILENCE] * 5)
        self.assertEqual(loop.state, "listening")

        self.speaking = True  # Brain answers; the user interrupts with the wake word
        wake.fire_on = {wake.count + 4}
        self.feed(loop, [tone()] * 6)
        self.assertEqual(self.barge_ins, 1)
        self.speaking = False
        self.feed(loop, utterance())
        self.assertEqual(self.commands, ["Kapcsold le a zenét"])

    def test_transcriber_errors_do_not_stop_listening(self) -> None:
        class Broken:
            def transcribe(self, samples: Sequence[float]) -> str:
                raise RuntimeError("model crashed")

        loop = self.loop(Broken())  # type: ignore[arg-type]
        with self.assertLogs("braien.speech.listen", level="ERROR"):
            self.feed(loop, utterance())
        self.assertEqual(self.commands, [])

    def test_run_stops_on_request(self) -> None:
        stop = threading.Event()
        loop = self.loop(FakeTranscriber())
        frames = iter([SILENCE] * 1000)
        stop.set()
        loop.run(frames, stop)
        self.assertEqual(next(frames), SILENCE)  # nothing was consumed after stop


class WhisperDeviceTests(unittest.TestCase):
    def test_small_is_the_default_and_the_message_names_its_size(self) -> None:
        import os
        import unittest.mock

        from braien.speech.listen import whisper_loading_message, whisper_model

        with unittest.mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("BRAIEN_WHISPER_MODEL", None)
            self.assertEqual(whisper_model(), "small")
        self.assertIn("kb. 480 MB", whisper_loading_message("small"))
        self.assertIn("kb. 1,6 GB", whisper_loading_message("turbo"))
        self.assertIn("a mérete a modelltől függ", whisper_loading_message("valami-egyedi"))

    def test_cpu_by_default_and_the_gpu_only_on_request(self) -> None:
        import unittest.mock

        with unittest.mock.patch.dict("os.environ", {}, clear=False):
            import os

            os.environ.pop("BRAIEN_WHISPER_DEVICE", None)
            self.assertEqual(whisper_devices(), [("cpu", "int8")])
        self.assertEqual(whisper_devices("mps")[0], ("mps", "float16"))
        self.assertEqual(whisper_devices("MPS")[-1], ("cpu", "int8"))
        self.assertEqual(whisper_devices("cuda"), [("cuda", "default"), ("cpu", "int8")])

    def test_falls_back_to_the_cpu_at_load_and_at_run_time(self) -> None:
        import sys
        import types

        created: list[str] = []

        class FakeModel:
            def __init__(self, name: str, device: str, compute_type: str, cpu_threads: int = 0) -> None:
                if (device, compute_type) == ("mps", "float16"):
                    raise ValueError("float16 is not supported on this device")
                created.append(device)
                self.device = device

            def transcribe(self, audio: object, **_kwargs: object) -> tuple[list[object], object]:
                if self.device == "mps":
                    raise RuntimeError("MPS kernel failed")
                return [types.SimpleNamespace(text=" Brain, mennyi az idő?")], None

        fake = types.ModuleType("faster_whisper")
        fake.WhisperModel = FakeModel  # type: ignore[attr-defined]
        self.addCleanup(sys.modules.pop, "faster_whisper", None)
        sys.modules["faster_whisper"] = fake
        import importlib.util

        if importlib.util.find_spec("numpy") is None:  # numpy only comes with the .[listen] extra
            fake_numpy = types.ModuleType("numpy")
            fake_numpy.float32 = "float32"  # type: ignore[attr-defined]
            fake_numpy.asarray = lambda values, dtype=None: values  # type: ignore[attr-defined]
            self.addCleanup(sys.modules.pop, "numpy", None)
            sys.modules["numpy"] = fake_numpy
        import braien.speech.listen as listen

        original = listen.whisper_devices
        listen.whisper_devices = lambda: [("mps", "float16"), ("mps", "default"), ("cpu", "int8")]  # type: ignore[assignment]
        self.addCleanup(setattr, listen, "whisper_devices", original)

        transcriber = WhisperTranscriber("turbo")
        self.assertEqual(transcriber.device, "mps")  # float16 failed, "default" worked
        with self.assertLogs("braien.speech.listen", level="WARNING"):
            text = transcriber.transcribe([0.0] * 1600)
        self.assertEqual(text, "Brain, mennyi az idő?")
        self.assertEqual(transcriber.device, "cpu")
        self.assertEqual(created, ["mps", "cpu"])

if __name__ == "__main__":
    unittest.main()
