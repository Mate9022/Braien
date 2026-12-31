"""Deterministic, local slash commands for the interactive CLI."""

import re
from collections.abc import Callable
from datetime import datetime

from braien.core.focus_timer import FocusTimer, format_duration, parse_duration
from braien.core.pomodoro import PomodoroSession
from braien.core.proactive import ProactiveMonitor
from braien.core.protocols import ProtocolRunner
from braien.core.settings import SettingsStore, parse_clock
from braien.core.tools import ToolRegistry
from braien.core.when import find_schedule
from braien.tools.calendar_feed import CalendarService, mask_source
from braien.tools.chance import parse_dice, split_options
from braien.tools.home import HomeAssistant
from braien.tools.reminders import ReminderService, parse_reminder_delay
from braien.tools.vision import Vision, split_image_argument
from braien.tools.weather import WeatherService


HELP_TEXT = (
    "Parancsok: /time, /worldtime IDŐZÓNA [...], /date, /calc KIFEJEZÉS, "
    "/convert ÉRTÉK FORRÁS CÉL, "
    "/today, /remember SZÖVEG, /notes, "
    "/todo [add SZÖVEG|done AZONOSÍTÓ|delete AZONOSÍTÓ|all], /timer 25m, "
    "/habit [add NÉV|done AZONOSÍTÓ [tegnap]|stats|delete AZONOSÍTÓ], "
    "/timer status, /timer stop, /pomodoro [start|status|stop], "
    "/find KIFEJEZÉS, /delete AZONOSÍTÓ, /countdown ÜNNEP|DÁTUM, "
    "/roll [2d6], /coin, /choose A, B vagy C, "
    "/remind 20m|holnap 9:00|minden nap 8:00 SZÖVEG, /snooze [10m], /reminders [cancel AZONOSÍTÓ], "
    "/look [KÉPFÁJL] [KÉRDÉS], /home [set CÍM|list|on|off|scene], /briefing, /calendar [ma|holnap|set LINK|off], /weather [set HELY|off], /proactive [on|off], /quiet 22-7|off, /mute [1h], /unmute, "
    "/protocol [list|edit|NÉV], /open APP, /volume 0-100, /music play|pause|next, /shortcut NÉV, "
    "/profile [name|style|language|persona|forget], /export, /doctor, /status, /clear, exit. "
    "A teendő-, szokás- és időzítő-kéréseket természetes nyelven is értem."
)


class CommandDispatcher:
    """Runs built-in commands without requiring an Ollama tool call."""

    def __init__(
        self,
        tools: ToolRegistry,
        clear_history: Callable[[], None],
        model: str,
        voice_enabled: Callable[[], bool],
        timer: FocusTimer | None = None,
        pomodoro: PomodoroSession | None = None,
        diagnostics: Callable[[], str] | None = None,
        reminders: ReminderService | None = None,
        protocols: ProtocolRunner | None = None,
        settings: SettingsStore | None = None,
        proactive: ProactiveMonitor | None = None,
        weather: WeatherService | None = None,
        calendar: CalendarService | None = None,
        home: HomeAssistant | None = None,
        vision: Vision | None = None,
    ) -> None:
        self._tools = tools
        self._clear_history = clear_history
        self._model = model
        self._voice_enabled = voice_enabled
        self._timer = timer or FocusTimer()
        self._pomodoro = pomodoro
        self._diagnostics = diagnostics
        self._reminders = reminders
        self.protocols = protocols
        self._settings = settings
        self._proactive = proactive
        self._weather = weather
        self._calendar = calendar
        self._home = home
        self._vision = vision

    def dispatch(self, message: str) -> str | None:
        """Return a response for a known slash command, else ``None``."""
        parts = message.strip().split(maxsplit=1)
        if not parts:
            return None
        command = parts[0]
        command = command.casefold()
        argument = parts[1].strip() if len(parts) > 1 else ""

        if command in {"/help", "/?"}:
            return HELP_TEXT
        if command == "/time":
            return self._tools.execute("local_time", {})
        if command in {"/worldtime", "/tz"}:
            zones = argument.split()
            if not zones:
                return "Használat: /worldtime Europe/Budapest America/New_York"
            if len(zones) > 8:
                return "Egyszerre legfeljebb 8 időzónát kérdezz le."
            return "\n".join(
                self._tools.execute("world_time", {"timezone": zone})
                for zone in zones
            )
        if command == "/date":
            return self._tools.execute("current_date", {})
        if command == "/calc":
            if not argument:
                return "Használat: /calc KIFEJEZÉS (például: /calc (23 + 19) * 2)"
            return self._tools.execute("calculator", {"expression": argument})
        if command == "/convert":
            values = argument.split()
            if len(values) != 3:
                return "Használat: /convert ÉRTÉK FORRÁSEGYSÉG CÉLEGYSÉG (például: /convert 5 km mi)"
            return self._tools.execute(
                "convert_units",
                {"value": values[0], "from_unit": values[1], "to_unit": values[2]},
            )
        if command == "/today":
            return self._today_brief()
        if command == "/remember":
            if not argument:
                return "Használat: /remember JEGYZET SZÖVEGE"
            return self._tools.execute("save_note", {"note": argument})
        if command == "/notes":
            return self._tools.execute("list_notes", {})
        if command == "/find":
            if not argument:
                return "Használat: /find KIFEJEZÉS"
            return self._tools.execute("search_notes", {"query": argument})
        if command == "/delete":
            if not argument:
                return "Használat: /delete AZONOSÍTÓ"
            return self._tools.execute("delete_note", {"note_id": argument})
        if command == "/todo":
            return self._todo_command(argument)
        if command == "/habit":
            return self._habit_command(argument)
        if command == "/timer":
            return self._timer_command(argument)
        if command == "/pomodoro":
            return self._pomodoro_command(argument)
        if command == "/doctor":
            return self._diagnostics() if self._diagnostics is not None else "Diagnosztika nem érhető el."
        if command == "/profile":
            return self._profile_command(argument)
        if command == "/remind":
            return self._add_reminder(argument)
        if command in {"/roll", "/dobj", "/kocka"}:
            try:
                count, sides = parse_dice(argument)
            except ValueError as error:
                return f"Nem dobtam: {error}"
            return self._tools.execute("roll_dice", {"count": count, "sides": sides})
        if command in {"/coin", "/érme", "/fejvagyírás"}:
            return self._tools.execute("flip_coin", {})
        if command in {"/choose", "/válassz", "/valassz"}:
            options = split_options(argument)
            if len(options) < 2:
                return "Használat: /choose pizza, sushi vagy gyros"
            return self._tools.execute("choose_option", {"options": options})
        if command in {"/briefing", "/beszámoló", "/napom"}:
            if self._tools.get("briefing") is None:
                return "A napi beszámoló nem érhető el."
            return self._tools.execute("briefing", {})
        if command in {"/look", "/nézd", "/nezd"}:
            if self._vision is None:
                return "A képfelismerés nem érhető el."
            image, question = split_image_argument(argument)
            question = question or "Mi látható a képen? Foglald össze röviden."
            if image is not None:
                try:
                    return self._vision.look_at_file(question, image)
                except ValueError as error:
                    return str(error)
            return self._tools.execute("look_at_screen", {"question": question})
        if command in {"/home", "/otthon"}:
            return self._home_command(argument)
        if command in {"/calendar", "/naptár", "/naptar"}:
            return self._calendar_command(argument)
        if command in {"/weather", "/időjárás", "/idojaras"}:
            return self._weather_command(argument)
        if command in {"/proactive", "/proaktív"}:
            return self._proactive_command(argument)
        if command in {"/quiet", "/csend"}:
            return self._quiet_command(argument)
        if command in {"/mute", "/némít"}:
            try:
                minutes = parse_reminder_delay(argument) // 60 if argument.strip() else 60
            except ValueError as error:
                return f"Nem némítottam: {error}"
            return self._tools.execute("mute_notifications", {"minutes": max(1, minutes)})
        if command in {"/unmute"}:
            return self._tools.execute("unmute_notifications", {})
        if command in {"/protocol", "/protokoll", "/protocols"}:
            return self._protocol_command(argument)
        if command in {"/open", "/nyisd"}:
            if not argument:
                return "Használat: /open Safari"
            return self._tools.execute("open_app", {"app": argument})
        if command in {"/volume", "/hangerő", "/hangero"}:
            value = argument.strip().rstrip("%")
            if not value.isdecimal():
                return "Használat: /volume 0-100"
            return self._tools.execute("set_volume", {"level": int(value)})
        if command in {"/music", "/zene"}:
            return self._music_command(argument)
        if command in {"/shortcut", "/parancs"}:
            if not argument:
                return "Használat: /shortcut PARANCS NEVE"
            return self._tools.execute("run_shortcut", {"name": argument})
        if command in {"/export", "/mentés"}:
            if self._tools.get("export_data") is None:
                return "Az exportálás nem érhető el."
            return self._tools.execute("export_data", {})
        if command in {"/countdown", "/meddig"}:
            if not argument:
                return "Használat: /countdown karácsony vagy /countdown 2027-06-15"
            return self._tools.execute("countdown", {"target": argument})
        if command in {"/snooze", "/szundi"}:
            return self._snooze(argument)
        if command == "/reminders":
            return self._reminders_command(argument)
        if command == "/clear":
            self._clear_history()
            return "Töröltem a beszélgetés előzményeit."
        if command == "/status":
            voice = "bekapcsolva" if self._voice_enabled() else "kikapcsolva"
            return f"Modell: {self._model}. Magyar beszéd: {voice}. A jegyzetek helyben tárolódnak."
        return None

    def _todo_command(self, argument: str) -> str:
        parts = argument.split(maxsplit=1)
        action = parts[0].casefold() if parts else "list"
        value = parts[1].strip() if len(parts) > 1 else ""
        if action in {"list", "lista"}:
            return self._tools.execute("list_todos", {})
        if action in {"all", "mind"}:
            return self._tools.execute("list_todos", {"include_completed": True})
        if action in {"add", "hozzáad", "felvesz"}:
            if not value:
                return "Használat: /todo add TEENDŐ"
            return self._tools.execute("add_todo", {"text": value})
        if action in {"done", "kész"}:
            if not value:
                return "Használat: /todo done AZONOSÍTÓ"
            return self._tools.execute("complete_todo", {"todo_id": value})
        if action in {"delete", "töröl"}:
            if not value:
                return "Használat: /todo delete AZONOSÍTÓ"
            return self._tools.execute("delete_todo", {"todo_id": value})
        return "Használat: /todo [add TEENDŐ|list|done AZONOSÍTÓ|delete AZONOSÍTÓ|all]"

    def _timer_command(self, argument: str) -> str:
        value = argument.strip()
        action = value.casefold()
        if action in {"stop", "cancel", "leállít", "állj"}:
            return (
                "Leállítottam az időzítőt."
                if self._timer.cancel()
                else "Most nem fut időzítő."
            )
        if action in {"status", "állapot"}:
            status = self._timer.status()
            if status is None:
                return "Most nem fut időzítő."
            label, remaining = status
            return f"Még {format_duration(remaining)} van hátra: {label}."
        if not value:
            return "Használat: /timer 25m (vagy /timer status, /timer stop)"
        if self._pomodoro is not None and self._pomodoro.status() is not None:
            return "Pomodoro fut. Állítsd le a /pomodoro stop paranccsal, mielőtt másik időzítőt indítasz."
        try:
            seconds = parse_duration(value)
            self._timer.start(seconds, "fókusz")
        except ValueError as error:
            return f"Nem indítottam el az időzítőt: {error}"
        return (
            f"Elindítottam a(z) {format_duration(seconds)} fókuszidőzítőt. "
            "Leállítás: /timer stop."
        )

    def _habit_command(self, argument: str) -> str:
        parts = argument.split(maxsplit=1)
        action = parts[0].casefold() if parts else "list"
        value = parts[1].strip() if len(parts) > 1 else ""
        if action in {"list", "lista", ""}:
            return self._tools.execute("list_habits", {})
        if action in {"add", "hozzáad", "felvesz"}:
            if not value:
                return "Használat: /habit add NAPI SÉTA"
            return self._tools.execute("add_habit", {"name": value})
        if action in {"done", "kész", "megvolt"}:
            if not value:
                return "Használat: /habit done AZONOSÍTÓ [tegnap]"
            habit_id, _, when = value.partition(" ")
            yesterday = when.strip().casefold() in {"tegnap", "yesterday"}
            if when.strip() and not yesterday:
                return "Használat: /habit done AZONOSÍTÓ [tegnap]"
            arguments: dict[str, object] = {"habit_id": habit_id}
            if yesterday:
                arguments["yesterday"] = True
            return self._tools.execute("complete_habit", arguments)
        if action in {"stats", "stat", "statisztika", "hét", "week"}:
            return self._tools.execute("habit_stats", {})
        if action in {"delete", "töröl"}:
            if not value:
                return "Használat: /habit delete AZONOSÍTÓ"
            return self._tools.execute("delete_habit", {"habit_id": value})
        return "Használat: /habit [add NÉV|list|done AZONOSÍTÓ [tegnap]|stats|delete AZONOSÍTÓ]"

    def _pomodoro_command(self, argument: str) -> str:
        if self._pomodoro is None:
            return "A Pomodoro-mód nem érhető el."
        parts = argument.split()
        action = parts[0].casefold() if parts else "start"
        if action in {"status", "állapot"}:
            status = self._pomodoro.status()
            if status is None:
                return "Most nem fut Pomodoro-menet."
            return (
                f"Pomodoro: {status.phase} {status.cycle}/{status.cycles}, "
                f"még {format_duration(status.remaining_seconds)}."
            )
        if action in {"stop", "cancel", "leállít"}:
            return (
                "Leállítottam a Pomodoro-menetet."
                if self._pomodoro.stop()
                else "Most nem fut Pomodoro-menet."
            )
        if action == "start":
            parts = parts[1:]
        if len(parts) > 3:
            return "Használat: /pomodoro start [MUNKA] [SZÜNET] [CIKLUS]"

        try:
            work_seconds = parse_duration(parts[0]) if len(parts) >= 1 else 25 * 60
            break_seconds = parse_duration(parts[1]) if len(parts) >= 2 else 5 * 60
            cycles_raw = parts[2].casefold().removeprefix("x") if len(parts) >= 3 else "4"
            cycles = int(cycles_raw)
            self._pomodoro.start(work_seconds, break_seconds, cycles)
        except (ValueError, TypeError) as error:
            detail = str(error) or "A ciklusszám egész szám legyen."
            return f"Nem indítottam el a Pomodoro-menetet: {detail}"
        return (
            f"Elindítottam a Pomodoro-menetet: {format_duration(work_seconds)} munka, "
            f"{format_duration(break_seconds)} szünet, {cycles} ciklus."
        )

    def _today_brief(self) -> str:
        lines = [
            "Mai áttekintés",
            self._tools.execute("current_date", {}),
            f"Helyi idő: {self._tools.execute('local_time', {})}",
            self._tools.execute("list_todos", {}),
        ]
        if self._tools.get("list_habits") is not None:
            habits = self._tools.execute("list_habits", {})
            if not habits.startswith("Még nincs követett szokás"):
                lines.append(habits)
        status = self._timer.status()
        if status is not None:
            label, remaining = status
            lines.append(f"Időzítő: {label}, még {format_duration(remaining)}.")
        if self._reminders is not None:
            pending = self._tools.execute("list_reminders", {})
            if pending != "Nincs függőben lévő emlékeztető.":
                lines.append(pending)
        return "\n".join(lines)

    def _add_reminder(self, argument: str) -> str:
        if self._reminders is None:
            return "Az emlékeztető-szolgáltatás nem érhető el."
        usage = "Használat: /remind 20m IGYÁL VIZET vagy /remind holnap 9:00 HÍVD FEL ANYÁT"
        parts = argument.split(maxsplit=1)
        if len(parts) < 2:
            return usage
        try:
            seconds = parse_reminder_delay(parts[0])
        except ValueError as relative_error:
            try:
                found = find_schedule(argument)
            except ValueError as error:
                return f"Nem állítottam be az emlékeztetőt: {error}"
            # The time must open the command: "/remind holnap 9:00 szöveg".
            if found is None or argument[: found.start].strip():
                return f"Nem állítottam be az emlékeztetőt: {relative_error}"
            text = argument[found.end :].strip(" ,-")
            if not text:
                return usage
            arguments: dict[str, object] = {"when": argument[: found.end].strip(), "text": text}
            if found.repeat is not None:
                arguments["repeat"] = found.repeat
            return self._tools.execute("add_reminder", arguments)
        return self._tools.execute(
            "add_reminder",
            {"delay_seconds": seconds, "text": parts[1]},
        )

    def _home_command(self, argument: str) -> str:
        if self._home is None:
            return "Az okosotthon nem érhető el."
        parts = argument.split(maxsplit=1)
        action = parts[0].casefold() if parts else ""
        value = parts[1].strip() if len(parts) > 1 else ""
        if action in {"set", "cím"}:
            if not value:
                return "Használat: /home set http://homeassistant.local:8123"
            try:
                return self._home.set_url(value)
            except ValueError as error:
                return f"Nem állítottam be: {error}"
        if action in {"on", "be", "fel", "off", "ki", "le", "toggle", "open", "close", "scene"}:
            if not value:
                return f"Használat: /home {action} ESZKÖZ NEVE"
            mapped = {"be": "on", "fel": "on", "ki": "off", "le": "off", "scene": "on"}.get(action, action)
            target = f"{value} jelenet" if action == "scene" else value
            return self._tools.execute("home_control", {"target": target, "action": mapped})
        if action in {"status", "állapot"}:
            return self._tools.execute("home_status", {"target": value} if value else {})
        if action in {"list", "lista"}:
            try:
                entities = [e for e in self._home.entities() if e.domain in {"light", "switch", "fan", "cover", "scene", "media_player", "climate"}]
            except ValueError as error:
                return str(error)
            if not entities:
                return "Nem találtam kapcsolható eszközt."
            return "Eszközök:\n" + "\n".join(f"• {e.name} ({e.domain}): {e.state}" for e in entities[:40])
        if not action:
            return self._tools.execute("home_status", {})
        return "Használat: /home [set CÍM|list|status [ESZKÖZ]|on ESZKÖZ|off ESZKÖZ|scene NÉV]"

    def _calendar_command(self, argument: str) -> str:
        if self._calendar is None:
            return "A naptár nem érhető el."
        parts = argument.split(maxsplit=1)
        action = parts[0].casefold() if parts else ""
        if action in {"set", "beállít", "forrás"}:
            if len(parts) < 2:
                return "Használat: /calendar set <iCal link vagy .ics fájl>"
            try:
                return self._calendar.set_source(parts[1])
            except ValueError as error:
                return f"Nem állítottam be: {error}"
        if action in {"off", "ki", "forget", "töröl"}:
            self._calendar.clear()
            return "Leválasztottam a naptárat."
        if action in {"source", "forrás?", "info"}:
            source = self._calendar.source()
            return f"Naptár: {mask_source(source)}" if source else "Nincs beállított naptár."
        if action in {"", "ma", "today"}:
            return self._tools.execute("calendar_events", {"day": "today"})
        if action in {"holnap", "tomorrow"}:
            return self._tools.execute("calendar_events", {"day": "tomorrow"})
        return "Használat: /calendar [ma|holnap|set LINK|off|info]"

    def _weather_command(self, argument: str) -> str:
        if self._weather is None:
            return "Az időjárás nem érhető el."
        parts = argument.split(maxsplit=1)
        action = parts[0].casefold() if parts else ""
        if action in {"set", "hely", "helyszín", "location"}:
            if len(parts) < 2:
                return "Használat: /weather set Budapest"
            try:
                return self._weather.set_location(parts[1])
            except ValueError as error:
                return f"Nem állítottam be: {error}"
        if action in {"off", "ki", "forget", "töröl"}:
            if self._settings is not None:
                self._settings.set("weather_location", None)
            return "Töröltem a helyszínt; nem kérdezek le időjárást."
        if action in {"holnap", "tomorrow"}:
            return self._tools.execute("weather", {"day": "tomorrow"})
        if action:
            return "Használat: /weather [holnap], /weather set Budapest vagy /weather off"
        return self._tools.execute("weather", {})

    def _proactive_command(self, argument: str) -> str:
        if self._settings is None or self._proactive is None:
            return "A proaktív értesítések nem érhetők el."
        action = argument.strip().casefold()
        if action in {"on", "be", "bekapcsol"}:
            self._settings.set("proactive", True)
        elif action in {"off", "ki", "kikapcsol"}:
            self._settings.set("proactive", False)
        elif action.startswith(("sit ", "ülés ")):
            value = action.split(maxsplit=1)[1].removesuffix("m")
            if not value.isdecimal():
                return "Használat: /proactive sit 60 (perc, 0 = ki)"
            try:
                self._settings.set("sit_minutes", int(value))
            except ValueError as error:
                return f"Nem állítottam be: {error}"
        elif action.startswith(("battery ", "akku ")):
            value = action.split(maxsplit=1)[1].rstrip("%")
            if not value.isdecimal():
                return "Használat: /proactive battery 20 (százalék, 0 = ki)"
            try:
                self._settings.set("battery_warn", int(value))
            except ValueError as error:
                return f"Nem állítottam be: {error}"
        elif action.startswith(("habits ", "szokás ")):
            value = action.split(maxsplit=1)[1]
            try:
                self._settings.set("habit_evening", "" if value in {"off", "ki"} else value)
            except ValueError as error:
                return f"Nem állítottam be: {error}"
        elif action not in {"", "status", "állapot"}:
            return "Használat: /proactive [on|off|sit PERC|battery SZÁZALÉK|habits ÓRA:PERC|off]"
        settings = self._settings.read()
        held = self._proactive.held_back(datetime.now().astimezone())
        state = "bekapcsolva" if settings["proactive"] else "kikapcsolva"
        habit = settings["habit_evening"] or "ki"
        lines = [
            f"Proaktív megjegyzések: {state}" + (f" (most hallgatok: {held})" if held and settings["proactive"] else ""),
            f"Csendes idő: {settings['quiet_start']}–{settings['quiet_end']}",
            f"Felállás-emlékeztető: {settings['sit_minutes'] or 'ki'}" + (" perc után" if settings["sit_minutes"] else ""),
            f"Akkumulátor-figyelmeztetés: {settings['battery_warn'] or 'ki'}" + ("%" if settings["battery_warn"] else ""),
            f"Esti szokás-emlékeztető: {habit}",
        ]
        return "\n".join(lines)

    def _quiet_command(self, argument: str) -> str:
        if self._settings is None:
            return "A csendes idő nem érhető el."
        value = argument.strip().casefold()
        if value in {"off", "ki"}:
            self._settings.set("quiet_start", "00:00")
            self._settings.set("quiet_end", "00:00")
            return "Kikapcsoltam a csendes időt."
        parts = [part for part in re.split(r"\s*[-–]\s*|\s+", value) if part]
        if len(parts) != 2:
            settings = self._settings.read()
            return f"Csendes idő: {settings['quiet_start']}–{settings['quiet_end']}. Módosítás: /quiet 22-7 vagy /quiet off"
        try:
            start, end = parse_clock(parts[0]), parse_clock(parts[1])
        except ValueError as error:
            return f"Nem állítottam be: {error}"
        self._settings.set("quiet_start", start)
        self._settings.set("quiet_end", end)
        return f"Csendes idő: {start}–{end}. Ilyenkor csak a sürgős dolgokkal zavarlak."

    def _protocol_command(self, argument: str) -> str:
        if self.protocols is None:
            return "A protokollok nem érhetők el."
        parts = argument.split(maxsplit=1)
        action = parts[0].casefold() if parts else "list"
        value = parts[1].strip() if len(parts) > 1 else ""
        if action in {"list", "lista"}:
            return self.protocols.describe()
        if action in {"edit", "szerkeszt"}:
            path = self.protocols.edit_path()
            return f"A protokollokat itt szerkesztheted: {path}\nMentés után azonnal érvényesek."
        if action in {"run", "indít", "futtat"}:
            if not value:
                return "Használat: /protocol run NÉV"
            return self._tools.execute("run_protocol", {"name": value})
        return self._tools.execute("run_protocol", {"name": argument})

    def _music_command(self, argument: str) -> str:
        words = argument.casefold().split()
        actions = {"play": "play", "lejátszás": "play", "pause": "pause", "szünet": "pause",
                   "stop": "pause", "toggle": "toggle", "next": "next", "következő": "next",
                   "previous": "previous", "prev": "previous", "előző": "previous"}
        action = next((actions[word] for word in words if word in actions), None)
        if action is None:
            return "Használat: /music play|pause|next|previous [spotify]"
        player = "Spotify" if "spotify" in words else "Music"
        return self._tools.execute("media_control", {"action": action, "player": player})

    def _snooze(self, argument: str) -> str:
        if self._reminders is None:
            return "Az emlékeztető-szolgáltatás nem érhető el."
        try:
            seconds = parse_reminder_delay(argument) if argument.strip() else 600
        except ValueError as error:
            return f"Nem szundiztattam: {error}"
        return self._tools.execute("snooze_reminder", {"delay_seconds": seconds})

    def _reminders_command(self, argument: str) -> str:
        if self._reminders is None:
            return "Az emlékeztető-szolgáltatás nem érhető el."
        parts = argument.split(maxsplit=1)
        action = parts[0].casefold() if parts else "list"
        value = parts[1].strip() if len(parts) > 1 else ""
        if action in {"list", "lista", ""}:
            return self._tools.execute("list_reminders", {})
        if action in {"cancel", "delete", "töröl"}:
            if not value:
                return "Használat: /reminders cancel AZONOSÍTÓ"
            return self._tools.execute("cancel_reminder", {"reminder_id": value})
        return "Használat: /reminders [cancel AZONOSÍTÓ]"

    def _profile_command(self, argument: str) -> str:
        parts = argument.split(maxsplit=1)
        action = parts[0].casefold() if parts else "show"
        value = parts[1].strip() if len(parts) > 1 else ""
        if action in {"show", "list", "lista", ""}:
            return self._tools.execute("get_profile", {})
        keys = {
            "name": "name", "név": "name", "megszólítás": "name",
            "style": "response_style", "stílus": "response_style",
            "language": "language", "nyelv": "language",
            "persona": "persona", "személyiség": "persona",
        }
        if action in keys:
            if not value:
                return (
                    "Használat: /profile name Mate, /profile style concise, "
                    "/profile language hu vagy /profile persona jarvis"
                )
            key = keys[action]
            return self._tools.execute("set_preference", {"key": key, "value": value})
        if action in {"forget", "töröl", "elfelejt"}:
            if not value:
                return "Használat: /profile forget name|style|language|persona|all"
            return self._tools.execute("forget_preference", {"key": value})
        return "Használat: /profile [name|style|language|persona|forget]"
