# Live loop latency: EEG sample → decision → safety gate → arm

How long it takes from the newest EEG sample to a move command leaving the computer, measured stage by stage.

## Measured (software path, 2026-12-19, Linux x86-64 cloud VM)

| Stage | How measured | p50 | p95 | p99 |
|---|---|---|---|---|
| Sample age at decision (BrainFlow synthetic board, 250 Hz) | `last_sample_time` vs clock | 3.2 ms | 4.6 ms | 4.7 ms |
| Pull + band-power features + LDA predict | `decode_ms` | 1.4 ms | 1.6 ms | 1.7 ms |
| Same, through the IPC registry (JSON in → validate → handler → JSON out) | `ipc_ms` | 1.6 ms | 1.8 ms | 2.0 ms |
| **Newest sample → command ready for the gate** | `decision_ms` | **4.7 ms** | **6.4 ms** | **6.6 ms** |
| Rust safety gate: confidence + cooldown + armed checks → link write (mock link) | `cargo test decoder_gate_latency` | 0.0013 ms | n/a | 0.0051 ms |
| USB serial wire time, 76-byte `T:102` command at 115200 baud | 76 × 10 bits / 115200 | 6.6 ms | n/a | n/a |

That puts the software path at about **11 ms** from the newest sample to the last byte on the wire, at the median.
Raw results are in `docs/benchmarks/live-loop-*.json`. Each run made 150 decisions at 10 Hz over 15 s.

What these numbers are not:

- **The decoder window is a separate latency.** The decision uses the last 2.0 s of EEG, so a change in intention only fully shows after the window fills. That is about 1 s on average for a band-power decoder. Shorter windows react faster but are noisier. Report both numbers.
- **The cooldown is deliberate.** The default `decoder_cooldown` of 2.5 s and `motion_interval` of 0.6 s are safety limits, not latency.
- **These numbers leave out Bluetooth, servo motion and the Tauri webview round trip.** Bluetooth headsets (Muse) add tens of ms. The hardware protocol below measures all of it.

## Real recording through LSL (2026-12-30, Linux x86-64 cloud VM)

The 4.7 ms above came from a synthetic board. This replaces the synthetic signal with real EEG: PhysioNet EEGMMIDB
S001 run 4 (C3/Cz/C4), streamed at its true 160 Hz through a Lab Streaming Layer outlet
(`python -m suite_backend.sim.lsl_replay`), read by the same live loop. 600 decisions at 10 Hz over 60 s each.
Still no physical headset: Bluetooth and the amplifier's own buffering are not in these numbers.

| Delivery | Decode (p50 / p95) | Through IPC | Newest sample age | **Newest sample → command ready for the gate** |
|---|---|---|---|---|
| 1 sample per LSL chunk | 1.15 / 1.49 ms | 1.32 / 1.68 ms | 3.75 / 7.57 ms | **6.2 / 9.0 ms** |
| 4 samples per chunk (25 ms blocks, like many amplifiers) | 1.32 / 1.74 ms | 1.50 / 1.97 ms | 12.3 / 13.3 ms | **13.9 / 15.1 ms** |

The compute stays near 1.5 ms. What changes is how long the newest sample has waited, which the device's sample rate
and block size set, not the software. Raw: `docs/benchmarks/live-loop-lsl-replay-eegmmidb-chunk{1,4}.json`.

## Window length: accuracy vs waiting for data (real EEG, 2026-12-20)

The decoder needs a window of EEG before it can decide, so the window length is usually the biggest delay in the loop, far above the ~5 ms of software. Measured on PhysioNet EEGMMIDB motor imagery (left vs right hand, imagined), 105 people, channels C3/Cz/C4, 45 trials each, window taken from the start of each trial, 5-fold cross-validation with one window per trial (no split leakage). Mean accuracy across people, chance = 0.50:

| Window | Waiting for data | Band power + LDA | CSP + LDA | People significantly above chance (CSP, binomial p<0.05) | CSP decode time |
|---|---|---|---|---|---|
| 0.5 s | 500 ms | 0.532 | 0.595 | 35% | 0.57 ms |
| 1.0 s | 1000 ms | 0.560 | 0.601 | 35% | 0.57 ms |
| 2.0 s | 2000 ms | 0.552 | 0.593 | 36% | 0.58 ms |
| 3.5 s | 3500 ms | 0.552 | 0.602 | 31% | 0.59 ms |

What it means: on three channels, CSP accuracy is flat from 0.5 s to 3.5 s, so a 0.5–1 s window gives the same accuracy with a fraction of the delay. CSP beats band power at every length. Only about a third of people decode clearly above chance with three channels and 45 trials, which is why the Suite keeps the confidence gate, dwell and cooldown. Data: `docs/benchmarks/neurotendrils_window_length.csv` and `..._per_subject.csv`.

## Reproduce

```bash
cd backend
pip install -e ".[live]"
python -m suite_backend.live.bench --kind brainflow --board-id -1 --seconds 15 --json synth.json
python -m suite_backend.live.bench --kind brainflow --board-id 22 --seconds 60 --json muse2.json  # real Muse 2
python -m suite_backend.live.bench --kind lsl --seconds 60 --json lsl.json                       # any LSL stream
cd ../apps/desktop/src-tauri && cargo test --release decoder_gate_latency -- --nocapture
```

## Hardware protocol (end to end, for the poster)

1. Mount a phone recording at 240 fps so it sees both the arm and the laptop screen. The BCI Lab flashes the decision label when a command is accepted.
2. Run 30 accepted commands, alternating left and right.
3. For each command, count the frames from the screen flash to the first visible arm motion, then divide by 240 to get seconds.
4. Report the median and the 95th percentile, plus the software numbers above, so judges see where the time goes.
5. Optional, for a sensor-to-sensor number: tap the headset (artifact spike) and measure spike → arm motion the same way.
