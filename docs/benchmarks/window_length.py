"""Decoder accuracy vs window length on PhysioNet EEGMMIDB (C3/Cz/C4, left vs right imagery).

Usage: python window_length.py mi3ch.npz
The npz holds s{subject}_r{0,1,2}_X (trials x 3 x samples at 160 Hz) and matching _y,
built from runs 4, 8 and 12 (see the LeakCheck repo's eeg_results_code.py).
"""
import sys
import time

import numpy as np
import pandas as pd
from mne.decoding import CSP
from scipy.signal import butter, sosfiltfilt
from scipy.stats import binomtest
from sklearn.discriminant_analysis import LinearDiscriminantAnalysis as LDA
from sklearn.model_selection import StratifiedKFold, cross_val_score
from sklearn.pipeline import make_pipeline

FS = 160
WINDOWS = [0.5, 1.0, 2.0, 3.5]
SOS = butter(4, [8, 30], btype="band", fs=FS, output="sos")


def bandpower(X):
    out = []
    for lo, hi in [(8, 13), (13, 30)]:
        s = butter(4, [lo, hi], btype="band", fs=FS, output="sos")
        out.append(np.log(np.var(sosfiltfilt(s, X, axis=-1), axis=-1)))
    return np.concatenate(out, 1)


def csp_lda():
    return make_pipeline(CSP(n_components=2, reg="ledoit_wolf", log=True), LDA())


def main(path):
    d = np.load(path)
    subs = sorted({int(k.split("_")[0][1:]) for k in d.files})
    rows = []
    for W in WINDOWS:
        n = int(W * FS)
        for s in subs:
            X = np.concatenate([d[f"s{s}_r{r}_X"] for r in range(3)])[:, :, :n]
            y = np.concatenate([d[f"s{s}_r{r}_y"] for r in range(3)])
            cv = StratifiedKFold(5, shuffle=True, random_state=0)
            a_bp = cross_val_score(LDA(), bandpower(X), y, cv=cv).mean()
            a_csp = cross_val_score(csp_lda(), sosfiltfilt(SOS, X, axis=-1), y, cv=cv).mean()
            rows.append((W, s, len(y), a_bp, a_csp))
    df = pd.DataFrame(rows, columns=["window_s", "subject", "n_trials", "acc_bandpower", "acc_csp"])
    X = np.concatenate([d[f"s{subs[0]}_r{r}_X"] for r in range(3)])
    y = np.concatenate([d[f"s{subs[0]}_r{r}_y"] for r in range(3)])
    lat = {}
    for W in WINDOWS:
        n = int(W * FS)
        m = csp_lda().fit(sosfiltfilt(SOS, X[:, :, :n], axis=-1), y)
        ts = []
        for i in range(200):
            one = X[i % len(X) : i % len(X) + 1, :, :n]
            t = time.perf_counter()
            m.predict(sosfiltfilt(SOS, one, axis=-1))
            ts.append((time.perf_counter() - t) * 1e3)
        lat[W] = float(np.median(ts))

    def above(g):
        return np.mean([binomtest(round(a * n), n, 0.5, alternative="greater").pvalue < 0.05 for a, n in zip(g.acc_csp, g.n_trials)])

    summ = df.groupby("window_s").apply(lambda g: pd.Series({
        "mean_bp": g.acc_bandpower.mean(), "mean_csp": g.acc_csp.mean(),
        "frac_above_chance_csp": above(g), "decode_ms_csp": lat[g.name]})).reset_index()
    summ["data_wait_ms"] = summ.window_s * 1000
    df.to_csv("neurotendrils_window_length_per_subject.csv", index=False)
    summ.to_csv("neurotendrils_window_length.csv", index=False)
    print(summ.round(3).to_string(index=False))


if __name__ == "__main__":
    main(sys.argv[1])
