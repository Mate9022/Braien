"""Command-line entry point."""

import _thread
import argparse
import os
import sys
import threading
from collections.abc import Callable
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
from braien.speech.listen import (
    OpenWakeWord,
    VoiceLoop,
    WhisperTranscriber,
    microphone_frames,
    missing_listen_packages,
)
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
from braien.tools.home import HomeAssistant, HomeControlTool, HomeStatusTool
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
from braien.tools.vision import LookAtScreenTool, Vision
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
    parser.add_argument(
        "--listen",
        action="store_true",
        help="Hangvezérlés: mondd, hogy „Brain, …” (vagy „Hey Jarvis”). Telepítés: pip install '.[listen]'",
    )
    args = parser.parse_args()
    if args.listen and missing_listen_packages():
        parser.error(
            "A hangvezérléshez hiányzik: " + ", ".join(missing_listen_packages())
            + ". Telepítsd: python -m pip install '.[listen]'"
        )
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
    home = HomeAssistant(settings)
    # Resolved at call time, once the chat brain (and its Ollama client) exists.
    vision = Vision(chat=lambda **kwargs: chat_brain.client.chat(**kwargs))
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
            HomeControlTool(home),
            HomeStatusTool(home),
            LookAtScreenTool(vision),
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
        home=home,
        vision=vision,
    )
    tools.register(BriefingTool(briefing))
    protocol_store = ProtocolStore(tools)
    chat_brain = OllamaBrain(model=args.model, tools=tools, profile_store=profile_store, memory=memory)
    assistant = Assistant(
        brain=SimpleBrain(
            fallback=chat_brain,
            protocols=protocol_store,
            home_ready=lambda: bool(home.url() and os.environ.get("BRAIEN_HA_TOKEN")),
        ),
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
        home=home,
        vision=vision,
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
    handle_lock = threading.Lock()

    def handle(message: str, spoken: bool = False) -> bool:
        """Answer one message, typed or spoken. False means the user said goodbye."""
        if message.strip().casefold() in {"exit", "quit", "kilépés", "viszlát"}:
            print("Brain> Viszlát!")
            if speaker is not None:
                speaker.speak("Viszlát!")
            return False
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
                    if not spoken:
                        speech_queue.wait()
                return True
            if live["started"]:
                print(flush=True)
            splitter.flush()
            answer = response.text
            emotion = response.emotion
        print(f"Brain> {answer}")
        if speech_queue is not None:
            speech_queue.say(answer, emotion)
            if not spoken:
                speech_queue.wait()  # typing waits for the voice, as before
        return True

    def warm_up() -> None:
        # The first answer would otherwise wait for Ollama to load the models (10+ seconds).
        chat_brain.warm_up()
        if memory.status().startswith("jelentés"):
            memory.search("bemelegítés")

    threading.Thread(target=warm_up, name="brain-warm-up", daemon=True).start()
    stop_listening = threading.Event()
    if args.listen:
        _start_listening(handle, handle_lock, speaker, speech_queue, stop_listening)

    print("Írd be: help. Kilépés: exit.")
    while True:
        try:
            message = input("Te> ")
            with handle_lock:
                if not handle(message):
                    break
        except (EOFError, KeyboardInterrupt):
            print("\nBrain> Viszlát!")
            break
    stop_listening.set()
    focus_timer.cancel()
    reminders.stop()
    proactive.stop()
    if speech_queue is not None:
        speech_queue.close()


def _start_listening(
    handle: Callable[[str, bool], bool],
    lock: threading.Lock,
    speaker: PiperSpeechOutput | None,
    speech_queue: SpeechQueue | None,
    stop: threading.Event,
) -> None:
    print(
        "A beszédfelismerő modell betöltése… Első alkalommal letöltődik (a turbo kb. 1,5 GB), "
        "ez a netkapcsolattól függően néhány perc is lehet.",
        flush=True,
    )
    transcriber = WhisperTranscriber(os.environ.get("BRAIEN_WHISPER_MODEL", "turbo"))
    wake = None
    try:
        wake = OpenWakeWord()
        print("🎙 Hangvezérlés: mondd, hogy „Hey Jarvis”, vagy „Brain, …”.", flush=True)
    except Exception:  # optional package missing or model download failed
        print("🎙 Hangvezérlés: kezdd így: „Brain, …” (például: „Brain, mennyi az idő?”).", flush=True)

    def on_command(text: str) -> None:
        print(f"\nTe (hang)> {text}", flush=True)
        with lock:
            keep_going = handle(text, True)
        if not keep_going:
            stop.set()
            _thread.interrupt_main()  # ends the input() loop as if Ctrl+C was pressed
        else:
            print("Te> ", end="", flush=True)

    def barge_in() -> None:
        if speech_queue is not None:
            speech_queue.clear()
        if speaker is not None:
            speaker.stop()

    def on_state(state: str) -> None:
        if state == "listening":
            print("\n🎙 Figyelek…", flush=True)

    loop = VoiceLoop(
        transcriber,
        on_command,
        wake=wake,
        is_speaking=lambda: speaker is not None and (
            speaker.speaking or (speech_queue is not None and speech_queue.busy)
        ),
        on_barge_in=barge_in,
        on_state=on_state,
    )
    threading.Thread(
        target=loop.run, args=(microphone_frames(stop), stop), name="brain-listen", daemon=True
    ).start()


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
