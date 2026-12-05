"""Cloud speech-to-text (Groq Whisper) with local fallback; the key comes only from the environment."""
import io
import wave

import numpy as np

from jarvis.config import SttCfg, load_config
from jarvis.stt_cloud import CloudTranscriber, to_wav


class FakeLocal:
    def __init__(self):
        self.calls = 0

    async def transcribe(self, audio):
        self.calls += 1
        return "local text"


AUDIO = (np.sin(np.arange(16000) / 5) * 8000).astype(np.int16)


def test_to_wav_is_16k_mono_pcm():
    with wave.open(io.BytesIO(to_wav(AUDIO))) as w:
        assert (w.getframerate(), w.getnchannels(), w.getsampwidth(), w.getnframes()) == (16000, 1, 2, 16000)


async def test_uses_cloud_with_prompt_and_english():
    sent = {}

    async def post(url, headers, fields, wav):
        sent.update(url=url, headers=headers, fields=fields, wav=wav)
        return {"text": " Hey Jarvis, open Google Chrome. ", "segments": [{"text": " Hey Jarvis, open Google Chrome. ", "no_speech_prob": 0.01, "avg_logprob": -0.1}]}

    local = FakeLocal()
    t = CloudTranscriber(local, api_key="k", post=post, prompt="Hey Jarvis.")
    assert await t.transcribe(AUDIO) == "Hey Jarvis, open Google Chrome."
    assert local.calls == 0
    assert sent["url"] == "https://api.groq.com/openai/v1/audio/transcriptions"
    assert sent["headers"]["Authorization"] == "Bearer k"
    assert sent["fields"] == {"model": "whisper-large-v3", "language": "en", "prompt": "Hey Jarvis.",
                              "response_format": "verbose_json", "temperature": "0"}


async def test_falls_back_to_local_on_error_and_without_key():
    async def boom(*a):
        raise OSError("offline")

    local = FakeLocal()
    assert await CloudTranscriber(local, api_key="k", post=boom).transcribe(AUDIO) == "local text"
    assert await CloudTranscriber(local, api_key="", post=boom).transcribe(AUDIO) == "local text"
    assert local.calls == 2


async def test_backs_off_after_failure_then_retries_cloud():
    n = {"cloud": 0}

    async def flaky(*a):
        n["cloud"] += 1
        raise OSError("down")

    now = [0.0]
    t = CloudTranscriber(FakeLocal(), api_key="k", post=flaky, clock=lambda: now[0], backoff=60)
    await t.transcribe(AUDIO)
    await t.transcribe(AUDIO)          # within back-off: straight to local
    assert n["cloud"] == 1
    now[0] = 61
    await t.transcribe(AUDIO)
    assert n["cloud"] == 2


def test_config_defaults_to_groq_and_key_not_in_config():
    s = load_config().stt
    assert s.cloud == "groq"
    assert not hasattr(s, "api_key") and SttCfg().cloud == ""


def test_prompt_is_not_the_bare_wake_phrase():
    # Whisper drops speech that repeats the prompt verbatim: "Hey Jarvis." as prompt erased "Hey Jarvis" (live check)
    for p in (load_config().stt.prompt, SttCfg().prompt):
        assert p.strip().rstrip(".").lower() != "hey jarvis" and "jarvis" in p.lower()


async def _run(resp, prompt="A conversation with Jarvis, a voice assistant."):
    async def post(url, headers, fields, wav):
        _run.fields = fields
        return resp
    return await CloudTranscriber(FakeLocal(), api_key="k", post=post, prompt=prompt).transcribe(AUDIO)


async def test_verbose_json_drops_segments_whisper_marks_as_not_speech():
    resp = {"text": "x", "segments": [
        {"text": " Open the calculator.", "no_speech_prob": 0.02, "avg_logprob": -0.2},
        {"text": " Thank you.", "no_speech_prob": 0.85, "avg_logprob": -0.4},
        {"text": " The voice of Jarvis is a voice.", "no_speech_prob": 0.1, "avg_logprob": -1.6}]}
    assert await _run(resp) == "Open the calculator."
    assert _run.fields["response_format"] == "verbose_json"


async def test_prompt_echo_is_dropped():
    resp = {"text": "A conversation with Jarvis, a voice assistant.",
            "segments": [{"text": " A conversation with Jarvis, a voice assistant.", "no_speech_prob": 0.3,
                          "avg_logprob": -0.3}]}
    assert await _run(resp) == ""


def test_default_cloud_model_is_full_large_v3():
    assert load_config().stt.cloud_model == "whisper-large-v3"
