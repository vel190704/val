"""Offline TTS via espeak-ng: the `espeak-ng` CLI if installed, else libespeak-ng via ctypes.

Robotic, but needs no network or API key. Used for offline dev, CI and the speech test fixture.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path

from studio.media.ffmpeg import run_ffmpeg
from studio.speech.tts.base import TtsError, TTSProvider, TtsResult, TtsVoice, rate_to_percent

BASE_WPM = 165


def _wpm(rate: str) -> int:
    return max(80, min(450, round(BASE_WPM * (1 + rate_to_percent(rate) / 100))))


def _synth_cli(text: str, voice: str, wpm: int, out_wav: Path) -> bool:
    exe = shutil.which("espeak-ng") or shutil.which("espeak")
    if not exe:
        return False
    subprocess.run([exe, "-v", voice, "-s", str(wpm), "-w", str(out_wav), text],
                   check=True, capture_output=True)
    return True


def _synth_lib(text: str, voice: str, wpm: int, out_wav: Path) -> bool:
    name = ctypes.util.find_library("espeak-ng") or "libespeak-ng.so.1"
    try:
        lib = ctypes.CDLL(name)
    except OSError:
        return False
    audio_output_synchronous, chars_utf8, espeak_rate = 2, 1, 1
    sample_rate = lib.espeak_Initialize(audio_output_synchronous, 500, None, 0)
    if sample_rate <= 0:
        return False
    chunks: list[bytes] = []
    cb_type = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.POINTER(ctypes.c_short), ctypes.c_int,
                               ctypes.c_void_p)

    def _cb(wav, n, _events):  # noqa: ANN001
        if wav and n > 0:
            chunks.append(ctypes.string_at(wav, n * 2))
        return 0

    cb = cb_type(_cb)  # keep a reference for the duration of the call
    lib.espeak_SetSynthCallback(cb)
    if lib.espeak_SetVoiceByName(voice.encode()) != 0:
        lib.espeak_SetVoiceByName(b"en")
    lib.espeak_SetParameter(espeak_rate, wpm, 0)
    data = text.encode("utf-8") + b"\0"
    lib.espeak_Synth(data, len(data), 0, 0, 0, chars_utf8, None, None)
    lib.espeak_Synchronize()
    with wave.open(str(out_wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(b"".join(chunks))
    return True


def espeak_available() -> bool:
    if shutil.which("espeak-ng") or shutil.which("espeak"):
        return True
    name = ctypes.util.find_library("espeak-ng") or "libespeak-ng.so.1"
    try:
        ctypes.CDLL(name)
        return True
    except OSError:
        return False


def wav_duration_ms(path: Path) -> int:
    with wave.open(str(path), "rb") as w:
        return round(w.getnframes() * 1000 / w.getframerate())


class EspeakProvider(TTSProvider):
    name = "espeak"

    def voices(self) -> list[TtsVoice]:
        return [
            TtsVoice(id="en-us", name="espeak English (US)", locale="en-US"),
            TtsVoice(id="en-gb", name="espeak English (UK)", locale="en-GB"),
            TtsVoice(id="hi", name="espeak Hindi", locale="hi-IN"),
            TtsVoice(id="ta", name="espeak Tamil", locale="ta-IN"),
        ]

    def synthesize(self, text: str, voice: str, rate: str, out_path: Path) -> TtsResult:
        text = text.strip()
        if not text:
            raise TtsError("empty text")
        with tempfile.TemporaryDirectory() as td:
            raw = Path(td) / "raw.wav"
            wpm = _wpm(rate)
            if not (_synth_cli(text, voice, wpm, raw) or _synth_lib(text, voice, wpm, raw)):
                raise TtsError("espeak-ng not found (install the espeak-ng package)")
            # normalise to 48 kHz mono s16 like every other audio asset
            run_ffmpeg(["-i", raw, "-ac", "1", "-ar", "48000", "-c:a", "pcm_s16le", out_path])
        res = TtsResult(path=str(out_path), provider=self.name, voice=voice, rate=rate,
                        text=text, duration_ms=wav_duration_ms(Path(out_path)))
        res.write_sidecar()
        return res
