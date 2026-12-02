"""Voice input: wake word, speech capture, Whisper transcription and barge-in.

The logic here is plain Python and works on lists of float samples (16 kHz, mono,
-1..1), so it can be tested without a microphone. The optional packages are only
imported by the small adapters at the bottom:

    python -m pip install ".[listen]"     # microphone + Whisper
    python -m pip install ".[wake]"       # optional "hey jarvis" wake-word model

Without the wake-word model, Brain listens for its name in the transcript
instead: "Brain, mennyi az idő?" works in one breath.

While Brain is speaking, the microphone also hears Brain itself. To avoid
answering its own voice, speech captured during playback is ignored; only the
wake word interrupts it (barge-in).
"""

import logging
import math
import queue
import re
import threading
import time as clock
import unicodedata
from collections.abc import Callable, Iterable, Iterator, Sequence
from typing import Protocol


_LOGGER = logging.getLogger(__name__)
SAMPLE_RATE = 16_000
FRAME_SAMPLES = 1_280  # 80 ms, what openWakeWord prefers
FRAME_MS = FRAME_SAMPLES * 1000 // SAMPLE_RATE

# Whisper does not know the name, so it also writes what it sounds like ("Brian, mennyi az idő?").
_NAME_SPELLINGS = ("brain", "brian", "brájen", "brajen", "brejn", "bréjn", "brein", "brayn", "bren", "brén")
WAKE_PHRASES = (
    *(f"{greeting} {name}" for greeting in ("hé", "hey", "hej", "szia") for name in _NAME_SPELLINGS),
    *_NAME_SPELLINGS,
    "hey jarvis", "hé jarvis", "jarvis",
)
# Things Whisper tends to "hear" in silence or noise.
_HALLUCINATIONS = (
    "köszönöm a figyelmet", "köszönöm szépen a figyelmet", "feliratozta", "felirat", "subtitles by",
    "thank you for watching", "thanks for watching", "amara.org", "iratkozz fel", "kövess be",
    "like-old", "a következő videóban", "sziasztok, kedves nézők",
)
# "Köszönöm, hogy megnézted / megtaláltad / meghallgattad / velünk voltál…": the end of a video,
# which Whisper loves to hear in silence.
_THANKS_FOR_WATCHING = re.compile(
    r"^köszön(?:öm|jük)(?: szépen)?,? (?:hogy (?:meg\w*|vel(?:em|ünk) \w+|itt \w+|figyel\w*|néz\w*|hallgat\w*)"
    r"|a (?:figyel|fegy)\w*)",
)


def _is_stuck(text: str) -> bool:
    """Whisper sometimes repeats one sentence over and over on unclear audio."""
    sentences = [part.strip().casefold() for part in re.split(r"[.!?]+", text) if part.strip()]
    return len(sentences) >= 3 and len(set(sentences)) <= len(sentences) // 2


def rms(frame: Sequence[float]) -> float:
    if not frame:
        return 0.0
    return math.sqrt(sum(sample * sample for sample in frame) / len(frame))


def _plain(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def clean_transcript(text: str) -> str:
    """Drop empty results and the phrases Whisper invents from silence."""
    stripped = text.strip()
    if len(re.sub(r"[\W_]+", "", stripped)) < 2:
        return ""
    lowered = stripped.casefold()
    if any(phrase in lowered for phrase in _HALLUCINATIONS) or _THANKS_FOR_WATCHING.match(lowered) or _is_stuck(stripped):
        return ""
    return stripped


def split_wake_phrase(text: str) -> str | None:
    """None if the text does not start with Brain's name; else the command after it ("" if none)."""
    stripped = text.lstrip(" ,.!?-")
    plain = _plain(stripped)  # same length as ``stripped``: only combining accents are removed
    for phrase in sorted(WAKE_PHRASES, key=len, reverse=True):
        key = _plain(phrase)
        if plain.startswith(key) and (len(plain) == len(key) or not plain[len(key)].isalnum()):
            return stripped[len(key) :].strip(" ,.!?-")
    return None


class Segmenter:
    """Energy-based speech capture: returns one utterance after a short silence."""

    def __init__(
        self,
        threshold: float = 0.012,
        silence_ms: int = 800,
        min_speech_ms: int = 240,
        max_ms: int = 15_000,
        preroll_ms: int = 240,
        calibration_ms: int = 480,
    ) -> None:
        self._threshold = threshold
        self._silence_frames = max(1, silence_ms // FRAME_MS)
        self._min_frames = max(1, min_speech_ms // FRAME_MS)
        self._max_frames = max(1, max_ms // FRAME_MS)
        self._preroll_frames = max(0, preroll_ms // FRAME_MS)
        self._noise = threshold / 3
        # Measure the room for about half a second before listening (0: start straight away).
        self._calibration_left = calibration_ms // FRAME_MS
        self._calibration_levels: list[float] = []
        self.reset()

    def reset(self) -> None:
        self._preroll: list[Sequence[float]] = []
        self._frames: list[Sequence[float]] = []
        self._voiced = 0
        self._quiet = 0
        self.speaking = False

    def _is_voice(self, level: float) -> bool:
        return level > max(self._threshold, self._noise * 3)

    def feed(self, frame: Sequence[float]) -> list[float] | None:
        level = rms(frame)
        if self._calibration_left > 0:
            # A fan or a busy street at start-up raises the bar instead of counting as speech.
            # The median is used, so a single click or a word during start-up does not deafen Brain.
            self._calibration_left -= 1
            self._calibration_levels.append(level)
            if self._calibration_left == 0:
                levels = sorted(self._calibration_levels)
                self._noise = max(self._noise, levels[len(levels) // 2])
            return None
        voice = self._is_voice(level)
        if not self.speaking:
            if not voice:
                self._noise = 0.95 * self._noise + 0.05 * level  # follow the room's background noise
                self._preroll = (self._preroll + [frame])[-self._preroll_frames :] if self._preroll_frames else []
                self._voiced = 0
                return None
            self._voiced += 1
            self._preroll.append(frame)
            if self._voiced >= self._min_frames:
                self.speaking = True
                self._frames = list(self._preroll)
                self._preroll = []
                self._quiet = 0
            return None
        self._frames.append(frame)
        self._quiet = 0 if voice else self._quiet + 1
        if self._quiet >= self._silence_frames or len(self._frames) >= self._max_frames:
            samples = [sample for part in self._frames for sample in part]
            self.reset()
            return samples
        return None


class WakeWord(Protocol):
    def heard(self, frame: Sequence[float]) -> bool: ...


class Transcriber(Protocol):
    def transcribe(self, samples: Sequence[float]) -> str: ...


class VoiceLoop:
    """sleeping → (wake word) → listening → command → follow-up window → sleeping."""

    def __init__(
        self,
        transcriber: Transcriber,
        on_command: Callable[[str], None],
        wake: WakeWord | None = None,
        is_speaking: Callable[[], bool] = lambda: False,
        on_barge_in: Callable[[], None] = lambda: None,
        on_state: Callable[[str], None] = lambda _state: None,
        follow_up_seconds: float = 8.0,
        segmenter: Segmenter | None = None,
        clock_seconds: Callable[[], float] = clock.monotonic,
    ) -> None:
        self._transcriber = transcriber
        self._on_command = on_command
        self._wake = wake
        self._is_speaking = is_speaking
        self._on_barge_in = on_barge_in
        self._on_state = on_state
        self._follow_up = follow_up_seconds
        self._segmenter = segmenter or Segmenter()
        self._clock = clock_seconds
        self._deadline = 0.0
        self._was_speaking = False
        self.state = "sleeping"

    def _set_state(self, state: str) -> None:
        if state != self.state:
            self.state = state
            self._on_state(state)

    def _listen(self) -> None:
        self._segmenter.reset()
        self._deadline = self._clock() + self._follow_up
        self._set_state("listening")

    def process(self, frame: Sequence[float]) -> None:
        speaking = self._is_speaking()
        if speaking:
            self._was_speaking = True
            # Brain's own voice is in the microphone: only the wake word may interrupt it.
            if self._wake is not None and self._wake.heard(frame):
                self._on_barge_in()
                self._listen()
            return
        if self._was_speaking:
            self._was_speaking = False
            self._segmenter.reset()
            if self.state == "listening":
                self._deadline = self._clock() + self._follow_up  # the follow-up window starts after Brain stops

        if self.state == "sleeping" and self._wake is not None:
            if self._wake.heard(frame):
                self._listen()
            return

        utterance = self._segmenter.feed(frame)
        if utterance is not None:
            self._handle(utterance)
        elif self.state == "listening" and not self._segmenter.speaking and self._clock() > self._deadline:
            self._set_state("sleeping")

    def _handle(self, samples: Sequence[float]) -> None:
        try:
            text = clean_transcript(self._transcriber.transcribe(samples))
        except Exception:
            _LOGGER.exception("A beszédfelismerés nem sikerült.")
            return
        if not text:
            return
        if self.state == "sleeping":
            command = split_wake_phrase(text)
            if command is None:
                return  # someone talking nearby, not to Brain
            if not command:
                self._listen()  # "Brain?" – wait for the actual request
                return
            text = command
        else:
            # "Brain, ..." inside the follow-up window is fine too.
            command = split_wake_phrase(text)
            if command:
                text = command
        self._on_command(text)
        self._listen()

    def run(self, frames: Iterable[Sequence[float]], stop: threading.Event) -> None:
        for frame in frames:
            if stop.is_set():
                return
            self.process(frame)


# --- Adapters for the optional packages ------------------------------------------


def missing_listen_packages() -> list[str]:
    import importlib.util

    names = {"numpy": "numpy", "sounddevice": "sounddevice", "faster_whisper": "faster-whisper"}
    return [package for module, package in names.items() if importlib.util.find_spec(module) is None]


def microphone_frames(stop: threading.Event) -> Iterator[list[float]]:
    """16 kHz mono frames from the default microphone (needs sounddevice)."""
    import sounddevice  # type: ignore[import-not-found]

    frames: queue.Queue[list[float]] = queue.Queue(maxsize=200)

    def callback(indata: object, _frames: int, _time: object, status: object) -> None:
        if status:
            _LOGGER.debug("Mikrofon: %s", status)
        try:
            frames.put_nowait(indata[:, 0].tolist())  # type: ignore[index]
        except queue.Full:
            pass  # falling behind: drop audio rather than lag further

    with sounddevice.InputStream(
        samplerate=SAMPLE_RATE, channels=1, dtype="float32", blocksize=FRAME_SAMPLES, callback=callback
    ):
        while not stop.is_set():
            try:
                yield frames.get(timeout=0.5)
            except queue.Empty:
                continue


def whisper_devices(choice: str | None = None) -> list[tuple[str, str]]:
    """(device, compute type) pairs to try, ending with the CPU, which always works.

    The CPU is the default: on a MacBook the experimental Apple Metal (MPS) backend was
    measured twice as slow (17.4 s against 8.5 s). Set BRAIEN_WHISPER_DEVICE=mps to try it.
    """
    import os

    wanted = (choice or os.environ.get("BRAIEN_WHISPER_DEVICE", "cpu")).strip().casefold()
    if wanted == "mps":
        return [("mps", "float16"), ("mps", "default"), ("cpu", "int8")]
    if wanted in {"cuda", "auto"}:
        return [(wanted, "default"), ("cpu", "int8")]
    return [("cpu", "int8")]


# small: about 3 s for a short sentence on a MacBook CPU and it understood Hungarian well;
# turbo needed about 8 s for the same, too slow for a conversation.
DEFAULT_WHISPER_MODEL = "small"
_DOWNLOAD_SIZES = {"tiny": "75 MB", "base": "150 MB", "small": "480 MB", "medium": "1,5 GB",
                   "turbo": "1,6 GB", "large-v3": "3 GB"}


def whisper_model() -> str:
    import os

    return os.environ.get("BRAIEN_WHISPER_MODEL", DEFAULT_WHISPER_MODEL)


def whisper_loading_message(model: str) -> str:
    size = _DOWNLOAD_SIZES.get(model)
    download = f"kb. {size}" if size else "a mérete a modelltől függ"
    return (
        f"A Whisper „{model}” beszédfelismerő betöltése… Első alkalommal letöltődik ({download}), "
        "ez néhány perc is lehet. Nem akadt el."
    )


class WhisperTranscriber:
    def __init__(self, model: str = DEFAULT_WHISPER_MODEL, language: str = "hu") -> None:
        import os

        # Keep the download progress bar, drop Hugging Face's sign-in nag.
        os.environ.setdefault("HF_HUB_VERBOSITY", "error")
        from faster_whisper import WhisperModel  # type: ignore[import-not-found]

        self._factory = WhisperModel
        self._name = model
        self._language = language
        self.device = ""
        self._model = self._load(whisper_devices())

    def _load(self, choices: Sequence[tuple[str, str]]) -> object:
        """Try the faster devices first; fall back step by step to the CPU."""
        import os

        try:  # ctranslate2 prints a tip about MPS on every start; keep the console clean
            import ctranslate2  # type: ignore[import-not-found]

            ctranslate2.set_log_level(logging.ERROR)
        except Exception:
            pass
        last_error: Exception | None = None
        for device, compute_type in choices:
            options: dict[str, object] = {"device": device, "compute_type": compute_type}
            if device == "cpu":
                options["cpu_threads"] = os.cpu_count() or 4  # use every core, not just a few
            try:
                model = self._factory(self._name, **options)
            except Exception as error:  # this build or this Mac cannot use that device
                last_error = error
                _LOGGER.info("A Whisper nem indult %s eszközön: %s", device, error)
                continue
            self.device = device
            return model
        raise RuntimeError(f"A Whisper modell nem tölthető be: {last_error}")

    def _run(self, audio: object) -> str:
        segments, _info = self._model.transcribe(  # type: ignore[attr-defined]
            audio, language=self._language, beam_size=1, vad_filter=True
        )
        return " ".join(segment.text.strip() for segment in segments).strip()

    def transcribe(self, samples: Sequence[float]) -> str:
        import numpy  # type: ignore[import-not-found]

        audio = numpy.asarray(samples, dtype=numpy.float32)
        try:
            return self._run(audio)
        except Exception:
            if self.device == "cpu":
                raise
            # The GPU path can fail only when it runs; the CPU always works.
            _LOGGER.warning("A Whisper %s eszközön hibázott, átváltok a processzorra.", self.device)
            self._model = self._load([("cpu", "int8")])
            return self._run(audio)


class OpenWakeWord:
    """The pre-trained "hey jarvis" model from openWakeWord (optional)."""

    def __init__(self, model_name: str = "hey_jarvis", threshold: float = 0.5) -> None:
        import openwakeword  # type: ignore[import-not-found]
        from openwakeword.model import Model  # type: ignore[import-not-found]

        openwakeword.utils.download_models([model_name])
        # tflite-runtime is only available on Linux, so use ONNX everywhere.
        self._model = Model(wakeword_models=[model_name], inference_framework="onnx")
        self._threshold = threshold

    def heard(self, frame: Sequence[float]) -> bool:
        import numpy  # type: ignore[import-not-found]

        pcm = numpy.clip(numpy.asarray(frame, dtype=numpy.float32), -1.0, 1.0)
        scores = self._model.predict((pcm * 32767).astype(numpy.int16))
        return max(scores.values(), default=0.0) >= self._threshold
