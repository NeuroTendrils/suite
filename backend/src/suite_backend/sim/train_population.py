"""Build the calibration-free population model (live/models/population_motor3.npz) from PhysioNet EEGMMIDB.

    python -m suite_backend.sim.train_population --data <folder with SxxxR04/R08/R12.edf> [--out path]

Each imagined left/right-hand trial gives one 2 s window (0.25-2.25 s after the cue), band-filtered with 1 s of
earlier EEG in front that is then dropped, as the live buffer allows (the old 3 s window from 0.5 s, filtered on
its own, scored 3 points lower: docs/guides/CALIBRATION_FREE.md) on C3/Cz/C4. Each person is
aligned on the log-Euclidean mean covariance of their own trials (no labels used for that), then mapped to the
tangent space. The script also scores the model leave-one-person-out: for each person, the model is refit without
them, aligned on their first 10 unlabelled trials only, and tested on their last run.
"""
from __future__ import annotations

import argparse
import glob
import json
import os

import numpy as np

from ..live.transfer import _model, band_covariances, logeuclid_mean, tangent
from .replay import MOTOR3, load_eegmmidb


def person_epochs(paths, win_s=2.0, lead_s=0.25, pad_s=1.0, channels=MOTOR3):
    runs = []
    for p in paths:
        x, fs, _ch, lab = load_eegmmidb([p], channels)
        X, y = [], []
        on = np.flatnonzero((lab[1:] != lab[:-1]) & (lab[1:] != "rest")) + 1
        for a in on:
            s, e = a + int((lead_s - pad_s) * fs), a + int((lead_s + win_s) * fs)
            if s >= 0 and e <= x.shape[1] and lab[a] == lab[e - 1]:
                X.append(x[:, s:e]); y.append(lab[a])
        runs.append((band_covariances(np.stack(X), fs, drop_s=pad_s), np.array(y)))
    return runs, fs


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", default=None, help="default: live/models/population_motor<channels>.npz")
    ap.add_argument("--channels", default=",".join(MOTOR3), help="comma-separated, e.g. C5,C3,C1,Cz,C2,C4,C6 for research caps")
    ap.add_argument("--align-trials", type=int, default=10)
    ap.add_argument("--win-s", type=float, default=2.0)
    ap.add_argument("--lead-s", type=float, default=0.25)
    ap.add_argument("--pad-s", type=float, default=1.0, help="extra EEG before the window, filtered then dropped")
    a = ap.parse_args(argv)
    chans = tuple(c.strip() for c in a.channels.split(",") if c.strip())
    if a.out is None:
        a.out = os.path.join(os.path.dirname(__file__), "..", "live", "models", f"population_motor{len(chans)}.npz")
    import mne
    mne.set_log_level("ERROR")
    subs = sorted({os.path.basename(p)[:4] for p in glob.glob(os.path.join(a.data, "S*R04.edf"))})
    P = {}
    for s in subs:
        paths = [os.path.join(a.data, f"{s}R{r:02d}.edf") for r in (4, 8, 12)]
        if all(os.path.exists(p) for p in paths):
            P[s], fs = person_epochs(paths, a.win_s, a.lead_s, a.pad_s, chans)
    feats = {}
    for s, runs in P.items():
        C = np.concatenate([c for c, _ in runs]); y = np.concatenate([l for _, l in runs])
        feats[s] = (tangent(C, logeuclid_mean(C)), y)
    accs = {}
    for s, runs in P.items():
        Xo = np.concatenate([feats[o][0] for o in P if o != s]); yo = np.concatenate([feats[o][1] for o in P if o != s])
        cal = np.concatenate([c for c, _ in runs[:2]])
        ref = logeuclid_mean(cal[:a.align_trials])
        Ct, yt = runs[2]
        accs[s] = float((_model().fit(Xo, yo).predict(tangent(Ct, ref)) == yt).mean())
    X = np.concatenate([f[0] for f in feats.values()]).astype(np.float32)
    y = np.concatenate([f[1] for f in feats.values()])
    loso = float(np.mean(list(accs.values())))
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    np.savez_compressed(a.out, X=X, y=y.astype("U16"), channels=np.array(chans), sfreq=fs, window_s=a.win_s, lead_s=a.lead_s, pad_s=a.pad_s, loso_accuracy=loso,
                        people=len(P), source="PhysioNet EEGMMIDB runs 4/8/12, imagined left/right hand")
    print(json.dumps({"people": len(P), "trials": len(y), "loso_accuracy_mean": loso,
                      "loso_accuracy_median": float(np.median(list(accs.values()))),
                      "above_0.6": int(sum(v > 0.6 for v in accs.values())), "window_s": a.win_s, "channels": list(chans), "out": os.path.abspath(a.out)}))
    return accs


if __name__ == "__main__":
    main()
