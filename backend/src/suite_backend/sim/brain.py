"""A virtual participant: multichannel EEG with known, time-varying mental states.

What is modelled (each piece is standard EEG phenomenology, kept deliberately simple):

* Background: 1/f ("pink") activity per source, mixed into the electrodes by a smooth distance-based matrix, so
  neighbouring electrodes are correlated the way volume conduction makes them.
* Alpha / mu: amplitude-modulated (bursty) oscillators at an individual alpha frequency. Posterior alpha rises when
  the person relaxes or closes their eyes and falls when they focus (the basis of Emotif's relax/focus control).
  Sensorimotor mu over C3/C4 desynchronises over the hemisphere opposite an imagined hand movement (event-related
  desynchronisation, ERD), by a per-person depth: some people show strong ERD, many show little, as in real data.
* Stress / arousal: frontal beta up, alpha down, and a right-shifted frontal asymmetry, with a per-person gain.
* Artifacts with their own ground truth: blinks (large, slow, frontal), jaw clenches (broadband 20-100 Hz muscle
  over temporal sites), 50/60 Hz mains, and occasional electrode pops.

The generator is causal and chunked, so it can feed a live loop sample by sample, and every chunk returns the
ground-truth state per sample. Units: volts.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

# 2-D scalp positions (unit circle, nose up) for the electrodes used by the projects' headsets
POS = {
    "Fp1": (-0.31, 0.95), "Fp2": (0.31, 0.95), "AF3": (-0.33, 0.78), "AF4": (0.33, 0.78), "F7": (-0.81, 0.59),
    "F8": (0.81, 0.59), "F3": (-0.42, 0.52), "F4": (0.42, 0.52), "Fz": (0.0, 0.5), "FC5": (-0.67, 0.31),
    "FC6": (0.67, 0.31), "T7": (-1.0, 0.0), "T8": (1.0, 0.0), "C3": (-0.5, 0.0), "Cz": (0.0, 0.0), "C4": (0.5, 0.0),
    "CP5": (-0.67, -0.31), "CP6": (0.67, -0.31), "P7": (-0.81, -0.59), "P8": (0.81, -0.59), "Pz": (0.0, -0.5),
    "O1": (-0.31, -0.95), "O2": (0.31, -0.95), "TP9": (-0.95, -0.25), "TP10": (0.95, -0.25),
}
MONTAGES = {
    "insight": ["AF3", "AF4", "T7", "T8", "Pz"],
    "muse": ["TP9", "AF3", "AF4", "TP10"],
    "motor3": ["C3", "Cz", "C4"],
    "epoc": ["AF3", "F7", "F3", "FC5", "T7", "P7", "O1", "O2", "P8", "T8", "FC6", "F4", "F8", "AF4"],
    "lab8": ["Fz", "C3", "Cz", "C4", "Pz", "O1", "O2", "AF3"],
}
STATES = ("rest", "relax", "focus", "left_hand", "right_hand", "stress", "eyes_closed")


@dataclass
class Subject:
    """Person-level parameters. `population()` draws realistic spreads."""
    iaf: float = 10.0               # individual alpha frequency, Hz
    alpha_uv: float = 10.0          # resting posterior alpha amplitude, µV
    mu_uv: float = 6.0              # resting sensorimotor mu amplitude, µV
    erd_depth: float = 0.4          # fraction of contralateral mu lost during motor imagery (0 = non-responder)
    relax_gain: float = 0.6         # posterior alpha change with relax (+) / focus (-), fraction
    stress_gain: float = 0.5        # frontal beta increase under stress, fraction
    background_uv: float = 6.0      # 1/f background scale, µV
    blink_rate_min: float = 15.0    # blinks per minute
    seed: int = 0


def population(n: int, seed: int = 0, erd_mean: float = 0.20, erd_sd: float = 0.25) -> list[Subject]:
    """`n` virtual people. ERD depth is drawn from a clipped normal; the defaults are calibrated so CSP+LDA accuracy
    across virtual people matches the spread on real 3-channel motor-imagery data (see sim/calibrate.py)."""
    r = np.random.default_rng(seed)
    out = []
    for i in range(n):
        out.append(Subject(iaf=float(np.clip(r.normal(10.0, 0.9), 8.0, 12.5)),
                           alpha_uv=float(np.clip(r.lognormal(np.log(10), 0.35), 3, 30)),
                           mu_uv=float(np.clip(r.lognormal(np.log(6), 0.35), 2, 20)),
                           erd_depth=float(np.clip(r.normal(erd_mean, erd_sd), 0.0, 0.85)),
                           relax_gain=float(np.clip(r.normal(0.6, 0.25), 0.05, 1.2)),
                           stress_gain=float(np.clip(r.normal(0.5, 0.25), 0.0, 1.2)),
                           background_uv=float(np.clip(r.lognormal(np.log(6), 0.25), 3, 15)),
                           blink_rate_min=float(np.clip(r.normal(15, 5), 4, 30)),
                           seed=int(r.integers(1 << 30))))
    return out


class _Pink:
    """Causal 1/f noise per channel (Voss-McCartney style sum of held random values; cheap and stateful)."""

    def __init__(self, n_ch, rng, octaves=10):
        self.r, self.k = rng, octaves
        self.vals = rng.standard_normal((octaves, n_ch))
        self.count = 0

    def take(self, n):
        out = np.empty((n, self.vals.shape[1]))
        for i in range(n):
            self.count += 1
            c = self.count
            j = 0
            while j < self.k - 1 and c % 2 == 0:
                c //= 2; j += 1
            self.vals[j] = self.r.standard_normal(self.vals.shape[1])
            out[i] = self.vals.sum(0) + self.r.standard_normal(self.vals.shape[1])
        return out / np.sqrt(self.k + 1)


class _Burst:
    """Slowly varying positive envelope (bursty oscillation amplitude), mean 1."""

    def __init__(self, n_ch, rng, sfreq, tau=0.4):
        self.r, self.a = rng, np.exp(-1.0 / (tau * sfreq))
        self.x = np.zeros(n_ch)

    def take(self, n):
        out = np.empty((n, len(self.x)))
        s = np.sqrt(1 - self.a ** 2)
        for i in range(n):
            self.x = self.a * self.x + s * self.r.standard_normal(len(self.x))
            out[i] = self.x
        return np.exp(0.5 * out - 0.125)          # log-normal envelope, mean ~1


@dataclass
class VirtualBrain:
    montage: str | list[str] = "motor3"
    subject: Subject = field(default_factory=Subject)
    sfreq: float = 250.0
    mains_hz: float = 60.0
    mains_uv: float = 1.0
    pop_rate_min: float = 0.2
    state: str = "rest"
    blink_on: bool = True
    jaw: float = 0.0                   # 0..1, jaw clench level (set by scenarios)

    def __post_init__(self):
        self.channels = list(MONTAGES[self.montage]) if isinstance(self.montage, str) else list(self.montage)
        unknown = [c for c in self.channels if c not in POS]
        if unknown:
            raise ValueError(f"no position for {unknown}")
        self.rng = np.random.default_rng(self.subject.seed)
        P = np.array([POS[c] for c in self.channels])
        d = np.linalg.norm(P[:, None] - P[None], axis=-1)
        self.mix = np.exp(-(d / 0.45) ** 2)                 # volume conduction between electrodes
        self.mix /= self.mix.sum(1, keepdims=True)
        n = len(self.channels)
        self._pink = _Pink(n, self.rng)
        self._alpha_env = _Burst(n, self.rng, self.sfreq)
        self._mu_env = _Burst(2, self.rng, self.sfreq)
        self._beta_env = _Burst(n, self.rng, self.sfreq, tau=0.2)
        self._phase = self.rng.uniform(0, 2 * np.pi, 4)
        self._t = 0
        self._blink_left = 0
        self._smooth = {"alpha": 1.0, "muL": 1.0, "muR": 1.0, "beta": 1.0, "faa": 0.0}
        y = P[:, 1]; x = P[:, 0]
        self.w_post = np.clip(-y, 0, None) ** 1.5                      # posterior weight
        self.w_front = np.clip(y, 0, None) ** 1.5
        self.w_C3 = np.exp(-(np.linalg.norm(P - POS["C3"], axis=1) / 0.3) ** 2)
        self.w_C4 = np.exp(-(np.linalg.norm(P - POS["C4"], axis=1) / 0.3) ** 2)
        self.w_temp = np.exp(-(np.abs(np.abs(x) - 1.0) / 0.25) ** 2) * (np.abs(y) < 0.45)
        self.side = np.sign(x)

    # ----------------------------------------------------------------- targets for each state
    def _targets(self):
        s, S = self.state, self.subject
        t = {"alpha": 1.0, "muL": 1.0, "muR": 1.0, "beta": 1.0, "faa": 0.0}
        if s == "relax":
            t["alpha"] = 1 + S.relax_gain
        elif s == "eyes_closed":
            t["alpha"] = 1 + 2.5 * S.relax_gain
        elif s == "focus":
            t["alpha"] = max(0.15, 1 - 0.6 * S.relax_gain); t["beta"] = 1.15
        elif s == "left_hand":
            t["muR"] = 1 - S.erd_depth                    # right hemisphere (C4) desynchronises
            t["muL"] = 1 - 0.25 * S.erd_depth
        elif s == "right_hand":
            t["muL"] = 1 - S.erd_depth
            t["muR"] = 1 - 0.25 * S.erd_depth
        elif s == "stress":
            t["alpha"] = 1 - 0.3 * S.stress_gain; t["beta"] = 1 + S.stress_gain; t["faa"] = -0.3 * S.stress_gain
        return t

    def generate(self, n: int):
        """Next `n` samples. Returns (data [n_channels, n] in volts, info dict with per-sample ground truth)."""
        S, fs = self.subject, self.sfreq
        tt = (self._t + np.arange(n)) / fs
        tgt = self._targets()
        k = 1 - np.exp(-1.0 / (0.5 * fs))                     # state changes take ~0.5 s to settle
        sm = {key: np.empty(n) for key in self._smooth}
        for i in range(n):
            for key in self._smooth:
                self._smooth[key] += k * (tgt[key] - self._smooth[key])
                sm[key][i] = self._smooth[key]
        bg = self._pink.take(n) @ self.mix.T * S.background_uv
        ae = self._alpha_env.take(n); me = self._mu_env.take(n); be = self._beta_env.take(n)
        alpha = np.sin(2 * np.pi * S.iaf * tt + self._phase[0])[:, None] * ae * S.alpha_uv
        alpha *= (0.25 + self.w_post)[None] * sm["alpha"][:, None]
        alpha *= (1 + sm["faa"][:, None] * self.side[None] * self.w_front[None])
        muf = S.iaf + 0.5
        muL = np.sin(2 * np.pi * muf * tt + self._phase[1]) * me[:, 0] * S.mu_uv * sm["muL"]
        muR = np.sin(2 * np.pi * muf * tt + self._phase[2]) * me[:, 1] * S.mu_uv * sm["muR"]
        mu = muL[:, None] * self.w_C3[None] + muR[:, None] * self.w_C4[None]
        beta = np.sin(2 * np.pi * 21 * tt + self._phase[3])[:, None] * be * 2.0 * sm["beta"][:, None] * (0.5 + self.w_front)[None]
        x = bg + alpha + mu + beta
        blink = np.zeros(n, bool)
        if self.blink_on and self.state != "eyes_closed":
            p = S.blink_rate_min / 60.0 / fs
            for i in range(n):
                if self._blink_left == 0 and self.rng.random() < p:
                    self._blink_left = int(0.3 * fs)
                if self._blink_left > 0:
                    ph = 1 - self._blink_left / (0.3 * fs)
                    x[i] += 90.0 * np.sin(np.pi * ph) ** 2 * self.w_front * 2.5
                    blink[i] = True; self._blink_left -= 1
        if self.jaw > 0:
            emg = self.rng.standard_normal((n, len(self.channels)))
            emg = np.diff(np.vstack([np.zeros((1, emg.shape[1])), emg]), axis=0)   # high-pass: muscle is broadband-high
            x += emg * 25.0 * self.jaw * (0.2 + self.w_temp)[None]
        x += self.mains_uv * np.sin(2 * np.pi * self.mains_hz * tt)[:, None]
        if self.rng.random() < self.pop_rate_min / 60.0 * n / fs:
            c = self.rng.integers(len(self.channels)); x[:, c] += 150.0 * np.exp(-np.arange(n) / (0.2 * fs))
        self._t += n
        info = {"t": tt, "state": np.array([self.state] * n), "blink": blink, "jaw": np.full(n, self.jaw)}
        return (x.T * 1e-6), info
