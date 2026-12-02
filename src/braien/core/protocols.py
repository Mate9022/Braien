"""Protocols: one phrase ("munka mód", "jó éjt") that runs several steps in order.

A step is one of:
  {"say": "Jó éjt, {name}!"}                              – a sentence Brain says
  {"tool": "set_volume", "arguments": {"level": 30}}      – a registered tool
  {"command": "/pomodoro start 25m 5m 4"}                 – a built-in slash command

Protocols live in ``protocols.json`` in Brain's data folder; until that file exists
the built-in defaults below are used. Steps may never delete anything, need a
confirmation, or start another protocol.
"""

import copy
import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from braien.core.storage import data_path, write_json_atomic
from braien.core.tools import ToolRegistry


MAX_STEPS = 20
MAX_PROTOCOLS = 50
FORBIDDEN_TOOLS = {"run_protocol", "export_data"}
FORBIDDEN_COMMANDS = {"/protocol", "/protokoll", "/clear", "/delete", "/export"}

# Replies of built-in commands that mean the step did not happen.
_FAILURE_PREFIXES = (
    "Nem indítottam",
    "Nem állítottam",
    "Nem sikerült",
    "Nem szundiztattam",
    "Nem dobtam",
    "Használat",
    "Pomodoro fut",
    "Ez a művelet nincs engedélyezve",
)

DEFAULT_PROTOCOLS: list[dict[str, object]] = [
    {
        "name": "munka mód",
        "aliases": ["munka", "munkamód", "dolgozzunk", "work mode"],
        "description": "Fókusz: halk zene, VS Code, Pomodoro, teendők.",
        "steps": [
            {"say": "Munka mód indul. Koncentráljunk, {name}."},
            {"tool": "set_volume", "arguments": {"level": 30}},
            {"tool": "open_app", "arguments": {"app": "Visual Studio Code"}},
            {"command": "/pomodoro start 25m 5m 4"},
            {"command": "/todo"},
        ],
    },
    {
        "name": "szünet",
        "aliases": ["pihenő", "break", "szünet mód"],
        "description": "Zene és Pomodoro le, 10 perces időzítő.",
        "steps": [
            {"tool": "media_control", "arguments": {"action": "pause"}},
            {"command": "/pomodoro stop"},
            {"command": "/timer 10m"},
            {"say": "Tíz perc szünet. Állj fel, igyál egy pohár vizet."},
        ],
    },
    {
        "name": "jó reggelt",
        "aliases": ["reggel", "reggeli protokoll", "good morning"],
        "description": "A mai nap áttekintése és a szokások.",
        "steps": [
            {"say": "Jó reggelt, {name}! Íme a mai nap."},
            {"command": "/today"},
            {"command": "/habit stats"},
        ],
    },
    {
        "name": "jó éjt",
        "aliases": ["jó éjszakát", "jóéjt", "alvás", "good night"],
        "description": "Zene le, hangerő halkra, holnapi teendők és emlékeztetők.",
        "steps": [
            {"tool": "media_control", "arguments": {"action": "pause"}},
            {"tool": "set_volume", "arguments": {"level": 15}},
            {"command": "/todo"},
            {"command": "/reminders"},
            {"say": "Jó éjt, {name}! Holnap is itt leszek."},
        ],
    },
]

_LEADING = re.compile(
    r"^(?:(?:brain|braien|jarvis)\s*,?\s*)?"
    r"(?:(?:indítsd|indítsd el|indíts|kapcsold be|aktiváld|jöhet|futtasd|start|run|activate)"
    r"(?:\s+(?:el|a|az|the))*\s+)?",
)
_TRAILING = re.compile(r"\s*(?:,\s*(?:brain|braien|jarvis))?\s*$")
_SUFFIX = re.compile(r"\s+(?:protokoll|protokollt|protocol)$")


def normalize(text: str) -> str:
    """Reduce "Brain, indítsd el a munka módot!" to "munka mód"."""
    cleaned = re.sub(r"\s+", " ", text.casefold()).strip(" .,!?:;")
    cleaned = _TRAILING.sub("", cleaned)
    cleaned = _LEADING.sub("", cleaned, count=1)
    cleaned = _SUFFIX.sub("", cleaned)
    if cleaned.endswith(" módot"):
        cleaned = cleaned[: -len("módot")] + "mód"
    return cleaned.strip()


@dataclass
class Protocol:
    name: str
    aliases: list[str] = field(default_factory=list)
    description: str = ""
    steps: list[dict[str, object]] = field(default_factory=list)


def default_protocols_path() -> Path:
    return data_path("protocols.json", "BRAIEN_PROTOCOLS_PATH")


class ProtocolStore:
    """Loads protocols from JSON (or the defaults) and validates every step."""

    def __init__(self, tools: ToolRegistry, path: Path | None = None) -> None:
        self._tools = tools
        self.path = path or default_protocols_path()

    def raw(self) -> list[dict[str, object]]:
        if not self.path.exists():
            return copy.deepcopy(DEFAULT_PROTOCOLS)
        data = json.loads(self.path.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            raise ValueError("A protocols.json egy lista legyen.")
        return data[:MAX_PROTOCOLS]

    def load(self) -> tuple[list[Protocol], list[str]]:
        """Return the valid protocols and a list of problems with the invalid ones."""
        protocols: list[Protocol] = []
        problems: list[str] = []
        seen: set[str] = set()
        for index, item in enumerate(self.raw(), start=1):
            try:
                protocol = self._validate(item)
            except ValueError as error:
                label = item.get("name") if isinstance(item, dict) else None
                problems.append(f"{label or f'{index}. protokoll'}: {error}")
                continue
            keys = {normalize(protocol.name), *(normalize(alias) for alias in protocol.aliases)}
            clash = keys & seen
            if clash:
                problems.append(f"{protocol.name}: a(z) „{sorted(clash)[0]}” név már foglalt.")
                continue
            seen |= keys
            protocols.append(protocol)
        return protocols, problems

    def ensure_file(self) -> Path:
        """Write the defaults to disk so the user can edit them."""
        if not self.path.exists():
            write_json_atomic(self.path, DEFAULT_PROTOCOLS)
        return self.path

    def find(self, text: str) -> Protocol | None:
        wanted = normalize(text)
        if not wanted:
            return None
        try:
            protocols, _ = self.load()
        except (OSError, ValueError):
            return None
        for protocol in protocols:
            if wanted in {normalize(protocol.name), *(normalize(alias) for alias in protocol.aliases)}:
                return protocol
        return None

    def _validate(self, item: object) -> Protocol:
        if not isinstance(item, dict):
            raise ValueError("objektum legyen.")
        name = item.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("hiányzik a neve.")
        aliases = item.get("aliases", [])
        if not isinstance(aliases, list) or not all(isinstance(alias, str) for alias in aliases):
            raise ValueError("az aliases szövegek listája legyen.")
        description = item.get("description", "")
        if not isinstance(description, str):
            raise ValueError("a description szöveg legyen.")
        steps = item.get("steps")
        if not isinstance(steps, list) or not steps:
            raise ValueError("legalább egy lépés kell.")
        if len(steps) > MAX_STEPS:
            raise ValueError(f"legfeljebb {MAX_STEPS} lépése lehet.")
        for number, step in enumerate(steps, start=1):
            self._validate_step(step, number)
        return Protocol(name.strip(), [alias.strip() for alias in aliases if alias.strip()], description, steps)

    def _validate_step(self, step: object, number: int) -> None:
        if not isinstance(step, dict):
            raise ValueError(f"a(z) {number}. lépés objektum legyen.")
        kinds = [key for key in ("say", "tool", "command") if key in step]
        if len(kinds) != 1:
            raise ValueError(f"a(z) {number}. lépés pontosan egy say, tool vagy command legyen.")
        kind = kinds[0]
        value = step[kind]
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"a(z) {number}. lépés {kind} értéke hiányzik.")
        if kind == "tool":
            if value in FORBIDDEN_TOOLS or self._tools.get(value) is None:
                raise ValueError(f"a(z) {number}. lépés ismeretlen vagy tiltott eszközt hív: {value}.")
            if self._tools.requires_confirmation(value):
                raise ValueError(f"a(z) {number}. lépés törlő eszközt hívna ({value}), ez nem engedélyezett.")
            arguments = step.get("arguments", {})
            if not isinstance(arguments, dict):
                raise ValueError(f"a(z) {number}. lépés arguments mezője objektum legyen.")
        if kind == "command":
            command = value.split(maxsplit=1)[0].casefold()
            if not command.startswith("/") or command in FORBIDDEN_COMMANDS:
                raise ValueError(f"a(z) {number}. lépés tiltott parancsot futtatna: {command}.")


class ProtocolRunner:
    def __init__(
        self,
        store: ProtocolStore,
        tools: ToolRegistry,
        dispatch: Callable[[str], str | None],
        name: Callable[[], str | None] = lambda: None,
    ) -> None:
        self._store = store
        self._tools = tools
        self._dispatch = dispatch
        self._name = name

    def run(self, protocol_name: str) -> str:
        protocol = self._store.find(protocol_name)
        if protocol is None:
            return f"Nem ismerek ilyen protokollt: {protocol_name}. A listát a /protocol mutatja."
        lines = [f"▶ {protocol.name.capitalize()} protokoll"]
        succeeded = 0
        actions = 0
        for step in protocol.steps:
            if "say" in step:
                lines.append(self._personalise(str(step["say"])))
                continue
            actions += 1
            ok, text = self._run_step(step)
            succeeded += ok
            lines.append(f"{'✓' if ok else '✗'} {text}")
        if actions:
            summary = "Minden lépés kész." if succeeded == actions else f"{succeeded}/{actions} lépés sikerült."
            lines.append(summary)
        return "\n".join(lines)

    def _run_step(self, step: Mapping[str, object]) -> tuple[bool, str]:
        if "tool" in step:
            tool = self._tools.get(str(step["tool"]))
            if tool is None:
                return False, f"Nincs ilyen eszköz: {step['tool']}."
            arguments = step.get("arguments", {})
            try:
                return True, tool.execute(arguments if isinstance(arguments, Mapping) else {})
            except (ArithmeticError, KeyError, OSError, TypeError, ValueError) as error:
                return False, str(error)
        command = str(step["command"])
        result = self._dispatch(command)
        if result is None:
            return False, f"Ismeretlen parancs: {command}."
        failed = result.startswith(_FAILURE_PREFIXES)
        return not failed, result

    def _personalise(self, text: str) -> str:
        name = self._name()
        if name:
            return text.replace("{name}", name)
        return re.sub(r",?\s*\{name\}", "", text)

    def edit_path(self) -> Path:
        return self._store.ensure_file()

    def describe(self) -> str:
        try:
            protocols, problems = self._store.load()
        except (OSError, ValueError) as error:
            return f"Nem tudtam beolvasni a protokollokat: {error}"
        lines = ["Protokollok:"]
        for protocol in protocols:
            aliases = f" (más néven: {', '.join(protocol.aliases)})" if protocol.aliases else ""
            lines.append(f"• {protocol.name}{aliases} – {protocol.description or f'{len(protocol.steps)} lépés'}")
        if problems:
            lines.append("Hibás, ezért kihagyott protokollok:")
            lines += [f"✗ {problem}" for problem in problems]
        source = "saját fájl" if self._store.path.exists() else "beépített alapértékek"
        lines.append(f"Forrás: {source}. Szerkesztés: /protocol edit")
        return "\n".join(lines)


class RunProtocolTool:
    name = "run_protocol"
    description = (
        "Lefuttat egy elmentett protokollt (több lépést egymás után), például "
        "'munka mód', 'szünet', 'jó reggelt' vagy 'jó éjt'. Csak kifejezett kérésre."
    )
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {"name": {"type": "string", "maxLength": 60}},
        "required": ["name"],
        "additionalProperties": False,
    }
    # The chat model may only propose a protocol; the user confirms it.
    requires_confirmation = True

    def __init__(self, runner: ProtocolRunner) -> None:
        self._runner = runner

    def confirmation_question(self, arguments: Mapping[str, object]) -> str:
        return f"Elindítsam a(z) „{arguments.get('name', '')}” protokollt? (igen/nem)"

    def execute(self, arguments: Mapping[str, object]) -> str:
        name = arguments.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Add meg a protokoll nevét.")
        return self._runner.run(name)
