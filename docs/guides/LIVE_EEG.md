# Live EEG in the BCI Lab

The BCI Lab can now decode EEG as it streams from a headset and send approved predictions
through the same safety gate and Rust interlock as simulated and prerecorded EEG.

## Install

```bash
cd backend
pip install -e '.[live]'   # brainflow + pylsl
```

## Sources

| Source | Hardware | Notes |
| --- | --- | --- |
| BrainFlow synthetic board (id -1) | none | Real BrainFlow pipeline with generated data, for testing |
| BrainFlow Muse 2 / Muse S | Bluetooth | Forehead and ear sensors, so motor imagery is weak; good for attention/relaxation |
| BrainFlow OpenBCI Cyton / Ganglion | USB dongle (serial port) | Put electrodes at C3 and C4 for motor imagery |
| Lab Streaming Layer | anything that publishes an LSL `EEG` stream | EMOTIV (via its LSL bridge), OpenViBE, BlueMuse, NeuroPype |
| Backend simulator | none | Follows calibration cues; never a measurement |

## Flow

1. BCI Lab → *2 · EEG input* → **Live EEG** → choose the source → **Connect headset**.
2. **Calibrate**: the screen cues "left hand" / "right hand" imagery (4 s each, 2 s rest,
   alternating order). Windows of 2 s, starting 0.5 s after each cue, are labelled.
3. The backend trains the chosen decoder and reports cross-validated calibration accuracy:
   - **band power**: shrinkage LDA on log mu (8–13 Hz) and beta (13–30 Hz) power per channel;
   - **CSP**: common spatial patterns on 8–30 Hz, then shrinkage LDA;
   - **Riemannian**: mu and beta band covariances mapped to the tangent space at your own mean
     covariance, then shrinkage LDA. Least sensitive to drift and headset scale.

   Windows from one cue overlap by half, so the accuracy holds out **whole cues** (stratified
   group k-fold; `cv_scheme: "trial"` in `live.train`). Splitting overlapping windows across folds
   inflates the score, which is the LeakCheck rule. Window-level folds are used only when there
   are fewer than two cues per class, and `cv_scheme` then says `"window"`.
4. **Artifact rejection**: calibration windows whose peak-to-peak amplitude on any channel is more
   than 4× that channel's median are dropped before training (`rejected_windows`). While
   decoding, the same rule runs against your recent clean windows: a blink, movement or loose
   electrode returns `artifact: true`, never reaches the decoder, and resets any dwell in
   progress, so it cannot fire a command. With the clench switch on, the switch sees every window
   first, and a window at clench level is treated as the deliberate control it is: it arms the arm
   exactly as before and is never counted as an artifact. Turn rejection off with
   `artifact_rejection: false` in `live.start`. The simulation studies run with it off, so their
   published numbers are unchanged.
5. **Start decoding**: every 500 ms the last 2 s of EEG is classified. The prediction goes
   through the gate (confidence, mapping, agreement, cooldown); the Rust driver re-checks
   confidence and cooldown before any motion.

## Watchdog

While live decoding runs, the BCI Lab sends the arm a heartbeat after every fresh prediction (samples under 1 s old). The Rust controller refuses live-EEG commands without a heartbeat in the last 2 s, and disarms the arm if heartbeats stop while motion is enabled (headset unplugged, backend crash, frozen stream). Stopping decoding on purpose ends the watching without disarming. Tests: `watchdog_disarms_when_live_decoding_stops` and `live_commands_need_a_fresh_heartbeat_but_stopping_on_purpose_does_not_disarm` in `src-tauri/src/robot/controller.rs`.

## Backend commands

`live.sources`, `live.start`, `live.status`, `live.cue.start`, `live.cue.end`, `live.train`,
`live.predict`, `live.stop` (see `backend/src/suite_backend/ipc/handlers/live_cmds.py`).
`live.predict` returns `decode_ms` so you can report decoding latency.

## Honest limits

- Calibration accuracy is within-session; report it as such.
- Muse placement is far from the motor cortex; expect near-chance motor-imagery accuracy.
- End-to-end latency (EEG sample → arm motion) also includes the 500 ms poll, the agreement
  check and the 2.5 s decoder cooldown. Measure it on your hardware before quoting a number.
