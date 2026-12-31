import unittest

from braien.tools.conversions import ConvertUnitsTool, convert_units


class ConversionTests(unittest.TestCase):
    def test_converts_common_units(self) -> None:
        self.assertEqual(convert_units(5, "km", "mi"), "5 km = 3.1069 mi")
        self.assertEqual(convert_units("0", "°C", "fahrenheit"), "0 c = 32 f")
        self.assertEqual(convert_units(1, "kg", "font"), "1 kg = 2.2046 lb")
        self.assertEqual(convert_units(1, "liter", "gallon"), "1 l = 0.2642 gal")

    def test_accepts_hungarian_inflections(self) -> None:
        self.assertEqual(convert_units(5, "km-t", "mérföldre"), "5 km = 3.1069 mi")
        self.assertEqual(convert_units(2, "kilométerből", "méterbe"), "2 km = 2000 m")

    def test_rejects_incompatible_unknown_and_impossible_units(self) -> None:
        with self.assertRaisesRegex(ValueError, "nem válthatók"):
            convert_units(1, "km", "kg")
        with self.assertRaisesRegex(ValueError, "Nem ismert"):
            convert_units(1, "smoot", "m")
        with self.assertRaisesRegex(ValueError, "abszolút nulla"):
            convert_units(-300, "c", "k")

    def test_tool_uses_the_same_converter(self) -> None:
        answer = ConvertUnitsTool().execute(
            {"value": "1.5", "from_unit": "l", "to_unit": "ml"}
        )

        self.assertEqual(answer, "1.5 l = 1500 ml")


if __name__ == "__main__":
    unittest.main()
