"""Natural Hungarian speech output using a local Piper voice."""

import os
import re
import subprocess
import tempfile
import threading
import wave
from pathlib import Path

from braien.core.contracts import VoiceEmotion


DEFAULT_VOICE = "hu_HU-imre-medium"
_BRAIN_PRONUNCIATION = re.compile(r"\bBrain\b", re.IGNORECASE)
_LAUGHTER_AT_START = re.compile(r"^(?:ha(?:-ha)?|haha|hehe|hihi)[!,. ]", re.IGNORECASE)


def speech_for_emotion(text: str, emotion: VoiceEmotion) -> tuple[str, dict[str, float]]:
    """Prepare spoken words and Piper settings for a response's delivery cue."""
    settings = {
        VoiceEmotion.NEUTRAL: {},
        VoiceEmotion.PLAYFUL: {
            "length_scale": 0.94,
            "noise_scale": 0.55,
            "pitch_scale": 1.025,
        },
        VoiceEmotion.LAUGH: {
            "length_scale": 0.9,
            "noise_scale": 0.6,
            "pitch_scale": 1.035,
        },
        VoiceEmotion.CHEERFUL: {
            "length_scale": 0.96,
            "noise_scale": 0.53,
            "pitch_scale": 1.02,
        },
        VoiceEmotion.EMPATHETIC: {
            "length_scale": 1.04,
            "noise_scale": 0.48,
            "volume": 0.94,
            "pitch_scale": 0.99,
        },
        VoiceEmotion.SAD: {
            "length_scale": 1.08,
            "noise_scale": 0.44,
            "volume": 0.86,
            "pitch_scale": 0.97,
        },
    }[emotion]

    spoken_text = text
    if emotion is VoiceEmotion.LAUGH and not _LAUGHTER_AT_START.match(text.lstrip()):
        spoken_text = f"Ha-ha! {text}"
    return spoken_text, settings


def _adjust_wave_pitch(path: Path, pitch_scale: float) -> None:
    """Shift pitch slightly by changing WAV playback rate, without extra packages."""
    if pitch_scale == 1.0:
        return

    temporary_path: Path | None = None
    try:
        with wave.open(str(path), "rb") as source:
            params = source.getparams()
            frames = source.readframes(source.getnframes())

        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as temporary:
            temporary_path = Path(temporary.name)
        with wave.open(str(temporary_path), "wb") as shifted:
            shifted.setparams(params._replace(framerate=round(params.framerate * pitch_scale)))
            shifted.writeframes(frames)
        os.replace(temporary_path, path)
        temporary_path = None
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def default_voice_directory() -> Path:
    configured = os.environ.get("BRAIEN_VOICE_DIR")
    if configured:
        return Path(configured).expanduser()
    return Path.home() / "Library" / "Application Support" / "Brain" / "voices"


class PiperSpeechOutput:
    def __init__(self, voice_name: str | None = None, voice_dir: Path | None = None) -> None:
        try:
            from piper import PiperVoice, SynthesisConfig
        except ImportError as error:
            raise RuntimeError(
                'A hangmotor hiányzik. Telepítsd: python -m pip install ".[voice]"'
            ) from error

        self.voice_name = voice_name or os.environ.get("BRAIEN_VOICE", DEFAULT_VOICE)
        self.voice_dir = voice_dir or default_voice_directory()
        self.model_path = self.voice_dir / f"{self.voice_name}.onnx"
        if not self.model_path.is_file():
            raise FileNotFoundError(
                f"Nem találom a(z) {self.voice_name} hangmodellt. Töltsd le ezzel:\n"
                f'python -m piper.download_voices {self.voice_name} '
                f'--data-dir "{self.voice_dir}"'
            )

        self._voice = PiperVoice.load(str(self.model_path))
        self._synthesis_config = SynthesisConfig()
        self._speak_lock = threading.Lock()
        self._player: subprocess.Popen[str] | None = None
        self.speaking = False

    def speak(self, text: str, emotion: VoiceEmotion = VoiceEmotion.NEUTRAL) -> None:
        with self._speak_lock:
            self.speaking = True
            try:
                self._speak_locked(text, emotion)
            finally:
                self.speaking = False

    def stop(self) -> None:
        """Cut off the sentence being played right now (barge-in)."""
        player = self._player
        if player is not None and player.poll() is None:
            player.terminate()

    def _speak_locked(self, text: str, emotion: VoiceEmotion) -> None:
        spoken_text, settings = speech_for_emotion(text, emotion)
        pitch_scale = settings.pop("pitch_scale", 1.0)
        spoken_text = _BRAIN_PRONUNCIATION.sub("Brájen", spoken_text)
        if not spoken_text.strip():
            return

        temporary_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as temporary:
                temporary_path = Path(temporary.name)

            with wave.open(str(temporary_path), "wb") as wav_file:
                self._voice.synthesize_wav(
                    spoken_text,
                    wav_file,
                    syn_config=(
                        self._synthesis_config
                        if not settings
                        else type(self._synthesis_config)(**settings)
                    ),
                )
            _adjust_wave_pitch(temporary_path, pitch_scale)

            self._player = subprocess.Popen(
                ["/usr/bin/afplay", str(temporary_path)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
            )
            _, stderr = self._player.communicate()
            # A negative code means stop() ended the playback on purpose.
            if self._player.returncode > 0:
                raise RuntimeError(stderr.strip() or "Nem sikerült lejátszani a beszédet.")
        finally:
            self._player = None
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)
