"""Check the virtual population against real data, and fit its ERD spread so the simulator is honest.

Target: per-person CSP+LDA accuracy on 3-channel motor imagery (C3/Cz/C4, 45 trials per person, 2 s windows) from
PhysioNet EEGMMIDB, 105 people (`neurotendrils_window_length_per_subject.csv`, produced by the NeuroTendrils
analysis). The simulator's ERD-depth distribution is chosen so the same decoder, on the same number of trials,
gives the same spread of accuracies across virtual people: mean, SD and the share clearly above chance.

  python -m suite_backend.sim.calibrate --real path/to/neurotendrils_window_length_per_subject.csv
"""
from __future__ import annotations

import argparse
import csv
import json

import numpy as np

import mne

from ..live.decoder import CspLdaDecoder
from .brain import VirtualBrain, population
from .scenario import Schedule

mne.set_log_level("ERROR")
ABOVE_CHANCE = 0.65      # rough per-person "clearly above chance" bar for 45 two-class trials (binomial p<.05 ~ 0.64)


def epochs(brain: VirtualBrain, trials: int, seed: int, window_s: float = 2.0):
    """Cue-locked 2 s windows (starting 0.5 s into each 4 s cue, as in the real analysis) and labels."""
    sch = Schedule.motor_imagery(trials=trials, seed=seed)
    x, st = sch.record(brain)
    fs = brain.sfreq
    w = int(window_s * fs)
    X, y = [], []
    pos = 0
    for dur, state, _ in sch.segments:
        n = int(round(dur * fs))
        if state in ("left_hand", "right_hand"):
            a = pos + int(0.5 * fs)
            X.append(x[:, a:a + w]); y.append(state)
        pos += n
    return X, y


def person_accuracy(subject, trials=45, folds=5, sfreq=160.0, seed=0) -> float:
    """5-fold CV accuracy of the Suite's own CSP+LDA decoder for one virtual person (same as the real analysis)."""
    b = VirtualBrain("motor3", subject, sfreq=sfreq)
    X, y = epochs(b, trials + (trials % 2), seed)
    y = np.array(y)
    idx = np.arange(len(y))
    rng = np.random.default_rng(seed)
    rng.shuffle(idx)
    correct = 0
    for k in range(folds):
        te = idx[k::folds]
        tr = np.setdiff1d(idx, te)
        d = CspLdaDecoder(sfreq, window_s=2.0, n_components=2)
        d.fit([X[i] for i in tr], list(y[tr]))
        for i in te:
            correct += d.predict(X[i])["label"] == y[i]
    return correct / len(y)


def cohort(n=105, seed=0, **pop_kw):
    accs = np.array([person_accuracy(s, seed=seed + i) for i, s in enumerate(population(n, seed, **pop_kw))])
    return {"n": n, "mean": float(accs.mean()), "sd": float(accs.std(ddof=1)),
            "above_chance": float((accs >= ABOVE_CHANCE).mean()), "acc": accs.tolist()}


def real_summary(path, window_s=2.0):
    a = [float(r["acc_csp"]) for r in csv.DictReader(open(path)) if abs(float(r["window_s"]) - window_s) < 1e-9]
    a = np.array(a)
    return {"n": len(a), "mean": float(a.mean()), "sd": float(a.std(ddof=1)),
            "above_chance": float((a >= ABOVE_CHANCE).mean()), "acc": a.tolist()}


def fit(real, n=105, grid_mean=(0.15, 0.2, 0.25), grid_sd=(0.15, 0.25), seed=0):
    best = None
    for m in grid_mean:
        for s in grid_sd:
            c = cohort(n, seed, erd_mean=m, erd_sd=s)
            loss = (c["mean"] - real["mean"]) ** 2 + (c["sd"] - real["sd"]) ** 2 + 0.25 * (c["above_chance"] - real["above_chance"]) ** 2
            row = {"erd_mean": m, "erd_sd": s, "loss": loss, **{k: c[k] for k in ("mean", "sd", "above_chance")}}
            print(json.dumps(row))
            if best is None or loss < best["loss"]:
                best = {**row, "acc": c["acc"]}
    return best


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--real", required=True)
    ap.add_argument("--n", type=int, default=105)
    ap.add_argument("--out", default="")
    a = ap.parse_args(argv)
    real = real_summary(a.real)
    print("real", json.dumps({k: real[k] for k in ("n", "mean", "sd", "above_chance")}))
    best = fit(real, a.n)
    ks = __import__("scipy.stats", fromlist=["ks_2samp"]).ks_2samp(real["acc"], best["acc"])
    best["ks_p"] = float(ks.pvalue)
    print("best", json.dumps({k: v for k, v in best.items() if k != "acc"}))
    if a.out:
        json.dump({"real": {k: real[k] for k in ("n", "mean", "sd", "above_chance")}, "simulated": best,
                   "note": "SIMULATED cohort vs real EEGMMIDB per-person accuracies"}, open(a.out, "w"), indent=1)


if __name__ == "__main__":
    main()
