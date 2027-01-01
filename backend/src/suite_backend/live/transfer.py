"""A decoder that works before calibration: a population model with per-person alignment.

Every new user of a motor-imagery BCI normally sits through minutes of cued calibration before the arm moves at
all, and with a 3-channel headset the result is often near chance anyway. Here the decoder is trained in advance
on many people (PhysioNet EEGMMIDB, C3/Cz/C4). What differs most between people is the overall shape of their EEG
covariance, so each person's data is first re-centred on their own mean covariance ("Euclidean/Riemannian
alignment", Zanini et al. 2018, doi:10.1109/tbme.2017.2742541; He & Wu 2020, doi:10.1109/tbme.2019.2913914). That mean needs no labels: about 30 s of any EEG from the person
is enough (ten 3 s windows), gathered while they wait. Labelled trials, if the person does give some, are added to the population
data with a higher weight.

Offline, leave-one-person-out (docs/guides/CALIBRATION_FREE.md): 65.1% on 109 people with 10 unlabelled windows for
alignment and no labelled ones (2 s decision window, Dec 30 model); the earlier 3 s model scored 62.1% on the same
people, and each person's own decoder after every calibration trial 58.6%.
"""
from __future__ import annotations

import os

import numpy as np
from scipy.signal import butter, sosfiltfilt
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

BANDS = ((8.0, 13.0), (13.0, 30.0))
DEFAULT_MODEL = os.path.join(os.path.dirname(__file__), "models", "population_motor3.npz")
MOTOR7_MODEL = os.path.join(os.path.dirname(__file__), "models", "population_motor7.npz")


def model_for(channel_names) -> str:
    """The ready-now model a device can use: the 7-channel one (C5 to C6) on a research cap that has all seven,
    otherwise the 3-channel one (C3, Cz, C4). 67.3% vs 65.1% on the same 109 people: docs/guides/CALIBRATION_FREE.md."""
    have = {str(c).lower() for c in channel_names}
    if os.path.exists(MOTOR7_MODEL):
        want = [str(c).lower() for c in np.load(MOTOR7_MODEL, allow_pickle=False)["channels"]]
        if all(c in have for c in want):
            return MOTOR7_MODEL
    return DEFAULT_MODEL
_IU = None


def _fn(C, f):
    w, V = np.linalg.eigh(C)
    return (V * f(w)[..., None, :]) @ np.swapaxes(V, -1, -2)


def logm(C):
    return _fn(C, np.log)


def expm_sym(C):
    return _fn(C, np.exp)


def inv_sqrtm(C):
    return _fn(C, lambda w: w ** -0.5)


def band_covariances(x: np.ndarray, sfreq: float, drop_s: float = 0.0, shrink: float = 0.05) -> np.ndarray:
    """x: (n, ch, samples) or (ch, samples). Returns (n, bands, ch, ch) shrunk covariances."""
    x = np.atleast_3d(x) if x.ndim == 3 else x[None]
    n_ch = x.shape[1]
    out = []
    for lo, hi in BANDS:
        sos = butter(4, (lo, min(hi, 0.45 * sfreq)), btype="band", fs=sfreq, output="sos")
        y = sosfiltfilt(sos, x, axis=-1)[..., int(drop_s * sfreq):]
        C = np.einsum("nct,ndt->ncd", y, y) / y.shape[-1]
        tr = np.trace(C, axis1=1, axis2=2)[:, None, None]
        out.append((1 - shrink) * C + shrink * tr / n_ch * np.eye(n_ch))
    return np.stack(out, 1)


def tangent(C: np.ndarray, ref: np.ndarray) -> np.ndarray:
    """Tangent vectors of covariances C (n, b, c, c) at the reference ref (b, c, c), upper triangle, sqrt(2) off-diagonal."""
    c = C.shape[-1]
    iu = np.triu_indices(c)
    w = np.where(iu[0] == iu[1], 1.0, np.sqrt(2.0))
    P = inv_sqrtm(ref)
    W = np.einsum("bij,nbjk,bkl->nbil", P, C, P)
    return (logm(W)[..., iu[0], iu[1]] * w).reshape(len(C), -1)


def logeuclid_mean(C: np.ndarray) -> np.ndarray:
    """(n, b, c, c) -> (b, c, c)"""
    return expm_sym(logm(C).mean(0))


def _model():
    return make_pipeline(StandardScaler(), LogisticRegression(max_iter=500))


class AlignedPopulationDecoder:
    """Drop-in for BandPowerDecoder/CspLdaDecoder (same fit/predict/features/window_n/classes), plus `observe()`
    for unlabelled data. Ready to predict once `min_align` unlabelled windows have been observed."""

    def __init__(self, sfreq: float, window_s: float | None = None, model_path: str = DEFAULT_MODEL,
                 min_align: int = 10, own_weight: float = 10.0) -> None:
        z = np.load(model_path, allow_pickle=False)
        if window_s is None:      # use the window the model was trained on (older model files: 3 s)
            window_s = float(z["window_s"]) if "window_s" in z.files else 3.0
        # the band filters run over pad_s of earlier EEG too, which is then dropped (as in training)
        self.pad_s = float(z["pad_s"]) if "pad_s" in z.files else 0.0
        self.sfreq, self.window_n = sfreq, round((window_s + self.pad_s) * sfreq)
        self.min_align, self.own_weight = min_align, own_weight
        self.pop_X, self.pop_y = z["X"].astype(float), z["y"].astype(str)
        self.channels = [str(c) for c in z["channels"]]
        self.model = _model().fit(self.pop_X, self.pop_y)
        self.classes = [str(c) for c in self.model.classes_]
        self.cv_accuracy: float | None = float(z["loso_accuracy"]) if "loso_accuracy" in z.files else None
        self._logs: list[np.ndarray] = []       # log-covariances of observed unlabelled windows
        self.ref: np.ndarray | None = None

    # --- unlabelled alignment -------------------------------------------------------------------------
    def observe(self, window: np.ndarray) -> None:
        C = band_covariances(window[:, -self.window_n:], self.sfreq, drop_s=self.pad_s)[0]
        self._logs.append(logm(C))
        self._logs = self._logs[-120:]
        if len(self._logs) >= self.min_align:
            self.ref = expm_sym(np.mean(self._logs, axis=0))

    @property
    def aligned(self) -> bool:
        return self.ref is not None

    def features(self, window: np.ndarray) -> np.ndarray:
        if self.ref is None:
            raise RuntimeError(f"needs {self.min_align} unlabelled windows first ({len(self._logs)} so far)")
        return tangent(band_covariances(window[:, -self.window_n:], self.sfreq, drop_s=self.pad_s), self.ref)[0]

    # --- optional labelled trials ---------------------------------------------------------------------
    def fit(self, windows: list[np.ndarray], labels: list[str], groups=None) -> dict:
        del groups   # the population model's accuracy is leave-one-person-out, fixed at training time
        for w in windows:
            self.observe(w)
        X = np.stack([self.features(w) for w in windows])
        y = np.asarray(labels, dtype=str)
        keep = np.isin(y, self.classes)        # a 'rest' class is not in the population model
        wts = np.r_[np.ones(len(self.pop_y)), np.full(int(keep.sum()), self.own_weight)]
        self.model = _model()
        self.model.fit(np.r_[self.pop_X, X[keep]], np.r_[self.pop_y, y[keep]], logisticregression__sample_weight=wts)
        return {"classes": self.classes, "n_windows": int(keep.sum()), "cv_accuracy": self.cv_accuracy,
                "population_trials": len(self.pop_y)}

    def predict(self, window: np.ndarray) -> dict:
        p = self.model.predict_proba(self.features(window)[None, :])[0]
        i = int(np.argmax(p))
        return {"label": self.classes[i], "confidence": float(p[i]),
                "proba": [{"cls": c, "p": float(v)} for c, v in zip(self.classes, p)]}
