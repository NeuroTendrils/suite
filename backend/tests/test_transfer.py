"""Calibration-free decoder and the session ring buffer."""
from __future__ import annotations

import numpy as np
import pytest

from suite_backend.live.session import LiveSession
from suite_backend.live.transfer import (
    AlignedPopulationDecoder,
    band_covariances,
    logeuclid_mean,
    tangent,
)
from suite_backend.sim import Subject
from suite_backend.sim.source import VirtualBrainSource
from suite_backend.sim.study import FakeClock


class _Chunks:
    kind = "test"
    channel_names = ("a", "b")
    sfreq = 100.0

    def __init__(self, sizes):
        self.sizes, self.i, self.k = list(sizes), 0, 0

    def start(self): ...
    def stop(self): ...

    def read(self):
        n = self.sizes[self.i % len(self.sizes)]; self.i += 1
        x = np.arange(self.k, self.k + n, dtype=float)
        self.k += n
        return np.stack([x, -x])


def test_ring_buffer_returns_the_newest_samples_in_order():
    sess = LiveSession(_Chunks([7, 130, 1, 33, 250, 64]), buffer_s=2.0)  # 200-sample buffer, chunks wrap it
    for _ in range(40):
        sess.pull()
        n = min(sess.filled, 150)
        w = sess.latest(n)
        assert np.array_equal(w[0], np.arange(sess.total - n, sess.total, dtype=float))
        assert np.array_equal(w[1], -w[0])


def test_alignment_makes_the_reference_the_identity():
    rng = np.random.default_rng(0)
    x = rng.standard_normal((20, 3, 480)) * np.array([1.0, 3.0, 0.5])[None, :, None]
    C = band_covariances(x, 160.0)
    T = tangent(C, logeuclid_mean(C))
    assert abs(T.mean(0)).max() < 0.05     # aligned features are centred on zero


def _session(**kw):
    clock = FakeClock()
    src = VirtualBrainSource("motor3", Subject(erd_depth=0.7, seed=3), sfreq=160.0, clock=clock)
    return clock, src, LiveSession(src, clock=clock, decoder="population", **kw)


def test_ready_now_decoder_predicts_without_any_calibration():
    clock, _src, sess = _session()
    assert sess.status()["trained"] and not sess.status()["aligned"]
    out = {"ready": False}
    steps = 0
    while not out["ready"] and steps < 600:      # about a minute of unlabelled EEG
        clock.t += 0.1; steps += 1
        out = sess.predict()
        if not out["ready"] and "aligning" in out:
            assert out["aligning"] <= out["aligning_needed"]
    assert out["ready"] and out["label"] in ("left_hand", "right_hand")
    assert sess.status()["aligned"] and steps * 0.1 <= 35


def test_ready_now_decoder_decodes_a_strong_virtual_responder():
    clock, src, sess = _session()
    for _ in range(400):
        clock.t += 0.1; sess.predict()
    hits = n = 0
    for i in range(12):
        src.intent = ("left_hand", "right_hand")[i % 2]
        for j in range(60):
            clock.t += 0.1
            out = sess.predict()
            if j >= 35 and out.get("ready"):
                n += 1; hits += out["label"] == src.intent
    assert hits / n > 0.6


def test_labelled_trials_still_help_and_rest_is_ignored():
    dec = AlignedPopulationDecoder(160.0)
    rng = np.random.default_rng(1)
    ws = [rng.standard_normal((3, 480)) for _ in range(12)]
    res = dec.fit(ws, ["left_hand", "right_hand", "rest"] * 4)
    assert res["n_windows"] == 8 and dec.aligned


def test_wrong_montage_is_refused():
    class Muse(_Chunks):
        channel_names = ("TP9", "AF7", "AF8", "TP10")
    with pytest.raises(ValueError, match="C3"):
        LiveSession(Muse([10]), decoder="population")
