"""Brain smoke test: checks, in one go, what actually works on this computer.

    brain-selftest                 # everything that is safe and silent
    brain-selftest --speak         # also says one sentence out loud
    brain-selftest --mic           # also records 4 seconds and transcribes them
    brain-selftest --screen        # also takes one screenshot and asks the vision model
    brain-selftest --full          # all of the above
    brain-selftest --offline       # skip weather, calendar and Home Assistant

Nothing here touches your notes, to-dos, reminders, habits or settings: the
stores are exercised in a temporary folder. On the Mac it only reads (battery,
idle time, volume, Shortcuts list); it never changes the volume or opens apps.
A report is saved next to the exports (Desktop) so it can be shared.
"""

import argparse
import importlib.util
import math
import os
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path


OK, WARN, FAIL, SKIP = "ok", "warn", "fail", "skip"
SYMBOLS = {OK: "✓", WARN: "⚠", FAIL: "✗", SKIP: "–"}
COLORS = {OK: "\033[32m", WARN: "\033[33m", FAIL: "\033[31m", SKIP: "\033[90m"}


@dataclass
class Result:
    status: str
    detail: str = ""
    hint: str = ""


@dataclass
class Check:
    group: str
    name: str
    run: Callable[["Context"], Result]
    timeout: float = 30.0
    needs: str = ""  # an option that must be on ("speak", "mic", "screen"); "network" is on unless --offline


@dataclass
class Context:
    options: set[str]
    work: Path
    real_settings: Path
    platform: str = sys.platform
    cache: dict[str, object] = field(default_factory=dict)


def run_check(check: Check, context: Context) -> tuple[Result, float]:
    """Run one check in a thread so a hanging model or device cannot stop the rest."""
    outcome: list[Result] = []

    def target() -> None:
        try:
            outcome.append(check.run(context))
        except Exception as error:  # every failure becomes a readable line
            outcome.append(Result(FAIL, f"{type(error).__name__}: {error}"))

    started = time.monotonic()
    thread = threading.Thread(target=target, name=f"selftest-{check.name}", daemon=True)
    thread.start()
    thread.join(check.timeout)
    elapsed = time.monotonic() - started
    if not outcome:
        return Result(FAIL, f"nem végzett {check.timeout:.0f} másodperc alatt", "Túl lassú vagy beragadt."), elapsed
    return outcome[0], elapsed


# --- helpers -----------------------------------------------------------------------


def _mac_only(context: Context) -> Result | None:
    return None if context.platform == "darwin" else Result(SKIP, "csak macOS-en")


def _client(context: Context) -> object:
    if "client" not in context.cache:
        from ollama import Client

        host = os.environ.get("BRAIEN_OLLAMA_HOST") or os.environ.get("OLLAMA_HOST") or "http://127.0.0.1:11434"
        context.cache["client"] = Client(host=host)
    return context.cache["client"]


def _installed_models(context: Context) -> set[str] | None:
    """Names of the pulled Ollama models, or None if Ollama is not reachable."""
    if "models" not in context.cache:
        try:
            response = _client(context).list()  # type: ignore[attr-defined]
        except Exception:
            context.cache["models"] = None
        else:
            names = set()
            for item in getattr(response, "models", ()):
                name = str(getattr(item, "model", None) or getattr(item, "name", ""))
                names.add(name)
                names.add(name.removesuffix(":latest"))
            context.cache["models"] = names
    return context.cache["models"]  # type: ignore[return-value]


def _model_check(context: Context, model: str, purpose: str) -> Result | None:
    models = _installed_models(context)
    if models is None:
        return Result(SKIP, "az Ollama nem érhető el")
    if model not in models:
        return Result(WARN, f"{model} nincs letöltve ({purpose})", f"ollama pull {model}")
    return None


def _chat_model() -> str:
    return os.environ.get("BRAIEN_MODEL", "qwen3.5:2b")


def _cosine(first: list[float], second: list[float]) -> float:
    dot = sum(a * b for a, b in zip(first, second))
    norm = math.sqrt(sum(a * a for a in first)) * math.sqrt(sum(b * b for b in second))
    return dot / norm if norm else 0.0


# --- checks: basics ------------------------------------------------------------------


def check_python(context: Context) -> Result:
    version = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    if sys.version_info >= (3, 13):
        return Result(OK, version)
    return Result(FAIL, f"{version} (3.13 kell)", "Telepíts Python 3.13-at, és hozd létre újra a .venv-et.")


def check_timezones(context: Context) -> Result:
    from zoneinfo import ZoneInfo

    now = datetime.now(ZoneInfo("Europe/Budapest"))
    return Result(OK, f"Europe/Budapest: {now:%H:%M}")


def check_unit_tests(context: Context) -> Result:
    root = Path(__file__).resolve().parents[2]
    tests = root / "tests"
    if not tests.is_dir():
        return Result(SKIP, "a tesztmappa nincs mellette (telepített csomag)")
    existing = os.environ.get("PYTHONPATH", "")
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(filter(None, [str(root / "src"), existing])))
    completed = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", str(tests)],
        capture_output=True, text=True, timeout=600, env=env, cwd=root,
    )
    lines = completed.stderr.strip().splitlines()
    ran = next((line for line in lines if line.startswith("Ran ")), "?")
    count = ran.split()[1] if ran.startswith("Ran ") else "?"
    if completed.returncode == 0:
        return Result(OK, f"mind a {count} teszt zöld")
    failing = [line for line in lines if line.startswith(("FAIL:", "ERROR:"))][:5]
    return Result(FAIL, f"{count} tesztből hibás: " + "; ".join(failing), "Küldd el a riportot; a hibák listája benne van.")


def check_router(context: Context) -> Result:
    from braien.brain.simple import SimpleBrain

    brain = SimpleBrain()
    expected = {
        "Mennyi az idő?": "local_time",
        "Emlékeztess holnap 9-kor, hogy hívjam fel anyát": "add_reminder",
        "Írd fel teendőnek, hogy vegyek tejet": "add_todo",
        "Hány nap van még karácsonyig?": "countdown",
        "Milyen idő lesz ma?": "weather",
        "Mi vár ma rám?": "briefing",
        "Jegyezd meg, hogy a wifi jelszó a hűtőn van": "save_note",
    }
    wrong = [
        f"„{text}” → {getattr(brain.respond(text), 'name', 'modell')}"
        for text, tool in expected.items()
        if getattr(brain.respond(text), "name", None) != tool
    ]
    if wrong:
        return Result(FAIL, "; ".join(wrong))
    return Result(OK, f"{len(expected)} mondat jó helyre ment")


def check_stores(context: Context) -> Result:
    from braien.tools.habits import HabitStore
    from braien.tools.notes import NoteStore
    from braien.tools.reminders import ReminderStore, resolve_when
    from braien.tools.todos import TodoStore

    work = context.work
    todos = TodoStore(work / "todos.json")
    todos.add("selftest tej")
    notes = NoteStore(work / "notes.json")
    notes.add("selftest: a wifi jelszó a hűtőn van")
    reminders = ReminderStore(work / "reminders.json")
    reminders.add(None, "selftest", due_at=resolve_when("holnap 9-kor"))
    habits = HabitStore(work / "habits.json")
    habit = habits.add("selftest séta")
    habits.check_in(str(habit["id"]))
    problems = []
    if len(todos.list_todos()) != 1:
        problems.append("teendő")
    if not notes.search("wifi"):
        problems.append("jegyzet")
    if len(reminders.list_pending()) != 1:
        problems.append("emlékeztető")
    if habits.list_habits()[0]["streak"] != 1:
        problems.append("szokás")
    if problems:
        return Result(FAIL, "nem működik: " + ", ".join(problems))
    return Result(OK, "teendő, jegyzet, emlékeztető, szokás (ideiglenes mappában)")


def check_startup(context: Context) -> Result:
    """Start the real program once (with scratch data) and quit: catches wiring mistakes."""
    env = dict(os.environ, BRAIEN_DATA_DIR=str(context.work / "startup"), BRAIEN_EXPORT_DIR=str(context.work))
    started = time.monotonic()
    completed = subprocess.run(
        [sys.executable, "-m", "braien.main"],
        input="/todo add selftest\nexit\n", capture_output=True, text=True, timeout=120, env=env,
    )
    seconds = time.monotonic() - started
    if completed.returncode != 0 or "Traceback" in completed.stderr:
        last = (completed.stderr.strip().splitlines() or ["ismeretlen hiba"])[-1]
        return Result(FAIL, f"nem indul: {last}", "Küldd el a riportot; ez programhiba, nem beállítás.")
    if "Felírtam: selftest" not in completed.stdout:
        return Result(WARN, "elindult, de a próbaparancsra nem a várt választ adta")
    return Result(OK, f"elindul, válaszol és kilép ({seconds:.1f} mp)")


def check_data_folder(context: Context) -> Result:
    folder = context.real_settings.parent
    if folder.exists() and not os.access(folder, os.W_OK):
        return Result(FAIL, f"nem írható: {folder}", "Ellenőrizd a mappa jogosultságait.")
    return Result(OK, str(folder) + ("" if folder.exists() else " (még nem jött létre)"))


# --- checks: Ollama --------------------------------------------------------------------


def check_ollama(context: Context) -> Result:
    models = _installed_models(context)
    if models is None:
        return Result(FAIL, "nem érhető el", "Indítsd el az Ollama alkalmazást.")
    shown = sorted(name for name in models if ":" in name)
    return Result(OK, f"{len(shown)} modell: " + ", ".join(shown[:6]) + (" …" if len(shown) > 6 else ""))


def check_chat_model(context: Context) -> Result:
    model = _chat_model()
    missing = _model_check(context, model, "beszélgetés")
    if missing:
        return missing
    started = time.monotonic()
    response = _client(context).chat(  # type: ignore[attr-defined]
        model=model,
        messages=[{"role": "user", "content": "Válaszolj pontosan egy szóval: igen"}],
        stream=False, think=False, options={"temperature": 0},
    )
    seconds = time.monotonic() - started
    text = (response.message.content or "").strip()
    if not text:
        return Result(FAIL, "üres választ adott")
    if seconds > 15:
        return Result(WARN, f"válaszolt, de lassan ({seconds:.0f} mp): „{text[:40]}”", "Első betöltésnél ez normális.")
    return Result(OK, f"„{text[:40]}” ({seconds:.1f} mp)")


def check_streaming(context: Context) -> Result:
    if _model_check(context, _chat_model(), "beszélgetés"):
        return Result(SKIP, "a beszélgető modell nem érhető el")
    from braien.brain.ollama import OllamaBrain

    pieces: list[str] = []
    brain = OllamaBrain(model=_chat_model())
    brain.on_text = lambda text, _emotion: pieces.append(text)
    response = brain.respond("Mondj két rövid mondatot a macskákról.")
    if not response.streamed or len(pieces) < 2:
        return Result(WARN, f"{len(pieces)} darabban jött a válasz", "A folyamatos megjelenítés nem működik ezzel a modellel.")
    leaked = "[[tone" in "".join(pieces)
    if leaked:
        return Result(WARN, "a hangulatjelölő látszott a szövegben")
    return Result(OK, f"{len(pieces)} darabban, hangulat: {response.emotion.value}")


def check_tool_calling(context: Context) -> Result:
    if _model_check(context, _chat_model(), "beszélgetés"):
        return Result(SKIP, "a beszélgető modell nem érhető el")
    from braien.brain.ollama import OllamaBrain
    from braien.core.tools import ToolRegistry
    from braien.tools.local_time import LocalTimeTool

    calls: list[str] = []

    class CountingTime(LocalTimeTool):
        def execute(self, arguments: object) -> str:  # type: ignore[override]
            calls.append("local_time")
            return super().execute(arguments)  # type: ignore[arg-type]

    brain = OllamaBrain(model=_chat_model(), tools=ToolRegistry([CountingTime()]))
    brain.respond("Használd az eszközt, és mondd meg, pontosan hány óra van most.")
    if not calls:
        return Result(
            WARN, "a modell nem hívta meg az eszközt",
            "Kis modellnél gyakori. A beépített mondatok így is működnek; szabad kérdésekhez nagyobb modell kell "
            "(BRAIEN_MODEL).",
        )
    return Result(OK, "meghívta a local_time eszközt")


def check_embedding(context: Context) -> Result:
    model = os.environ.get("BRAIEN_EMBED_MODEL", "bge-m3")
    if model.casefold() in {"", "off", "none"}:
        return Result(SKIP, "kikapcsolva (BRAIEN_EMBED_MODEL=off)")
    missing = _model_check(context, model, "memória, jelentés szerinti keresés")
    if missing:
        missing.detail += "; kulcsszavas keresés megy helyette"
        return missing
    from braien.core.memory import ollama_embedder

    embed = ollama_embedder(_client(context), model)
    note, related, unrelated = (list(vector) for vector in embed(
        ["A wifi jelszó a hűtőn lévő cetlin van", "Hol találom az internet jelszavát?", "Holnap esni fog az eső"]
    ))
    close, far = _cosine(note, related), _cosine(note, unrelated)
    if close <= far:
        return Result(WARN, f"a kapcsolódó mondat nem került közelebb ({close:.2f} ≤ {far:.2f})")
    return Result(OK, f"kapcsolódó {close:.2f} > nem kapcsolódó {far:.2f}")


def check_vision(context: Context) -> Result:
    from braien.tools.vision import vision_model

    model = vision_model()
    missing = _model_check(context, model, "képfelismerés")
    if missing:
        return missing
    if "screen" not in context.options:
        return Result(OK, f"{model} letöltve (élő próba: --screen)")
    from braien.tools.vision import Vision

    from braien.tools.vision import terminal_app

    vision = Vision(chat=lambda **kwargs: _client(context).chat(**kwargs))  # type: ignore[attr-defined]
    try:
        answer = vision.look_at_screen("Egy mondatban: milyen alkalmazás vagy ablak látható?")
    except ValueError as error:
        if "Képernyőfelvétel" in str(error):
            return Result(
                WARN, f"a modell megvan, de a képernyőkép engedélye hiányzik ({terminal_app()})",
                f"Rendszerbeállítások → Adatvédelem és biztonság → Képernyőfelvétel: kapcsold be ezt: "
                f"{terminal_app()}, zárd be és nyisd meg újra, aztán: brain-selftest --screen",
            )
        raise
    return Result(OK, f"„{answer[:80]}”")


# --- checks: Mac --------------------------------------------------------------------------


def check_battery(context: Context) -> Result:
    skipped = _mac_only(context)
    if skipped:
        return skipped
    from braien.core.proactive import read_battery
    from braien.tools.mac import run_command

    reading = read_battery(run_command)
    if reading is None:
        return Result(OK, "nincs akkumulátor (asztali gép) – a figyelmeztetés nem fog szólni")
    level, discharging = reading
    return Result(OK, f"{level}%, " + ("akkumulátorról" if discharging else "töltőn"))


def check_idle(context: Context) -> Result:
    skipped = _mac_only(context)
    if skipped:
        return skipped
    from braien.core.proactive import read_idle_seconds
    from braien.tools.mac import run_command

    idle = read_idle_seconds(run_command)
    if idle is None:
        return Result(FAIL, "nem olvasható", "A felállás-emlékeztető nem fog működni; küldd el a riportot.")
    return Result(OK, f"utolsó gépelés/egér óta {idle:.0f} mp")


def check_applescript(context: Context) -> Result:
    skipped = _mac_only(context)
    if skipped:
        return skipped
    from braien.tools.mac import run_command

    volume = run_command(["osascript", "-e", "output volume of (get volume settings)"])
    players = []
    for player in ("Music", "Spotify"):
        running = run_command(["osascript", "-e", f'application "{player}" is running'])
        players.append(f"{player}: {'fut' if running.strip() == 'true' else 'nem fut'}")
    return Result(OK, f"hangerő {volume}% (nem változtattam), " + ", ".join(players))


def check_shortcuts(context: Context) -> Result:
    skipped = _mac_only(context)
    if skipped:
        return skipped
    from braien.tools.mac import run_command

    names = [line for line in run_command(["shortcuts", "list"]).splitlines() if line.strip()]
    if not names:
        return Result(
            WARN, "nincs saját Parancs",
            "A Ne zavarjanak módhoz hozz létre egy Parancsot a Parancsok appban, és tedd a munka mód protokollba.",
        )
    return Result(OK, f"{len(names)} Parancs, például: " + ", ".join(names[:3]))


def check_screencapture(context: Context) -> Result:
    skipped = _mac_only(context)
    if skipped:
        return skipped
    if not Path("/usr/sbin/screencapture").exists():
        return Result(FAIL, "a screencapture parancs hiányzik")
    return Result(OK, "elérhető (élő próba: --screen)")


# --- checks: voice -------------------------------------------------------------------------


def check_piper(context: Context) -> Result:
    if importlib.util.find_spec("piper") is None:
        return Result(WARN, "a piper-tts nincs telepítve", "python -m pip install '.[voice]'")
    from braien.speech.piper import DEFAULT_VOICE, default_voice_directory

    voice = os.environ.get("BRAIEN_VOICE", DEFAULT_VOICE)
    if not (default_voice_directory() / f"{voice}.onnx").is_file():
        return Result(
            WARN, f"a {voice} hangmodell hiányzik",
            f'python -m piper.download_voices {voice} --data-dir "{default_voice_directory()}"',
        )
    if "speak" not in context.options:
        return Result(OK, f"{voice} megvan (hangos próba: --speak)")
    if context.platform != "darwin":
        return Result(SKIP, "a lejátszás csak macOS-en megy")
    from braien.speech.piper import PiperSpeechOutput

    started = time.monotonic()
    PiperSpeechOutput().speak("Szia, itt Brain. A hangom működik.")
    return Result(OK, f"elhangzott ({time.monotonic() - started:.1f} mp) – hallottad?")


def check_listen(context: Context) -> Result:
    from braien.speech.listen import missing_listen_packages

    missing = missing_listen_packages()
    if missing:
        return Result(WARN, "hiányzik: " + ", ".join(missing), "python -m pip install '.[listen]'")
    import sounddevice  # type: ignore[import-not-found]

    try:
        device = sounddevice.query_devices(kind="input")
    except Exception as error:
        return Result(FAIL, f"nincs mikrofon: {error}", "Csatlakoztass mikrofont, vagy engedélyezd a Terminálnak.")
    name = device.get("name", "?") if isinstance(device, dict) else str(device)
    if "mic" not in context.options:
        return Result(OK, f"mikrofon: {name} (élő próba: --mic)")
    from braien.speech.listen import SAMPLE_RATE, WhisperTranscriber, rms

    from braien.speech.listen import whisper_loading_message, whisper_model

    model = whisper_model()
    print(f"\n   ⏳ {whisper_loading_message(model)}", flush=True)
    started = time.monotonic()
    transcriber = WhisperTranscriber(model)
    loaded = time.monotonic() - started
    print(f"   ✓ Betöltve ({transcriber.device}). Amikor azt látod, „MOST”, mondd: „Brain, mennyi az idő?”", flush=True)
    for count in ("3", "2", "1"):
        print(f"   {count}…", flush=True)
        time.sleep(1)
    print("   🎙  MOST! (5 másodperc)", flush=True)
    recording = sounddevice.rec(int(5 * SAMPLE_RATE), samplerate=SAMPLE_RATE, channels=1, dtype="float32")
    sounddevice.wait()
    samples = recording[:, 0].tolist()
    level = rms(samples)
    peak = max((abs(sample) for sample in samples), default=0.0)
    saved = save_recording(samples, SAMPLE_RATE)
    speech_ms = detected_speech_ms(samples)
    print(
        f"   Hangerő: átlag {level:.3f}, csúcs {peak:.2f}; beszédnek tűnő rész: {speech_ms} ms"
        + (f"\n   Felvétel meghallgatható: {saved}" if saved else ""),
        flush=True,
    )
    if level < 0.002:
        return Result(
            FAIL, "csend jött a mikrofonból",
            "Rendszerbeállítások → Adatvédelem és biztonság → Mikrofon: engedélyezd a terminálodnak.",
        )
    from braien.speech.listen import clean_transcript, split_wake_phrase

    started = time.monotonic()
    raw = transcriber.transcribe(samples)
    seconds = time.monotonic() - started
    text = clean_transcript(raw)
    timing = (
        f"{model} / {transcriber.device}, felismerés {seconds:.1f} mp, betöltés {loaded:.0f} mp, "
        f"hangerő {level:.3f} (csúcs {peak:.2f}), beszéd {speech_ms} ms"
    )
    if not text:
        heard = f" (a Whisper ezt találta ki: „{raw}”)" if raw.strip() else ""
        if speech_ms == 0:
            hint = (
                "A mikrofon nem hallott beszédet. Hallgasd meg a mentett felvételt; ha csend vagy zaj, "
                "beszélj hangosabban és közelebb, vagy válassz másik bemenetet (Rendszerbeállítások → Hang → Bemenet)."
            )
        else:
            hint = (
                "Beszédet hallottam, de a Whisper nem értette. Hallgasd meg a felvételt, és küldd el, "
                "mit hallasz rajta; próbáld a BRAIEN_WHISPER_MODEL=large-v3 beállítást is."
            )
        return Result(WARN, f"nem hallottam érthető beszédet{heard}; {timing}", hint)
    command = split_wake_phrase(text)
    understood = f"„{text}”" + (" – a „Brain” név megvan" if command is not None else " – a „Brain” nevet nem hallottam")
    status = OK if seconds < 4 else WARN
    hint = "" if status == OK else (
        "Lassú felismerés: próbáld a BRAIEN_WHISPER_MODEL=small beállítást."
        if model != "small" else "Lassú felismerés: zárj be más nehéz programokat, vagy próbáld a BRAIEN_WHISPER_MODEL=base-t."
    )
    return Result(status, f"{understood}; {timing}", hint)


def check_wake_word(context: Context) -> Result:
    if importlib.util.find_spec("openwakeword") is None:
        return Result(SKIP, "nincs telepítve – a „Brain, …” kezdés így is működik", "Opcionális: pip install '.[wake]'")
    from braien.speech.listen import OpenWakeWord

    detector = OpenWakeWord()
    detector.heard([0.0] * 1280)
    return Result(OK, "a „hey jarvis” modell betöltve (ONNX)")


def detected_speech_ms(samples: list[float]) -> int:
    """How much of a recording Brain's own speech detector would treat as speech."""
    from braien.speech.listen import FRAME_MS, FRAME_SAMPLES, Segmenter

    # No room measurement here: the recording starts on "MOST", so it may begin with speech.
    segmenter = Segmenter(silence_ms=10_000, max_ms=60_000, calibration_ms=0)
    frames = [samples[index : index + FRAME_SAMPLES] for index in range(0, len(samples), FRAME_SAMPLES)]
    for frame in frames:
        segmenter.feed(frame)
    if not segmenter.speaking:
        return 0
    return len(segmenter._frames) * FRAME_MS  # frames collected since speech started


def save_recording(samples: list[float], rate: int) -> Path | None:
    """Write the test recording as a WAV next to the report so it can be listened to."""
    import array
    import wave

    from braien.tools.export import default_export_directory

    try:
        folder = default_export_directory()
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / "brain-selftest-mic.wav"
        pcm = array.array("h", (int(max(-1.0, min(1.0, sample)) * 32767) for sample in samples))
        with wave.open(str(path), "wb") as audio:
            audio.setnchannels(1)
            audio.setsampwidth(2)
            audio.setframerate(rate)
            audio.writeframes(pcm.tobytes())
    except OSError:
        return None
    return path


# --- checks: outside world (network) ----------------------------------------------------------


def _real_settings(context: Context) -> object:
    from braien.core.settings import SettingsStore

    return SettingsStore(context.real_settings)


def check_weather(context: Context) -> Result:
    from braien.core.settings import SettingsStore
    from braien.tools.weather import WeatherService

    real = _real_settings(context)
    location = real.get("weather_location")  # type: ignore[attr-defined]
    scratch = SettingsStore(context.work / "settings.json")
    scratch.set("weather_location", location or {"name": "Budapest", "latitude": 47.498, "longitude": 19.04})
    try:
        summary = WeatherService(scratch).summary()
    except ValueError as error:
        return Result(FAIL, str(error), "Van internet? Az időjárás az api.open-meteo.com címről jön.")
    note = "" if location else " (próba Budapesttel; állítsd be: /weather set VÁROS)"
    return Result(OK, summary[:90] + note)


def check_calendar(context: Context) -> Result:
    from braien.tools.calendar_feed import CalendarService, mask_source

    service = CalendarService(_real_settings(context))  # type: ignore[arg-type]
    if not service.source():
        return Result(SKIP, "nincs beállítva (/calendar set LINK)")
    try:
        events = service.day(date.today())
    except ValueError as error:
        return Result(FAIL, str(error), "Ellenőrizd a naptár linkjét (/calendar set …).")
    return Result(OK, f"{mask_source(service.source())}: ma {len(events)} esemény")


def check_home_assistant(context: Context) -> Result:
    from braien.tools.home import HomeAssistant

    home = HomeAssistant(_real_settings(context))  # type: ignore[arg-type]
    if not home.url():
        return Result(SKIP, "nincs beállítva (/home set CÍM)")
    if not os.environ.get("BRAIEN_HA_TOKEN"):
        return Result(WARN, "a cím megvan, a BRAIEN_HA_TOKEN hiányzik ebből a terminálból",
                      "Tedd a tokent a ~/.zshrc-be, és nyiss új terminált.")
    try:
        entities = home.entities()
    except ValueError as error:
        return Result(FAIL, str(error), "Ellenőrizd a címet és a tokent.")
    lights = sum(1 for entity in entities if entity.domain == "light")
    return Result(OK, f"{len(entities)} eszköz, ebből {lights} lámpa (semmit nem kapcsoltam)")


CHECKS = [
    Check("Alapok", "Python", check_python),
    Check("Alapok", "Időzónák", check_timezones),
    Check("Alapok", "Adatmappa", check_data_folder),
    Check("Alapok", "Router (beépített mondatok)", check_router),
    Check("Alapok", "Tárolók", check_stores),
    Check("Alapok", "Brain elindul", check_startup, timeout=150),
    Check("Alapok", "Egységtesztek", check_unit_tests, timeout=600),
    Check("Ollama", "Szerver", check_ollama, timeout=15),
    Check("Ollama", "Beszélgető modell", check_chat_model, timeout=180),
    Check("Ollama", "Folyamatos válasz", check_streaming, timeout=180),
    Check("Ollama", "Eszközhívás", check_tool_calling, timeout=180),
    Check("Ollama", "Memória (beágyazás)", check_embedding, timeout=180),
    Check("Ollama", "Látás", check_vision, timeout=240),
    Check("Mac", "Akkumulátor (pmset)", check_battery),
    Check("Mac", "Tétlenség (ioreg)", check_idle),
    Check("Mac", "AppleScript, hangerő, zene", check_applescript),
    Check("Mac", "Parancsok (Shortcuts)", check_shortcuts),
    Check("Mac", "Képernyőkép", check_screencapture),
    Check("Hang", "Felolvasás (Piper)", check_piper, timeout=60),
    Check("Hang", "Hangvezérlés (mikrofon, Whisper)", check_listen, timeout=1800),
    Check("Hang", "„Hey Jarvis” ébresztőszó", check_wake_word, timeout=180),
    Check("Kapcsolatok", "Időjárás (Open-Meteo)", check_weather, needs="network"),
    Check("Kapcsolatok", "Naptár", check_calendar, needs="network"),
    Check("Kapcsolatok", "Home Assistant", check_home_assistant, needs="network"),
]


# --- running and reporting ------------------------------------------------------------------


def run_all(
    checks: list[Check],
    context: Context,
    echo: Callable[[str], None] = print,
    color: bool = False,
    runner: Callable[[Check, Context], tuple[Result, float]] = run_check,
) -> list[tuple[Check, Result, float]]:
    results = []
    group = None
    interrupted = False
    for check in checks:
        if check.group != group:
            group = check.group
            echo(f"\n{group}")
        if interrupted:
            result, seconds = Result(SKIP, "megszakítva (Ctrl+C)"), 0.0
        elif check.needs and check.needs not in context.options:
            result, seconds = Result(SKIP, "kihagyva (--offline)" if check.needs == "network" else ""), 0.0
        else:
            try:
                result, seconds = runner(check, context)
            except KeyboardInterrupt:
                # Ctrl+C stops the run but still prints the summary and saves the report.
                interrupted = True
                result, seconds = Result(SKIP, "megszakítva (Ctrl+C)"), 0.0
        results.append((check, result, seconds))
        echo(format_line(check, result, seconds, color))
    return results


def format_line(check: Check, result: Result, seconds: float, color: bool = False) -> str:
    symbol = SYMBOLS[result.status]
    if color:
        symbol = f"{COLORS[result.status]}{symbol}\033[0m"
    timing = f" [{seconds:.1f} mp]" if seconds >= 1 else ""
    return f"  {symbol} {check.name}: {result.detail}{timing}"


def summary(results: list[tuple[Check, Result, float]]) -> str:
    counts = {status: sum(1 for _, result, _ in results if result.status == status) for status in SYMBOLS}
    lines = [
        "",
        f"Összesen: {counts[OK]} rendben, {counts[WARN]} figyelmeztetés, "
        f"{counts[FAIL]} hiba, {counts[SKIP]} kihagyva.",
    ]
    todo = [(check, result) for check, result, _ in results if result.status in {FAIL, WARN} and result.hint]
    if todo:
        lines.append("\nTeendők:")
        lines += [f"  • {check.name}: {result.hint}" for check, result in todo]
    if not counts[FAIL]:
        lines.append("\nNincs hiba. " + ("A figyelmeztetések nem akadályozzák a használatot." if counts[WARN] else "Minden működik!"))
    return "\n".join(lines)


def parse_options(argv: list[str] | None = None) -> set[str]:
    parser = argparse.ArgumentParser(prog="brain-selftest", description="Brain füstpróba: mi működik ezen a gépen?")
    parser.add_argument("--speak", action="store_true", help="egy mondat hangos felolvasása")
    parser.add_argument("--mic", action="store_true", help="4 másodperc felvétel és leírás")
    parser.add_argument("--screen", action="store_true", help="egy képernyőkép a látó modellnek (utána törlődik)")
    parser.add_argument("--full", action="store_true", help="mindhárom fenti")
    parser.add_argument("--offline", action="store_true", help="időjárás, naptár és Home Assistant kihagyása")
    args = parser.parse_args(argv)
    options = {name for name in ("speak", "mic", "screen") if getattr(args, name) or args.full}
    if not args.offline:
        options.add("network")
    return options


def main(argv: list[str] | None = None) -> int:
    from braien.core.settings import default_settings_path
    from braien.tools.export import default_export_directory

    options = parse_options(argv)
    real_settings = default_settings_path()  # resolved before anything else is redirected
    with tempfile.TemporaryDirectory(prefix="brain-selftest-") as work:
        # Anything that falls back to default paths now lands in the scratch folder.
        for variable in [name for name in os.environ if name.startswith("BRAIEN_") and name.endswith("_PATH")]:
            del os.environ[variable]
        os.environ["BRAIEN_DATA_DIR"] = work
        context = Context(options=options, work=Path(work), real_settings=real_settings)
        print(f"Brain füstpróba – {datetime.now():%Y-%m-%d %H:%M}, {sys.platform}, Python {sys.version.split()[0]}")
        results = run_all(CHECKS, context, lambda text: print(text, flush=True), color=sys.stdout.isatty())
    plain: list[str] = []
    group = None
    for check, result, seconds in results:
        if check.group != group:
            group = check.group
            plain.append(f"\n{group}")
        plain.append(format_line(check, result, seconds))
    text = summary(results)
    print(text)
    report_folder = default_export_directory()
    try:
        report_folder.mkdir(parents=True, exist_ok=True)
        report = report_folder / f"brain-selftest-{datetime.now():%Y-%m-%d-%H%M}.txt"
        report.write_text(
            f"Brain füstpróba – {datetime.now():%Y-%m-%d %H:%M}, {sys.platform}, Python {sys.version.split()[0]}\n"
            + "\n".join(plain) + "\n" + text + "\n",
            encoding="utf-8",
        )
        print(f"\nRiport elmentve: {report}")
    except OSError as error:
        print(f"\nA riportot nem sikerült elmenteni: {error}")
    return 1 if any(result.status == FAIL for _, result, _ in results) else 0


if __name__ == "__main__":
    raise SystemExit(main())
