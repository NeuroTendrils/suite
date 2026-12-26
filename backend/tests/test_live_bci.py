from __future__ import annotations

import time

import numpy as np
import pytest

from suite_backend.live.decoder import log_bandpower
from suite_backend.live.session import LiveSession
from suite_backend.live.sources import SimulatedSource


class FakeClock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


def _session(seed: int = 1) -> tuple[LiveSession, FakeClock]:
    clock = FakeClock()
    src = SimulatedSource(seed=seed, _clock=clock)
    return LiveSession(src, clock=clock), clock


def test_bandpower_sees_mu_suppression() -> None:
    src = SimulatedSource(seed=3, noise_uv=1.0)
    src.start()
    src.intent = "left_hand"
    w = src.generate(256)
    f = log_bandpower(w, 128.0)
    assert f[1] < f[0]  # mu power at C4 below C3 during left-hand imagery


def test_calibrate_train_and_decode_live() -> None:
    s, clock = _session()
    for rep in range(8):
        for label in ("left_hand", "right_hand"):
            s.cue_start(label)
            clock.t += 4.0
            s.cue_end()
            clock.t += 1.0
    info = s.train()
    assert info["classes"] == ["left_hand", "right_hand"]
    assert info["cv_accuracy"] is not None and info["cv_accuracy"] > 0.8

    hits = 0
    for label in ("left_hand", "right_hand") * 5:
        s.source.intent = label
        clock.t += 2.5
        out = s.predict()
        assert out["ready"] and 0.0 <= out["confidence"] <= 1.0
        hits += out["label"] == label
    assert hits >= 8


def test_predict_before_buffer_full_is_not_ready() -> None:
    s, clock = _session()
    clock.t += 0.5
    assert s.predict()["ready"] is False


def test_short_cue_rejected() -> None:
    s, clock = _session()
    s.cue_start("left_hand")
    clock.t += 1.0
    with pytest.raises(ValueError):
        s.cue_end()


def test_ipc_commands_roundtrip() -> None:
    from suite_backend.ipc.handlers import live_cmds as lc

    st = lc.live_start(lc.LiveStartParams(kind="simulated"), None)
    assert st["channels"] == ["C3", "C4"]
    assert lc.live_status(lc.Empty(), None)["running"] is True
    assert any(x["kind"] == "brainflow" for x in lc.live_sources(lc.Empty(), None)["sources"])
    assert lc.live_stop(lc.Empty(), None) == {"running": False}


def test_brainflow_synthetic_board_streams() -> None:
    pytest.importorskip("brainflow")
    from suite_backend.live.sources import BrainFlowSource

    src = BrainFlowSource(board_id=-1, channels=[0, 1])
    src.start()
    try:
        time.sleep(0.6)
        x = src.read()
    finally:
        src.stop()
    assert x.shape[0] == 2 and x.shape[1] > 50
    assert np.isfinite(x).all()


def test_latency_bench_runs_end_to_end_through_ipc(monkeypatch):
    from suite_backend.live import bench

    monkeypatch.setattr(bench, "calibrate",
                        lambda sess, **k: bench.LiveSession.train(_fake_cal(sess)))
    res = bench.run("simulated", seconds=0.6, rate_hz=20, window_s=0.5, through_ipc=True)
    assert res["decode_ms"]["n"] > 0
    assert res["sample_age_ms"]["n"] == res["decode_ms"]["n"]
    assert res["decision_ms"]["p50"] >= res["sample_age_ms"]["p50"]
    from suite_backend.ipc.handlers import live_cmds
    assert live_cmds._SESSION["s"] is None, "bench must not leave a session behind"


def _fake_cal(sess):
    """Calibrate from generated data instead of waiting on the wall clock."""
    from suite_backend.live.sources import SimulatedSource

    gen = SimulatedSource(seed=1)
    gen.start()  # a separate generator, so the live source's sample clock is untouched
    for label in ("left_hand", "right_hand") * 3:
        gen.intent = label
        sess.cal_windows.append(gen.generate(sess.decoder.window_n))
        sess.cal_labels.append(label)
    return sess


def test_intent_filter_needs_dwell_and_refires_only_after_fresh_frames():
    from suite_backend.live import IntentFilter

    f = IntentFilter(alpha=1.0, threshold=0.7, dwell=3)
    hi = [{"cls": "left_hand", "p": 0.9}, {"cls": "right_hand", "p": 0.1}]
    lo = [{"cls": "left_hand", "p": 0.55}, {"cls": "right_hand", "p": 0.45}]
    assert [f.update(hi)["command"] for _ in range(3)] == [None, None, "left_hand"]
    assert f.update(hi)["command"] is None, "a held intention must not fire every frame"
    f.update(lo)
    assert f.update(hi)["command"] is None


def test_intent_filter_smoothing_suppresses_a_single_spike():
    from suite_backend.live import IntentFilter

    f = IntentFilter(alpha=0.3, threshold=0.7, dwell=1)
    flat = [{"cls": "a", "p": 0.5}, {"cls": "b", "p": 0.5}]
    spike = [{"cls": "a", "p": 0.99}, {"cls": "b", "p": 0.01}]
    for _ in range(5):
        f.update(flat)
    out = f.update(spike)
    assert out["command"] is None and out["smoothed_confidence"] < 0.7


def test_csp_decoder_separates_simulated_left_and_right():
    from suite_backend.live import CspLdaDecoder
    from suite_backend.live.sources import SimulatedSource

    src = SimulatedSource(seed=3)
    src.start()
    dec = CspLdaDecoder(src.sfreq, window_s=2.0)
    wins, labels = [], []
    for i in range(30):
        src.intent = "left_hand" if i % 2 else "right_hand"
        wins.append(src.generate(dec.window_n))
        labels.append(src.intent)
    res = dec.fit(wins, labels)
    assert res["cv_accuracy"] is not None and res["cv_accuracy"] > 0.8
    src.intent = "left_hand"
    assert dec.predict(src.generate(dec.window_n))["label"] == "left_hand"


def test_live_start_accepts_decoder_choice():
    from suite_backend.ipc.handlers import live_cmds

    out = live_cmds.live_start(live_cmds.LiveStartParams(kind="simulated", decoder="csp", dwell=2), None)
    try:
        assert out["decoder"] == "csp"
    finally:
        live_cmds.live_stop(live_cmds.Empty(), None)
