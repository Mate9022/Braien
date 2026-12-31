"""Start the real program end to end: catches wiring mistakes that unit tests miss."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run_brain(script: str, *arguments: str) -> subprocess.CompletedProcess[str]:
    with tempfile.TemporaryDirectory() as data:
        env = {key: value for key, value in os.environ.items() if not key.startswith("BRAIEN_")}
        env.update(
            BRAIEN_DATA_DIR=data,
            BRAIEN_EXPORT_DIR=data,
            BRAIEN_OLLAMA_HOST="http://127.0.0.1:9",  # nothing listens there: no real model is used
            BRAIEN_EMBED_MODEL="off",
            PYTHONPATH=os.pathsep.join(filter(None, [str(ROOT / "src"), os.environ.get("PYTHONPATH", "")])),
        )
        return subprocess.run(
            [sys.executable, "-m", "braien.main", *arguments],
            input=script, capture_output=True, text=True, timeout=60, env=env, cwd=ROOT,
        )


class StartUpTests(unittest.TestCase):
    def test_brain_starts_answers_and_exits(self) -> None:
        result = run_brain(
            "/help\n/todo add tej\nMennyi az idő?\nHány nap van még karácsonyig?\n/protocol\nexit\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        output = result.stdout
        self.assertIn("Írd be: help", output)
        self.assertIn("Felírtam: tej", output)
        self.assertIn("Most ", output)
        self.assertIn("Karácsonyig", output)
        self.assertIn("munka mód", output)
        self.assertIn("Viszlát", output)

    def test_end_of_input_exits_cleanly(self) -> None:
        result = run_brain("")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("Traceback", result.stderr)


if __name__ == "__main__":
    unittest.main()
