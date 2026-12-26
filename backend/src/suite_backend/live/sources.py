from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Protocol

import numpy as np


class LiveSource(Protocol):
    kind: str
    sfreq: float
    channel_names: list[str]

    def start(self) -> None: ...
    def read(self) -> np.ndarray:
        """Samples since the last call, shape (n_channels, n_samples), in volts."""
        ...
    def stop(self) -> None: ...


# ---------------------------------------------------------------- simulated


@dataclass
class SimulatedSource:
    """Motor-imagery EEG generated in the backend; never a measurement.

    Mirrors `apps/desktop/src/lib/simEeg.ts`: imagining a hand movement lowers the
    8-12 Hz mu rhythm over the opposite hemisphere (C4 for left, C3 for right).
    `intent` is set by calibration cues or by tests to choose the simulated class.
    """

    sfreq: float = 128.0
    channel_names: list[str] = field(default_factory=lambda: ["C3", "C4"])
    noise_uv: float = 4.0
    seed: int = 0
    intent: str = "rest"
    kind: str = "simulated"
    _t0: float | None = None
    _emitted: int = 0
    _rng: np.random.Generator | None = None
    _clock: object = time.monotonic

    def start(self) -> None:
        self._rng = np.random.default_rng(self.seed)
        self._t0 = self._clock()  # type: ignore[operator]
        self._emitted = 0

    def _mu_gain(self, ch: str) -> float:
        if self.intent == "left_hand" and ch == "C4":
            return 0.5
        if self.intent == "right_hand" and ch == "C3":
            return 0.5
        return 1.0

    def generate(self, n: int) -> np.ndarray:
        assert self._rng is not None, "start() first"
        t = (self._emitted + np.arange(n)) / self.sfreq
        out = np.zeros((len(self.channel_names), n))
        for i, ch in enumerate(self.channel_names):
            sig = np.zeros(n)
            for f in range(1, 31):
                sig += (5.0 / f) * np.sin(2 * np.pi * f * t + self._rng.uniform(0, 2 * np.pi))
            sig += 10.0 * self._mu_gain(ch) * np.sin(2 * np.pi * 10.0 * t + self._rng.uniform(0, 0.3))
            sig += self.noise_uv * self._rng.standard_normal(n)
            out[i] = sig * 1e-6
        self._emitted += n
        return out

    def read(self) -> np.ndarray:
        assert self._t0 is not None, "start() first"
        due = int((self._clock() - self._t0) * self.sfreq)  # type: ignore[operator]
        return self.generate(max(0, due - self._emitted))

    @property
    def last_sample_time(self) -> float | None:
        """Clock time at which the newest emitted sample was due (same clock as `clock`)."""
        if self._t0 is None or self._emitted == 0:
            return None
        return self._t0 + (self._emitted - 1) / self.sfreq

    @property
    def clock(self):
        return self._clock

    def stop(self) -> None:
        self._t0 = None


# ---------------------------------------------------------------- BrainFlow


class BrainFlowSource:
    """Any BrainFlow board: Muse 2/S, OpenBCI Cyton/Ganglion, the synthetic board (id -1), ..."""

    kind = "brainflow"

    def __init__(self, board_id: int = -1, serial_port: str = "", mac_address: str = "",
                 channels: list[int] | None = None) -> None:
        from brainflow.board_shim import BoardShim, BrainFlowInputParams

        params = BrainFlowInputParams()
        params.serial_port = serial_port
        params.mac_address = mac_address
        self._board = BoardShim(board_id, params)
        self.board_id = board_id
        eeg = BoardShim.get_eeg_channels(board_id)
        self._rows = [eeg[i] for i in channels] if channels else eeg
        try:
            names = BoardShim.get_eeg_names(board_id)
            self.channel_names = [names[eeg.index(r)] for r in self._rows]
        except Exception:  # noqa: BLE001 - some boards have no names
            self.channel_names = [f"EEG{r}" for r in self._rows]
        self.sfreq = float(BoardShim.get_sampling_rate(board_id))
        try:
            self._ts_row: int | None = BoardShim.get_timestamp_channel(board_id)
        except Exception:  # noqa: BLE001 - boards without a timestamp row
            self._ts_row = None
        self.last_sample_time: float | None = None  # unix seconds of the newest sample
        self.clock = time.time

    def start(self) -> None:
        self._board.prepare_session()
        self._board.start_stream()

    def read(self) -> np.ndarray:
        data = self._board.get_board_data()  # drains the buffer
        if self._ts_row is not None and data.shape[1]:
            self.last_sample_time = float(data[self._ts_row, -1])
        return data[self._rows] * 1e-6  # BrainFlow EEG is in microvolts

    def stop(self) -> None:
        try:
            self._board.stop_stream()
        finally:
            self._board.release_session()


# ---------------------------------------------------------------- Lab Streaming Layer


class LslSource:
    """First EEG stream on the network (EMOTIV via LSL, OpenViBE, NeuroPype, BlueMuse, ...)."""

    kind = "lsl"

    def __init__(self, stream_name: str | None = None, timeout: float = 3.0,
                 units: str = "uV") -> None:
        import pylsl

        pred = f"name='{stream_name}'" if stream_name else "type='EEG'"
        found = pylsl.resolve_bypred(pred, 1, timeout)
        if not found:
            raise RuntimeError(f"no LSL stream matching {pred}")
        info = found[0]
        self._inlet = pylsl.StreamInlet(info, max_buflen=10)
        self.sfreq = float(info.nominal_srate())
        n = info.channel_count()
        try:  # resolve() returns a header without <desc>; the inlet's own info has the channel labels
            info = self._inlet.info(timeout)
        except Exception:  # noqa: BLE001, S110 - labels are a nicety; fall back to EEG0..n
            pass
        names: list[str] = []
        ch = info.desc().child("channels").child("channel")
        for _ in range(n):
            names.append(ch.child_value("label") or f"EEG{len(names)}")
            ch = ch.next_sibling()
        self.channel_names = names
        self._scale = 1e-6 if units == "uV" else 1.0
        self.last_sample_time: float | None = None  # LSL clock seconds of the newest sample
        self.clock = pylsl.local_clock

    def start(self) -> None:
        self._inlet.open_stream()

    def read(self) -> np.ndarray:
        chunk, stamps = self._inlet.pull_chunk(timeout=0.0)
        if not chunk:
            return np.zeros((len(self.channel_names), 0))
        if stamps:
            self.last_sample_time = float(stamps[-1]) + self._inlet.time_correction()
        return np.asarray(chunk).T * self._scale

    def stop(self) -> None:
        self._inlet.close_stream()


# ---------------------------------------------------------------- factory


def available_sources() -> list[dict]:
    out = [{"kind": "simulated", "available": True, "note": "Generated, not a measurement."},
           {"kind": "virtual", "available": True,
            "note": "Virtual participant (suite_backend.sim): simulated EEG with known intent, not a measurement."}]
    for kind, mod in (("brainflow", "brainflow"), ("lsl", "pylsl")):
        try:
            __import__(mod)
            out.append({"kind": kind, "available": True})
        except Exception:  # noqa: BLE001 - a broken native lib is "unavailable"
            out.append({"kind": kind, "available": False,
                        "note": "pip install suite-backend[live]"})
    return out


def make_source(kind: str, **opts) -> LiveSource:
    if kind == "simulated":
        return SimulatedSource(**{k: v for k, v in opts.items() if k in {"seed", "noise_uv"}})
    if kind == "virtual":
        from suite_backend.sim.brain import Subject
        from suite_backend.sim.source import VirtualBrainSource

        subj = Subject(**{k: v for k, v in opts.items() if k in Subject.__dataclass_fields__})
        return VirtualBrainSource(montage=opts.get("montage", "motor3"), subject=subj,
                                  sfreq=float(opts.get("sfreq", 250.0)))
    if kind == "brainflow":
        return BrainFlowSource(**{k: v for k, v in opts.items()
                                  if k in {"board_id", "serial_port", "mac_address", "channels"}})
    if kind == "lsl":
        return LslSource(**{k: v for k, v in opts.items() if k in {"stream_name", "units"}})
    raise ValueError(f"unknown live source: {kind}")
