"""Safe deterministic conversions for common everyday units."""

from collections.abc import Mapping
from decimal import Decimal, InvalidOperation
import re


_UNIT_TABLE: dict[str, tuple[str, Decimal]] = {
    "m": ("length", Decimal("1")),
    "km": ("length", Decimal("1000")),
    "cm": ("length", Decimal("0.01")),
    "mm": ("length", Decimal("0.001")),
    "mi": ("length", Decimal("1609.344")),
    "ft": ("length", Decimal("0.3048")),
    "in": ("length", Decimal("0.0254")),
    "g": ("mass", Decimal("1")),
    "kg": ("mass", Decimal("1000")),
    "mg": ("mass", Decimal("0.001")),
    "lb": ("mass", Decimal("453.59237")),
    "oz": ("mass", Decimal("28.349523125")),
    "ml": ("volume", Decimal("0.001")),
    "l": ("volume", Decimal("1")),
    "gal": ("volume", Decimal("3.785411784")),
    "m/s": ("speed", Decimal("1")),
    "km/h": ("speed", Decimal("0.2777777777777777777777777778")),
    "mph": ("speed", Decimal("0.44704")),
    "c": ("temperature", Decimal("1")),
    "f": ("temperature", Decimal("1")),
    "k": ("temperature", Decimal("1")),
}

_ALIASES: dict[str, str] = {
    "meter": "m", "meters": "m", "metre": "m", "metres": "m", "méter": "m",
    "kilometer": "km", "kilometers": "km", "kilometre": "km", "kilometres": "km",
    "kilométer": "km", "kilométerek": "km",
    "centimeter": "cm", "centimeters": "cm", "centimetre": "cm", "centimetres": "cm",
    "centiméter": "cm",
    "millimeter": "mm", "millimeters": "mm", "millimetre": "mm", "millimetres": "mm",
    "milliméter": "mm",
    "mile": "mi", "miles": "mi", "mérföld": "mi", "mérföldek": "mi",
    "foot": "ft", "feet": "ft", "láb": "ft",
    "inch": "in", "inches": "in", "hüvelyk": "in",
    "gram": "g", "grams": "g", "gramm": "g",
    "kilogram": "kg", "kilograms": "kg", "kilogramm": "kg", "kilogrammok": "kg",
    "milligram": "mg", "milligrams": "mg", "milligramm": "mg",
    "pound": "lb", "pounds": "lb", "font": "lb",
    "ounce": "oz", "ounces": "oz", "uncia": "oz",
    "milliliter": "ml", "milliliters": "ml", "millilitre": "ml", "millilitres": "ml",
    "liter": "l", "liters": "l", "litre": "l", "litres": "l",
    "gallon": "gal", "gallons": "gal",
    "celsius": "c", "c": "c", "°c": "c",
    "fahrenheit": "f", "f": "f", "°f": "f",
    "kelvin": "k", "k": "k",
    "kilometersperhour": "km/h", "kilometresperhour": "km/h", "milesperhour": "mph",
}


def _canonical_unit(raw_unit: str) -> str:
    unit = raw_unit.strip().casefold().replace(" ", "")
    if unit.endswith("-t"):
        unit = unit[:-2]
    direct = _ALIASES.get(unit, unit)
    if direct in _UNIT_TABLE:
        return direct
    for suffix in ("ból", "ből", "ben", "re", "ra", "be", "ba", "ről", "ról", "et", "ot", "at", "t"):
        if unit.endswith(suffix):
            base = unit[: -len(suffix)]
            direct = _ALIASES.get(base, base)
            if direct in _UNIT_TABLE:
                return direct
    return direct


def _to_base(value: Decimal, unit: str) -> Decimal:
    if unit == "c":
        return value + Decimal("273.15")
    if unit == "f":
        return (value - Decimal("32")) * Decimal("5") / Decimal("9") + Decimal("273.15")
    return value * _UNIT_TABLE[unit][1]


def _from_base(value: Decimal, unit: str) -> Decimal:
    if unit == "c":
        return value - Decimal("273.15")
    if unit == "f":
        return (value - Decimal("273.15")) * Decimal("9") / Decimal("5") + Decimal("32")
    return value / _UNIT_TABLE[unit][1]


def _format(value: Decimal) -> str:
    rounded = value.quantize(Decimal("0.0001")).normalize()
    return format(rounded, "f")


def convert_units(value: object, from_unit: object, to_unit: object) -> str:
    if isinstance(value, bool):
        raise ValueError("Adj meg egy számot az átváltáshoz.")
    try:
        amount = Decimal(str(value).replace(",", "."))
    except (InvalidOperation, ValueError) as error:
        raise ValueError("Nem értelmezhető szám az átváltáshoz.") from error
    if not amount.is_finite() or abs(amount) > Decimal("1e12"):
        raise ValueError("Az érték túl nagy vagy nem véges.")
    if not isinstance(from_unit, str) or not isinstance(to_unit, str):
        raise ValueError("A forrás- és célmértékegység neve szöveg legyen.")

    source = _canonical_unit(from_unit)
    target = _canonical_unit(to_unit)
    if source not in _UNIT_TABLE:
        raise ValueError(f"Nem ismert mértékegység: {from_unit}.")
    if target not in _UNIT_TABLE:
        raise ValueError(f"Nem ismert mértékegység: {to_unit}.")
    source_dimension, _ = _UNIT_TABLE[source]
    target_dimension, _ = _UNIT_TABLE[target]
    if source_dimension != target_dimension:
        raise ValueError("Ezek a mértékegységek nem válthatók át egymásba.")

    result = _from_base(_to_base(amount, source), target)
    if source_dimension == "temperature" and _to_base(amount, source) < 0:
        raise ValueError("Az érték nem lehet az abszolút nulla alatt.")
    return f"{_format(amount)} {source} = {_format(result)} {target}"


class ConvertUnitsTool:
    name = "convert_units"
    description = (
        "Átvált egy hétköznapi hosszt, tömeget, térfogatot, sebességet vagy "
        "hőmérsékletet. Csak ezt az eszközt használd a számításhoz, ne becsülj."
    )
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {
            "value": {"type": "number"},
            "from_unit": {"type": "string"},
            "to_unit": {"type": "string"},
        },
        "required": ["value", "from_unit", "to_unit"],
        "additionalProperties": False,
    }

    def execute(self, arguments: Mapping[str, object]) -> str:
        return convert_units(
            arguments.get("value"),
            arguments.get("from_unit"),
            arguments.get("to_unit"),
        )
