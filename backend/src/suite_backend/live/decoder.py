from __future__ import annotations

import numpy as np
from sklearn.discriminant_analysis import LinearDiscriminantAnalysis
from sklearn.model_selection import cross_val_score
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

    def fit(self, windows: list[np.ndarray], labels: list[str]) -> dict:
        if len(set(labels)) < 2:
            raise ValueError("calibration needs at least two classes")
        X = np.stack([self.features(w) for w in windows])
        y = np.asarray(labels)
        folds = int(min(5, min(np.unique(y, return_counts=True)[1])))
        if folds >= 2:
            self.cv_accuracy = float(cross_val_score(self.model, X, y, cv=folds).mean())
        self.model.fit(X, y)
        self.classes = [str(c) for c in self.model.classes_]
        return {"classes": self.classes, "n_windows": len(labels), "cv_accuracy": self.cv_accuracy}

    def predict(self, window: np.ndarray) -> dict:
        if not self.classes:
            raise RuntimeError("decoder is not trained")
        p = self.model.predict_proba(self.features(window)[None, :])[0]
        i = int(np.argmax(p))
        return {"label": self.classes[i], "confidence": float(p[i]),
                "proba": [{"cls": c, "p": float(v)} for c, v in zip(self.classes, p)]}
