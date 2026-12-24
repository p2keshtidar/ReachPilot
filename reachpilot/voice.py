"""Hearing and speaking on this computer. Whisper turns the recording into text, Piper reads the answers aloud.

Both are optional (pip install -e ".[voice]") and need no network once their models are there. No recording is stored or sent anywhere."""

import importlib.util
import io
import logging
import threading
import wave
from pathlib import Path

import numpy as np

log = logging.getLogger(__name__)
EAR = "small"  # hears German names well enough and answers within a second on a laptop
VOICES = {"de": "de_DE-thorsten-medium", "en": "en_US-lessac-medium"}
RATE = 16000
USUAL = {  # everyday words that are easily misheard
    "de": ["Wasserhahn", "Handwerker", "Zahnarzt", "Kitaplatz", "Fahrrad", "Umkreis", "Besuchsrunde", "Treffer"],
    "en": ["plumber", "dentist", "matches", "closest"],
}


class Voice:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self._ear, self._mouths = None, {}
        self._hearing, self._speaking = threading.Lock(), threading.Lock()
        self.state = ""  # "", loading, failed

    @staticmethod
    def installed() -> dict[str, bool]:
        return {"hear": importlib.util.find_spec("faster_whisper") is not None, "speak": importlib.util.find_spec("piper") is not None}

    def ready(self, lang: str = "de") -> dict:
        """What works right now, and what a first use would load."""
        has = self.installed()
        ear = any(self.folder.glob(f"whisper/models--Systran--faster-whisper-{EAR}/snapshots/*/model.bin"))
        mouth = (self.folder / f"{VOICES[lang]}.onnx").exists()
        return {"hear": has["hear"] and ear, "speak": has["speak"] and mouth, "installed": has, "state": self.state}

    def fetch(self) -> None:
        """Once: the two models, about 600 megabytes from Hugging Face."""
        if self.state == "loading":
            return
        self.state = "loading"
        try:
            has = self.installed()
            if has["hear"]:
                self.ear()
            if has["speak"]:
                from piper.download_voices import download_voice

                for name in VOICES.values():
                    if not (self.folder / f"{name}.onnx").exists():
                        download_voice(name, self.folder)
            self.state = ""
        except Exception as e:
            log.warning("voice models not loaded: %s", e)
            self.state = "failed"

    def ear(self):
        with self._hearing:
            if self._ear is None:
                from faster_whisper import WhisperModel

                self.folder.mkdir(parents=True, exist_ok=True)
                self._ear = WhisperModel(EAR, device="cpu", compute_type="int8", download_root=str(self.folder / "whisper"), cpu_threads=8)
            return self._ear

    def hear(self, sound: bytes, lang: str = "de", hints: list[str] | None = None) -> str:
        """sound: 16 000 samples a second, 16 bits. hints: names on the page, so that 'Ecke Oberau' is not heard as something else."""
        samples = np.frombuffer(sound[: len(sound) // 2 * 2], np.int16).astype(np.float32) / 32768
        if len(samples) < RATE // 4 or float(np.abs(samples).max()) < 0.01:
            return ""
        ear = self.ear()
        before = ", ".join([*(hints or []), *USUAL[lang]])[:300]
        with self._hearing:
            parts, _ = ear.transcribe(samples, language=lang, beam_size=2, condition_on_previous_text=False, hotwords=before)
            return " ".join(p.text.strip() for p in parts if p.no_speech_prob < 0.8).strip()

    def speak(self, text: str, lang: str = "de", pace: float = 1.0) -> bytes:
        """pace: above 1 is slower. Somebody in a hurry talks faster."""
        from piper import PiperVoice, SynthesisConfig

        with self._speaking:
            if lang not in self._mouths:
                self._mouths[lang] = PiperVoice.load(str(self.folder / f"{VOICES[lang]}.onnx"))
            out = io.BytesIO()
            with wave.open(out, "wb") as w:
                self._mouths[lang].synthesize_wav(text, w, syn_config=SynthesisConfig(length_scale=min(max(pace, 0.7), 1.4)))
            return out.getvalue()
