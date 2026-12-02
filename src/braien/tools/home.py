"""Smart home control through Home Assistant's REST API.

Set the address once with `/home set http://homeassistant.local:8123` and put a
long-lived access token (Home Assistant → Profile → Security) in the
BRAIEN_HA_TOKEN environment variable. The token is never written to disk.

For safety, locks, alarm panels, garage doors and gates are never touched.
"""

import json
import os
import time as clock
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from braien.core.memory import keywords
from braien.core.settings import SettingsStore


Request = Callable[[str, str, str, Mapping[str, object] | None], object]
CACHE_SECONDS = 30
CONTROLLABLE = {"light", "switch", "fan", "cover", "media_player", "input_boolean", "scene", "script", "climate"}
FORBIDDEN_DOMAINS = {"lock", "alarm_control_panel"}
FORBIDDEN_COVER_CLASSES = {"garage", "gate", "door"}
_SYNONYMS = {
    "villa": "lampa",  # villany, villanyt
    "feny": "lampa",  # fény, fényt
    "vilag": "lampa",  # világítás
    "light": "lampa",
    "lamp": "lampa",
    "redon": "redon",
    "rolo": "redon",  # roló
    "blind": "redon",
    "zene": "hangs",  # zene → hangszóró
    "tevet": "tevek",
    "tevek": "tevek",
}
_ACTIONS = {
    "on": {"cover": "open_cover", "scene": "turn_on", "script": "turn_on", "default": "turn_on"},
    "off": {"cover": "close_cover", "default": "turn_off"},
    "toggle": {"cover": "toggle", "default": "toggle"},
    "open": {"cover": "open_cover", "default": "turn_on"},
    "close": {"cover": "close_cover", "default": "turn_off"},
}
_DONE = {"on": "Bekapcsoltam", "off": "Kikapcsoltam", "toggle": "Átkapcsoltam", "open": "Kinyitottam", "close": "Becsuktam"}
_STATE_WORDS = {"on": "be van kapcsolva", "off": "ki van kapcsolva", "open": "nyitva", "closed": "zárva",
                "playing": "lejátszik", "paused": "szünetel", "idle": "tétlen", "unavailable": "nem elérhető"}


@dataclass(frozen=True)
class Entity:
    entity_id: str
    name: str
    state: str
    attributes: Mapping[str, object]

    @property
    def domain(self) -> str:
        return self.entity_id.split(".", 1)[0]


def http_request(method: str, url: str, token: str, body: Mapping[str, object] | None) -> object:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            raw = response.read().decode("utf-8")
    except urllib.error.HTTPError as error:
        if error.code == 401:
            raise ValueError("A Home Assistant elutasította a tokent (401). Ellenőrizd a BRAIEN_HA_TOKEN-t.") from error
        raise ValueError(f"A Home Assistant hibát jelzett ({error.code}).") from error
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise ValueError("Nem érem el a Home Assistantot. Fut, és jó a cím?") from error
    return json.loads(raw) if raw else None


def _words(text: str) -> set[str]:
    found = set()
    for word in keywords(text):
        found.add(_SYNONYMS.get(word, word))
    return found


def is_allowed(entity: Entity) -> bool:
    if entity.domain in FORBIDDEN_DOMAINS or entity.domain not in CONTROLLABLE:
        return False
    if entity.domain == "cover" and entity.attributes.get("device_class") in FORBIDDEN_COVER_CLASSES:
        return False
    return True


class HomeAssistant:
    def __init__(
        self,
        settings: SettingsStore,
        request: Request = http_request,
        token: Callable[[], str | None] = lambda: os.environ.get("BRAIEN_HA_TOKEN"),
        monotonic: Callable[[], float] = clock.monotonic,
    ) -> None:
        self._settings = settings
        self._request = request
        self._token = token
        self._monotonic = monotonic
        self._cache: tuple[float, list[Entity]] | None = None

    # --- setup -------------------------------------------------------------------

    def url(self) -> str:
        return str(self._settings.get("home_assistant_url") or "")

    def _credentials(self) -> tuple[str, str]:
        url, token = self.url(), self._token()
        if not url:
            raise ValueError("Még nincs Home Assistant. Állítsd be így: /home set http://homeassistant.local:8123")
        if not token:
            raise ValueError(
                "Hiányzik a token. A Home Assistantban: Profil → Biztonság → Hosszú élettartamú hozzáférési "
                "token, majd tedd a BRAIEN_HA_TOKEN környezeti változóba."
            )
        return url.rstrip("/"), token

    def set_url(self, url: str) -> str:
        clean = url.strip().rstrip("/")
        if not clean.startswith(("http://", "https://")):
            raise ValueError("A cím http:// vagy https:// kezdetű legyen.")
        self._settings.set("home_assistant_url", clean)
        self._cache = None
        try:
            _, token = self._credentials()
            answer = self._request("GET", f"{clean}/api/", token, None)
        except ValueError as error:
            return f"Elmentettem a címet ({clean}), de: {error}"
        ok = isinstance(answer, dict) and answer.get("message") == "API running."
        return f"Kapcsolódtam a Home Assistanthoz: {clean}." if ok else f"Elmentettem a címet: {clean}."

    # --- reading -----------------------------------------------------------------

    def entities(self) -> list[Entity]:
        if self._cache is not None and self._monotonic() - self._cache[0] < CACHE_SECONDS:
            return self._cache[1]
        url, token = self._credentials()
        data = self._request("GET", f"{url}/api/states", token, None)
        if not isinstance(data, list):
            raise ValueError("Érthetetlen választ kaptam a Home Assistanttól.")
        entities = [
            Entity(
                str(item["entity_id"]),
                str((item.get("attributes") or {}).get("friendly_name") or item["entity_id"]),
                str(item.get("state", "")),
                item.get("attributes") or {},
            )
            for item in data
            if isinstance(item, dict) and isinstance(item.get("entity_id"), str)
        ]
        self._cache = (self._monotonic(), entities)
        return entities

    def find(self, target: str, domains: Sequence[str] | None = None) -> Entity:
        """The one entity the words name, or a ValueError that says what to try."""
        wanted = _words(target)
        if not wanted:
            raise ValueError("Melyik eszközre gondolsz?")
        candidates = [
            entity for entity in self.entities()
            if (domains is None or entity.domain in domains)
        ]
        scored: list[tuple[float, Entity]] = []
        for entity in candidates:
            names = _words(entity.name) | _words(entity.entity_id.split(".", 1)[1].replace("_", " "))
            if entity.domain == "light":
                names.add("lampa")
            hits = len(wanted & names)
            if hits:
                # Share of the entity's own name that was mentioned, then how much of the request it covers.
                scored.append((hits / max(1, len(_words(entity.name))) + hits / len(wanted), entity))
        if not scored:
            raise ValueError(f"Nem találok ilyen eszközt: {target}.")
        scored.sort(key=lambda pair: pair[0], reverse=True)
        best_score, best = scored[0]
        ties = [entity for score, entity in scored if abs(score - best_score) < 1e-9]
        if len(ties) > 1:
            names = ", ".join(entity.name for entity in ties[:5])
            raise ValueError(f"Több eszköz is illik rá: {names}. Melyikre gondolsz?")
        return best

    # --- acting ------------------------------------------------------------------

    def act(self, target: str, action: str, brightness: int | None = None) -> str:
        if action not in _ACTIONS:
            raise ValueError("A művelet on, off, toggle, open vagy close lehet.")
        domains = ["scene", "script"] if action == "on" and _is_scene_request(target) else None
        entity = self.find(target, domains)
        if not is_allowed(entity):
            if entity.domain in FORBIDDEN_DOMAINS or entity.domain == "cover":
                raise ValueError(f"Biztonsági okból a(z) {entity.name} eszközt nem kezelem (zár, riasztó, kapu).")
            raise ValueError(f"A(z) {entity.name} eszközt nem tudom kapcsolni.")
        service = _ACTIONS[action].get(entity.domain, _ACTIONS[action]["default"])
        body: dict[str, object] = {"entity_id": entity.entity_id}
        if brightness is not None:
            if entity.domain != "light" or not 1 <= brightness <= 100:
                raise ValueError("Fényerőt 1 és 100% között, csak lámpánál tudok állítani.")
            body["brightness_pct"] = brightness
            service = "turn_on"
        url, token = self._credentials()
        self._request("POST", f"{url}/api/services/{entity.domain}/{service}", token, body)
        self._cache = None
        if brightness is not None:
            return f"{entity.name}: fényerő {brightness}%."
        if entity.domain in {"scene", "script"}:
            return f"Elindítottam: {entity.name}."
        return f"{_DONE[action]}: {entity.name}."

    def status(self, target: str) -> str:
        entity = self.find(target)
        unit = entity.attributes.get("unit_of_measurement")
        if isinstance(unit, str):
            return f"{entity.name}: {entity.state} {unit}."
        return f"{entity.name}: {_STATE_WORDS.get(entity.state, entity.state)}."

    def overview(self) -> str:
        on = [entity.name for entity in self.entities() if entity.domain in {"light", "switch", "fan"} and entity.state == "on"]
        if not on:
            return "Most minden lámpa és kapcsoló ki van kapcsolva."
        return "Be van kapcsolva: " + ", ".join(on[:10]) + (f" és még {len(on) - 10}" if len(on) > 10 else "") + "."


def _is_scene_request(target: str) -> bool:
    lowered = target.casefold()
    return any(word in lowered for word in ("jelenet", "scene", "hangulat", "szkript", "script", "mód"))


class HomeControlTool:
    name = "home_control"
    description = (
        "Okosotthon-eszközt kapcsol a Home Assistanton: lámpa, kapcsoló, ventilátor, redőny, "
        "hangszóró, jelenet. A target az eszköz neve a felhasználó szavaival."
    )
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {
            "target": {"type": "string", "maxLength": 80},
            "action": {"type": "string", "enum": list(_ACTIONS)},
            "brightness": {"type": "integer", "minimum": 1, "maximum": 100},
        },
        "required": ["target", "action"],
        "additionalProperties": False,
    }

    def __init__(self, home: HomeAssistant) -> None:
        self._home = home

    def execute(self, arguments: Mapping[str, object]) -> str:
        target, action = arguments.get("target"), arguments.get("action")
        brightness = arguments.get("brightness")
        if not isinstance(target, str) or not isinstance(action, str):
            raise ValueError("Add meg az eszközt és a műveletet.")
        if brightness is not None and (isinstance(brightness, bool) or not isinstance(brightness, int)):
            raise ValueError("A fényerő egész szám legyen.")
        try:
            return self._home.act(target, action, brightness)  # type: ignore[arg-type]
        except ValueError as error:
            return str(error)


class HomeStatusTool:
    name = "home_status"
    description = "Megmondja egy okosotthon-eszköz vagy érzékelő állapotát (például hőmérséklet, lámpa)."
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {"target": {"type": "string", "maxLength": 80}},
        "additionalProperties": False,
    }

    def __init__(self, home: HomeAssistant) -> None:
        self._home = home

    def execute(self, arguments: Mapping[str, object]) -> str:
        target = arguments.get("target")
        try:
            if isinstance(target, str) and target.strip():
                return self._home.status(target)
            return self._home.overview()
        except ValueError as error:
            return str(error)
