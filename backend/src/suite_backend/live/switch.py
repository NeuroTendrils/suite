"""An on/off switch for the arm: a deliberate jaw clench engages it for one command.

Why: a left/right motor-imagery decoder always answers left or right, so on its own it moves the arm while the
person rests (see docs/guides/SIMULATION.md: about 2 of every 3 moves unintended). A jaw clench is easy to make on
purpose, rare by accident, and shows up on any EEG channel as broadband power above ~25 Hz, far from the 8-30 Hz
band the decoder uses. So: clench -> the arm listens for `engage_s` seconds -> the first command fires -> the arm
stops listening again. No clench, no motion.
"""
from __future__ import annotations

import numpy as np


def hf_power(window: np.ndarray, sfreq: float, lo: float = 25.0, hi: float | None = None) -> float:
    """Mean log power above `lo` Hz across channels (first difference whitens the 1/f background)."""
    hi = hi or min(70.0, 0.45 * sfreq)
    x = window - window.mean(axis=1, keepdims=True)
    f = np.fft.rfftfreq(x.shape[1], 1 / sfreq)
    p = np.abs(np.fft.rfft(x, axis=1)) ** 2
    m = (f >= lo) & (f <= hi)
    return float(np.log(p[:, m].mean() + 1e-30))


class ClenchSwitch:
    """Detects a clench as high-frequency power `factor` (in natural-log units) above the person's resting
    level, held for `hold` consecutive checks. Baseline adapts slowly while no clench is seen."""

    def __init__(self, sfreq: float, win_s: float = 0.25, margin: float = 2.0, hold: int = 2,
                 engage_s: float = 4.0, adapt: float = 0.02) -> None:
        self.sfreq, self.win_n = sfreq, max(8, int(win_s * sfreq))
        self.margin, self.hold, self.engage_s, self.adapt = margin, hold, engage_s, adapt
        self.baseline: float | None = None
        self.spread = 0.5
        self._count = 0
        self._was_on = False
        self.engaged_until = -1e9

    def calibrate(self, windows: list[np.ndarray]) -> dict:
        v = np.array([hf_power(w[:, -self.win_n:], self.sfreq) for w in windows])
        self.baseline = float(np.median(v))
        self.spread = float(max(0.2, np.subtract(*np.percentile(v, [84, 16])) / 2))
        return {"baseline": self.baseline, "spread": self.spread}

    def update(self, window: np.ndarray, now: float) -> dict:
        """Feed the newest samples; returns {'clench': onset detected now, 'engaged': listening for a command,
        'on': this window is at clench level (a deliberate control, not an artifact)}."""
        v = hf_power(window[:, -self.win_n:], self.sfreq)
        if self.baseline is None:
            self.baseline = v
        on = v > self.baseline + self.margin * self.spread + 1.0
        self._count = self._count + 1 if on else 0
        onset = self._count >= self.hold and not self._was_on
        if self._count >= self.hold:
            self._was_on = True
        elif not on:
            self._was_on = False
            self.baseline += self.adapt * (v - self.baseline)
        if onset:
            self.engaged_until = now + self.engage_s
        return {"clench": onset, "engaged": now < self.engaged_until, "hf": v, "on": bool(on)}

    def consume(self) -> None:
        """A command fired: stop listening until the next clench."""
        self.engaged_until = -1e9
