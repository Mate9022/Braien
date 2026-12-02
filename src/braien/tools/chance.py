"""Small decision helpers: dice, coin flips, random numbers and picking an option."""

import random
import re
from collections.abc import Mapping, Sequence


MAX_DICE = 20
MAX_SIDES = 1000
MAX_OPTIONS = 20
_DICE_NOTATION = re.compile(r"(\d*)\s*[dk]\s*(\d+)", re.IGNORECASE)
_OPTION_SPLIT = re.compile(r"\s*(?:,|;|/|\bvagy\b|\bor\b)\s*", re.IGNORECASE)


def parse_dice(notation: str) -> tuple[int, int]:
    """Parse "2d6", "d20", "3k6" (Hungarian k for kocka) or a bare "6" into (count, sides)."""
    raw = notation.strip()
    if not raw:
        return 1, 6
    if raw.isdecimal():
        return 1, int(raw)
    match = _DICE_NOTATION.fullmatch(raw)
    if not match:
        raise ValueError("Használj például 2d6 vagy d20 formátumot.")
    count = int(match.group(1) or 1)
    return count, int(match.group(2))


def split_options(text: str) -> list[str]:
    """Split "pizza, sushi vagy gyros" into ["pizza", "sushi", "gyros"]."""
    parts = [part.strip(" .!?\"'„”") for part in _OPTION_SPLIT.split(text)]
    options: list[str] = []
    for part in parts:
        if part and part.casefold() not in {option.casefold() for option in options}:
            options.append(part)
    return options


class RollDiceTool:
    name = "roll_dice"
    description = "Dob egy vagy több dobókockával (alapból egy hatoldalúval)."
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {
            "count": {"type": "integer", "minimum": 1, "maximum": MAX_DICE},
            "sides": {"type": "integer", "minimum": 2, "maximum": MAX_SIDES},
        },
        "additionalProperties": False,
    }

    def __init__(self, rng: random.Random | None = None) -> None:
        self._rng = rng or random.SystemRandom()

    def execute(self, arguments: Mapping[str, object]) -> str:
        count = arguments.get("count", 1)
        sides = arguments.get("sides", 6)
        if not isinstance(count, int) or not isinstance(sides, int) or isinstance(count, bool):
            raise ValueError("A kockák száma és oldalszáma egész szám legyen.")
        if not 1 <= count <= MAX_DICE:
            raise ValueError(f"Egyszerre 1–{MAX_DICE} kockával dobhatok.")
        if not 2 <= sides <= MAX_SIDES:
            raise ValueError(f"A kocka 2–{MAX_SIDES} oldalú lehet.")
        rolls = [self._rng.randint(1, sides) for _ in range(count)]
        die = f"{sides} oldalú kockával" if sides != 6 else "kockával"
        if count == 1:
            return f"🎲 Dobtam egy {die}: {rolls[0]}."
        listed = ", ".join(str(value) for value in rolls)
        return f"🎲 Dobtam {count} {die}: {listed} (összesen {sum(rolls)})."


class FlipCoinTool:
    name = "flip_coin"
    description = "Feldob egy pénzérmét: fej vagy írás."
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {},
        "additionalProperties": False,
    }

    def __init__(self, rng: random.Random | None = None) -> None:
        self._rng = rng or random.SystemRandom()

    def execute(self, arguments: Mapping[str, object]) -> str:
        return f"🪙 {self._rng.choice(('Fej', 'Írás'))}!"


class RandomNumberTool:
    name = "random_number"
    description = "Mond egy véletlen egész számot a megadott határok között (a határokat is beleértve)."
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {
            "minimum": {"type": "integer"},
            "maximum": {"type": "integer"},
        },
        "required": ["minimum", "maximum"],
        "additionalProperties": False,
    }

    def __init__(self, rng: random.Random | None = None) -> None:
        self._rng = rng or random.SystemRandom()

    def execute(self, arguments: Mapping[str, object]) -> str:
        low = arguments.get("minimum")
        high = arguments.get("maximum")
        if not isinstance(low, int) or not isinstance(high, int):
            raise ValueError("A határok egész számok legyenek.")
        if low > high:
            low, high = high, low
        if high - low > 10**12:
            raise ValueError("Ez túl nagy tartomány.")
        return f"A véletlen szám: {self._rng.randint(low, high)}."


class ChooseOptionTool:
    name = "choose_option"
    description = (
        "Véletlenszerűen választ a felhasználó által felsorolt lehetőségek közül, "
        "ha ő kéri, hogy válassz helyette."
    )
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {
            "options": {
                "type": "array",
                "items": {"type": "string", "maxLength": 100},
                "minItems": 2,
                "maxItems": MAX_OPTIONS,
            }
        },
        "required": ["options"],
        "additionalProperties": False,
    }

    def __init__(self, rng: random.Random | None = None) -> None:
        self._rng = rng or random.SystemRandom()

    def execute(self, arguments: Mapping[str, object]) -> str:
        raw = arguments.get("options")
        if isinstance(raw, str):
            options = split_options(raw)
        elif isinstance(raw, Sequence) and all(isinstance(item, str) for item in raw):
            options = [item.strip() for item in raw if item.strip()]
        else:
            raise ValueError("Sorold fel a lehetőségeket.")
        if len(options) < 2:
            raise ValueError("Legalább két lehetőség kell, hogy választhassak.")
        if len(options) > MAX_OPTIONS:
            raise ValueError(f"Legfeljebb {MAX_OPTIONS} lehetőség közül választok.")
        return f"Én a(z) „{self._rng.choice(options)}” mellett döntök. 🎯"
