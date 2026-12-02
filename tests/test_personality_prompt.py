import unittest

from braien.brain.ollama import SYSTEM_PROMPT


class PersonalityPromptTests(unittest.TestCase):
    def test_prompt_encourages_jokes_and_gentle_banter(self) -> None:
        self.assertIn("Értsd a hétköznapi humort", SYSTEM_PROMPT)
        self.assertIn("szólj vissza röviden, játékosan", SYSTEM_PROMPT)
        self.assertIn("legfeljebb két mondat", SYSTEM_PROMPT)
        self.assertIn("ne kérdezd meg, folytassátok-e", SYSTEM_PROMPT)
        self.assertIn("Ne vezesd fel", SYSTEM_PROMPT)
        self.assertIn("Ne legyél durva, megalázó vagy támadó", SYSTEM_PROMPT)
        self.assertIn("ne erőltesd a humort komoly", SYSTEM_PROMPT)
        self.assertIn("[[tone:playful]]", SYSTEM_PROMPT)
        self.assertIn("[[tone:empathetic]]", SYSTEM_PROMPT)
        self.assertIn("mindig hívd meg az add_todo eszközt", SYSTEM_PROMPT)
        self.assertIn("hívd meg a start_timer eszközt", SYSTEM_PROMPT)
        self.assertIn("ne találj ki személyes történetet", SYSTEM_PROMPT)


if __name__ == "__main__":
    unittest.main()
