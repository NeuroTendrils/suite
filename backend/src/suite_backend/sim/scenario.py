"""Timed scenarios: a list of (seconds, state, extras) segments played on a VirtualBrain."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .brain import VirtualBrain


@dataclass
class Schedule:
    segments: list[tuple[float, str, dict]]

    @classmethod
    def motor_imagery(cls, trials=40, cue_s=4.0, rest_s=2.0, seed=0):
        r = np.random.default_rng(seed)
        labels = ["left_hand", "right_hand"] * (trials // 2); r.shuffle(labels)
        segs = []
        for lab in labels:
            segs += [(rest_s, "rest", {}), (cue_s, lab, {})]
        return cls(segs)

    @classmethod
    def relax_focus(cls, blocks=6, block_s=20.0):
        return cls([(30.0, "rest", {})] + [(block_s, "relax" if i % 2 == 0 else "focus", {}) for i in range(blocks)])

    @classmethod
    def stress_recovery(cls, rounds=3, stress_s=60.0, recover_s=150.0):
        segs = [(90.0, "rest", {})]
        for _ in range(rounds):
            segs += [(stress_s, "stress", {}), (recover_s, "relax", {})]
        return cls(segs)

    def total_s(self):
        return sum(s for s, _, _ in self.segments)

    def play(self, brain: VirtualBrain, chunk_s: float = 0.25):
        """Yields (data chunk, info) for the whole schedule."""
        for dur, state, extra in self.segments:
            brain.state = state
            brain.jaw = float(extra.get("jaw", 0.0))
            left = int(round(dur * brain.sfreq))
            step = max(1, int(round(chunk_s * brain.sfreq)))
            while left > 0:
                n = min(step, left)
                yield brain.generate(n)
                left -= n

    def record(self, brain: VirtualBrain):
        xs, st = [], []
        for x, info in self.play(brain, chunk_s=1.0):
            xs.append(x); st.append(info["state"])
        return np.hstack(xs), np.concatenate(st)
