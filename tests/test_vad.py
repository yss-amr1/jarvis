import asyncio

import numpy as np

from jarvis.vad import record_utterance

F = 1280


class ScriptVad:
    def __init__(self, probs):
        self.probs = list(probs)

    def predict(self, frame):
        return self.probs.pop(0) if self.probs else 0.0


def queue_of(n, start=0):
    q = asyncio.Queue()
    for i in range(n):
        q.put_nowait(np.full(F, start + i, dtype=np.int16))
    return q


async def test_returns_none_when_no_speech_starts():
    q = queue_of(20)
    assert await record_utterance(q, ScriptVad([0.1] * 20), start_timeout=0.8) is None


async def test_records_until_silence_and_keeps_onset():
    # 3 silent frames, 5 speech frames, then silence; end_silence 0.24 s = 3 frames
    probs = [0.0] * 3 + [0.9] * 5 + [0.0] * 10
    audio = await record_utterance(queue_of(30), ScriptVad(probs), start_timeout=5, end_silence=0.24)
    frames = audio.reshape(-1, F)[:, 0].tolist()
    assert frames[:4] == [0, 1, 2, 3]          # pre-roll (onset) kept
    assert frames[-1] == 10                    # stopped after 3 silent frames (8, 9, 10)


async def test_hysteresis_keeps_weaker_speech_after_onset():
    # onset needs 0.5; afterwards 0.3 (>= half the threshold) still counts as speech
    probs = [0.9] + [0.3] * 6 + [0.0] * 10
    audio = await record_utterance(queue_of(30), ScriptVad(probs), start_timeout=5, end_silence=0.24)
    assert audio.reshape(-1, F)[-1, 0] == 9    # 0..6 speech, then 3 silent frames 7, 8, 9


def test_silero_wrapper_uses_exact_512_windows():
    from jarvis.vad import SileroVad

    class Inner:
        def __init__(self):
            self.sizes = []

        def predict(self, x, frame_size=512):
            self.sizes.append((len(x), frame_size))
            return 0.7 if len(self.sizes) % 2 else 0.2

    inner = Inner()
    v = SileroVad(inner)
    probs = [v.predict(np.zeros(F, dtype=np.int16)) for _ in range(4)]   # 4 x 1280 = 10 x 512
    assert all(size == (512, 512) for size in inner.sizes)
    assert len(inner.sizes) == 10
    assert probs[0] == 0.7                    # max of the windows in that frame


async def test_max_seconds_caps_recording():
    audio = await record_utterance(queue_of(100), ScriptVad([0.9] * 100), start_timeout=5, max_seconds=0.8)
    assert len(audio) <= 14 * F


async def test_no_frames_at_all_returns_none():
    q = asyncio.Queue()
    assert await record_utterance(q, ScriptVad([]), start_timeout=0.2, frame_timeout=0.05) is None
