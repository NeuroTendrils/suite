"""A VirtualBrain as a live EEG source: drop-in for BrainFlow/LSL in LiveSession, with a clock and ground truth."""
from __future__ import annotations

import time

import numpy as np

from .brain import Subject, VirtualBrain


class VirtualBrainSource:
    """Live source backed by a virtual participant. `intent` (set by calibration cues, scenarios or tests) is the
    participant's mental state. SIMULATED: never a measurement."""

    kind = "virtual"

    def __init__(self, montage: str = "motor3", subject: Subject | None = None, sfreq: float = 250.0,
                 clock=time.monotonic, **brain_opts) -> None:
        self.brain = VirtualBrain(montage=montage, subject=subject or Subject(), sfreq=sfreq, **brain_opts)
        self.sfreq = sfreq
        self.channel_names = self.brain.channels
        self._clock = clock
        self._t0: float | None = None
        self._emitted = 0
        self.truth: list[str] = []          # ground-truth state of every emitted sample (for scoring)

    @property
    def intent(self) -> str:
        return self.brain.state

    @intent.setter
    def intent(self, s: str) -> None:
        self.brain.state = s

    def start(self) -> None:
        self._t0 = self._clock()
        self._emitted = 0

    def read(self) -> np.ndarray:
        assert self._t0 is not None, "start() first"
        due = int((self._clock() - self._t0) * self.sfreq)
        n = max(0, due - self._emitted)
        if n == 0:
            return np.zeros((len(self.channel_names), 0))
        x, info = self.brain.generate(n)
        self._emitted += n
        self.truth.extend(info["state"].tolist())
        return x

    @property
    def last_sample_time(self) -> float | None:
        if self._t0 is None or self._emitted == 0:
            return None
        return self._t0 + self._emitted / self.sfreq

    def clock(self) -> float:
        return self._clock()

    def stop(self) -> None:
        self._t0 = None
