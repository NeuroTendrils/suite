"""Real EEG through the live loop: PhysioNet EEGMMIDB imagery runs replayed into LiveSession.

For each person: the first `cal_runs` imagery runs calibrate the decoder from the recording's own cue labels
(through the same `cue_start/cue_end` path the desktop panel uses), then the remaining run is replayed and decoded
at `rate_hz`; every decision is scored against the cue the person was actually following. With a fake clock this
runs faster than real time; `--realtime 1` additionally streams one person through a real LSL outlet and the Suite's
LslSource, to measure the latency of the full transport on real EEG.

Wording: "replayed from PhysioNet EEGMMIDB"; real human EEG, but nobody was in the loop.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import threading
import time

import numpy as np

from ..live.decoder import IntentFilter
from ..live.session import LiveSession
from .replay import ReplaySource, load_eegmmidb, stream_lsl
from .study import FakeClock


def run_person(paths, decoder="csp", rate_hz=10.0, threshold=0.7, dwell=3, refractory=20, gate_cooldown_s=2.5):
    cal_paths, test_paths = paths[:-1], paths[-1:]
    clock = FakeClock()
    src = ReplaySource.eegmmidb(cal_paths, clock=clock)
    sess = LiveSession(src, clock=clock, decoder=decoder, buffer_s=60.0,
                       intent=IntentFilter(threshold=threshold, dwell=dwell, refractory=refractory))
    step = 1.0 / rate_hz
    for lab, a, b in src.cue_times():
        if lab == "rest":
            continue
        while clock.t < a:
            clock.t += step; sess.pull()
        sess.cue_start(lab)
        while clock.t < b:
            clock.t += step; sess.pull()
        try:
            sess.cue_end()
        except ValueError:
            sess._trial = None
    cal = sess.train()

    clock2 = FakeClock()
    test = ReplaySource.eegmmidb(test_paths, clock=clock2)
    sess.source, sess.clock = test, clock2
    sess.buf[:] = 0; sess.filled = 0
    sess.intent.reset()
    test.start()
    correct = total = 0
    moves = {"correct": 0, "wrong": 0, "rest": 0}
    last_move = -1e9
    rest_s = 0.0
    while not test.finished:
        clock2.t += step
        out = sess.predict()
        truth = test.truth
        if truth == "rest":
            rest_s += step
        if not out.get("ready"):
            continue
        if truth != "rest":
            total += 1
            correct += out["label"] == truth
        cmd = out.get("command")
        if cmd and clock2.t - last_move >= gate_cooldown_s:
            last_move = clock2.t
            moves["rest" if truth == "rest" else ("correct" if cmd == truth else "wrong")] += 1
    return {"cv_accuracy": cal["cv_accuracy"], "online_window_accuracy": correct / max(1, total),
            "arm_moves_correct": moves["correct"], "arm_moves_wrong_hand": moves["wrong"],
            "arm_moves_per_min_rest": moves["rest"] / max(1e-9, rest_s / 60.0),
            "arm_move_precision": moves["correct"] / max(1, sum(moves.values()))}


def realtime_latency(paths, seconds=20.0, rate_hz=10.0):
    """Stream one recording through a real LSL outlet into LslSource + LiveSession; returns latency summary."""
    from ..live.bench import summarize
    from ..live.sources import LslSource

    x, fs, ch, lab = load_eegmmidb(paths)
    name = f"replay-{os.getpid()}"
    stop = threading.Event()
    th = threading.Thread(target=stream_lsl, args=(x, fs, ch, lab), kwargs={"name": name, "stop_event": stop}, daemon=True)
    th.start()
    try:
        sess = LiveSession(LslSource(stream_name=name, timeout=5.0), decoder="bandpower")
        time.sleep(2.5)
        # The decoder is fit offline on the first 90 s of the recording; the live stream is then decoded.
        w = sess.decoder.window_n
        X, y = [], []
        segs = ReplaySource(x, fs, ch, lab).cue_times()
        for l, a, b in segs:
            if l != "rest" and b < 90:
                s = int(a * fs) + int(0.5 * fs)
                if s + w <= int(b * fs):
                    X.append(x[:, s:s + w]); y.append(l)
        sess.decoder.fit(X, y)
        age, dec = [], []
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            out = sess.predict()
            if out.get("ready") and out.get("sample_age_ms") is not None:
                age.append(out["sample_age_ms"]); dec.append(out["decode_ms"])
            time.sleep(1.0 / rate_hz)
        sess.stop()
        return {"transport": "LSL outlet -> LslSource (same machine)", "sample_age_ms": summarize(age),
                "decode_ms": summarize(dec), "decisions": len(age)}
    finally:
        stop.set(); th.join(2)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True, help="folder with SxxxR04/R08/R12.edf")
    ap.add_argument("--people", type=int, default=105)
    ap.add_argument("--decoder", default="csp", choices=["bandpower", "csp"])
    ap.add_argument("--realtime", type=int, default=0, help="also stream N people through real LSL")
    ap.add_argument("--out", default="")
    a = ap.parse_args(argv)
    import mne
    mne.set_log_level("ERROR")
    subs = sorted({os.path.basename(p)[:4] for p in glob.glob(os.path.join(a.data, "S*R04.edf"))})[:a.people]
    rows = []
    for s in subs:
        paths = [os.path.join(a.data, f"{s}R{r:02d}.edf") for r in (4, 8, 12)]
        if all(os.path.exists(p) for p in paths):
            r = run_person(paths, decoder=a.decoder); r["subject"] = s; rows.append(r)
            print(json.dumps(r))
    keys = ["cv_accuracy", "online_window_accuracy", "arm_moves_per_min_rest", "arm_move_precision"]
    summ = {k: {"median": float(np.median([r[k] for r in rows])), "q1": float(np.percentile([r[k] for r in rows], 25)),
                "q3": float(np.percentile([r[k] for r in rows], 75))} for k in keys}
    summ["n"] = len(rows)
    rt = [realtime_latency([os.path.join(a.data, f"{s}R04.edf")]) for s in subs[:a.realtime]]
    res = {"REPLAYED": "PhysioNet EEGMMIDB imagery runs, replayed (not live)", "decoder": a.decoder,
           "summary": summ, "realtime_lsl": rt, "people": rows}
    print(json.dumps({"summary": summ, "realtime_lsl": rt}, indent=1))
    if a.out:
        json.dump(res, open(a.out, "w"), indent=1)


if __name__ == "__main__":
    main()
