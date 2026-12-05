"""openWakeWord detector with a stricter threshold while Jarvis speaks and a weak-hit 'candidate' level."""
from __future__ import annotations

from typing import Literal

import numpy as np

from jarvis.vad import FRAME_SECONDS

Hit = Literal["wake", "candidate"] | None


class WakeDetector:
    def __init__(self, threshold: float = 0.5, speaking_threshold: float = 0.75,
                 candidate_threshold: float = 0.25, refractory_seconds: float = 1.5,
                 model_name: str = "hey_jarvis", model=None) -> None:
        if model is None:
            from openwakeword.model import Model
            model = Model(wakeword_models=[model_name], inference_framework="onnx")
        self.model = model
        self.threshold = threshold
        self.speaking_threshold = speaking_threshold
        self.candidate_threshold = candidate_threshold
        self._refractory_frames = round(refractory_seconds / FRAME_SECONDS)
        self._cooldown = 0
        self.speaking = False
        self.last_score = 0.0

    @classmethod
    def from_config(cls, wake_cfg) -> "WakeDetector":
        return cls(wake_cfg.threshold, wake_cfg.speaking_threshold, wake_cfg.candidate_threshold,
                   wake_cfg.refractory_seconds, wake_cfg.model)

    def process(self, frame: np.ndarray) -> Hit:
        scores = self.model.predict(frame)
        self.last_score = score = max(scores.values()) if scores else 0.0
        if self._cooldown > 0:
            self._cooldown -= 1
            return None
        hit: Hit = None
        if score >= (self.speaking_threshold if self.speaking else self.threshold):
            hit = "wake"
        elif not self.speaking and score >= self.candidate_threshold:
            hit = "candidate"
        if hit:
            self._cooldown = self._refractory_frames
        return hit

    def reset(self) -> None:
        self.model.reset()
        self._cooldown = 0
