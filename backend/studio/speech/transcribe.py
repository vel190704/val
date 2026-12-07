"""faster-whisper transcription with word-level timestamps.

Device policy (STUDIO_WHISPER_DEVICE=auto): try CUDA float16, and on any CUDA/cuBLAS/cuDNN error
fall back to CPU int8 for the rest of the process. Models download to <storage>/models/whisper.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from pathlib import Path

from pydantic import BaseModel

from studio.config import get_settings
from studio.media.ffmpeg import run_ffmpeg

log = logging.getLogger("studio.transcribe")


class TWord(BaseModel):
    w: str
    s: int  # ms, relative to the start of the transcribed audio
    e: int
    p: float | None = None


class Transcript(BaseModel):
    language: str
    language_probability: float | None = None
    model: str
    device: str
    compute_type: str
    duration_ms: int
    words: list[TWord]

    @property
    def text(self) -> str:
        return " ".join(w.w for w in self.words)


# ---------------------------------------------------------------- audio prep (pure)


def transcription_audio_args(
    src: Path, stream_indices: list[int], start_ms: int, duration_ms: int, dst: Path
) -> list:
    """Mix the chosen streams of [start, start+dur] to 16 kHz mono PCM for Whisper."""
    if not stream_indices:
        raise ValueError("no audio streams selected for transcription")
    args: list = ["-ss", f"{start_ms / 1000:.3f}", "-t", f"{duration_ms / 1000:.3f}", "-i", src]
    if len(stream_indices) == 1:
        args += ["-map", f"0:{stream_indices[0]}"]
        af = "aresample=16000,aformat=sample_fmts=s16:channel_layouts=mono"
        args += ["-af", af]
    else:
        ins = "".join(f"[0:{i}]" for i in stream_indices)
        graph = (f"{ins}amix=inputs={len(stream_indices)}:normalize=0,"
                 "aresample=16000,aformat=sample_fmts=s16:channel_layouts=mono[a]")
        args += ["-filter_complex", graph, "-map", "[a]"]
    return [*args, "-c:a", "pcm_s16le", "-vn", dst]


def load_wav_16k(wav: Path):  # noqa: ANN201  (numpy array)
    """Read our 16 kHz mono s16 WAV into float32 [-1, 1].

    Passing an array to faster-whisper skips its PyAV decoder (which breaks across PyAV
    releases: `metadata_errors` was removed in av 15+), and ffmpeg already did the decode.
    """
    import wave

    import numpy as np

    with wave.open(str(wav), "rb") as w:
        if w.getframerate() != 16000 or w.getnchannels() != 1 or w.getsampwidth() != 2:
            raise ValueError(f"{wav}: expected 16 kHz mono s16 WAV")
        pcm = w.readframes(w.getnframes())
    return np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0


# ---------------------------------------------------------------- model management

_lock = threading.Lock()
_models: dict[tuple[str, str, str], object] = {}
_cuda_broken = False


def _is_cuda_error(e: BaseException) -> bool:
    msg = str(e).lower()
    return any(k in msg for k in ("cuda", "cublas", "cudnn", "libcu", "gpu", "nvidia"))


def _load(size: str, device: str, compute: str):  # noqa: ANN202
    from faster_whisper import WhisperModel

    key = (size, device, compute)
    with _lock:
        if key not in _models:
            root = get_settings().models_path / "whisper"
            root.mkdir(parents=True, exist_ok=True)
            log.info("loading whisper %s on %s/%s", size, device, compute)
            _models[key] = WhisperModel(size, device=device, compute_type=compute,
                                        download_root=str(root))
        return _models[key]


def _candidates(pref: str) -> list[tuple[str, str]]:
    if pref == "cpu" or _cuda_broken:
        return [("cpu", "int8")]
    if pref == "cuda":
        return [("cuda", "float16")]
    try:
        import ctranslate2

        has_gpu = ctranslate2.get_cuda_device_count() > 0
    except Exception:  # noqa: BLE001
        has_gpu = False
    return [("cuda", "float16"), ("cpu", "int8")] if has_gpu else [("cpu", "int8")]


def transcribe_wav(
    wav: Path, *, model: str | None = None, language: str | None = None,
    on_progress: Callable[[float], None] | None = None,
) -> Transcript:
    global _cuda_broken
    s = get_settings()
    size = model or s.whisper_model
    last: BaseException | None = None
    audio = load_wav_16k(wav)
    for device, compute in _candidates(s.whisper_device):
        try:
            m = _load(size, device, compute)
            segments, info = m.transcribe(  # type: ignore[attr-defined]
                audio, word_timestamps=True, language=language, beam_size=5,
                vad_filter=True, vad_parameters={"min_silence_duration_ms": 300},
                condition_on_previous_text=False,
            )
            dur = max(info.duration, 0.001)
            words: list[TWord] = []
            for seg in segments:  # generator: decoding happens here
                for w in seg.words or []:
                    text = w.word.strip()
                    if text:
                        words.append(TWord(w=text, s=round(w.start * 1000),
                                           e=round(w.end * 1000), p=round(w.probability, 3)))
                if on_progress:
                    on_progress(min(1.0, seg.end / dur))
            return Transcript(language=info.language,
                              language_probability=round(info.language_probability, 3),
                              model=size, device=device, compute_type=compute,
                              duration_ms=round(info.duration * 1000), words=words)
        except Exception as e:  # noqa: BLE001
            last = e
            if device == "cuda" and _is_cuda_error(e):
                log.warning("CUDA whisper failed (%s); falling back to CPU int8", e)
                _cuda_broken = True
                continue
            raise
    raise RuntimeError(f"transcription failed: {last}")


def transcribe_range(
    src: Path, stream_indices: list[int], start_ms: int, duration_ms: int, work_dir: Path,
    *, model: str | None = None, language: str | None = None,
    on_progress: Callable[[float, str], None] | None = None,
) -> Transcript:
    """Transcribe [start, start+dur] of the given streams. Word times are relative to start."""
    work_dir.mkdir(parents=True, exist_ok=True)
    wav = work_dir / f"asr_{start_ms}_{duration_ms}_{'-'.join(map(str, stream_indices))}.wav"
    if on_progress:
        on_progress(0.0, "audio")
    run_ffmpeg(transcription_audio_args(src, stream_indices, start_ms, duration_ms, wav))
    try:
        return transcribe_wav(
            wav, model=model, language=language,
            on_progress=(lambda f: on_progress(0.1 + 0.9 * f, "transcribe")) if on_progress
            else None)
    finally:
        wav.unlink(missing_ok=True)
