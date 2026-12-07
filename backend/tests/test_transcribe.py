import json
import re

import pytest

from studio.speech.transcribe import transcription_audio_args


def test_transcription_audio_args_single_and_mix():
    a = [str(x) for x in transcription_audio_args("in.mkv", [3], 1500, 2000, "o.wav")]
    assert a[:4] == ["-ss", "1.500", "-t", "2.000"] and "0:3" in a and "-filter_complex" not in a
    b = [str(x) for x in transcription_audio_args("in.mkv", [2, 3], 0, 1000, "o.wav")]
    assert "[0:2][0:3]amix=inputs=2:normalize=0" in b[b.index("-filter_complex") + 1]
    with pytest.raises(ValueError):
        transcription_audio_args("in.mkv", [], 0, 1000, "o.wav")


def _norm(t):
    return re.sub(r"[^a-z ]", "", t.lower()).split()


@pytest.mark.ffmpeg
@pytest.mark.slow
@pytest.mark.whisper
def test_transcribe_speech_fixture(storage, fixture_path, monkeypatch):
    """Offline espeak comms on the voice_chat track -> words at roughly the right times."""
    from studio.captions.segment import segment_words
    from studio.speech.transcribe import transcribe_range

    monkeypatch.setenv("STUDIO_MODELS_DIR", str(fixture_path("speech_720p30_3a.mkv").parents[2]
                                                  / ".models-cache"))
    from studio.config import get_settings
    get_settings.cache_clear()

    src = fixture_path("speech_720p30_3a.mkv")
    meta = json.loads(src.with_suffix(".json").read_text())
    tr = transcribe_range(src, [meta["voice_chat_stream_index"]], 0, meta["duration_ms"],
                          storage / "work", model="tiny.en", language="en")
    heard = _norm(tr.text)
    expected = _norm(" ".join(line["text"] for line in meta["lines"]))
    hits = sum(1 for w in set(expected) if w in heard)
    assert hits / len(set(expected)) >= 0.6, f"heard {heard!r}"
    # each comms line should produce words that start near its true start time
    for line in meta["lines"]:
        near = [w for w in tr.words if abs(w.s - line["start_ms"]) < 900]
        assert near, f"no words near {line['start_ms']} ms; got {[(w.w, w.s) for w in tr.words]}"
    segs = segment_words(tr.words, clip_duration_ms=meta["duration_ms"])
    assert len(segs) >= 3 and all(s.end_ms > s.start_ms for s in segs)
