import tempfile
import unittest
import wave
from pathlib import Path

from braien.core.contracts import VoiceEmotion
from braien.speech.piper import _adjust_wave_pitch, speech_for_emotion


class SpeechEmotionTests(unittest.TestCase):
    def test_playful_delivery_is_quicker_and_slightly_higher(self) -> None:
        text, settings = speech_for_emotion("Jó poén volt!", VoiceEmotion.PLAYFUL)

        self.assertEqual(text, "Jó poén volt!")
        self.assertLess(settings["length_scale"], 1.0)
        self.assertGreater(settings["pitch_scale"], 1.0)

    def test_laugh_delivery_adds_a_short_spoken_laugh(self) -> None:
        text, _ = speech_for_emotion("Ezen jót nevettem.", VoiceEmotion.LAUGH)
        already_laughing, _ = speech_for_emotion("Haha, ez jó!", VoiceEmotion.LAUGH)

        self.assertTrue(text.startswith("Ha-ha! "))
        self.assertEqual(already_laughing, "Haha, ez jó!")

    def test_sad_delivery_is_slower_quieter_and_lower(self) -> None:
        _, settings = speech_for_emotion("Sajnálom.", VoiceEmotion.SAD)

        self.assertGreater(settings["length_scale"], 1.0)
        self.assertLess(settings["volume"], 1.0)
        self.assertLess(settings["pitch_scale"], 1.0)

    def test_pitch_adjustment_updates_wave_playback_rate(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "tone.wav"
            with wave.open(str(path), "wb") as audio:
                audio.setnchannels(1)
                audio.setsampwidth(2)
                audio.setframerate(22050)
                audio.writeframes(b"\x00\x00" * 64)

            _adjust_wave_pitch(path, 1.03)

            with wave.open(str(path), "rb") as audio:
                self.assertEqual(audio.getframerate(), round(22050 * 1.03))


if __name__ == "__main__":
    unittest.main()
