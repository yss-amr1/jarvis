"""Piper TTS speaker: synthesizes sentence N+1 while sentence N plays; stop() is immediate."""
from __future__ import annotations

import asyncio
import contextlib
import logging
import threading
from pathlib import Path
from typing import AsyncIterator

import numpy as np

log = logging.getLogger(__name__)
BLOCK = 1024


class Speaker:
    def __init__(self, voice_path: Path, length_scale: float = 1.12, device: int | None = None,
                 sentence_silence: float = 0.15, sink_dir: Path | None = None) -> None:
        from piper import PiperVoice, SynthesisConfig
        self.sink_dir = sink_dir  # --simulate: write WAVs instead of playing
        self._sink_n = 0
        self.voice = PiperVoice.load(str(voice_path))
        self.syn = SynthesisConfig(length_scale=length_scale)
        self.sample_rate = self.voice.config.sample_rate
        self.device = device
        self.gap = np.zeros(int(sentence_silence * self.sample_rate), dtype=np.float32)
        self._stop = threading.Event()
        self.speaking = False
        self.playing = False
        self._queue: asyncio.Queue | None = None

    def synth(self, text: str) -> np.ndarray:
        chunks = [c.audio_float_array.astype(np.float32) for c in self.voice.synthesize(text, syn_config=self.syn)]
        return np.concatenate(chunks + [self.gap]) if chunks else self.gap

    def _play_blocking(self, audio: np.ndarray) -> bool:
        if self.sink_dir is not None:
            import wave
            self._sink_n += 1
            self.sink_dir.mkdir(parents=True, exist_ok=True)
            with wave.open(str(self.sink_dir / f"reply_{self._sink_n:03d}.wav"), "wb") as w:
                w.setnchannels(1), w.setsampwidth(2), w.setframerate(self.sample_rate)
                w.writeframes((np.clip(audio, -1, 1) * 32767).astype(np.int16).tobytes())
            return not self._stop.is_set()
        import sounddevice as sd
        with sd.OutputStream(samplerate=self.sample_rate, channels=1, dtype="float32", device=self.device) as out:
            for i in range(0, len(audio), BLOCK):
                if self._stop.is_set():
                    return False
                out.write(audio[i:i + BLOCK].reshape(-1, 1))
        return not self._stop.is_set()

    async def speak(self, sentences: AsyncIterator[str]) -> bool:
        """Speak sentences as they arrive. Returns True if finished, False if stopped."""
        loop = asyncio.get_running_loop()
        self._stop.clear()
        self.speaking = True
        q: asyncio.Queue = asyncio.Queue()
        self._queue = q

        async def produce():
            try:
                async for s in sentences:
                    if self._stop.is_set():
                        break
                    q.put_nowait(await loop.run_in_executor(None, self.synth, s))
            finally:
                q.put_nowait(None)

        prod = asyncio.create_task(produce())
        try:
            while (audio := await q.get()) is not None:
                self.playing = True
                try:
                    if not await loop.run_in_executor(None, self._play_blocking, audio):
                        break
                finally:
                    self.playing = False
        finally:
            self.speaking = False
            if not prod.done():
                prod.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await prod  # re-raises producer errors (e.g. Claude failures)
        return not self._stop.is_set()

    async def say(self, text: str) -> bool:
        async def one():
            yield text
        return await self.speak(one())

    async def drain(self) -> None:
        """Wait until everything already queued has been spoken."""
        while self.playing or (self._queue is not None and not self._queue.empty()):
            await asyncio.sleep(0.05)

    async def say_now(self, text: str) -> None:
        """Speak one line immediately (used for confirmations while a reply is in progress)."""
        loop = asyncio.get_running_loop()
        audio = await loop.run_in_executor(None, self.synth, text)
        self.playing = True
        try:
            await loop.run_in_executor(None, self._play_blocking, audio)
        finally:
            self.playing = False

    def stop(self) -> None:
        self._stop.set()
