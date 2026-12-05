import numpy as np

from jarvis.wake import WakeDetector


class StubModel:
    def __init__(self):
        self.score = 0.0
        self.resets = 0

    def predict(self, frame):
        return {"hey_jarvis_v0.1": self.score}

    def reset(self):
        self.resets += 1


def det(**kw):
    m = StubModel()
    d = WakeDetector(threshold=0.5, speaking_threshold=0.75, candidate_threshold=0.25,
                     refractory_seconds=0.16, model=m)
    return d, m


F = np.zeros(1280, dtype=np.int16)


def test_wake_detector_uses_speaking_threshold():
    d, m = det()
    m.score = 0.6
    assert d.process(F) == "wake"
    d.reset()
    d.speaking = True
    assert d.process(F) is None
    m.score = 0.8
    assert d.process(F) == "wake"


def test_candidate_only_when_not_speaking():
    d, m = det()
    m.score = 0.3
    assert d.process(F) == "candidate"
    d.reset()
    d.speaking = True
    assert d.process(F) is None


def test_refractory_after_hit():
    d, m = det()
    m.score = 0.9
    assert d.process(F) == "wake"
    assert d.process(F) is None  # 80 ms later, still refractory (160 ms)
    assert d.process(F) is None
    assert d.process(F) == "wake"


def test_reset_clears_model_state():
    d, m = det()
    d.reset()
    assert m.resets == 1
