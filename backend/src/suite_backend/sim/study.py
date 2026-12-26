"""Virtual user study of the Suite's live loop: calibration -> decoder -> IntentFilter -> arm commands.

Every number this produces is SIMULATED (virtual participants, no headset, no person). It answers engineering
questions before anyone wears a cap: how many calibration trials are enough, how often the arm would move when the
person is resting, how long a deliberate command takes, and how those depend on the person's ERD strength.

Each virtual person goes through the real LiveSession code on a fake clock (so it runs faster than real time):
  1. calibration: `cal_trials` alternating left/right cues of `cue_s` seconds (same as the desktop Live panel)
  2. online: a scripted sequence of rest / left / right periods; the loop decodes at `rate_hz` and the IntentFilter
     fires commands. A command is correct if it matches the intent at that moment, wrong if it names the other hand,
     and a false alarm if the person was resting.

  python -m suite_backend.sim.study --people 30 --out results.json
"""
from __future__ import annotations

import argparse
import json

import numpy as np

from ..live.decoder import IntentFilter
from ..live.session import LiveSession
from .brain import Subject, population
from .source import VirtualBrainSource


class FakeClock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


def run_person(subject: Subject, cal_trials: int = 20, cue_s: float = 4.0, online_blocks: int = 12,
               block_s: float = 6.0, rate_hz: float = 10.0, decoder: str = "bandpower", seed: int = 0,
               threshold: float = 0.7, dwell: int = 3, rest_class: bool = False, refractory: int = 0,
               gate_cooldown_s: float = 2.5, clench_switch: bool = False, clench_s: float = 0.6,
               engage_s: float = 4.0) -> dict:
    clock = FakeClock()
    src = VirtualBrainSource("motor3", subject, sfreq=160.0, clock=clock)
    from ..live.switch import ClenchSwitch
    sw = ClenchSwitch(160.0, engage_s=engage_s) if clench_switch else None
    sess = LiveSession(src, clock=clock, decoder=decoder, intent=IntentFilter(threshold=threshold, dwell=dwell,
                                                                            refractory=refractory), switch=sw,
                       artifacts=False)   # keeps the published simulation numbers reproducible
    step = 1.0 / rate_hz

    def advance(sec):
        n = int(round(sec / step))
        for _ in range(n):
            clock.t += step
            sess.pull()

    advance(2.5)
    cues = ["left_hand", "right_hand"] + (["rest"] if rest_class else [])
    for i in range(cal_trials):
        sess.cue_start(cues[i % len(cues)])
        advance(cue_s)
        sess.cue_end()
        advance(1.5)
    cal = sess.train()

    rng = np.random.default_rng(seed)
    plan = []
    for _ in range(online_blocks):
        plan += ["rest", str(rng.choice(["left_hand", "right_hand"]))]
    hits = wrong = false_alarms = 0
    moves = {"correct": 0, "wrong": 0, "rest": 0}       # what passes the Rust gate's cooldown (controller.rs: 2.5 s)
    last_move = -1e9
    latencies: list[float] = []
    rest_s = intent_s = 0.0
    engages_at_rest = 0
    for intent in plan:
        if clench_switch and intent != "rest":
            # the person clenches their jaw briefly to tell the arm "listen", then imagines the movement
            src.brain.jaw = 1.0
            for _ in range(int(round(clench_s / step))):
                clock.t += step
                sess.predict()
            src.brain.jaw = 0.0
        src.intent = intent
        t_start = clock.t
        first = None
        for _ in range(int(round(block_s / step))):
            clock.t += step
            out = sess.predict()
            if not out.get("ready"):
                continue
            if intent == "rest" and out.get("clench"):
                engages_at_rest += 1
            cmd = out.get("command")
            if cmd is None:
                continue
            if clock.t - last_move >= gate_cooldown_s:
                last_move = clock.t
                moves["rest" if intent == "rest" else ("correct" if cmd == intent else "wrong")] += 1
            if intent == "rest":
                false_alarms += 1
            elif cmd == intent:
                hits += 1
                if first is None:
                    first = clock.t - t_start
            else:
                wrong += 1
        if intent == "rest":
            rest_s += block_s
        else:
            intent_s += block_s
            if first is not None:
                latencies.append(first)
    n_intent = sum(p != "rest" for p in plan)
    return {"erd_depth": subject.erd_depth, "cv_accuracy": cal["cv_accuracy"],
            "blocks_with_correct_command": len(latencies) / n_intent,
            "correct_commands": hits, "wrong_hand_commands": wrong,
            "false_alarms_per_min_rest": false_alarms / (rest_s / 60.0),
            "precision": hits / max(1, hits + wrong + false_alarms),
            "arm_moves_correct": moves["correct"], "arm_moves_wrong_hand": moves["wrong"],
            "arm_moves_per_min_rest": moves["rest"] / (rest_s / 60.0),
            "arm_move_precision": moves["correct"] / sum(moves.values()) if sum(moves.values()) else None,
            "false_engages_per_min_rest": engages_at_rest / (rest_s / 60.0),
            "median_time_to_command_s": float(np.median(latencies)) if latencies else None}


def summarize(rows: list[dict]) -> dict:
    def stat(k):
        v = np.array([r[k] for r in rows if r[k] is not None], float)
        return {"median": float(np.median(v)), "q1": float(np.percentile(v, 25)), "q3": float(np.percentile(v, 75)),
                "n": len(v)} if len(v) else None
    keys = ["cv_accuracy", "blocks_with_correct_command", "false_alarms_per_min_rest", "precision",
            "median_time_to_command_s", "arm_moves_per_min_rest", "arm_move_precision",
            "false_engages_per_min_rest"]
    out = {k: stat(k) for k in keys}
    erd = np.array([r["erd_depth"] for r in rows])
    out["by_erd"] = {}
    for lo, hi, name in ((0, 0.15, "weak ERD (<0.15)"), (0.15, 0.35, "moderate"), (0.35, 1, "strong ERD (>0.35)")):
        sub = [r for r, e in zip(rows, erd) if lo <= e < hi]
        if sub:
            out["by_erd"][name] = {"n": len(sub),
                                   "blocks_with_correct_command": float(np.median([s["blocks_with_correct_command"] for s in sub])),
                                   "false_alarms_per_min_rest": float(np.median([s["false_alarms_per_min_rest"] for s in sub])),
                                   "precision": float(np.median([s["precision"] for s in sub])),
                                   "arm_moves_per_min_rest": float(np.median([s["arm_moves_per_min_rest"] for s in sub])),
                                   "arm_move_precision": float(np.median([s["arm_move_precision"] for s in sub
                                                                          if s["arm_move_precision"] is not None] or [np.nan]))}
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--people", type=int, default=30)
    ap.add_argument("--cal-trials", type=int, default=20)
    ap.add_argument("--decoder", default="bandpower", choices=["bandpower", "csp"])
    ap.add_argument("--threshold", type=float, default=0.7)
    ap.add_argument("--dwell", type=int, default=3)
    ap.add_argument("--erd-mean", type=float, default=0.20)
    ap.add_argument("--erd-sd", type=float, default=0.25)
    ap.add_argument("--rest-class", action="store_true", help="calibrate a third 'rest' class")
    ap.add_argument("--refractory", type=int, default=0, help="decisions to skip after a command")
    ap.add_argument("--clench-switch", action="store_true", help="arm listens only after a jaw clench")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--out", default="")
    a = ap.parse_args(argv)
    import mne
    mne.set_log_level("ERROR")
    rows = [run_person(s, a.cal_trials, decoder=a.decoder, seed=a.seed + i, threshold=a.threshold, dwell=a.dwell,
                       rest_class=a.rest_class, refractory=a.refractory,
                       clench_switch=a.clench_switch)
            for i, s in enumerate(population(a.people, a.seed, erd_mean=a.erd_mean, erd_sd=a.erd_sd))]
    res = {"SIMULATED": True, "settings": vars(a), "summary": summarize(rows), "people": rows}
    print(json.dumps(res["summary"], indent=1))
    if a.out:
        json.dump(res, open(a.out, "w"), indent=1)


if __name__ == "__main__":
    main()
