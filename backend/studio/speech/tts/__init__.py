from studio.speech.tts.base import TtsError, TTSProvider, TtsResult, TtsVoice, TtsWord


def get_provider(name: str) -> TTSProvider:
    if name == "edge":
        from studio.speech.tts.edge_tts_provider import EdgeTTSProvider

        return EdgeTTSProvider()
    if name == "espeak":
        from studio.speech.tts.espeak_provider import EspeakProvider

        return EspeakProvider()
    raise TtsError(f"unknown TTS provider {name!r} (edge | espeak)")


PROVIDERS = ("edge", "espeak")

__all__ = ["PROVIDERS", "TTSProvider", "TtsError", "TtsResult", "TtsVoice", "TtsWord",
           "get_provider"]
