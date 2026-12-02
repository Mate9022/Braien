"""Command-line entry point."""

import argparse
import os
import sys
from datetime import datetime

from braien.brain.ollama import OllamaBrain
from braien.brain.simple import SimpleBrain
from braien.core.application import Assistant
from braien.core.briefing import Briefing, BriefingTool
from braien.core.commands import CommandDispatcher
from braien.core.focus_timer import FocusTimer
from braien.core.contracts import VoiceEmotion
from braien.core.greeting import startup_greeting
from braien.core.memory import NoteMemory, ollama_embedder
from braien.core.pomodoro import PomodoroSession
from braien.core.proactive import (
    BatterySensor,
    HabitEveningSensor,
    MuteNotificationsTool,
    Notice,
    ProactiveMonitor,
    SittingSensor,
    UnmuteNotificationsTool,
)
from braien.core.settings import SettingsStore
from braien.core.protocols import ProtocolRunner, ProtocolStore, RunProtocolTool
from braien.core.tools import ToolRegistry
from braien.speech.piper import PiperSpeechOutput
from braien.speech.streaming import SentenceSplitter, SpeechQueue
from braien.tools.calculator import CalculatorTool
from braien.tools.calendar_feed import CalendarService, CalendarTool, MeetingSensor
from braien.tools.chance import ChooseOptionTool, FlipCoinTool, RandomNumberTool, RollDiceTool
from braien.tools.conversions import ConvertUnitsTool
from braien.tools.countdown import CountdownTool
from braien.tools.current_date import CurrentDateTool
from braien.tools.export import ExportDataTool
from braien.tools.habits import (
    AddHabitTool,
    CompleteHabitTool,
    DeleteHabitTool,
    HabitStatsTool,
    HabitStore,
    ListHabitsTool,
)
from braien.tools.local_time import LocalTimeTool
from braien.tools.mac import (
    MacController,
    MediaControlTool,
    OpenAppTool,
    RunShortcutTool,
    SetVolumeTool,
)
from braien.tools.notes import (
    DeleteNoteTool,
    ListNotesTool,
    NoteStore,
    SaveNoteTool,
    SearchNotesTool,
)
from braien.tools.profile import (
    ForgetPreferenceTool,
    GetProfileTool,
    ProfileStore,
    SetPreferenceTool,
)
from braien.tools.reminders import (
    AddReminderTool,
    CancelReminderTool,
    ListRemindersTool,
    ReminderService,
    SnoozeReminderTool,
)
from braien.tools.timer import StartTimerTool
from braien.tools.todos import (
    AddTodoTool,
    CompleteTodoTool,
    DeleteTodoTool,
    ListTodosTool,
    TodoStore,
)
from braien.tools.weather import WeatherService, WeatherTool
from braien.tools.world_time import WorldTimeTool


def main() -> None:
    parser = argparse.ArgumentParser(prog="brain")
    parser.add_argument(
        "--voice",
        action="store_true",
        help="Olvasd fel a válaszokat a magyar Imre férfihanggal.",
    )
    parser.add_argument(
        "--model",
        help="Használj egy már telepített Ollama-modellt a BRAIEN_MODEL helyett.",
    )
    args = parser.parse_args()
    if args.voice and sys.platform != "darwin":
        parser.error("A --voice jelenleg csak macOS-en használható.")
    try:
        speaker = PiperSpeechOutput() if args.voice else None
    except (FileNotFoundError, RuntimeError) as error:
        parser.error(str(error))

    def notify_timer(label: str) -> None:
        is_pomodoro = label.startswith("Pomodoro ")
        notice = (
            "Lejárt egy Pomodoro-szakasz."
            if is_pomodoro
            else f"Lejárt a(z) {label} időzítő!"
        )
        print(f"\n⏰ {notice}", flush=True)
        print("\a", end="", flush=True)
        if speaker is not None and not is_pomodoro:
            speaker.speak(f"Lejárt a(z) {label} időzítő!", emotion=VoiceEmotion.CHEERFUL)

    def notify_pomodoro(message: str) -> None:
        print(f"\n🍅 {message}", flush=True)
        if speaker is not None:
            speaker.speak(message, emotion=VoiceEmotion.CHEERFUL)

    def notify_reminder(text: str) -> None:
        print(f"\n🔔 Emlékeztető: {text}", flush=True)
        print("\a", end="", flush=True)
        if speaker is not None:
            speaker.speak(f"Emlékeztető: {text}", emotion=VoiceEmotion.CHEERFUL)

    def notify_proactive(notice: Notice) -> None:
        print(f"\n💡 {notice.text}", flush=True)
        if speaker is not None:
            speaker.speak(notice.text, emotion=VoiceEmotion.EMPATHETIC if notice.urgent else VoiceEmotion.NEUTRAL)

    focus_timer = FocusTimer(notify_timer)
    pomodoro = PomodoroSession(focus_timer, notify_pomodoro)
    reminders = ReminderService(on_reminder=notify_reminder)
    note_store = NoteStore()
    embed_model = os.environ.get("BRAIEN_EMBED_MODEL", "bge-m3").strip()
    memory = NoteMemory(
        note_store,
        # Resolved at call time, once the chat brain (and its Ollama client) exists.
        embed=None if embed_model.casefold() in {"", "off", "none"} else (
            lambda texts: ollama_embedder(chat_brain.client, embed_model)(texts)
        ),
        model_name=embed_model,
    )
    todo_store = TodoStore()
    habit_store = HabitStore()
    profile_store = ProfileStore()
    mac = MacController()
    settings = SettingsStore()
    weather = WeatherService(settings)
    calendar = CalendarService(settings)
    proactive = ProactiveMonitor(
        [
            MeetingSensor(settings, calendar),
            BatterySensor(settings),
            SittingSensor(settings),
            HabitEveningSensor(settings, habit_store.list_habits),
        ],
        notify_proactive,
        settings,
    )

    tools = ToolRegistry(
        [
            LocalTimeTool(),
            WorldTimeTool(),
            CurrentDateTool(),
            CalculatorTool(),
            ConvertUnitsTool(),
            CountdownTool(),
            RollDiceTool(),
            FlipCoinTool(),
            RandomNumberTool(),
            ChooseOptionTool(),
            SaveNoteTool(note_store),
            ListNotesTool(note_store),
            SearchNotesTool(note_store, memory),
            DeleteNoteTool(note_store),
            AddTodoTool(todo_store),
            ListTodosTool(todo_store),
            CompleteTodoTool(todo_store),
            DeleteTodoTool(todo_store),
            AddHabitTool(habit_store),
            ListHabitsTool(habit_store),
            CompleteHabitTool(habit_store),
            DeleteHabitTool(habit_store),
            HabitStatsTool(habit_store),
            StartTimerTool(focus_timer),
            GetProfileTool(profile_store),
            SetPreferenceTool(profile_store),
            ForgetPreferenceTool(profile_store),
            AddReminderTool(reminders),
            ListRemindersTool(reminders),
            CancelReminderTool(reminders),
            SnoozeReminderTool(reminders),
            ExportDataTool(profile_store, todo_store, habit_store, reminders, note_store),
            OpenAppTool(mac),
            SetVolumeTool(mac),
            MediaControlTool(mac),
            RunShortcutTool(mac),
            WeatherTool(weather),
            CalendarTool(calendar),
            MuteNotificationsTool(proactive),
            UnmuteNotificationsTool(proactive),
        ]
    )
    briefing = Briefing(
        address=profile_store.address,
        todos=todo_store.list_todos,
        reminders=reminders.pending,
        habits=habit_store.list_habits,
        weather=weather,
        calendar=calendar,
    )
    tools.register(BriefingTool(briefing))
    protocol_store = ProtocolStore(tools)
    chat_brain = OllamaBrain(model=args.model, tools=tools, profile_store=profile_store, memory=memory)
    assistant = Assistant(
        brain=SimpleBrain(fallback=chat_brain, protocols=protocol_store),
        tools=tools,
    )
    commands = CommandDispatcher(
        tools=tools,
        clear_history=assistant.clear_history,
        model=chat_brain.model,
        voice_enabled=lambda: speaker is not None,
        timer=focus_timer,
        pomodoro=pomodoro,
        diagnostics=lambda: chat_brain.diagnostics(voice_enabled=speaker is not None),
        reminders=reminders,
        settings=settings,
        proactive=proactive,
        weather=weather,
        calendar=calendar,
    )
    protocol_runner = ProtocolRunner(
        protocol_store,
        tools,
        dispatch=commands.dispatch,
        name=profile_store.address,
    )
    commands.protocols = protocol_runner
    tools.register(RunProtocolTool(protocol_runner))
    reminders.start()
    proactive.start()
    print(_greeting(profile_store, todo_store, habit_store, reminders))
    speech_queue = SpeechQueue(speaker) if speaker is not None else None
    splitter = SentenceSplitter()
    live = {"started": False}

    def show_live_text(text: str, emotion: VoiceEmotion) -> None:
        if not live["started"]:
            print("Brain> ", end="")
            live["started"] = True
        print(text, end="", flush=True)
        if speech_queue is not None:
            for sentence in splitter.feed(text):
                speech_queue.say(sentence, emotion)

    chat_brain.on_text = show_live_text
    print("Írd be: help. Kilépés: exit.")
    while True:
        try:
            message = input("Te> ")
            if message.strip().casefold() in {"exit", "quit", "kilépés"}:
                print("Brain> Viszlát!")
                if speaker is not None:
                    speaker.speak("Viszlát!")
                break
            answer = commands.dispatch(message)
            emotion = VoiceEmotion.NEUTRAL
            if answer is None and message.strip().casefold() == "előzmények törlése":
                answer = commands.dispatch("/clear")
            if answer is None:
                live["started"] = False
                response = assistant.respond(message)
                if response.streamed:
                    # Already printed and queued sentence by sentence while it was written.
                    print(flush=True)
                    if speech_queue is not None:
                        speech_queue.say(splitter.flush(), response.emotion)
                        speech_queue.wait()
                    continue
                if live["started"]:
                    print(flush=True)
                splitter.flush()
                answer = response.text
                emotion = response.emotion
            print(f"Brain> {answer}")
            if speaker is not None:
                speaker.speak(answer, emotion=emotion)
        except (EOFError, KeyboardInterrupt):
            print("\nBrain> Viszlát!")
            break
    focus_timer.cancel()
    reminders.stop()
    proactive.stop()
    if speech_queue is not None:
        speech_queue.close()


def _greeting(
    profile_store: ProfileStore,
    todo_store: TodoStore,
    habit_store: HabitStore,
    reminders: ReminderService,
) -> str:
    now = datetime.now().astimezone()
    try:
        name = profile_store.address()
        open_todos = len(todo_store.list_todos())
        habits_left = sum(1 for habit in habit_store.list_habits() if not habit.get("done_today"))
        reminders_today = sum(
            1
            for item in reminders.pending()
            if datetime.fromisoformat(item["due_at"]).date() == now.date()
        )
    except (OSError, ValueError):
        return "Brain elindult."
    return startup_greeting(now, name, open_todos, reminders_today, habits_left)


if __name__ == "__main__":
    main()
