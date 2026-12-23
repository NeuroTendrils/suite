from __future__ import annotations

import time

import numpy as np

from suite_backend.live.decoder import BandPowerDecoder, CspLdaDecoder, IntentFilter
from suite_backend.live.sources import LiveSource

DECODERS = ("bandpower", "csp", "population")


class LiveSession:
    """Ring buffer + calibration + decoding around one live source."""

    def __init__(self, source: LiveSource, buffer_s: float = 30.0, window_s: float = 2.0,
                 clock=time.monotonic, decoder: str = "bandpower",
                 intent: IntentFilter | None = None, switch=None) -> None:
        self.source = source
        self.clock = clock
        self.sfreq = source.sfreq
        self.n_ch = len(source.channel_names)
        self.buf = np.zeros((self.n_ch, int(buffer_s * self.sfreq)))
        self._head = 0                # ring buffer: next write position; no copying of old samples per pull
        self.filled = 0
        self.total = 0
        if decoder not in DECODERS:
            raise ValueError(f"unknown decoder {decoder!r}")
        self.decoder_kind = decoder
        if decoder == "population":
            from suite_backend.live.transfer import AlignedPopulationDecoder
            self.decoder = AlignedPopulationDecoder(self.sfreq, max(window_s, 3.0))
            names = [c.lower() for c in source.channel_names]
            want = [c.lower() for c in self.decoder.channels]
            if all(c in names for c in want):
                self._pick = [names.index(c) for c in want]
            elif self.n_ch == len(want):
                self._pick = list(range(self.n_ch))   # unnamed 3-channel device: assume C3, Cz, C4 order
            else:
                raise ValueError(f"the ready-now decoder needs channels {self.decoder.channels}; got {source.channel_names}")
        else:
            self.decoder = (CspLdaDecoder if decoder == "csp" else BandPowerDecoder)(self.sfreq, window_s)
        self._observed_at = 0
        if decoder != "population":
            self._pick = None
        self.intent = intent or IntentFilter()
        self.switch = switch          # optional ClenchSwitch: commands only pass while it is engaged
        self.cal_windows: list[np.ndarray] = []
        self.cal_labels: list[str] = []
        self._trial: tuple[str, int] | None = None
        self.started_at = clock()
        self.last_pull_at: float | None = None
        source.start()

    # -- acquisition
    def pull(self) -> int:
        x = self.source.read()
        self.last_pull_at = self.clock()
        n = x.shape[1]
        if n == 0:
            return 0
        size = self.buf.shape[1]
        if n >= size:
            self.buf[:] = x[:, -size:]
            self._head = 0
        else:
            end = self._head + n
            if end <= size:
                self.buf[:, self._head:end] = x
            else:
                k = size - self._head
                self.buf[:, self._head:] = x[:, :k]
                self.buf[:, :n - k] = x[:, k:]
            self._head = end % size
        self.filled = min(self.buf.shape[1], self.filled + n)
        self.total += n
        return n

    def _view(self, w: np.ndarray) -> np.ndarray:
        return w if self._pick is None else w[self._pick]

    def latest(self, n: int) -> np.ndarray | None:
        if self.filled < n:
            return None
        a = self._head - n
        if a >= 0:
            return self.buf[:, a:self._head].copy()
        return np.concatenate([self.buf[:, a:], self.buf[:, :self._head]], axis=1)

    # -- calibration: cue on (label) ... cue off
    def cue_start(self, label: str) -> None:
        self.pull()
        if hasattr(self.source, "intent"):
            self.source.intent = label  # simulated source follows the cue
        self._trial = (label, self.total)

    def cue_end(self) -> dict:
        self.pull()
        if self._trial is None:
            raise RuntimeError("no cue in progress")
        label, start_total = self._trial
        self._trial = None
        if hasattr(self.source, "intent"):
            self.source.intent = "rest"
        n = self.total - start_total
        w = self.decoder.window_n
        if n < w:
            raise ValueError(f"cue too short: {n} samples, need {w}")
        seg = self.latest(min(n, self.filled))
        assert seg is not None
        # Non-overlapping windows from the cue, skipping the first 0.5 s (reaction time).
        skip = int(0.5 * self.sfreq)
        added = 0
        for s in range(skip, seg.shape[1] - w + 1, w // 2):
            self.cal_windows.append(seg[:, s:s + w])
            self.cal_labels.append(label)
            added += 1
        return {"label": label, "windows": added, "total": len(self.cal_labels)}

    def train(self) -> dict:
        self.intent.reset()
        res = self.decoder.fit([self._view(w) for w in self.cal_windows], self.cal_labels)
        if self.switch is not None and self.switch.baseline is None:
            res["switch"] = self.switch.calibrate(self.cal_windows)
        res["decoder"] = self.decoder_kind
        return res

    def predict(self) -> dict:
        t0 = self.clock()
        self.pull()
        w = self.latest(self.decoder.window_n)
        if w is None:
            return {"ready": False, "buffered_s": self.filled / self.sfreq}
        if hasattr(self.decoder, "observe"):
            # calibration-free decoder: learn this person's mean covariance from non-overlapping unlabelled windows
            if self.total - self._observed_at >= self.decoder.window_n:
                self.decoder.observe(self._view(w))
                self._observed_at = self.total
            if not self.decoder.aligned:
                return {"ready": False, "buffered_s": self.filled / self.sfreq, "aligning": len(self.decoder._logs),
                        "aligning_needed": self.decoder.min_align}
        out = self.decoder.predict(self._view(w))
        out.update(self.intent.update(out["proba"]))
        if self.switch is not None:
            sw = self.switch.update(w, self.clock())
            out["engaged"], out["clench"] = sw["engaged"], sw["clench"]
            if out.get("command") and not sw["engaged"]:
                out["blocked_command"], out["command"] = out["command"], None
            elif out.get("command"):
                self.switch.consume()
        out.update({"ready": True, "decode_ms": (self.clock() - t0) * 1000.0,
                    "samples_total": self.total, "sample_age_ms": self.sample_age_ms()})
        return out

    def sample_age_ms(self) -> float | None:
        """How old the newest sample is right now: acquisition + transport delay, in ms."""
        last = getattr(self.source, "last_sample_time", None)
        clock = getattr(self.source, "clock", None)
        if last is None or clock is None:
            return None
        return max(0.0, (clock() - last) * 1000.0)

    def status(self) -> dict:
        return {"kind": self.source.kind, "sfreq": self.sfreq,
                "channels": list(self.source.channel_names),
                "buffered_s": self.filled / self.sfreq, "samples_total": self.total,
                "calibration": {c: self.cal_labels.count(c) for c in sorted(set(self.cal_labels))},
                "trained": bool(self.decoder.classes), "cv_accuracy": self.decoder.cv_accuracy,
                "decoder": self.decoder_kind, "aligned": getattr(self.decoder, "aligned", True),
                "cue": self._trial[0] if self._trial else None}

    def stop(self) -> None:
        self.source.stop()
