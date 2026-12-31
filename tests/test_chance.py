import random
import unittest

from braien.brain.simple import SimpleBrain
from braien.core.contracts import AssistantResponse, ToolCall
from braien.tools.chance import (
    ChooseOptionTool,
    FlipCoinTool,
    RandomNumberTool,
    RollDiceTool,
    parse_dice,
    split_options,
)


class ChanceToolTests(unittest.TestCase):
    def test_dice_results_stay_in_range_and_sum_up(self) -> None:
        tool = RollDiceTool(random.Random(1))
        for _ in range(50):
            text = tool.execute({"count": 1, "sides": 6})
            value = int(text.rstrip(".").rsplit(" ", 1)[-1])
            self.assertTrue(1 <= value <= 6)
        text = RollDiceTool(random.Random(7)).execute({"count": 3, "sides": 20})
        rolls = [int(part) for part in text.split(": ")[1].split(" (")[0].split(", ")]
        self.assertEqual(len(rolls), 3)
        self.assertIn(f"összesen {sum(rolls)}", text)
        self.assertIn("20 oldalú", text)

    def test_dice_limits(self) -> None:
        tool = RollDiceTool(random.Random(1))
        for arguments in ({"count": 0}, {"count": 21}, {"sides": 1}, {"sides": 1001}):
            with self.subTest(arguments=arguments), self.assertRaises(ValueError):
                tool.execute(arguments)

    def test_dice_notation(self) -> None:
        self.assertEqual(parse_dice(""), (1, 6))
        self.assertEqual(parse_dice("2d6"), (2, 6))
        self.assertEqual(parse_dice("d20"), (1, 20))
        self.assertEqual(parse_dice("3k6"), (3, 6))
        self.assertEqual(parse_dice("12"), (1, 12))
        with self.assertRaises(ValueError):
            parse_dice("sok")

    def test_coin_gives_both_sides_over_time(self) -> None:
        tool = FlipCoinTool(random.Random(3))
        results = {tool.execute({}) for _ in range(40)}
        self.assertEqual(results, {"🪙 Fej!", "🪙 Írás!"})

    def test_random_number_accepts_reversed_bounds(self) -> None:
        tool = RandomNumberTool(random.Random(5))
        for _ in range(30):
            value = int(tool.execute({"minimum": 10, "maximum": 1}).rstrip(".").rsplit(" ", 1)[-1])
            self.assertTrue(1 <= value <= 10)

    def test_choose_option(self) -> None:
        self.assertEqual(split_options("pizza, sushi vagy gyros"), ["pizza", "sushi", "gyros"])
        self.assertEqual(split_options("rizs és bab vagy tészta"), ["rizs és bab", "tészta"])
        tool = ChooseOptionTool(random.Random(2))
        text = tool.execute({"options": ["tea", "kávé"]})
        self.assertTrue("„tea”" in text or "„kávé”" in text)
        with self.assertRaises(ValueError):
            tool.execute({"options": ["csak egy"]})


class ChanceRoutingTests(unittest.TestCase):
    def test_natural_requests(self) -> None:
        brain = SimpleBrain()
        cases = {
            "Dobj két kockával": ToolCall("roll_dice", {"count": 2}),
            "Dobj egy 20 oldalú kockával": ToolCall("roll_dice", {"count": 1, "sides": 20}),
            "roll 2d6": ToolCall("roll_dice", {"count": 2, "sides": 6}),
            "Fej vagy írás?": ToolCall("flip_coin"),
            "Sorsolj egy számot 1-től 90-ig": ToolCall("random_number", {"minimum": 1, "maximum": 90}),
            "Válassz: pizza, sushi vagy gyros": ToolCall(
                "choose_option", {"options": ["pizza", "sushi", "gyros"]}
            ),
            "Pizza vagy sushi? Válassz te!": ToolCall("choose_option", {"options": ["Pizza", "sushi"]}),
            "choose between tea and coffee": ToolCall("choose_option", {"options": ["tea", "coffee"]}),
        }
        for message, expected in cases.items():
            with self.subTest(message=message):
                self.assertEqual(brain.respond(message), expected)

    def test_creative_requests_are_left_for_the_chat_model(self) -> None:
        brain = SimpleBrain()
        for message in ("Válassz egy szép nevet a kutyámnak", "dobj egy jó viccet"):
            with self.subTest(message=message):
                self.assertIsInstance(brain.respond(message), AssistantResponse)


if __name__ == "__main__":
    unittest.main()
