"""Download the local voice models named in config.toml (called by setup.ps1)."""
from __future__ import annotations

import subprocess
import sys

from jarvis.config import load_config

# Extra British male voices downloaded for auditioning (python -m jarvis.voice_demo --all).
AUDITION_VOICES = ["en_GB-alan-medium", "en_GB-northern_english_male-medium"]


def main() -> int:
    cfg = load_config()
    models = cfg.paths.models
    ok = True

    print("  wake word + VAD (openWakeWord)")
    import openwakeword.utils
    openwakeword.utils.download_models([cfg.wake.model])

    piper_dir = cfg.tts.voice.parent
    piper_dir.mkdir(parents=True, exist_ok=True)
    for voice in dict.fromkeys([cfg.tts.voice.stem, *AUDITION_VOICES]):
        if (piper_dir / f"{voice}.onnx").exists():
            continue
        print(f"  piper voice {voice}")
        r = subprocess.run([sys.executable, "-m", "piper.download_voices", voice, "--data-dir", str(piper_dir)])
        ok &= r.returncode == 0

    whisper_dir = models / "whisper" / cfg.stt.model
    if not (whisper_dir / "model.bin").exists():
        print(f"  whisper {cfg.stt.model}")
        from faster_whisper import download_model
        download_model(cfg.stt.model, output_dir=str(whisper_dir))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
