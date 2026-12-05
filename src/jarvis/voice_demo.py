"""Hear the voice: python -m jarvis.voice_demo [--voice PATH | --all] [--text "..."] [--wav out.wav]"""
from __future__ import annotations

import argparse
import asyncio
import wave
from pathlib import Path

import numpy as np

from jarvis.audio.devices import resolve_device
from jarvis.audio.speaker import Speaker
from jarvis.config import load_config

SAMPLE = "Good evening. All systems are running normally, and your next meeting is in forty minutes."


def main() -> None:
    cfg = load_config()
    ap = argparse.ArgumentParser()
    ap.add_argument("--voice", type=Path, default=cfg.tts.voice)
    ap.add_argument("--all", action="store_true", help="play every downloaded voice")
    ap.add_argument("--text", default=SAMPLE)
    ap.add_argument("--wav", type=Path, help="write to a WAV file instead of playing")
    a = ap.parse_args()
    voices = sorted(cfg.tts.voice.parent.glob("*.onnx")) if a.all else [a.voice]
    device = resolve_device(cfg.audio.output_device, "output")
    for v in voices:
        sp = Speaker(v, cfg.tts.length_scale, device, cfg.tts.sentence_silence)
        if a.wav:
            audio = (np.clip(sp.synth(a.text), -1, 1) * 32767).astype(np.int16)
            with wave.open(str(a.wav), "wb") as w:
                w.setnchannels(1), w.setsampwidth(2), w.setframerate(sp.sample_rate)
                w.writeframes(audio.tobytes())
            print(f"wrote {a.wav} ({sp.sample_rate} Hz)")
        else:
            print(f"> {v.stem}")
            asyncio.run(sp.say(a.text))


if __name__ == "__main__":
    main()
