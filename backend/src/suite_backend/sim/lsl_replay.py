"""Replay a PhysioNet EEGMMIDB recording (C3/Cz/C4) as a Lab Streaming Layer stream at its true rate (160 Hz).

    python -m suite_backend.sim.lsl_replay <SxxxRyy.edf> <seconds> <samples per chunk>

Chunks of 1 sample give the lowest sample age; 4-sample chunks (25 ms) mimic an amplifier that sends blocks.
Then run `python -m suite_backend.live.bench --kind lsl` against it (docs/guides/LATENCY.md)."""
import sys
import time


def main(argv=None):
    import mne
    import pylsl
    a = sys.argv[1:] if argv is None else argv
    edf, dur, C = a[0], float(a[1]), int(a[2]) if len(a) > 2 else 1
    mne.set_log_level("ERROR")
    raw = mne.io.read_raw_edf(edf, preload=True)
    mne.datasets.eegbci.standardize(raw)
    raw.pick(["C3", "Cz", "C4"])
    x, fs = raw.get_data() * 1e6, raw.info["sfreq"]
    info = pylsl.StreamInfo("EEGMMIDB-replay", "EEG", 3, fs, "float32", "eegmmidb-replay")
    ch = info.desc().append_child("channels")
    for n in ["C3", "Cz", "C4"]:
        ch.append_child("channel").append_child_value("label", n)
    out = pylsl.StreamOutlet(info, chunk_size=C)
    t0, i, N = time.perf_counter(), 0, x.shape[1]
    while time.perf_counter() - t0 < dur:
        due = int((time.perf_counter() - t0) * fs)
        while i + C <= due:   # loops the recording; each chunk is stamped when it is pushed
            k = i % (N - C)
            out.push_chunk(x[:, k:k + C].T.tolist(), pylsl.local_clock())
            i += C
        time.sleep(0.002)


if __name__ == "__main__":
    main()
