import tempfile
import threading
import unittest
from pathlib import Path

from braien.selftest import (
    CHECKS,
    FAIL,
    OK,
    SKIP,
    WARN,
    Check,
    Context,
    Result,
    check_router,
    check_stores,
    parse_options,
    run_all,
    run_check,
    summary,
)


class SelfTestTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.context = Context(options={"network"}, work=Path(temporary.name),
                               real_settings=Path(temporary.name) / "real" / "settings.json")

    def test_exceptions_and_hangs_become_failures(self) -> None:
        def broken(_context: Context) -> Result:
            raise RuntimeError("boom")

        release = threading.Event()

        def hangs(_context: Context) -> Result:
            release.wait(5)
            return Result(OK)

        self.addCleanup(release.set)
        result, _ = run_check(Check("g", "törött", broken), self.context)
        self.assertEqual((result.status, result.detail), (FAIL, "RuntimeError: boom"))
        result, seconds = run_check(Check("g", "beragadt", hangs, timeout=0.1), self.context)
        self.assertEqual(result.status, FAIL)
        self.assertIn("nem végzett", result.detail)
        self.assertLess(seconds, 1)

    def test_optional_checks_are_skipped_without_their_flag(self) -> None:
        offline = Context(options=set(), work=self.context.work, real_settings=self.context.real_settings)
        lines: list[str] = []
        results = run_all([Check("Kapcsolatok", "Időjárás", lambda _c: Result(OK), needs="network")],
                          offline, lines.append)
        self.assertEqual(results[0][1].status, SKIP)
        self.assertIn("--offline", lines[-1])

    def test_summary_lists_hints_for_problems_only(self) -> None:
        results = [
            (Check("g", "A", lambda _c: Result(OK)), Result(OK, "jó", "nem kell"), 0.0),
            (Check("g", "B", lambda _c: Result(OK)), Result(WARN, "lassú", "BRAIEN_WHISPER_MODEL=small"), 0.0),
            (Check("g", "C", lambda _c: Result(OK)), Result(FAIL, "nincs", "Indítsd el az Ollamát."), 0.0),
        ]
        text = summary(results)
        self.assertIn("1 rendben, 1 figyelmeztetés, 1 hiba, 0 kihagyva", text)
        self.assertIn("• B: BRAIEN_WHISPER_MODEL=small", text)
        self.assertIn("• C: Indítsd el az Ollamát.", text)
        self.assertNotIn("nem kell", text)

    def test_options(self) -> None:
        self.assertEqual(parse_options([]), {"network"})
        self.assertEqual(parse_options(["--full", "--offline"]), {"speak", "mic", "screen"})
        self.assertEqual(parse_options(["--mic"]), {"mic", "network"})

    def test_real_checks_that_need_nothing_external(self) -> None:
        self.assertEqual(check_router(self.context).status, OK)
        self.assertEqual(check_stores(self.context).status, OK)
        self.assertTrue((self.context.work / "todos.json").exists())  # scratch folder, not the real one
        self.assertFalse(self.context.real_settings.parent.exists())

    def test_startup_check_runs_the_real_program(self) -> None:
        import os
        import unittest.mock

        from braien.selftest import check_startup

        here = str(Path(__file__).resolve().parents[1] / "src")
        path = os.pathsep.join(filter(None, [here, os.environ.get("PYTHONPATH", "")]))
        with unittest.mock.patch.dict(os.environ, {"PYTHONPATH": path, "BRAIEN_OLLAMA_HOST": "http://127.0.0.1:9",
                                                   "BRAIEN_EMBED_MODEL": "off"}):
            result = check_startup(self.context)
        self.assertEqual(result.status, OK, result.detail)

    def test_every_check_has_a_unique_name(self) -> None:
        names = [check.name for check in CHECKS]
        self.assertEqual(len(names), len(set(names)))


    def test_ctrl_c_stops_the_run_but_keeps_the_results(self) -> None:
        checks = [Check("g", name, lambda _c: Result(OK)) for name in ("első", "második", "harmadik")]

        def runner(check: Check, context: Context) -> tuple[Result, float]:
            if check.name == "második":
                raise KeyboardInterrupt
            return Result(OK, "jó"), 0.0

        results = run_all(checks, self.context, lambda _line: None, runner=runner)
        self.assertEqual([result.status for _, result, _ in results], [OK, SKIP, SKIP])
        self.assertEqual(results[2][1].detail, "megszakítva (Ctrl+C)")
        self.assertIn("1 rendben, 0 figyelmeztetés, 0 hiba, 2 kihagyva", summary(results))


class MicDiagnosticsTests(unittest.TestCase):
    def test_speech_detector_and_wav(self) -> None:
        import math
        import os
        import unittest.mock
        import wave

        from braien.selftest import detected_speech_ms, save_recording

        rate = 16_000
        silence = [0.0] * rate
        voice = [0.2 * math.sin(index / 5) for index in range(rate * 2)]
        self.assertEqual(detected_speech_ms(silence + silence), 0)
        self.assertGreaterEqual(detected_speech_ms(silence + voice + silence), 1500)
        # Speaking right on "MOST": the recording starts with speech.
        self.assertGreaterEqual(detected_speech_ms(voice + silence), 1500)

        with tempfile.TemporaryDirectory() as directory:
            with unittest.mock.patch.dict(os.environ, {"BRAIEN_EXPORT_DIR": directory}):
                path = save_recording(silence + voice, rate)
            assert path is not None
            with wave.open(str(path), "rb") as audio:
                self.assertEqual((audio.getframerate(), audio.getnframes()), (rate, rate * 3))


if __name__ == "__main__":
    unittest.main()
