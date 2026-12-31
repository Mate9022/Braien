"""A small, allow-listed set of macOS controls: apps, volume, music and Shortcuts.

Nothing here runs an arbitrary shell command. Every action builds a fixed argument
list for ``open``, ``osascript`` or ``shortcuts``, and user-supplied names are
validated so they cannot change the meaning of the command.
"""

import re
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence


Runner = Callable[[Sequence[str]], str]

_APP_NAME = re.compile(r"^[\w .&+'()-]{1,60}$")
_SHORTCUT_NAME = re.compile(r"^[^\x00-\x1f\"\\]{1,80}$")
_PLAYERS = ("Music", "Spotify")
_MEDIA_ACTIONS = {
    "play": ("play", "Elindítottam a zenét"),
    "pause": ("pause", "Megállítottam a zenét"),
    "toggle": ("playpause", "Váltottam a lejátszás és a szünet között"),
    "next": ("next track", "Következő szám"),
    "previous": ("previous track", "Előző szám"),
}


def run_command(arguments: Sequence[str]) -> str:
    """Run one fixed command without a shell and return its output."""
    try:
        completed = subprocess.run(
            list(arguments),
            capture_output=True,
            text=True,
            timeout=15,
            check=True,
        )
    except FileNotFoundError as error:
        raise ValueError(f"Nem található a(z) {arguments[0]} program.") from error
    except subprocess.TimeoutExpired as error:
        raise ValueError("A művelet túl sokáig tartott.") from error
    except subprocess.CalledProcessError as error:
        detail = (error.stderr or error.stdout or "").strip().splitlines()
        raise ValueError(detail[-1] if detail else "A macOS hibát jelzett.") from error
    return completed.stdout.strip()


class MacController:
    def __init__(self, runner: Runner = run_command, platform: str = sys.platform) -> None:
        self._runner = runner
        self._platform = platform

    def _require_macos(self) -> None:
        if self._platform != "darwin":
            raise ValueError("Ez a művelet csak macOS-en működik.")

    def open_app(self, app: str) -> str:
        self._require_macos()
        name = app.strip()
        if not _APP_NAME.fullmatch(name):
            raise ValueError("Az alkalmazás neve csak betűket, számokat és szóközt tartalmazhat.")
        try:
            self._runner(["open", "-a", name])
        except ValueError as error:
            raise ValueError(f"Nem találtam ilyen alkalmazást: {name}.") from error
        return f"Megnyitottam: {name}."

    def set_volume(self, level: int) -> str:
        self._require_macos()
        if isinstance(level, bool) or not isinstance(level, int) or not 0 <= level <= 100:
            raise ValueError("A hangerő 0 és 100 közötti egész szám legyen.")
        self._runner(["osascript", "-e", f"set volume output volume {level}"])
        return f"Hangerő: {level}%."

    def media(self, action: str, player: str = "Music") -> str:
        self._require_macos()
        if action not in _MEDIA_ACTIONS:
            raise ValueError("A zenevezérlés play, pause, toggle, next vagy previous lehet.")
        if player not in _PLAYERS:
            raise ValueError("A lejátszó Music vagy Spotify lehet.")
        verb, message = _MEDIA_ACTIONS[action]
        # Only talk to a player that is already running, so "pause" never launches it.
        script = (
            f'if application "{player}" is running then '
            f'tell application "{player}" to {verb}'
        )
        self._runner(["osascript", "-e", script])
        return f"{message} ({player})."

    def run_shortcut(self, name: str) -> str:
        self._require_macos()
        clean = name.strip()
        if not _SHORTCUT_NAME.fullmatch(clean):
            raise ValueError("A parancs neve hiányzik vagy érvénytelen.")
        try:
            self._runner(["shortcuts", "run", clean])
        except ValueError as error:
            raise ValueError(f"Nem sikerült futtatni a(z) „{clean}” parancsot: {error}") from error
        return f"Lefuttattam a(z) „{clean}” parancsot."


class OpenAppTool:
    name = "open_app"
    description = "Megnyit egy telepített macOS-alkalmazást a neve alapján, például Safari vagy Notes."
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {"app": {"type": "string", "maxLength": 60}},
        "required": ["app"],
        "additionalProperties": False,
    }

    def __init__(self, controller: MacController) -> None:
        self._controller = controller

    def execute(self, arguments: Mapping[str, object]) -> str:
        app = arguments.get("app")
        if not isinstance(app, str):
            raise ValueError("Add meg az alkalmazás nevét.")
        return self._controller.open_app(app)


class SetVolumeTool:
    name = "set_volume"
    description = "Beállítja a Mac hangerejét 0 és 100 között."
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {"level": {"type": "integer", "minimum": 0, "maximum": 100}},
        "required": ["level"],
        "additionalProperties": False,
    }

    def __init__(self, controller: MacController) -> None:
        self._controller = controller

    def execute(self, arguments: Mapping[str, object]) -> str:
        level = arguments.get("level")
        if not isinstance(level, int):
            raise ValueError("A hangerő egész szám legyen.")
        return self._controller.set_volume(level)


class MediaControlTool:
    name = "media_control"
    description = "Zenét indít, megállít vagy léptet a Music vagy a Spotify alkalmazásban."
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": list(_MEDIA_ACTIONS)},
            "player": {"type": "string", "enum": list(_PLAYERS)},
        },
        "required": ["action"],
        "additionalProperties": False,
    }

    def __init__(self, controller: MacController) -> None:
        self._controller = controller

    def execute(self, arguments: Mapping[str, object]) -> str:
        action = arguments.get("action")
        player = arguments.get("player", "Music")
        if not isinstance(action, str) or not isinstance(player, str):
            raise ValueError("Add meg a zenevezérlés műveletét.")
        return self._controller.media(action, player)


class RunShortcutTool:
    name = "run_shortcut"
    description = (
        "Lefuttatja a felhasználó egyik saját macOS-parancsát (Shortcuts) a neve alapján, "
        "például egy Ne zavarjanak módot bekapcsoló parancsot."
    )
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {"name": {"type": "string", "maxLength": 80}},
        "required": ["name"],
        "additionalProperties": False,
    }

    def __init__(self, controller: MacController) -> None:
        self._controller = controller

    def execute(self, arguments: Mapping[str, object]) -> str:
        name = arguments.get("name")
        if not isinstance(name, str):
            raise ValueError("Add meg a parancs nevét.")
        return self._controller.run_shortcut(name)
