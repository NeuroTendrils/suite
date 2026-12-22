"""Virtual participants and replay: the simulator must plant what it claims, and the live loop must recover it."""
from __future__ import annotations

import numpy as np
import pytest
from scipy.signal import welch

from suite_backend.live.decoder import IntentFilter
from suite_backend.live.sources import available_sources, make_source
from suite_backend.sim import Schedule, Subject, VirtualBrain, population
from suite_backend.sim.replay import ReplaySource
from suite_backend.sim.study import FakeClock, run_person


def band(x, fs, lo, hi):
    f, p = welch(x, fs, nperseg=int(2 * fs), axis=-1)
    return p[..., (f >= lo) & (f < hi)].mean(-1)


def test_shapes_units_and_ground_truth():
    b = VirtualBrain("insight", Subject(seed=1))
    x, info = b.generate(500)
    assert x.shape == (5, 500)
    assert 1e-6 < x.std() < 1e-4          # tens of microvolts, in volts
    assert len(info["state"]) == 500 and info["blink"].dtype == bool


def test_alpha_peak_at_individual_frequency():
    b = VirtualBrain("lab8", Subject(iaf=9.0, seed=2), blink_on=False)
    b.state = "eyes_closed"
    b.generate(500)
    x, _ = b.generate(250 * 20)
    f, p = welch(x[b.channels.index("O1")], 250, nperseg=1000)
    m = (f > 6) & (f < 14)
    assert abs(f[m][np.argmax(p[m])] - 9.0) <= 0.5


def test_motor_imagery_erd_is_contralateral():
    s = Subject(erd_depth=0.6, seed=3)
    b = VirtualBrain("motor3", s, blink_on=False)
    pw = {}
    for st in ("rest", "left_hand", "right_hand"):
        b.state = st; b.generate(250)
        x, _ = b.generate(250 * 30)
        pw[st] = band(x, 250, 8, 13)
    c3, c4 = 0, 2
    assert pw["left_hand"][c4] < 0.7 * pw["rest"][c4]       # left imagery -> right hemisphere (C4) desynchronises
    assert pw["right_hand"][c3] < 0.7 * pw["rest"][c3]
    assert pw["left_hand"][c3] > pw["left_hand"][c4]


def test_relax_raises_and_focus_lowers_posterior_alpha():
    b = VirtualBrain("insight", Subject(relax_gain=0.8, seed=4), blink_on=False)
    pz = b.channels.index("Pz")
    out = {}
    for st in ("relax", "focus"):
        b.state = st; b.generate(500)
        x, _ = b.generate(250 * 20)
        out[st] = band(x[pz], 250, 8, 13)
    assert out["relax"] > 2 * out["focus"]


def test_blinks_are_frontal_and_labelled():
    b = VirtualBrain("insight", Subject(blink_rate_min=30, seed=5))
    x, info = b.generate(250 * 60)
    assert info["blink"].sum() > 0
    af3, pz = b.channels.index("AF3"), b.channels.index("Pz")
    assert np.abs(x[af3][info["blink"]]).mean() > 3 * np.abs(x[pz][info["blink"]]).mean()


def test_jaw_clench_is_broadband_high_frequency():
    b = VirtualBrain("insight", Subject(seed=6), blink_on=False)
    x0, _ = b.generate(250 * 10)
    b.jaw = 1.0
    x1, _ = b.generate(250 * 10)
    t7 = b.channels.index("T7")
    assert band(x1[t7], 250, 30, 100) > 10 * band(x0[t7], 250, 30, 100)


def test_population_spread_and_reproducibility():
    a, b = population(20, seed=7), population(20, seed=7)
    assert [s.erd_depth for s in a] == [s.erd_depth for s in b]
    e = np.array([s.erd_depth for s in a])
    assert e.min() < 0.15 and e.max() > 0.35        # weak and strong responders both exist


def test_schedule_records_labels():
    sch = Schedule.motor_imagery(trials=4, cue_s=2, rest_s=1)
    x, st = sch.record(VirtualBrain("motor3", Subject(seed=8), sfreq=100))
    assert x.shape[1] == len(st) == int(sch.total_s() * 100)
    assert {"rest", "left_hand", "right_hand"} <= set(st)


def test_virtual_source_through_factory():
    assert any(s["kind"] == "virtual" for s in available_sources())
    clock = FakeClock()
    src = make_source("virtual", erd_depth=0.5, sfreq=160)
    src._clock = clock
    src.start(); clock.t = 1.0
    assert src.read().shape == (3, 160)


def test_live_loop_decodes_a_strong_responder():
    r = run_person(Subject(erd_depth=0.7, seed=9), cal_trials=20, online_blocks=6)
    assert r["cv_accuracy"] >= 0.7
    assert r["blocks_with_correct_command"] >= 0.8


def test_non_responder_is_near_chance():
    r = run_person(Subject(erd_depth=0.0, seed=10), cal_trials=20, online_blocks=4)
    assert r["cv_accuracy"] <= 0.75


def test_intent_filter_never_commands_rest_and_respects_refractory():
    f = IntentFilter(alpha=1.0, threshold=0.6, dwell=1, refractory=3)
    rest = [{"cls": "rest", "p": 0.9}, {"cls": "left_hand", "p": 0.1}]
    assert all(f.update(rest)["command"] is None for _ in range(5))
    left = [{"cls": "rest", "p": 0.1}, {"cls": "left_hand", "p": 0.9}]
    fired = [f.update(left)["command"] for _ in range(8)]
    assert fired[0] == "left_hand" and fired[1:4] == [None, None, None] and fired[4] == "left_hand"


def test_replay_source_plays_in_order_and_reports_cues():
    clock = FakeClock()
    data = np.arange(30, dtype=float).reshape(1, 30)
    labels = np.array(["rest"] * 10 + ["left_hand"] * 10 + ["rest"] * 10, dtype=object)
    src = ReplaySource(data, 10.0, ["C3"], labels, clock=clock)
    src.start(); clock.t = 1.5
    assert src.read()[0].tolist() == list(range(15)) and src.truth == "left_hand"
    clock.t = 10
    assert src.read().shape[1] == 15 and src.finished
    assert ("left_hand", 1.0, 2.0) in src.cue_times()


def test_lsl_replay_round_trip():
    pylsl = pytest.importorskip("pylsl")
    import threading
    import time

    from suite_backend.live.sources import LslSource
    from suite_backend.sim.replay import stream_lsl

    b = VirtualBrain("motor3", Subject(seed=11), sfreq=160)
    x, _ = b.generate(160 * 10)
    stop = threading.Event()
    th = threading.Thread(target=stream_lsl, args=(x, 160.0, b.channels), kwargs={"name": "pytest-replay", "stop_event": stop}, daemon=True)
    th.start()
    try:
        src = LslSource(stream_name="pytest-replay", timeout=5.0)
        assert src.channel_names == ["C3", "Cz", "C4"] and src.sfreq == 160
        src.start(); time.sleep(1.5)
        got = src.read()
        assert got.shape[0] == 3 and got.shape[1] > 100
        i = int(np.argmin(np.abs(x[0] - got[0, 0])))           # the inlet may join a few chunks in
        assert np.allclose(got[:, :50], x[:, i:i + 50], atol=1e-9)  # same signal after the µV round trip
        src.stop()
    finally:
        stop.set(); th.join(2)


def test_clench_switch_detects_a_clench_and_ignores_rest():
    from suite_backend.live.switch import ClenchSwitch

    b = VirtualBrain("motor3", Subject(seed=12), sfreq=160)
    sw = ClenchSwitch(160.0, engage_s=4.0)
    rest = [b.generate(320)[0] for _ in range(20)]
    sw.calibrate(rest)
    t, fired_at_rest = 0.0, 0
    for _ in range(600):                     # 60 s of rest with blinks, checked 10 times a second
        t += 0.1
        fired_at_rest += sw.update(b.generate(16)[0], t)["clench"]
    assert fired_at_rest == 0
    b.jaw = 1.0
    hits = [sw.update(b.generate(16)[0], t + 0.1 * i)["clench"] for i in range(1, 8)]
    assert any(hits) and sw.update(b.generate(16)[0], t + 1.0)["engaged"]
    sw.consume()
    assert not sw.update(b.generate(16)[0], t + 1.1)["engaged"]


def test_switch_stops_arm_moves_at_rest():
    off = run_person(Subject(erd_depth=0.5, seed=13), cal_trials=20, online_blocks=6, refractory=20)
    on = run_person(Subject(erd_depth=0.5, seed=13), cal_trials=20, online_blocks=6, refractory=20,
                    clench_switch=True)
    assert on["arm_moves_per_min_rest"] < off["arm_moves_per_min_rest"]
    assert on["arm_moves_per_min_rest"] <= 2.0
