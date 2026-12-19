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
