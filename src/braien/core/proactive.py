"""Proactive notices: Brain speaks up on its own, like JARVIS, but politely.

A ``ProactiveMonitor`` asks a few sensors every half minute whether something is
worth saying (battery running low, an hour at the desk, habits still open in the
evening). Quiet hours and "ne zavarj" hold back everything except urgent notices.
Every sensor only reads local state; nothing leaves the computer.
"""

import logging
import re
import sys
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Protocol

from braien.core.settings import SettingsStore, clock_time
from braien.tools.mac import Runner, run_command


_LOGGER = logging.getLogger(__name__)
IDLE_RESET_SECONDS = 5 * 60


@dataclass(frozen=True)
class Notice:
    key: str
    text: str
    urgent: bool = False  # urgent notices ignore quiet hours and "ne zavarj"


class Sensor(Protocol):
    def check(self, now: datetime) -> list[Notice]: ...


def in_quiet_hours(now: time, start: time, end: time) -> bool:
    """True inside [start, end), also when the window wraps past midnight."""
    if start == end:
        return False
    if start < end:
        return start <= now < end
    return now >= start or now < end


# --- Sensors -------------------------------------------------------------------

_BATTERY = re.compile(r"(\d{1,3})%;\s*([a-zA-Z ]+?);")


def read_battery(runner: Runner) -> tuple[int, bool] | None:
    """(percent, discharging) from ``pmset -g batt``; None on desktops or errors."""
    try:
        output = runner(["pmset", "-g", "batt"])
    except ValueError:
        return None
    match = _BATTERY.search(output)
    if not match:
        return None
    return int(match.group(1)), match.group(2).strip().casefold() == "discharging"


class BatterySensor:
    def __init__(
        self,
        settings: SettingsStore,
        runner: Runner = run_command,
        platform: str = sys.platform,
    ) -> None:
        self._settings = settings
        self._runner = runner
        self._platform = platform
        self._warned: set[int] = set()

    def check(self, now: datetime) -> list[Notice]:
        threshold = int(self._settings.get("battery_warn"))  # type: ignore[arg-type]
        if self._platform != "darwin" or threshold <= 0:
            return []
        reading = read_battery(self._runner)
        if reading is None:
            return []
        level, discharging = reading
        if not discharging:
            self._warned.clear()  # plugged in: warn again next time
            return []
        critical = min(10, threshold)
        for limit, urgent in ((critical, True), (threshold, False)):
            if level <= limit and limit not in self._warned:
                self._warned.update(value for value in (critical, threshold) if value >= limit)
                text = (
                    f"Az akkumulátor {level}%-on van. Ideje töltőre tenni."
                    if urgent
                    else f"Az akkumulátor {level}%-ra merült. Érdemes lenne töltőt keresni."
                )
                return [Notice(f"battery-{limit}", text, urgent=urgent)]
        return []


_IDLE = re.compile(r'"HIDIdleTime"\s*=\s*(\d+)')


def read_idle_seconds(runner: Runner) -> float | None:
    """Seconds since the last keyboard or mouse input, from ``ioreg``; None if unknown."""
    try:
        output = runner(["ioreg", "-c", "IOHIDSystem"])
    except ValueError:
        return None
    match = _IDLE.search(output)
    return int(match.group(1)) / 1_000_000_000 if match else None


class SittingSensor:
    """Reminds you to stand up after a stretch of continuous activity at the computer."""

    def __init__(
        self,
        settings: SettingsStore,
        idle_seconds: Callable[[], float | None] | None = None,
        platform: str = sys.platform,
    ) -> None:
        self._settings = settings
        self._idle_seconds = idle_seconds or (lambda: read_idle_seconds(run_command))
        self._platform = platform
        self._active_since: datetime | None = None

    def check(self, now: datetime) -> list[Notice]:
        minutes = int(self._settings.get("sit_minutes"))  # type: ignore[arg-type]
        if self._platform != "darwin" or minutes <= 0:
            return []
        idle = self._idle_seconds()
        if idle is None:
            return []
        if idle >= IDLE_RESET_SECONDS or self._active_since is None:
            self._active_since = now  # away from the keyboard: the stretch starts over
            return []
        if now - self._active_since >= timedelta(minutes=minutes):
            self._active_since = now
            hours, rest = divmod(minutes, 60)
            span = f"{hours} órája" if hours and not rest else f"{minutes} perce"
            return [Notice("sitting", f"{span.capitalize()} ülsz a gép előtt. Állj fel, nyújtózz egyet!")]
        return []


class HabitEveningSensor:
    """Once a day, in the evening, lists habits that are not ticked off yet."""

    def __init__(self, settings: SettingsStore, habits: Callable[[], Sequence[dict[str, object]]]) -> None:
        self._settings = settings
        self._habits = habits
        self._last_day: date | None = None

    def check(self, now: datetime) -> list[Notice]:
        at = str(self._settings.get("habit_evening"))
        if not at or self._last_day == now.date() or now.time() < clock_time(at):
            return []
        self._last_day = now.date()
        try:
            open_habits = [str(habit["name"]) for habit in self._habits() if not habit.get("done_today")]
        except (OSError, ValueError):
            return []
        if not open_habits:
            return []
        listed = ", ".join(open_habits)
        return [Notice("habits-evening", f"Még nincs kipipálva mára: {listed}. Van még időd!")]


# --- Monitor -------------------------------------------------------------------


class ProactiveMonitor:
    def __init__(
        self,
        sensors: Sequence[Sensor],
        notify: Callable[[Notice], None],
        settings: SettingsStore,
        interval_seconds: float = 30.0,
        clock: Callable[[], datetime] = lambda: datetime.now().astimezone(),
    ) -> None:
        self._sensors = list(sensors)
        self._notify = notify
        self._settings = settings
        self._interval = interval_seconds
        self._clock = clock
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def held_back(self, now: datetime) -> str | None:
        """Why ordinary notices are held back right now, or None."""
        settings = self._settings.read()
        if not settings["proactive"]:
            return "kikapcsolva"
        muted = settings["muted_until"]
        if isinstance(muted, str) and now < datetime.fromisoformat(muted):
            return f"ne zavarj {datetime.fromisoformat(muted):%H:%M}-ig"
        start, end = clock_time(str(settings["quiet_start"])), clock_time(str(settings["quiet_end"]))
        if in_quiet_hours(now.time(), start, end):
            return f"csendes idő ({settings['quiet_start']}–{settings['quiet_end']})"
        return None

    def tick(self, now: datetime | None = None) -> list[Notice]:
        """Ask every sensor once and deliver what may be said now."""
        now = now or self._clock()
        if not self._settings.get("proactive"):
            return []
        quiet = self.held_back(now) is not None
        delivered: list[Notice] = []
        for sensor in self._sensors:
            try:
                notices = sensor.check(now)
            except Exception:  # a broken sensor must never stop the others
                _LOGGER.exception("Egy proaktív érzékelő hibát dobott.")
                continue
            for notice in notices:
                if quiet and not notice.urgent:
                    continue
                delivered.append(notice)
                try:
                    self._notify(notice)
                except Exception:
                    _LOGGER.exception("A proaktív értesítés kiírása nem sikerült.")
        return delivered

    def mute(self, minutes: int, now: datetime | None = None) -> datetime:
        if not 1 <= minutes <= 24 * 60:
            raise ValueError("A némítás 1 perc és 24 óra között lehet.")
        until = (now or self._clock()) + timedelta(minutes=minutes)
        self._settings.set("muted_until", until.isoformat(timespec="minutes"))
        return until

    def unmute(self) -> None:
        self._settings.set("muted_until", None)

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="brain-proactive", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
        self._thread = None

    def _run(self) -> None:
        while not self._stop.wait(self._interval):
            self.tick()


# --- Tools ---------------------------------------------------------------------


class MuteNotificationsTool:
    name = "mute_notifications"
    description = (
        "Megadott időre elhallgattatja Brain magától érkező (proaktív) megjegyzéseit. "
        "Az emlékeztetők és az időzítők ettől még szólnak."
    )
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {"minutes": {"type": "integer", "minimum": 1, "maximum": 1440}},
        "additionalProperties": False,
    }

    def __init__(self, monitor: ProactiveMonitor) -> None:
        self._monitor = monitor

    def execute(self, arguments: Mapping[str, object]) -> str:
        minutes = arguments.get("minutes", 60)
        if isinstance(minutes, bool) or not isinstance(minutes, int):
            raise ValueError("A némítás ideje egész perc legyen.")
        until = self._monitor.mute(minutes)
        return f"Rendben, {until:%H:%M}-ig nem szólok magamtól. Az emlékeztetők ettől még jönnek."


class UnmuteNotificationsTool:
    name = "unmute_notifications"
    description = "Feloldja a némítást: Brain újra szólhat magától."
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {},
        "additionalProperties": False,
    }

    def __init__(self, monitor: ProactiveMonitor) -> None:
        self._monitor = monitor

    def execute(self, arguments: Mapping[str, object]) -> str:
        self._monitor.unmute()
        return "Újra szólok, ha valami fontosat látok."
