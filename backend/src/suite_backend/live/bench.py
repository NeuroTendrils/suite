"""Latency benchmark for the live loop: acquire -> features -> decode -> gate-ready command.

    python -m suite_backend.live.bench --kind brainflow --board-id -1 --seconds 30 --rate 10

Reports, per decision:
  decode_ms      pull + band-power features + LDA predict (backend compute)
  ipc_ms         the same call through the IPC registry dispatch (adds validation + JSON)
  sample_age_ms  age of the newest EEG sample when the decision is made (device -> host)
  decision_ms    sample_age_ms + ipc_ms: newest sample to a command the robot gate can take
The robot gate itself is measured by the Rust test `decoder_gate_latency` and the physical
arm response by the protocol in docs/guides/LATENCY.md.
"""

from __future__ import annotations

import argparse
import json
import statistics
import time

import numpy as np

from suite_backend.live.session import LiveSession
from suite_backend.live.sources import make_source


def _pct(xs: list[float], q: float) -> float:
    return float(np.percentile(np.asarray(xs), q)) if xs else float("nan")


def summarize(xs: list[float]) -> dict:
    xs = [x for x in xs if x is not None and np.isfinite(x)]
    if not xs:
        return {"n": 0}
    return {"n": len(xs), "mean": statistics.fmean(xs), "p50": _pct(xs, 50),
            "p95": _pct(xs, 95), "p99": _pct(xs, 99), "max": max(xs)}


def calibrate(sess: LiveSession, trials: int = 6, cue_s: float = 2.6, sleep=time.sleep) -> dict:
    """Alternate left/right cues; with real EEG, the person imagines the cued hand."""
    for i in range(trials):
        sess.cue_start("left_hand" if i % 2 == 0 else "right_hand")
        sleep(cue_s)
        sess.cue_end()
    return sess.train()


def run(kind: str = "simulated", seconds: float = 20.0, rate_hz: float = 10.0,
        window_s: float = 2.0, through_ipc: bool = True, **source_opts) -> dict:
    sess = LiveSession(make_source(kind, **source_opts), window_s=window_s)
    try:
        time.sleep(window_s + 0.3)
        cal = calibrate(sess)
        decode, age, ipc, decision = [], [], [], []
        dispatch = None
        if through_ipc:
            from suite_backend.ipc.handlers import live_cmds
            from suite_backend.ipc.protocol import RpcRequest
            from suite_backend.ipc.registry import REGISTRY

            live_cmds._SESSION["s"] = sess

            def dispatch(i: int) -> dict:
                # Same path as a desktop request: JSON line in -> validate -> handler -> JSON out.
                raw = json.dumps({"id": str(i), "command": "live.predict", "params": {}})
                resp = REGISTRY.dispatch(RpcRequest.model_validate_json(raw), None)
                body = json.loads(resp.model_dump_json())
                if not body["ok"]:
                    raise RuntimeError(f"live.predict failed: {body['error']}")
                return body["result"]
        period = 1.0 / rate_hz
        end = time.monotonic() + seconds
        nxt = time.monotonic()
        i = 0
        while time.monotonic() < end:
            i += 1
            if dispatch is not None:
                t0 = time.perf_counter()
                out = dispatch(i)
                ipc_ms = (time.perf_counter() - t0) * 1000.0
            else:
                out = sess.predict()
                ipc_ms = out.get("decode_ms", float("nan"))
            if out.get("ready"):
                decode.append(out["decode_ms"])
                ipc.append(ipc_ms)
                if out.get("sample_age_ms") is not None:
                    age.append(out["sample_age_ms"])
                    decision.append(out["sample_age_ms"] + ipc_ms)
            nxt += period
            time.sleep(max(0.0, nxt - time.monotonic()))
        return {"source": sess.status()["kind"], "sfreq": sess.sfreq, "window_s": window_s,
                "rate_hz": rate_hz, "calibration": cal,
                "decode_ms": summarize(decode), "ipc_ms": summarize(ipc),
                "sample_age_ms": summarize(age), "decision_ms": summarize(decision)}
    finally:
        if through_ipc:
            from suite_backend.ipc.handlers import live_cmds

            live_cmds._SESSION["s"] = None
        sess.stop()


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--kind", default="simulated", choices=["simulated", "virtual", "brainflow", "lsl"])
    ap.add_argument("--board-id", type=int, default=-1)
    ap.add_argument("--serial-port", default="")
    ap.add_argument("--seconds", type=float, default=20.0)
    ap.add_argument("--rate", type=float, default=10.0)
    ap.add_argument("--window", type=float, default=2.0)
    ap.add_argument("--json", default="")
    a = ap.parse_args(argv)
    opts = {"board_id": a.board_id, "serial_port": a.serial_port} if a.kind == "brainflow" else {}
    res = run(a.kind, a.seconds, a.rate, a.window, **opts)
    txt = json.dumps(res, indent=2)
    print(txt)
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            f.write(txt)


if __name__ == "__main__":
    main()
