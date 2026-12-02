# Brain

[![tests](https://github.com/Mate9022/Braien/actions/workflows/tests.yml/badge.svg)](https://github.com/Mate9022/Braien/actions/workflows/tests.yml)

Brain (the Python package and repository are named Braien) is a personal assistant that uses a local Ollama model for conversation. The rule-based layer keeps built-in commands predictable, and actions run only when explicitly registered.

## Requirements

- Python 3.13 or newer
- Ollama for macOS, Windows, or Linux
- A local Ollama model; Brain defaults to `qwen3.5:2b`
- Piper voice engine for local male Hungarian speech output
- Optional: a microphone, faster-whisper and openWakeWord for voice control

## Install and run

Install Ollama from [ollama.com/download](https://ollama.com/download), open the app, and leave it running while using Braien. Pull the default model:

```sh
ollama pull qwen3.5:2b
```

Create the Python environment and install Braien.

macOS/Linux (Python 3.13 is recommended for the local voice engine):

```sh
python3.13 -m venv .venv
source .venv/bin/activate
python -m pip install ".[voice]"
brain
```

For macOS voice output, download the Hungarian male voice once:

```sh
python -m piper.download_voices hu_HU-imre-medium --data-dir "$HOME/Library/Application Support/Brain/voices"
```

Windows PowerShell:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install '.[voice]'
brain
```

Type `help` or `/help` for commands and `exit` to quit. Built-in slash commands work directly without a model tool call: `/time`, `/worldtime Europe/Budapest America/New_York`, `/date`, `/calc (23 + 19) * 2`, `/convert 5 km mi`, `/today`, `/remember pénteken 10-kor találkozóm van`, `/notes`, `/todo add bevásárlás`, `/todo`, `/todo done AZONOSÍTÓ`, `/habit add napi séta`, `/habit`, `/habit done AZONOSÍTÓ`, `/habit delete AZONOSÍTÓ`, `/timer 25m`, `/timer status`, `/timer stop`, `/pomodoro start 25m 5m 4`, `/pomodoro status`, `/pomodoro stop`, `/profile`, `/profile name Mate`, `/profile style concise`, `/profile language hu`, `/profile forget name`, `/doctor`, `/find pénteken`, `/delete AZONOSÍTÓ`, `/status`, and `/clear`. Pomodoro automatically alternates focus and break periods. `/worldtime` accepts IANA zones and can show up to eight at once; city questions such as “Mennyi az idő Londonban?” are also supported. The `/doctor` command checks the local Ollama connection, selected model, Piper package, and voice files. `/profile` stores only the explicitly selected name, response style, and language locally. To-dos, timers, unit conversions, and habits also understand explicit natural-language requests such as “Írd fel teendőnek, hogy vegyek tejet”, “Indíts egy 25 perces időzítőt”, “Váltsd át 5 km-t mérföldre” and “Adj hozzá egy szokást: napi séta.” The to-do and habit lists persist locally; `/today` shows current tasks and tracked habits. A focus timer can notify you while Brain is waiting for your next message. Clearing history does not remove saved notes, tasks, or habits. The last ten conversation turns stay in memory for the current session only. Brain routes supported local actions directly and sends other messages to the local model.

Create a persistent reminder with `/remind 20m igyál vizet` or at a clock time with `/remind holnap 9:00 hívd fel anyát`, review it with `/reminders`, and cancel one with `/reminders cancel AZONOSÍTÓ`. Explicit requests are routed directly, both relative ones such as “Emlékeztess 10 perc múlva, hogy igyak vizet” and absolute ones such as “Emlékeztess holnap 9-kor, hogy hívjam fel anyát”, “Emlékeztess, hogy pénteken 14:30-kor adjam le a beadandót” or “Remind me tomorrow at 9 to call mom”. Everyday Hungarian is understood: “3-kor” means 15:00, “ma 9-kor” said at 11:00 means 21:00, and “délben”, “este 8-kor” or “éjfélkor” work too. The chat model can pass such a phrase in the `when` field, so it never has to calculate dates itself.

Repeating reminders work the same way: “Emlékeztess minden nap 8-kor, hogy vegyem be a vitamint”, “Emlékeztess minden hétfőn 9-kor, hogy írjam meg a heti jelentést”, “hétköznaponként 7:30-kor”, or `/remind minden nap 8:00 vitamin`. A repeating reminder moves to its next occurrence after it fires; if the computer was off for days, it fires once and then continues on schedule. After a reminder fires, “szundi”, “szundi 5 perc” or `/snooze 15m` brings it back later (10 minutes by default).

## Protocols

A protocol runs several steps from one phrase, like JARVIS: “munka mód”, “Brain, indítsd el a munka módot”, “szünet”, “Jó reggelt!” or “Jó éjt!”, or `/protocol munka mód`. `/protocol` lists them.

| Protocol | Steps |
| --- | --- |
| munka mód | volume 30%, opens Visual Studio Code, starts a 25/5 Pomodoro, lists open to-dos |
| szünet | pauses music, stops the Pomodoro, starts a 10-minute timer |
| jó reggelt | today's overview and habit statistics |
| jó éjt | pauses music, volume 15%, open to-dos and pending reminders |

`/protocol edit` writes the defaults to `protocols.json` in Brain's data folder, where you can change them or add your own. A step is `{"say": "Szia, {name}!"}`, `{"tool": "set_volume", "arguments": {"level": 30}}` or `{"command": "/todo"}`. Each step reports ✓ or ✗, and a failed step does not stop the rest. Protocols can never delete anything, clear history, export data or start another protocol; invalid ones are skipped and listed by `/protocol`. When the chat model wants to start a protocol, Brain asks first.

### macOS controls

`/open Safari`, `/volume 40`, `/music pause` (or `play`, `next`, `previous`, add `spotify` for Spotify) and `/shortcut NAME`, which runs one of your own Shortcuts, for example one that turns on Do Not Disturb. These build fixed `open`, `osascript` and `shortcuts` commands with validated names; Brain still never runs arbitrary shell commands. Music commands only talk to a player that is already running.

## Talking to Brain

`brain --listen` turns on voice control (add `--voice` to hear the answers too):

```sh
python -m pip install ".[listen]"   # microphone and Whisper speech recognition
python -m pip install ".[wake]"     # optional: the "Hey Jarvis" wake word
brain --listen --voice
```

Start a sentence with Brain's name — “Brain, mennyi az idő?”, “Hé Brain, indítsd el a munka módot” — or, with the optional wake-word model, say “Hey Jarvis” and then the request. After an answer Brain keeps listening for about eight seconds, so a follow-up (“És holnap?”) needs no name. Speech from other people that does not start with the name is ignored, and so are the phrases Whisper tends to invent from silence.

While Brain is speaking, the microphone also hears Brain itself, so speech during playback is never taken as a command. With the wake-word model, saying “Hey Jarvis” interrupts Brain mid-sentence (barge-in). At start-up Brain measures the room's background noise for half a second, so a fan does not count as speech.

Speech recognition runs locally with [faster-whisper](https://github.com/SYSTRAN/faster-whisper); the `small` model (about 480 MB) is downloaded on first use. On a MacBook it understood a short Hungarian sentence in about 3 seconds, while `turbo` needed about 8. Set `BRAIEN_WHISPER_MODEL` to `turbo` or `large-v3` for more accuracy at the cost of speed, or `base` for even faster answers. Recognition runs on the CPU; `BRAIEN_WHISPER_DEVICE=mps` tries Apple's experimental Metal backend instead (it was slower on a MacBook, so it is not the default). `/doctor` shows what is installed, and `brain-selftest --mic` records five seconds, saves them as `brain-selftest-mic.wav` on the Desktop and shows what was understood.

## Speaking up on its own

Like JARVIS, Brain notices things and says so without being asked (macOS):

- **Battery:** a warning at 20%, and an urgent one at 10% while running on battery. Warnings reset once the charger is connected.
- **Standing up:** after an hour of continuous keyboard and mouse activity, “1 órája ülsz a gép előtt. Állj fel, nyújtózz egyet!” Five minutes away from the computer starts the count over.
- **Habits:** at 20:00, the habits not yet ticked off today, once a day.

Quiet hours (22:00–07:00 by default) and “Ne zavarj!” (“Ne zavarj két óráig”, `/mute 2h`) hold back everything except urgent notices; “zavarhatsz” or `/unmute` ends it. Reminders and timers you set yourself always ring. Adjust with `/quiet 23-6:30`, `/quiet off`, `/proactive sit 45`, `/proactive battery 15`, `/proactive habits 21:00`, or turn it all off with `/proactive off`. `/proactive` shows the current settings, which are stored in `settings.json`.

## Answers as they are written

When the chat model answers, the text appears word by word, and with `--voice` Brain starts speaking after the first sentence instead of waiting for the whole answer. The sentence splitter knows that “2026. december”, “24.,” “pl.” or “3.5” do not end a sentence. The model puts its tone marker at the start of the answer, so the voice already has the right delivery for the first sentence.

## Morning briefing, weather and calendar

“Mi vár ma rám?”, `/briefing` or the “Jó reggelt!” protocol gives one short, spoken-friendly summary: greeting, weather, today's events, open to-dos, today's reminders and habits still open. Anything not set up is simply left out.

- **Weather:** `/weather set Budapest` once, then “Milyen idő lesz ma?”, “Esni fog?”, “Milyen idő lesz holnap?” or `/weather [holnap]`. Weather comes from [Open-Meteo](https://open-meteo.com) (free, no API key). It is the only feature that contacts the internet by itself, and only after a location is set; only the coordinates are sent. `/weather off` forgets the location.
- **Calendar:** `/calendar set <link or file>` with your calendar's private iCal address (Google Calendar: *Settings → your calendar → Secret address in iCal format*; iCloud: share the calendar as a public link) or a downloaded `.ics` file. Then “Mi a programom ma?”, “Van holnap meetingem?” or `/calendar [holnap]`. Time zones, all-day, cancelled and moved events, exceptions and the common repeat rules are understood. Brain also says “10 perc múlva: …” before an event (`meeting_warn_minutes` in `settings.json`). The link is stored only in `settings.json` and shown masked.

## Long-term memory

Notes are Brain's long-term memory. “Jegyezd meg, hogy a húgom neve Anna” saves one; later “Hogy hívják a testvéremet?” finds it by meaning, not only by the same words, and the chat model gets the related notes as context. “Mit tudsz rólam?” lists them, and `/find` also searches by meaning when the exact words are not found.

Meaning-based search uses a local Ollama embedding model, `bge-m3` by default, which understands Hungarian:

```sh
ollama pull bge-m3
```

Set `BRAIEN_EMBED_MODEL` to use another model, or `off` to disable it. Without the model, or while Ollama is not running, Brain falls back to keyword search with rough Hungarian stemming. `/doctor` shows which mode is active. Note vectors are cached in `note_vectors.json` and stay on the computer.

## Smart home (Home Assistant)

Connect [Home Assistant](https://www.home-assistant.io) once:

1. In Home Assistant: *Profile → Security → Long-lived access tokens → Create token*.
2. Put the token in the `BRAIEN_HA_TOKEN` environment variable (for example in `~/.zshrc`). Brain never writes it to disk.
3. In Brain: `/home set http://homeassistant.local:8123`.

Then: “Kapcsold le a villanyt a nappaliban”, “Kapcsold fel a kávéfőzőt”, “Húzd fel a hálószoba redőnyt”, “Állítsd a nappali lámpát 40%-ra”, “Indítsd a mozi jelenetet”, “Mi van bekapcsolva?”, or `/home list`, `/home on NAME`, `/home off NAME`, `/home scene NAME`, `/home status [NAME]`. Devices are found by their Home Assistant names, Hungarian endings and all (“villanyt” matches a lamp). When two devices fit, Brain asks which one. Locks, alarm panels, garage doors and gates are never controlled, whoever asks.

## Looking at the screen

“Mi ez a hiba a képernyőn?”, “Mit látsz a képernyőn?” or `/look [question]` takes a screenshot of the main display, asks a local vision model about it, and deletes the picture right away. `/look ~/Képek/fotó.jpg ki van rajta?` works with an image file too. The first screenshot needs *System Settings → Privacy & Security → Screen Recording* permission for the terminal.

```sh
ollama pull qwen3-vl:4b
```

Set `BRAIEN_VISION_MODEL` to use another vision model (for example `qwen3-vl:8b` for better answers). Screenshots are only taken when you ask; if the chat model wants one, Brain asks first. Text in the picture is treated as data, never as instructions.

## JARVIS style

“Legyél olyan, mint Jarvis!” or `/profile persona jarvis` switches Brain to a polite, butler-like assistant with dry humour that calls you “uram” — in chat, in the start-up greeting and in protocols. “Ne legyél Jarvis” or `/profile persona default` switches back.

## Small extras

- **Habit statistics:** `/habit stats` or “Hogy állok a szokásaimmal?” shows the last 7 days as `■■□■■■■`, the current and longest streak, and the rate over the last 30 days. Forgot to tick yesterday? `/habit done AZONOSÍTÓ tegnap`.
- **Countdowns:** “Hány nap van még karácsonyig?”, “Hány nap múlva lesz húsvét?”, `/countdown 2027-06-15` or `/countdown június 15`. Brain knows Christmas, New Year's Eve, New Year, St. Nicholas Day, Valentine's Day, the Hungarian national holidays (március 15, augusztus 20, október 23), Mother's Day (first Sunday of May), Halloween, and calculates Easter and Pentecost for any year.
- **Decisions:** “Dobj két kockával”, `/roll 2d6`, “Fej vagy írás?”, `/coin`, “Sorsolj egy számot 1-től 90-ig”, and “Válassz: pizza, sushi vagy gyros” (or `/choose tea vagy kávé`).
- **Export:** `/export` or “Exportáld az adataimat” writes your profile, to-dos, habits, reminders and notes into one Markdown file on the Desktop (or in `BRAIEN_EXPORT_DIR`). Earlier exports are never overwritten.

When Brain starts, it greets you by name for the time of day and summarises open to-dos, today's reminders, and habits not yet ticked off.

Deleting is guarded: when the chat model wants to delete a note, to-do, habit or reminder, or forget a preference, Brain first shows exactly what would be removed and asks “igen/nem”. Nothing is deleted until you answer yes. Slash commands such as `/delete AZONOSÍTÓ` still act immediately, because you typed them yourself. Pending reminders are stored locally in `reminders.json` and checked while Brain is running; an overdue reminder is delivered when Brain is launched again.

## Smoke test: what works on this computer?

One command checks everything that can be checked on your machine and saves a report (on the Desktop) that you can share:

```sh
brain-selftest            # or: PYTHONPATH=src .venv/bin/python -m braien.selftest
```

It runs the unit tests, the built-in phrases and the local stores, then talks to Ollama (chat model, streaming, tool calling, the `bge-m3` memory model, the vision model), reads the Mac's battery, idle time, volume and Shortcuts list, checks the voice packages and microphone, and finally weather, calendar and Home Assistant if they are set up. Each line is ✓, ⚠, ✗ or – (skipped), and the end lists what to do about the problems.

It is safe to run any time: notes, to-dos, reminders, habits and settings are never touched (the stores are tried in a temporary folder), and on the Mac it only reads — it does not change the volume, open apps or switch anything in Home Assistant. Live tests that make noise or take a picture run only when asked: `--speak` (says one sentence), `--mic` (records four seconds and transcribes them), `--screen` (one screenshot for the vision model, deleted afterwards), or `--full` for all three. `--offline` skips the internet checks.

## VS Code and tests

The workspace settings add `src` to Python imports, configure unittest discovery, and load `.env.example` for Python runs. Select the repository's `.venv` interpreter in VS Code, then use **Testing: Refresh Tests** or run the suite in a new integrated terminal:

```sh
PYTHONPATH=src .venv/bin/python -m unittest discover -s tests -v
```

To run the current source tree from that terminal, use `PYTHONPATH=src .venv/bin/python -m braien.main` (add `--voice` to speak replies).

All data files live in one folder (on macOS `~/Library/Application Support/Brain`). Set `BRAIEN_DATA_DIR` to move all of them, or `BRAIEN_NOTES_PATH`, `BRAIEN_TODOS_PATH`, `BRAIEN_HABITS_PATH`, `BRAIEN_PROFILE_PATH` or `BRAIEN_REMINDERS_PATH` to move one file.

Set `BRAIEN_MODEL` to choose a default model, or run `brain --model qwen3.5:2b` to override it for one launch. Set `BRAIEN_OLLAMA_HOST` (or Ollama's standard `OLLAMA_HOST`) to use a different local server address.

On macOS, run `brain --voice` to hear Brain's responses in Hungarian with the local male Imre voice. The voice says “Brájen” for the written name “Brain”. Set `BRAIEN_VOICE_DIR` or `BRAIEN_VOICE` to use another local voice model. Piper runs locally and sends no speech text to a cloud service.

## Architecture

- `core/contracts.py`: response, tool-call, brain, and tool interfaces
- `core/application.py`: coordinates a brain response with an allowed tool
- `core/focus_timer.py`: runs one cancellable local countdown at a time
- `core/pomodoro.py`: alternates automatic work and break intervals
- `tools/reminders.py`: stores and delivers local reminders
- `tools/habits.py`: stores daily habit check-ins and calculates current streaks
- `core/tools.py`: allowlist of explicitly registered tools; marks destructive tools that need a yes
- `core/when.py`: understands Hungarian and English clock times and day names (“holnap 9-kor”)
- `core/storage.py`: shared data folder and atomic JSON writes for every local store
- `core/greeting.py`: time-of-day greeting and daily summary shown at launch
- `selftest.py`: the `brain-selftest` smoke test
- `core/protocols.py`: protocol definitions, validation and the step runner
- `core/briefing.py`: the morning briefing
- `core/memory.py`: meaning-based note search with a keyword fallback
- `tools/home.py`: Home Assistant devices by name, with locks, alarms and gates excluded
- `tools/vision.py`: screenshots and image files described by a local vision model
- `tools/weather.py`: Open-Meteo weather for the chosen location
- `tools/calendar_feed.py`: iCalendar parsing, today/tomorrow events and the meeting heads-up
- `core/proactive.py`: background monitor, quiet hours and the battery, sitting and habit sensors
- `core/settings.py`: validated app settings (`settings.json`)
- `speech/streaming.py`: sentence splitter, tone-marker filter and background speech queue
- `speech/listen.py`: speech capture, wake word, Whisper transcription, follow-up window and barge-in
- `tools/mac.py`: allow-listed macOS controls (apps, volume, music, Shortcuts)
- `tools/countdown.py`: days until holidays (with Easter calculation) or any date
- `tools/chance.py`: dice, coin flip, random number, and picking between options
- `tools/export.py`: one-file Markdown export of all local data
- `brain/simple.py`: handles built-in commands and routes other messages to the chat brain
- `brain/ollama.py`: local Ollama chat integration with bounded session history
- `speech/piper.py`: local speech output using Piper's Hungarian male voice
- `tools`: notes, to-dos, timers, and other actions Brain may perform when registered by the application
- `tools/profile.py`: explicit local name, response-style, and language preferences

Brain can answer date and time questions, calculate basic arithmetic, and save, search, list, or delete notes, to-dos, and habits. Notes, to-dos, habits, and profile preferences change only after an explicit request; on macOS they stay in `~/Library/Application Support/Brain/notes.json`, `todos.json`, `habits.json`, and `profile.json`. Habit completion uses the computer's local date; repeated check-ins on one day do not inflate the streak. Focus timers last only while the program is running. Conversation history is session-only. The calculator parses arithmetic expressions and does not evaluate Python code.

Brain uses the local Ollama server by default; it does not sign in to a cloud service or send prompts to one. The only other requests are the optional weather lookup, calendar link and Home Assistant address you set up yourself. It does not execute arbitrary shell commands; the macOS controls only run fixed `open`, `osascript` and `shortcuts` commands. The optional Piper engine is GPL-3.0-or-later; the `hu_HU-imre-medium` voice model is CC0.
