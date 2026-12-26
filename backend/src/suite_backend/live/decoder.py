from __future__ import annotations

import numpy as np
from sklearn.base import BaseEstimator, TransformerMixin
from sklearn.discriminant_analysis import LinearDiscriminantAnalysis
from sklearn.model_selection import StratifiedGroupKFold, StratifiedKFold, cross_val_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

BANDS: dict[str, tuple[float, float]] = {"mu": (8.0, 13.0), "beta": (13.0, 30.0)}


def log_bandpower(window: np.ndarray, sfreq: float,
                  bands: dict[str, tuple[float, float]] = BANDS) -> np.ndarray:
    """Log band power per channel and band from a Hann-windowed FFT. window: (n_ch, n_samp)."""
    x = window - window.mean(axis=1, keepdims=True)
    x = x * np.hanning(x.shape[1])
    spec = np.abs(np.fft.rfft(x, axis=1)) ** 2
    freqs = np.fft.rfftfreq(x.shape[1], 1.0 / sfreq)
    feats = []
    for lo, hi in bands.values():
        m = (freqs >= lo) & (freqs < hi)
        feats.append(np.log(spec[:, m].mean(axis=1) + 1e-30))
    return np.concatenate(feats)


def cv_score(pipe, X: np.ndarray, y: np.ndarray, groups=None) -> tuple[float | None, str | None]:
    """Cross-validated accuracy, holding out whole calibration trials when `groups` (one trial id per window) is
    given. Windows cut from the same cue overlap and share slow drifts, so splitting them across folds inflates the
    score (the LeakCheck rule). Falls back to window-level folds only when there are too few trials per class."""
    y = np.asarray(y)
    if groups is not None and len(groups) == len(y):
        g = np.asarray(groups)
        per_class = min(len(np.unique(g[y == c])) for c in np.unique(y))
        k = int(min(5, per_class))
        if k >= 2:
            cv = StratifiedGroupKFold(n_splits=k, shuffle=True, random_state=0)
            return float(cross_val_score(pipe, X, y, cv=cv, groups=g).mean()), "trial"
    k = int(min(5, min(np.unique(y, return_counts=True)[1])))
    if k < 2:
        return None, None
    return float(cross_val_score(pipe, X, y, cv=StratifiedKFold(n_splits=k)).mean()), "window"


class BandPowerDecoder:
    """Shrinkage LDA on log mu/beta power: the classic, fast, calibration-friendly MI baseline."""

    def __init__(self, sfreq: float, window_s: float = 2.0) -> None:
        self.sfreq = sfreq
        self.window_n = round(window_s * sfreq)
        self.model = make_pipeline(StandardScaler(),
                                   LinearDiscriminantAnalysis(solver="lsqr", shrinkage="auto"))
        self.classes: list[str] = []
        self.cv_accuracy: float | None = None

    def features(self, window: np.ndarray) -> np.ndarray:
        return log_bandpower(window[:, -self.window_n:], self.sfreq)

    def fit(self, windows: list[np.ndarray], labels: list[str], groups=None) -> dict:
        if len(set(labels)) < 2:
            raise ValueError("calibration needs at least two classes")
        X = np.stack([self.features(w) for w in windows])
        y = np.asarray(labels)
        self.cv_accuracy, scheme = cv_score(self.model, X, y, groups)
        self.model.fit(X, y)
        self.classes = [str(c) for c in self.model.classes_]
        return {"classes": self.classes, "n_windows": len(labels), "cv_accuracy": self.cv_accuracy,
                "cv_scheme": scheme}

    def predict(self, window: np.ndarray) -> dict:
        if not self.classes:
            raise RuntimeError("decoder is not trained")
        p = self.model.predict_proba(self.features(window)[None, :])[0]
        i = int(np.argmax(p))
        return {"label": self.classes[i], "confidence": float(p[i]),
                "proba": [{"cls": c, "p": float(v)} for c, v in zip(self.classes, p)]}


class CspLdaDecoder(BandPowerDecoder):
    """Common spatial patterns on 8-30 Hz band-passed EEG, then shrinkage LDA.

    The standard motor-imagery pipeline when more than two channels are available
    (OpenBCI Cyton, EMOTIV); with two channels it reduces to a log-variance ratio.
    """

    def __init__(self, sfreq: float, window_s: float = 2.0, n_components: int = 4) -> None:
        super().__init__(sfreq, window_s)
        from scipy.signal import butter

        self._sos = butter(4, [8.0, 30.0], btype="bandpass", fs=sfreq, output="sos")
        self.n_components = n_components
        self._csp = None

    def _filt(self, window: np.ndarray) -> np.ndarray:
        from scipy.signal import sosfiltfilt

        w = window[:, -self.window_n:]
        return sosfiltfilt(self._sos, w - w.mean(axis=1, keepdims=True), axis=1)

    def features(self, window: np.ndarray) -> np.ndarray:  # one window -> CSP log-variance
        if self._csp is None:
            raise RuntimeError("decoder is not trained")
        return self._csp.transform(self._filt(window)[None])[0]

    def fit(self, windows: list[np.ndarray], labels: list[str], groups=None) -> dict:
        from mne.decoding import CSP

        if len(set(labels)) < 2:
            raise ValueError("calibration needs at least two classes")
        X = np.stack([self._filt(w) for w in windows])
        y = np.asarray(labels)
        k = int(min(self.n_components, X.shape[1]))
        pipe = make_pipeline(CSP(n_components=k, log=True, reg="ledoit_wolf"), StandardScaler(),
                             LinearDiscriminantAnalysis(solver="lsqr", shrinkage="auto"))
        # CSP is refit inside each fold, so the score is not inflated by the spatial filter.
        self.cv_accuracy, scheme = cv_score(pipe, X, y, groups)
        self._csp = CSP(n_components=k, log=True, reg="ledoit_wolf").fit(X, y)
        self.model.fit(self._csp.transform(X), y)
        self.classes = [str(c) for c in self.model.classes_]
        return {"classes": self.classes, "n_windows": len(labels), "cv_accuracy": self.cv_accuracy,
                "cv_scheme": scheme}


class TangentSpace(BaseEstimator, TransformerMixin):
    """Band covariances mapped to the tangent space at the training data's log-Euclidean mean.

    The reference is learned in `fit`, so inside cross-validation it never sees the held-out trials."""

    def __init__(self, sfreq: float = 128.0) -> None:
        self.sfreq = sfreq

    def _covs(self, X):
        from suite_backend.live.transfer import band_covariances

        return band_covariances(np.asarray(X), self.sfreq)

    def fit(self, X, y=None):
        from suite_backend.live.transfer import logeuclid_mean

        self.ref_ = logeuclid_mean(self._covs(X))
        return self

    def transform(self, X):
        from suite_backend.live.transfer import tangent

        return tangent(self._covs(X), self.ref_)


class RiemannDecoder(BandPowerDecoder):
    """Riemannian tangent-space decoder: mu and beta band covariances, re-centred on the person's own mean, then
    shrinkage LDA. Robust to the scale and drift differences that hurt band power, and works from two channels up
    (Barachant et al. 2012, doi:10.1109/TBME.2011.2172210)."""

    def __init__(self, sfreq: float, window_s: float = 2.0) -> None:
        super().__init__(sfreq, window_s)
        self._ts: TangentSpace | None = None

    def _pipe(self):
        return make_pipeline(TangentSpace(self.sfreq), StandardScaler(),
                             LinearDiscriminantAnalysis(solver="lsqr", shrinkage="auto"))

    def features(self, window: np.ndarray) -> np.ndarray:
        if self._ts is None:
            raise RuntimeError("decoder is not trained")
        return self._ts.transform(window[None, :, -self.window_n:])[0]

    def fit(self, windows: list[np.ndarray], labels: list[str], groups=None) -> dict:
        if len(set(labels)) < 2:
            raise ValueError("calibration needs at least two classes")
        X = np.stack([w[:, -self.window_n:] for w in windows])
        y = np.asarray(labels)
        self.cv_accuracy, scheme = cv_score(self._pipe(), X, y, groups)
        self._ts = TangentSpace(self.sfreq).fit(X)
        self.model.fit(self._ts.transform(X), y)
        self.classes = [str(c) for c in self.model.classes_]
        return {"classes": self.classes, "n_windows": len(labels), "cv_accuracy": self.cv_accuracy,
                "cv_scheme": scheme}


class ArtifactGate:
    """Holds decoding while a window looks like a blink, jaw clench or loose electrode.

    The threshold is relative to the wearer's own recent signal: a window is rejected when any channel's
    peak-to-peak amplitude exceeds `k` times that channel's median over recent accepted windows. Being relative
    makes it work for any headset and unit. It stays open until `min_windows` windows have been seen."""

    def __init__(self, k: float = 4.0, min_windows: int = 10, history: int = 120) -> None:
        if k <= 1 or min_windows < 1:
            raise ValueError("k must be > 1 and min_windows >= 1")
        self.k, self.min_windows, self.history = k, min_windows, history
        self._ptp: list[np.ndarray] = []
        self.rejected = 0

    @staticmethod
    def _amp(window: np.ndarray) -> np.ndarray:
        x = window - np.median(window, axis=1, keepdims=True)
        return np.ptp(x, axis=1)

    @property
    def ready(self) -> bool:
        return len(self._ptp) >= self.min_windows

    def threshold(self) -> np.ndarray | None:
        return self.k * np.median(np.stack(self._ptp), axis=0) if self.ready else None

    def check(self, window: np.ndarray, learn: bool = True) -> bool:
        """True if the window is an artifact. Clean windows (and every window before the gate is ready) are learned."""
        a = self._amp(window)
        thr = self.threshold()
        bad = bool(thr is not None and np.any(a > thr))
        if bad:
            self.rejected += 1
        elif learn:
            self._ptp.append(a)
            self._ptp = self._ptp[-self.history:]
        return bad

    def reset(self) -> None:
        self._ptp, self.rejected = [], 0


class IntentFilter:
    """Turns noisy per-window probabilities into deliberate commands.

    Exponential smoothing of the class probabilities, then the same label must stay above
    `threshold` for `dwell` consecutive decisions. After a command fires, the filter needs
    `dwell` fresh frames again, so one long imagery period cannot fire repeatedly at the
    decision rate. The Rust gate still applies its own threshold and cooldown.
    """

    def __init__(self, alpha: float = 0.4, threshold: float = 0.7, dwell: int = 3,
                 idle_labels: tuple[str, ...] = ("rest",), refractory: int = 0) -> None:
        if not 0 < alpha <= 1 or dwell < 1 or refractory < 0:
            raise ValueError("alpha must be in (0, 1], dwell >= 1, refractory >= 0")
        self.alpha, self.threshold, self.dwell = alpha, threshold, dwell
        self.idle_labels = set(idle_labels)   # a calibrated "rest" class never becomes a command
        self.refractory = refractory          # decisions to sit out after a command fires
        self.reset()

    def reset(self) -> None:
        self.p: dict[str, float] = {}
        self._label: str | None = None
        self._count = 0
        self._quiet = 0

    def update(self, proba: list[dict]) -> dict:
        for item in proba:
            c, v = item["cls"], float(item["p"])
            self.p[c] = v if c not in self.p else self.alpha * v + (1 - self.alpha) * self.p[c]
        label = max(self.p, key=self.p.get)
        conf = self.p[label]
        if conf >= self.threshold and label == self._label:
            self._count += 1
        elif conf >= self.threshold:
            self._label, self._count = label, 1
        else:
            self._label, self._count = None, 0
        fire = self._count >= self.dwell and label not in self.idle_labels and self._quiet == 0
        if self._quiet:
            self._quiet -= 1
        if fire:
            self._count = 0
            self._quiet = self.refractory
        return {"smoothed_label": label, "smoothed_confidence": conf,
                "command": label if fire else None, "dwell": self._count}
