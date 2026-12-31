"""Speak a reply sentence by sentence while the model is still writing it."""

import logging
import queue
import re
import threading
from typing import Protocol

from braien.core.contracts import VoiceEmotion


_LOGGER = logging.getLogger(__name__)
_ABBREVIATIONS = {
    "pl", "kb", "stb", "dr", "ld", "vö", "ill", "ún", "jan", "febr", "márc", "ápr", "máj",
    "jún", "júl", "aug", "szept", "okt", "nov", "dec", "e.g", "i.e", "mr", "mrs", "vs",
}
_SENTENCE_END = re.compile(r"[.!?…]+[\"'”»)]*(?=\s)|\n+")
_TONE_MARKER = re.compile(r"\[\[tone:(neutral|playful|laugh|cheerful|empathetic|sad)\]\]", re.IGNORECASE)
_MARKER_PREFIX = "[[tone:"


class SentenceSplitter:
    """Collects streamed text and hands back whole sentences as soon as they end."""

    def __init__(self, minimum_length: int = 12) -> None:
        self._buffer = ""
        self._minimum = minimum_length

    def feed(self, text: str) -> list[str]:
        self._buffer += text
        sentences: list[str] = []
        start = 0
        for match in _SENTENCE_END.finditer(self._buffer):
            end = match.end()
            candidate = self._buffer[start:end].strip()
            if match.group(0)[0] == ".":
                before = self._buffer[start : match.start()]
                last_word = re.split(r"\s+", before.strip())[-1] if before.strip() else ""
                # "2026. december", "24. napja" and "pl. ez" are not sentence ends.
                if last_word[-1:].isdigit() or last_word.casefold().lstrip("(„\"") in _ABBREVIATIONS:
                    continue
            if len(candidate) < self._minimum and "\n" not in match.group(0):
                continue  # keep very short pieces ("Igen.") together with the next one
            if candidate:
                sentences.append(candidate)
            start = end
        self._buffer = self._buffer[start:]
        return sentences

    def flush(self) -> str:
        rest, self._buffer = self._buffer.strip(), ""
        return rest


class ToneFilter:
    """Removes [[tone:...]] markers from a stream, remembering the last one seen."""

    def __init__(self) -> None:
        self._pending = ""
        self.emotion = VoiceEmotion.NEUTRAL
        self._started = False

    def feed(self, text: str) -> str:
        self._pending += text
        for match in _TONE_MARKER.finditer(self._pending):
            self.emotion = VoiceEmotion(match.group(1).lower())
        self._pending = _TONE_MARKER.sub("", self._pending)
        hold_from = len(self._pending)
        index = self._pending.rfind("[")
        while index != -1:
            tail = self._pending[index:].casefold()
            if _MARKER_PREFIX.startswith(tail) or (tail.startswith(_MARKER_PREFIX) and len(tail) < 24):
                hold_from = index
            index = self._pending.rfind("[", 0, index)
        visible, self._pending = self._pending[:hold_from], self._pending[hold_from:]
        if not self._started:
            visible = visible.lstrip()
            self._started = bool(visible)
        return visible

    def flush(self) -> str:
        rest, self._pending = self._pending, ""
        return rest if self._started else rest.lstrip()


class Speaker(Protocol):
    def speak(self, text: str, emotion: VoiceEmotion = VoiceEmotion.NEUTRAL) -> None: ...


class SpeechQueue:
    """Speaks queued sentences one after another on a background thread."""

    def __init__(self, speaker: Speaker) -> None:
        self._speaker = speaker
        self._queue: queue.Queue[tuple[str, VoiceEmotion] | None] = queue.Queue()
        self._busy = threading.Event()
        self._thread = threading.Thread(target=self._run, name="brain-speech", daemon=True)
        self._thread.start()

    @property
    def busy(self) -> bool:
        """True while a sentence is being spoken or waiting to be spoken."""
        return self._busy.is_set() or not self._queue.empty()

    def say(self, text: str, emotion: VoiceEmotion = VoiceEmotion.NEUTRAL) -> None:
        if text.strip():
            self._queue.put((text, emotion))

    def wait(self) -> None:
        """Block until everything queued so far has been spoken."""
        self._queue.join()

    def clear(self) -> None:
        """Drop sentences that have not started yet (for interrupting Brain)."""
        while True:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                return
            self._queue.task_done()

    def close(self) -> None:
        self._queue.put(None)
        self._thread.join(timeout=2.0)

    def _run(self) -> None:
        while True:
            item = self._queue.get()
            try:
                if item is None:
                    return
                text, emotion = item
                self._busy.set()
                try:
                    self._speaker.speak(text, emotion=emotion)
                except Exception:
                    _LOGGER.exception("A felolvasás nem sikerült.")
                finally:
                    self._busy.clear()
            finally:
                self._queue.task_done()
