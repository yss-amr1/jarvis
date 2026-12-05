"""Cloud speech-to-text: Groq's Whisper large-v3-turbo (accurate with accents, ~0.3 s), local fallback.

The API key is read only from the GROQ_API_KEY environment variable; it is never logged or stored by Jarvis.
"""
from __future__ import annotations

import io
import logging
import os
import re
import time
import wave
from typing import Awaitable, Callable

import numpy as np

log = logging.getLogger(__name__)
GROQ_URL = "https://api.groq.com/openai/v1/audio/transcriptions"
DEFAULT_PROMPT = "A conversation with Jarvis, a voice assistant."


def to_wav(audio: np.ndarray, rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(rate)
        w.writeframes(audio.astype(np.int16).tobytes())
    return buf.getvalue()


async def _aiohttp_post(url: str, headers: dict, fields: dict, wav: bytes) -> dict:
    import aiohttp
    form = aiohttp.FormData()
    for k, v in fields.items():
        form.add_field(k, v)
    form.add_field("file", wav, filename="speech.wav", content_type="audio/wav")
    timeout = aiohttp.ClientTimeout(total=8)
    async with aiohttp.ClientSession(timeout=timeout) as s:
        async with s.post(url, headers=headers, data=form) as r:
            if r.status != 200:
                raise OSError(f"HTTP {r.status}: {(await r.text())[:200]}")
            return await r.json()


NO_SPEECH_MAX = 0.6     # Whisper's own "this segment is probably not speech" score
LOGPROB_MIN = -1.0      # below this the words are mostly guessed (hallucinations on noise)


def clean_transcript(res: dict, prompt: str = "") -> str:
    """Keep only segments Whisper believes are real speech; drop echoes of the prompt."""
    segs = res.get("segments")
    if segs is None:
        text = str(res.get("text", "")).strip()
    else:
        text = " ".join(str(s.get("text", "")).strip() for s in segs
                        if s.get("no_speech_prob", 0) <= NO_SPEECH_MAX and s.get("avg_logprob", 0) >= LOGPROB_MIN)
    norm = lambda s: re.sub(r"[^a-z0-9 ]", "", s.lower()).strip()
    if prompt and norm(text) == norm(prompt):
        return ""
    return text.strip()


class CloudTranscriber:
    def __init__(self, local, api_key: str | None = None, model: str = "whisper-large-v3",
                 prompt: str = DEFAULT_PROMPT, post: Callable[..., Awaitable[dict]] = _aiohttp_post,
                 clock: Callable[[], float] = time.monotonic, backoff: float = 60.0) -> None:
        self.local = local
        self.model = local.model if hasattr(local, "model") else None  # nightly code reuses .model
        self._key = os.environ.get("GROQ_API_KEY", "") if api_key is None else api_key
        self.cloud_model, self.prompt, self._post = model, prompt, post
        self._clock, self._backoff, self._down_until = clock, backoff, 0.0
        if not self._key:
            log.warning("GROQ_API_KEY not set: using the local speech model")

    async def transcribe(self, audio: np.ndarray) -> str:
        if not self._key or self._clock() < self._down_until:
            return await self.local.transcribe(audio)
        fields = {"model": self.cloud_model, "language": "en", "prompt": self.prompt,
                  "response_format": "verbose_json", "temperature": "0"}
        try:
            t = time.perf_counter()
            res = await self._post(GROQ_URL, {"Authorization": f"Bearer {self._key}"}, fields, to_wav(audio))
            log.info("cloud stt %.2fs", time.perf_counter() - t)
            return clean_transcript(res, self.prompt)
        except Exception as e:
            log.warning("cloud speech-to-text failed (%s); local model for %.0fs", str(e)[:120], self._backoff)
            self._down_until = self._clock() + self._backoff
            return await self.local.transcribe(audio)
