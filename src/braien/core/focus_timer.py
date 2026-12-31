"""One cancellable, in-session countdown timer for focus sessions."""

import math
import logging
import re
import threading
import time
from collections.abc import Callable


MAX_TIMER_SECONDS = 8 * 60 * 60
_DURATION_TOKEN = re.compile(r"(\d+)(h|m|s)")
_LOGGER = logging.getLogger(__name__)


def parse_duration(value: str) -> int:
    """Parse values such as ``25m`` or ``1h20m``; bare numbers mean minutes."""
    raw = value.strip().casefold()
    if raw.isdecimal():
        seconds = int(raw) * 60
    else:
        compact = re.sub(r"\s+", "", raw)
        matches = list(_DURATION_TOKEN.finditer(compact))
        if not matches or "".join(match.group(0) for match in matches) != compact:
            raise ValueError("Használj például 25m, 1h20m vagy 90s formátumot.")
        factors = {"h": 3600, "m": 60, "s": 1}
        seen: set[str] = set()
        seconds = 0
        for match in matches:
            amount, unit = match.groups()
            if unit in seen:
                raise ValueError("Egy időegységet csak egyszer adj meg, például 1h20m.")
            seen.add(unit)
            seconds += int(amount) * factors[unit]

    if seconds < 1:
        raise ValueError("Az időzítő legalább 1 másodperces legyen.")
    if seconds > MAX_TIMER_SECONDS:
        raise ValueError("Az időzítő legfeljebb 8 órás lehet.")
    return seconds


def format_duration(seconds: int) -> str:
    remaining = max(0, seconds)
    parts: list[str] = []
    for size, label in ((3600, "óra"), (60, "perc"), (1, "mp")):
        count, remaining = divmod(remaining, size)
        if count:
            parts.append(f"{count} {label}")
    return " ".join(parts) or "0 mp"


class FocusTimer:
    def __init__(self, on_complete: Callable[[str], None] | None = None) -> None:
        self._on_complete = on_complete or (lambda _label: None)
        self._listeners: list[Callable[[str], None]] = []
        self._lock = threading.Lock()
        self._event: threading.Event | None = None
        self._deadline: float | None = None
        self._label: str | None = None

    def start(self, seconds: int, label: str = "fókusz") -> None:
        if seconds < 1 or seconds > MAX_TIMER_SECONDS:
            raise ValueError("Az időzítő 1 másodperc és 8 óra közötti lehet.")
        with self._lock:
            if self._event is not None and not self._event.is_set():
                raise ValueError("Már fut egy időzítő. Állítsd le a /timer stop paranccsal.")
            event = threading.Event()
            deadline = time.monotonic() + seconds
            self._event = event
            self._deadline = deadline
            self._label = label.strip() or "fókusz"
            thread = threading.Thread(
                target=self._wait_and_notify,
                args=(event, deadline, self._label),
                name="brain-focus-timer",
                daemon=True,
            )
            thread.start()

    def add_listener(self, listener: Callable[[str], None]) -> None:
        with self._lock:
            self._listeners.append(listener)

    def status(self) -> tuple[str, int] | None:
        with self._lock:
            if self._event is None or self._deadline is None or self._label is None:
                return None
            if self._event.is_set():
                return None
            remaining = max(0, math.ceil(self._deadline - time.monotonic()))
            return self._label, remaining

    def cancel(self) -> bool:
        with self._lock:
            if self._event is None or self._event.is_set():
                return False
            self._event.set()
            self._event = None
            self._deadline = None
            self._label = None
            return True

    def _wait_and_notify(
        self, event: threading.Event, deadline: float, label: str
    ) -> None:
        if event.wait(max(0, deadline - time.monotonic())):
            return
        with self._lock:
            if self._event is not event:
                return
            self._event = None
            self._deadline = None
            self._label = None
            listeners = [self._on_complete, *self._listeners]
        for listener in listeners:
            try:
                listener(label)
            except Exception:
                _LOGGER.exception("A fókuszidőzítő lejárati értesítése nem sikerült.")
