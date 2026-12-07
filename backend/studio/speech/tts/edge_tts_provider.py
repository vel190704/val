"""edge-tts (Microsoft Edge online voices; no API key, needs internet). Has en-IN and ta-IN
voices and returns word boundaries, which become caption word timings."""

from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path

from studio.media.ffmpeg import run_ffmpeg
from studio.speech.tts.base import TtsError, TTSProvider, TtsResult, TtsVoice, TtsWord
from studio.speech.tts.espeak_provider import wav_duration_ms

# Curated defaults for an Indian-English / Tamil funny-moments channel; any edge voice id works.
CURATED = [
    TtsVoice(id="en-IN-PrabhatNeural", name="Prabhat (en-IN)", locale="en-IN", gender="Male"),
    TtsVoice(id="en-IN-NeerjaNeural", name="Neerja (en-IN)", locale="en-IN", gender="Female"),
    TtsVoice(id="ta-IN-ValluvarNeural", name="Valluvar (ta-IN)", locale="ta-IN", gender="Male"),
    TtsVoice(id="ta-IN-PallaviNeural", name="Pallavi (ta-IN)", locale="ta-IN", gender="Female"),
    TtsVoice(id="en-US-GuyNeural", name="Guy (en-US)", locale="en-US", gender="Male"),
    TtsVoice(id="en-US-JennyNeural", name="Jenny (en-US)", locale="en-US", gender="Female"),
]


class EdgeTTSProvider(TTSProvider):
    name = "edge"

    def voices(self) -> list[TtsVoice]:
        return CURATED

    async def _run(self, text: str, voice: str, rate: str, mp3: Path) -> list[TtsWord]:
        import edge_tts

        comm = edge_tts.Communicate(text, voice, rate=rate, boundary="WordBoundary")
        words: list[TtsWord] = []
        with open(mp3, "wb") as f:
            async for chunk in comm.stream():
                if chunk["type"] == "audio":
                    f.write(chunk["data"])
                elif chunk["type"] == "WordBoundary":
                    s = round(chunk["offset"] / 10_000)  # 100-ns ticks -> ms
                    e = s + round(chunk["duration"] / 10_000)
                    words.append(TtsWord(w=chunk["text"], s=s, e=e))
        return words

    def synthesize(self, text: str, voice: str, rate: str, out_path: Path) -> TtsResult:
        text = text.strip()
        if not text:
            raise TtsError("empty text")
        with tempfile.TemporaryDirectory() as td:
            mp3 = Path(td) / "tts.mp3"
            try:
                words = asyncio.run(self._run(text, voice, rate, mp3))
            except Exception as e:  # network, unknown voice, service changes
                raise TtsError(f"edge-tts failed ({type(e).__name__}: {e}). "
                               "It needs internet; try provider 'espeak' offline.") from e
            if not mp3.exists() or mp3.stat().st_size == 0:
                raise TtsError("edge-tts returned no audio")
            run_ffmpeg(["-i", mp3, "-ac", "1", "-ar", "48000", "-c:a", "pcm_s16le", out_path])
        res = TtsResult(path=str(out_path), provider=self.name, voice=voice, rate=rate,
                        text=text, duration_ms=wav_duration_ms(Path(out_path)), words=words)
        res.write_sidecar()
        return res
