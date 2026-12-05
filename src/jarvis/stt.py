"""Local speech-to-text with faster-whisper (CPU)."""
from __future__ import annotations

import asyncio
import os
from pathlib import Path

import numpy as np


class Transcriber:
    def __init__(self, model: str = "small.en", compute_type: str = "int8", models_dir: Path | None = None,
                 beam_size: int = 1) -> None:
        from faster_whisper import WhisperModel
        local = models_dir / "whisper" / model if models_dir else None
        source = str(local) if local and (local / "model.bin").exists() else model
        threads = max(2, (os.cpu_count() or 4) // 2)
        self.model = WhisperModel(source, device="cpu", compute_type=compute_type, cpu_threads=threads)
        self.beam_size = beam_size

    def _run(self, audio: np.ndarray) -> str:
        pcm = audio.astype(np.float32) / 32768.0
        segments, _ = self.model.transcribe(pcm, language="en", beam_size=self.beam_size, vad_filter=False,
                                            condition_on_previous_text=False, without_timestamps=True)
        return " ".join(s.text.strip() for s in segments).strip()

    async def transcribe(self, audio: np.ndarray) -> str:
        return await asyncio.get_running_loop().run_in_executor(None, self._run, audio)
