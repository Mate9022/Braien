import unittest

from braien.tools.calculator import CalculatorTool


class CalculatorToolTests(unittest.TestCase):
    def setUp(self) -> None:
        self.calculator = CalculatorTool()

    def test_calculates_parentheses_and_precedence(self) -> None:
        self.assertEqual(
            self.calculator.execute({"expression": "(23 + 19) * 2"}),
            "(23 + 19) * 2 = 84",
        )

    def test_rejects_python_expressions(self) -> None:
        with self.assertRaisesRegex(ValueError, "alapműveleteket"):
            self.calculator.execute({"expression": "__import__('os').getcwd()"})

    def test_rejects_division_by_zero(self) -> None:
        with self.assertRaises(ZeroDivisionError):
            self.calculator.execute({"expression": "5 / 0"})

    def test_rejects_excessive_power(self) -> None:
        with self.assertRaisesRegex(ValueError, "kitevő"):
            self.calculator.execute({"expression": "2 ** 13"})


if __name__ == "__main__":
    unittest.main()
