import tempfile
import unittest
from collections.abc import Sequence
from datetime import datetime, time, timedelta
from pathlib import Path

from braien.brain.simple import SimpleBrain
from braien.core.commands import CommandDispatcher
from braien.core.contracts import ToolCall
from braien.core.proactive import (
    BatterySensor,
    HabitEveningSensor,
    MuteNotificationsTool,
    Notice,
    ProactiveMonitor,
    SittingSensor,
    UnmuteNotificationsTool,
    in_quiet_hours,
    read_battery,
    read_idle_seconds,
)
from braien.core.settings import SettingsStore, parse_clock
from braien.core.tools import ToolRegistry

NOON = datetime(2026, 12, 2, 12, 0)


class FixedSensor:
    def __init__(self, *notices: Notice) -> None:
        self.notices = list(notices)

    def check(self, now: datetime) -> list[Notice]:
        return list(self.notices)


class BrokenSensor:
    def check(self, now: datetime) -> list[Notice]:
        raise RuntimeError("boom")


class PmsetRunner:
    def __init__(self) -> None:
        self.output = ""

    def __call__(self, arguments: Sequence[str]) -> str:
        return self.output


def pmset(level: int, state: str) -> str:
    return (
        "Now drawing from 'Battery Power'\n"
        f" -InternalBattery-0 (id=1234)\t{level}%; {state}; 2:10 remaining present: true"
    )


class ProactiveTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.settings = SettingsStore(Path(temporary.name) / "settings.json")
        self.heard: list[Notice] = []

    def monitor(self, *sensors: object) -> ProactiveMonitor:
        return ProactiveMonitor(sensors, self.heard.append, self.settings, clock=lambda: NOON)  # type: ignore[arg-type]

    def test_quiet_hours_wrap_past_midnight(self) -> None:
        start, end = time(22), time(7)
        self.assertTrue(in_quiet_hours(time(23, 30), start, end))
        self.assertTrue(in_quiet_hours(time(6, 59), start, end))
        self.assertFalse(in_quiet_hours(time(7, 0), start, end))
        self.assertFalse(in_quiet_hours(time(12), time(0), time(0)))
        self.assertTrue(in_quiet_hours(time(13), time(12), time(14)))

    def test_settings_validate_and_persist(self) -> None:
        self.assertEqual(parse_clock("7"), "07:00")
        self.assertEqual(self.settings.set("quiet_start", "21:30"), "21:30")
        self.assertEqual(SettingsStore(self.settings.path).get("quiet_start"), "21:30")
        for key, value in (("sit_minutes", -1), ("battery_warn", 95), ("quiet_end", "25:00"), ("nope", 1)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.settings.set(key, value)

    def test_quiet_hours_and_mute_hold_back_all_but_urgent(self) -> None:
        ordinary, urgent = Notice("a", "nyújtózz"), Notice("b", "akku 5%", urgent=True)
        monitor = self.monitor(FixedSensor(ordinary, urgent))

        self.assertEqual(monitor.tick(NOON), [ordinary, urgent])
        self.assertEqual(monitor.tick(NOON.replace(hour=23)), [urgent])

        monitor.mute(30, now=NOON)
        self.assertEqual(monitor.tick(NOON + timedelta(minutes=10)), [urgent])
        self.assertEqual(monitor.tick(NOON + timedelta(minutes=31)), [ordinary, urgent])

        self.settings.set("proactive", False)
        self.assertEqual(monitor.tick(NOON), [])

    def test_a_broken_sensor_does_not_stop_the_others(self) -> None:
        with self.assertLogs("braien.core.proactive", level="ERROR"):
            delivered = self.monitor(BrokenSensor(), FixedSensor(Notice("ok", "rendben"))).tick(NOON)
        self.assertEqual([notice.key for notice in delivered], ["ok"])

    def test_battery_parsing(self) -> None:
        runner = PmsetRunner()
        runner.output = pmset(42, "discharging")
        self.assertEqual(read_battery(runner), (42, True))
        runner.output = pmset(100, "charged")
        self.assertEqual(read_battery(runner), (100, False))
        runner.output = "Now drawing from 'AC Power'"
        self.assertIsNone(read_battery(runner))

    def test_battery_warns_once_per_level_and_resets_on_charge(self) -> None:
        runner = PmsetRunner()
        sensor = BatterySensor(self.settings, runner, platform="darwin")

        runner.output = pmset(50, "discharging")
        self.assertEqual(sensor.check(NOON), [])
        runner.output = pmset(19, "discharging")
        first = sensor.check(NOON)
        self.assertEqual([(n.key, n.urgent) for n in first], [("battery-20", False)])
        self.assertEqual(sensor.check(NOON), [])
        runner.output = pmset(9, "discharging")
        self.assertEqual([(n.key, n.urgent) for n in sensor.check(NOON)], [("battery-10", True)])
        self.assertEqual(sensor.check(NOON), [])
        runner.output = pmset(30, "charging")
        self.assertEqual(sensor.check(NOON), [])
        runner.output = pmset(18, "discharging")
        self.assertEqual(len(sensor.check(NOON)), 1)

    def test_battery_is_silent_elsewhere(self) -> None:
        runner = PmsetRunner()
        runner.output = pmset(5, "discharging")
        self.assertEqual(BatterySensor(self.settings, runner, platform="linux").check(NOON), [])

    def test_idle_parsing(self) -> None:
        runner = PmsetRunner()
        runner.output = '    | |   "HIDIdleTime" = 2500000000\n'
        self.assertEqual(read_idle_seconds(runner), 2.5)

    def test_sitting_reminder_after_an_hour_and_reset_after_a_break(self) -> None:
        idle = {"seconds": 1.0}
        sensor = SittingSensor(self.settings, lambda: idle["seconds"], platform="darwin")

        self.assertEqual(sensor.check(NOON), [])
        self.assertEqual(sensor.check(NOON + timedelta(minutes=59)), [])
        notices = sensor.check(NOON + timedelta(minutes=60))
        self.assertEqual(notices[0].text, "1 órája ülsz a gép előtt. Állj fel, nyújtózz egyet!")

        idle["seconds"] = 600  # away for ten minutes
        self.assertEqual(sensor.check(NOON + timedelta(minutes=100)), [])
        idle["seconds"] = 1
        self.assertEqual(sensor.check(NOON + timedelta(minutes=150)), [])
        self.assertEqual(len(sensor.check(NOON + timedelta(minutes=160))), 1)

        self.settings.set("sit_minutes", 0)
        self.assertEqual(sensor.check(NOON + timedelta(minutes=400)), [])

    def test_habit_evening_nudge_once_a_day(self) -> None:
        habits = [{"name": "napi séta", "done_today": False}, {"name": "olvasás", "done_today": True}]
        sensor = HabitEveningSensor(self.settings, lambda: habits)
        evening = NOON.replace(hour=20, minute=5)

        self.assertEqual(sensor.check(NOON), [])
        self.assertEqual(sensor.check(evening)[0].text, "Még nincs kipipálva mára: napi séta. Van még időd!")
        self.assertEqual(sensor.check(evening + timedelta(hours=1)), [])
        self.assertEqual(len(sensor.check(evening + timedelta(days=1))), 1)

        habits[0]["done_today"] = True
        self.assertEqual(sensor.check(evening + timedelta(days=2)), [])

    def test_mute_tools_and_commands(self) -> None:
        monitor = self.monitor()
        tools = ToolRegistry([MuteNotificationsTool(monitor), UnmuteNotificationsTool(monitor)])
        commands = CommandDispatcher(
            tools, lambda: None, "m", lambda: False, settings=self.settings, proactive=monitor
        )

        self.assertIn("nem szólok magamtól", commands.dispatch("/mute 2h"))
        self.assertIsNotNone(self.settings.get("muted_until"))
        self.assertIn("Újra szólok", commands.dispatch("/unmute"))
        self.assertIsNone(self.settings.get("muted_until"))

        self.assertIn("23:00–06:30", commands.dispatch("/quiet 23-6:30"))
        self.assertIn("Kikapcsoltam", commands.dispatch("/quiet off"))
        status = commands.dispatch("/proactive sit 45")
        self.assertIn("Felállás-emlékeztető: 45 perc után", status)
        self.assertIn("kikapcsolva", commands.dispatch("/proactive off"))

    def test_natural_mute_requests(self) -> None:
        brain = SimpleBrain()
        self.assertEqual(brain.respond("Ne zavarj!"), ToolCall("mute_notifications", {"minutes": 60}))
        self.assertEqual(
            brain.respond("Ne zavarj két óráig"), ToolCall("mute_notifications", {"minutes": 120})
        )
        self.assertEqual(
            brain.respond("ne zavarj most fél órát"), ToolCall("mute_notifications", {"minutes": 30})
        )
        self.assertEqual(brain.respond("Most már zavarhatsz."), ToolCall("unmute_notifications"))


if __name__ == "__main__":
    unittest.main()
