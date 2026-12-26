"""Decoder honesty and robustness: whole-trial cross-validation, the Riemannian decoder, artifact rejection."""
from __future__ import annotations

import numpy as np
from sklearn.model_selection import StratifiedKFold, cross_val_score
from sklearn.neighbors import KNeighborsClassifier

from suite_backend.live import ArtifactGate, RiemannDecoder
from suite_backend.live.decoder import cv_score
from suite_backend.live.session import LiveSession
from suite_backend.live.sources import SimulatedSource


class FakeClock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


def _calibrated(decoder: str, reps: int = 8, seed: int = 1, **kw):
    clock = FakeClock()
    s = LiveSession(SimulatedSource(seed=seed, _clock=clock), clock=clock, decoder=decoder, **kw)
    for _ in range(reps):
        for label in ("left_hand", "right_hand"):
            s.cue_start(label)
            clock.t += 4.0
            s.cue_end()
            clock.t += 1.0
    return s, clock


def test_overlapping_windows_from_one_trial_inflate_window_level_cv():
    # 24 trials of pure noise, each with its own slow signature; labels carry no signal at all.
    rng = np.random.default_rng(0)
    X, y, g = [], [], []
    for trial in range(24):
        sig = rng.normal(0, 1, 8)
        for _ in range(6):                       # six overlapping windows per trial look alike
            X.append(sig + rng.normal(0, 0.1, 8))
            y.append(trial % 2)
            g.append(trial)
    X, y = np.array(X), np.array(y)
    pipe = KNeighborsClassifier(n_neighbors=1)   # a flexible model memorises each trial's signature
    leaky = cross_val_score(pipe, X, y, cv=StratifiedKFold(5, shuffle=True, random_state=0)).mean()
    honest, scheme = cv_score(pipe, X, y, groups=g)
    assert scheme == "trial"
    assert leaky > 0.9                           # windows of a held-out trial were seen in training
    assert honest < 0.75                         # holding out whole trials shows there is nothing to learn


def test_session_reports_trial_grouped_cv():
    s, _ = _calibrated("bandpower")
    info = s.train()
    assert info["cv_scheme"] == "trial"
    assert len(set(s.cal_trials)) == 16 and len(s.cal_trials) == len(s.cal_windows)
    assert info["cv_accuracy"] > 0.8


def test_riemann_decoder_separates_left_and_right():
    src = SimulatedSource(seed=3)
    src.start()
    dec = RiemannDecoder(src.sfreq, window_s=2.0)
    wins, labels = [], []
    for i in range(30):
        src.intent = "left_hand" if i % 2 else "right_hand"
        wins.append(src.generate(dec.window_n))
        labels.append(src.intent)
    res = dec.fit(wins, labels, groups=list(range(30)))
    assert res["cv_accuracy"] is not None and res["cv_accuracy"] > 0.8
    hits = 0
    for label in ("left_hand", "right_hand") * 5:
        src.intent = label
        hits += dec.predict(src.generate(dec.window_n))["label"] == label
    assert hits >= 8


def test_riemann_decoder_live_session():
    s, clock = _calibrated("riemann")
    info = s.train()
    assert info["decoder"] == "riemann" and info["cv_accuracy"] > 0.8
    s.source.intent = "left_hand"
    clock.t += 2.5
    out = s.predict()
    assert out["ready"] and out["artifact"] is False and out["label"] in ("left_hand", "right_hand")


def test_artifact_gate_learns_then_rejects_a_blink_sized_window():
    rng = np.random.default_rng(1)
    gate = ArtifactGate(k=4.0, min_windows=10)
    for _ in range(10):
        assert not gate.check(rng.normal(0, 10, (3, 256)))
    assert gate.ready
    blink = rng.normal(0, 10, (3, 256))
    blink[0, 100:130] += 400                     # a frontal blink: one channel, huge, brief
    assert gate.check(blink) and gate.rejected == 1
    assert not gate.check(rng.normal(0, 10, (3, 256)))


def test_artifact_window_never_fires_a_command():
    s, clock = _calibrated("bandpower")
    s.train()
    assert s.artifacts.ready
    s.source.intent = "left_hand"
    for _ in range(4):                           # build up dwell on clean data
        clock.t += 0.25
        s.predict()
    s.buf[:, :] += np.where(np.arange(s.buf.shape[1]) % 50 == 0, 5000.0, 0.0)   # electrode pops everywhere
    out = s.predict()
    assert out["artifact"] is True and out["command"] is None and out["dwell"] == 0
    assert s.status()["artifacts_rejected"] >= 1


def test_calibration_drops_artifact_windows():
    s, _ = _calibrated("bandpower")
    s.cal_windows[3] = s.cal_windows[3] + np.where(np.arange(s.cal_windows[3].shape[1]) == 40, 3000.0, 0.0)
    info = s.train()
    assert info["rejected_windows"] >= 1
    assert info["cv_accuracy"] > 0.8


def test_artifact_rejection_can_be_turned_off():
    s, _ = _calibrated("bandpower", artifacts=False)
    assert s.artifacts is None
    assert s.train()["rejected_windows"] == 0
    assert s.status()["artifacts_rejected"] is None


def test_live_start_accepts_riemann_and_artifact_switch():
    from suite_backend.ipc.handlers import live_cmds

    out = live_cmds.live_start(live_cmds.LiveStartParams(kind="simulated", decoder="riemann",
                                                         artifact_rejection=False), None)
    try:
        assert out["decoder"] == "riemann" and out["artifacts_rejected"] is None
    finally:
        live_cmds.live_stop(live_cmds.Empty(), None)


def test_a_deliberate_jaw_clench_still_arms_the_robot():
    # The clench switch is how the wearer arms the arm. A clench is huge on every channel, but it must reach the
    # switch and must not be thrown away as an artifact; a blink-sized spike with no clench power still is.
    from suite_backend.live.decoder import IntentFilter
    from suite_backend.live.switch import ClenchSwitch

    clock = FakeClock()
    src = SimulatedSource(seed=1, _clock=clock)
    s = LiveSession(src, clock=clock, switch=ClenchSwitch(src.sfreq, engage_s=4.0), intent=IntentFilter(dwell=1))
    for _ in range(8):
        for label in ("left_hand", "right_hand"):
            s.cue_start(label)
            clock.t += 4.0
            s.cue_end()
            clock.t += 1.0
    s.train()
    assert s.artifacts.ready
    rng = np.random.default_rng(0)
    clock.t += 1.0
    s.predict()
    n = int(0.5 * src.sfreq)
    emg = rng.normal(0, 150.0, (s.n_ch, n))          # broadband muscle burst, far over 4x the usual amplitude
    s.buf[:, np.arange(s._head - n, s._head) % s.buf.shape[1]] += emg   # the newest half second of the ring buffer
    outs = [s.predict(), s.predict()]                # the switch needs two checks in a row
    assert not any(o["artifact"] for o in outs), "a clench is a control, not an artifact"
    assert any(o["clench"] for o in outs) and outs[-1]["engaged"]
    assert s.status()["artifacts_rejected"] == 0


def test_sim_studies_run_without_artifact_rejection():
    import inspect

    from suite_backend.sim import replay_study, study

    assert "artifacts=False" in inspect.getsource(study) and "artifacts=False" in inspect.getsource(replay_study)
