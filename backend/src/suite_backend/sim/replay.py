"""Replay real recorded EEG as if a headset were producing it.

Two ways, same data:

* `ReplaySource`: a LiveSession source that plays an array (or an EEGMMIDB EDF) on a clock, with the recording's own
  labels as ground truth. With a fake clock it runs faster than real time, for cohort studies.
* `stream_lsl()`: an LSL outlet at the recording's true sample rate (plus a marker stream with the cues), so the
  Suite's ordinary LSL input, or any LSL app, receives it exactly as it would a headset.

Wording for papers and posters: "replayed in real time from PhysioNet EEGMMIDB through an LSL outlet".
It is real human EEG, but it is not live: nobody is in the loop and nothing the system does changes the signal.

  python -m suite_backend.sim.replay --edf S001R04.edf S001R08.edf S001R12.edf      # stream until Ctrl-C
"""
from __future__ import annotations

import argparse
import time

import numpy as np

MOTOR3 = ("C3", "Cz", "C4")
# EEGMMIDB imagery runs (4, 8, 12): T1 = imagine left fist, T2 = imagine right fist, T0 = rest
EEGMMIDB_LABELS = {"T0": "rest", "T1": "left_hand", "T2": "right_hand"}


def load_eegmmidb(paths, channels=MOTOR3):
    """Concatenate EEGMMIDB EDF runs: returns (data [C, N] volts, sfreq, channel names, per-sample labels)."""
    import mne

    xs, labs, fs = [], [], None
    for p in paths:
        raw = mne.io.read_raw_edf(p, preload=True, verbose="ERROR")
        mne.datasets.eegbci.standardize(raw)
        raw.pick(list(channels))
        fs = raw.info["sfreq"]
        x = raw.get_data()
        lab = np.array(["rest"] * x.shape[1], dtype=object)
        for on, du, d in zip(raw.annotations.onset, raw.annotations.duration, raw.annotations.description):
            a, b = int(round(on * fs)), int(round((on + du) * fs))
            lab[a:b] = EEGMMIDB_LABELS.get(d, "rest")
        xs.append(x); labs.append(lab)
    return np.hstack(xs), float(fs), list(channels), np.concatenate(labs)


class ReplaySource:
    """Plays a recording on a clock. `truth` is the label of the newest sample. `intent` is read-only here: a
    replayed brain does not follow cues, so calibration must use the recording's own labels (see `cue_times`)."""

    kind = "replay"

    def __init__(self, data: np.ndarray, sfreq: float, channel_names, labels=None, clock=time.monotonic,
                 loop: bool = False) -> None:
        self.data, self.sfreq, self.channel_names = data, float(sfreq), list(channel_names)
        self.labels = labels if labels is not None else np.array(["unknown"] * data.shape[1], dtype=object)
        self._clock, self.loop = clock, loop
        self._t0: float | None = None
        self._pos = 0

    @classmethod
    def eegmmidb(cls, paths, **kw):
        x, fs, ch, lab = load_eegmmidb(paths)
        return cls(x, fs, ch, lab, **kw)

    @property
    def truth(self) -> str:
        return str(self.labels[max(0, self._pos - 1) % self.data.shape[1]])

    def cue_times(self):
        """(label, start_s, end_s) of each labelled segment in the recording."""
        out, lab = [], self.labels
        edges = np.flatnonzero(lab[1:] != lab[:-1]) + 1
        starts = np.r_[0, edges]
        ends = np.r_[edges, len(lab)]
        for a, b in zip(starts, ends):
            out.append((str(lab[a]), a / self.sfreq, b / self.sfreq))
        return out

    def start(self) -> None:
        self._t0 = self._clock()
        self._pos = 0

    def read(self) -> np.ndarray:
        assert self._t0 is not None, "start() first"
        due = int((self._clock() - self._t0) * self.sfreq)
        N = self.data.shape[1]
        if not self.loop:
            due = min(due, N)
        n = max(0, due - self._pos)
        idx = (self._pos + np.arange(n)) % N
        self._pos += n
        return self.data[:, idx]

    @property
    def finished(self) -> bool:
        return not self.loop and self._pos >= self.data.shape[1]

    @property
    def last_sample_time(self) -> float | None:
        if self._t0 is None or self._pos == 0:
            return None
        return self._t0 + self._pos / self.sfreq

    def clock(self) -> float:
        return self._clock()

    def stop(self) -> None:
        self._t0 = None


def stream_lsl(data, sfreq, channel_names, labels=None, name="EEGMMIDB-replay", chunk_s=1 / 32, seconds=None,
               stop_event=None):
    """Push `data` (volts) to an LSL outlet in µV at the true rate; labels go to a '<name>-markers' stream."""
    import pylsl

    info = pylsl.StreamInfo(name, "EEG", len(channel_names), sfreq, "float32", f"{name}-{id(data)}")
    chs = info.desc().append_child("channels")
    for c in channel_names:
        e = chs.append_child("channel")
        e.append_child_value("label", c); e.append_child_value("unit", "microvolts"); e.append_child_value("type", "EEG")
    info.desc().append_child_value("note", "replayed recording, not live EEG")
    out = pylsl.StreamOutlet(info, chunk_size=max(1, int(sfreq * chunk_s)))
    mk = pylsl.StreamOutlet(pylsl.StreamInfo(f"{name}-markers", "Markers", 1, 0, "string", f"{name}-mk-{id(data)}"))
    step = max(1, int(round(sfreq * chunk_s)))
    t0 = pylsl.local_clock()
    pos, N, last = 0, data.shape[1], None
    while (seconds is None or pos < seconds * sfreq) and not (stop_event and stop_event.is_set()):
        due = int((pylsl.local_clock() - t0) * sfreq)
        while pos + step <= due:
            idx = (pos + np.arange(step)) % N
            out.push_chunk((data[:, idx].T * 1e6).astype(np.float32).tolist())
            if labels is not None:
                lab = str(labels[idx[-1]])
                if lab != last:
                    mk.push_sample([lab]); last = lab
            pos += step
        time.sleep(chunk_s / 4)
    return pos


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--edf", nargs="+", required=True, help="EEGMMIDB imagery runs (R04/R08/R12)")
    ap.add_argument("--name", default="EEGMMIDB-replay")
    ap.add_argument("--seconds", type=float, default=None)
    a = ap.parse_args(argv)
    x, fs, ch, lab = load_eegmmidb(a.edf)
    print(f"Replaying {x.shape[1] / fs:.0f} s of {', '.join(ch)} at {fs:g} Hz on LSL stream '{a.name}' "
          "(replayed recording, not live EEG). Ctrl-C to stop.")
    try:
        stream_lsl(x, fs, ch, lab, name=a.name, seconds=a.seconds)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
