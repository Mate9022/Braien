"""Automatic work and break cycles built on the shared focus timer."""

from dataclasses import dataclass
import threading
from collections.abc import Callable

from braien.core.focus_timer import FocusTimer, MAX_TIMER_SECONDS, format_duration


MAX_POMODORO_CYCLES = 12


@dataclass(frozen=True)
class PomodoroStatus:
    phase: str
    cycle: int
    cycles: int
    remaining_seconds: int


class PomodoroSession:
    def __init__(
        self,
        timer: FocusTimer,
        on_update: Callable[[str], None] | None = None,
    ) -> None:
        self._timer = timer
        self._on_update = on_update or (lambda _message: None)
        self._lock = threading.Lock()
        self._work_seconds = 0
        self._break_seconds = 0
        self._cycles = 0
        self._cycle = 0
        self._phase: str | None = None
        timer.add_listener(self._handle_timer_completion)

    def start(
        self,
        work_seconds: int = 25 * 60,
        break_seconds: int = 5 * 60,
        cycles: int = 4,
    ) -> None:
        if not 1 <= work_seconds <= MAX_TIMER_SECONDS:
            raise ValueError("A fókuszszakasz 1 másodperc és 8 óra közötti lehet.")
        if not 1 <= break_seconds <= MAX_TIMER_SECONDS:
            raise ValueError("A pihenőszakasz 1 másodperc és 8 óra közötti lehet.")
        if not 1 <= cycles <= MAX_POMODORO_CYCLES:
            raise ValueError(f"A ciklusszám 1 és {MAX_POMODORO_CYCLES} közötti legyen.")

        with self._lock:
            if self._phase is not None or self._timer.status() is not None:
                raise ValueError("Már fut egy időzítő vagy Pomodoro-szakasz.")
            self._work_seconds = work_seconds
            self._break_seconds = break_seconds
            self._cycles = cycles
            self._cycle = 1
            self._phase = "fókusz"
            self._timer.start(work_seconds, self._timer_label("fókusz"))

    def status(self) -> PomodoroStatus | None:
        with self._lock:
            if self._phase is None:
                return None
            timer_status = self._timer.status()
            remaining = timer_status[1] if timer_status is not None else 0
            return PomodoroStatus(self._phase, self._cycle, self._cycles, remaining)

    def stop(self) -> bool:
        with self._lock:
            if self._phase is None:
                return False
            self._phase = None
            self._cycle = 0
            return self._timer.cancel()

    def _timer_label(self, phase: str) -> str:
        return f"Pomodoro {phase} {self._cycle}/{self._cycles}"

    def _handle_timer_completion(self, label: str) -> None:
        if not label.startswith("Pomodoro "):
            return

        next_duration: int | None = None
        next_label: str | None = None
        if label.startswith("Pomodoro fókusz"):
            with self._lock:
                if self._phase != "fókusz":
                    return
                if self._cycle >= self._cycles:
                    self._phase = None
                    message = "Véget ért a Pomodoro-menet, minden fókuszciklus kész."
                else:
                    self._phase = "szünet"
                    next_duration = self._break_seconds
                    next_label = self._timer_label("szünet")
                    message = (
                        f"Lejárt a fókuszszakasz. Indul a "
                        f"{format_duration(self._break_seconds)} szünet."
                    )
        elif label.startswith("Pomodoro szünet"):
            with self._lock:
                if self._phase != "szünet":
                    return
                self._cycle += 1
                self._phase = "fókusz"
                next_duration = self._work_seconds
                next_label = self._timer_label("fókusz")
                message = f"Vége a szünetnek. Kezdődik a {self._cycle}. fókuszszakasz."
        else:
            return

        if next_duration is not None and next_label is not None:
            try:
                self._timer.start(next_duration, next_label)
            except ValueError:
                with self._lock:
                    self._phase = None
                message = "Nem sikerült elindítani a következő Pomodoro-szakaszt."
        self._on_update(message)
