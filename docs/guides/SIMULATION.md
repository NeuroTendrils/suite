# Testing without a headset: virtual participants and replayed EEG

Two ways to run the live loop (source, decoder, IntentFilter, robot gate) with no person in the cap. Neither is
a live measurement, and results from either must be labelled that way.

| | Virtual participant | Replayed recording |
|---|---|---|
| Code | `suite_backend.sim` (`VirtualBrain`, `VirtualBrainSource`) | `suite_backend.sim.replay` (`ReplaySource`, `stream_lsl`) |
| Signal | Generated EEG with a known mental state | Real human EEG from PhysioNet EEGMMIDB (C3/Cz/C4, 160 Hz) |
| Ground truth | Exact, sample by sample | The cue each person was following |
| Follows cues? | Yes: the virtual person does what the cue says | No: the recording plays as recorded |
| How to describe it | "simulated participants" | "replayed in real time from PhysioNet EEGMMIDB through an LSL outlet" |

## Virtual participants

Each virtual person has an individual alpha frequency, alpha and mu amplitudes, an ERD depth (how much the
mu rhythm over the opposite hemisphere drops during imagined hand movement), relax and stress gains, a blink
rate, and a 1/f background mixed across electrodes by volume conduction. States: `rest`, `left_hand`,
`right_hand`, `relax`, `focus`, `stress`, `eyes_closed`. Artifacts come with their own labels: blinks
(frontal), jaw clench (broadband above 20 Hz, temporal), mains hum and electrode pops. Montages: `insight`,
`muse`, `motor3`, `epoc`, `lab8`.

```bash
python -m suite_backend.live.bench --kind virtual          # latency bench on a virtual participant
python -m suite_backend.sim.study --people 60 --refractory 20 --out study.json
python -m suite_backend.sim.calibrate --real neurotendrils_window_length_per_subject.csv
```

### Calibrated against real people

The spread of ERD depth across virtual people is fitted so the Suite's own CSP+LDA decoder (3 channels,
45 trials, 5-fold) gives the same spread of accuracies as on the 105 real EEGMMIDB participants:

| | Real (EEGMMIDB, n=105) | Simulated (n=105) |
|---|---|---|
| Mean accuracy | 0.593 | 0.579 |
| SD | 0.157 | 0.152 |
| Share at or above 0.65 | 30% | 35% |

Two-sample KS test: D = 0.076, p = 0.92 (the two distributions can't be told apart). File:
`docs/research/simulation/population_calibration.json`. Fitted values: ERD depth ~ N(0.20, 0.25), clipped
to 0 to 0.85.

## Replayed recordings

```bash
python -m suite_backend.sim.replay --edf S001R04.edf S001R08.edf S001R12.edf   # LSL outlet, real time
python -m suite_backend.sim.replay_study --data eegmmidb/ --people 105 --realtime 2 --out replay.json
```

The Suite's normal LSL input picks the stream up like a headset. `replay_study` calibrates each person on
runs 4 and 8 through the same `cue_start`/`cue_end` path as the desktop panel, then decodes run 12 at 10 Hz.

## What the two agree on (December 2026)

![Simulation vs replay](../research/simulation/neurotendrils_fig4_simulation_vs_replay.png)

Recommended settings (CSP, refractory 20 decisions = 2 s, threshold 0.7, dwell 3, Rust gate cooldown 2.5 s):

| | Simulated (n=60) | Replayed real EEG (n=105) |
|---|---|---|
| Calibration CV accuracy, median | 0.62 | 0.60 |
| Arm moves that matched the intent, median | 29% | 29% |
| Unintended arm moves per minute of rest, median | 11.7 | 11.7 |

Without the refractory period the IntentFilter fires about 73 commands per minute of rest on simulated
people (median), and the Rust gate's cooldown is what keeps the arm to about 17 moves a minute.

**What this means:** with a two-class (left/right) decoder on three channels, about 2 of every 3 arm moves
are unintended, because the decoder has no way to say "nothing". Raising the threshold to 0.85 cuts rest moves
to 7.5 a minute but halves the share of intended moves that ever arrive. A calibrated rest class did not help in a one-person
simulated check (three-class accuracy fell to chance); it needs a proper test. The next step is an explicit idle/control switch (for example a deliberate
jaw clench or a long blink to arm and disarm), which the Suite's interlock already supports, and more
channels. Simulation and replay agree on this, so it doesn't depend on the simulator.

### Latency on replayed real EEG

Real EEG through an actual LSL outlet into `LslSource` on the same machine (2 people, 196 decisions each):
newest-sample age 15.7 to 16.1 ms (median), decode 1.1 to 1.2 ms (median). The sample age is mostly the
outlet's 1/32 s chunk size. This is separate from the 4.7 ms figure in LATENCY.md, which was measured on a
simulated BrainFlow board with no LSL hop.

## The fix: a jaw-clench on/off switch

`live/switch.py` (`ClenchSwitch`, passed to `LiveSession(switch=...)`): the arm listens only for 4 s after a
deliberate jaw clench (broadband power above 25 Hz, two checks in a row above the person's resting level) and
accepts one command per clench.

![Clench switch](../research/simulation/neurotendrils_fig5_clench_switch.png)

| | Replayed, off | Replayed, on | Simulated, off | Simulated, on |
|---|---|---|---|---|
| Arm moves per minute at rest, median | 11.7 | 1.0 | 11.7 | 0 |
| Arm moves that were intended, median | 29% | 40% | 29% | 55% |

In the replay the clench is simulated (30 µV RMS broadband noise added to the real EEG in the 0.6 s before each
cue). On real resting EEG the detector fired falsely 0.5 times a minute on average (median 0). 41 of 105
replayed people produced no arm move with the switch on: the decoder was never confident inside the window, so
the arm stayed still. The errors left are left/right confusions.

```bash
python -m suite_backend.sim.study --people 60 --decoder csp --refractory 20 --clench-switch
python -m suite_backend.sim.replay_study --data eegmmidb/ --people 105 --clench-switch
```

## Found by these tests

- `LslSource` read channel labels from the resolve result, which carries no channel description, so every
  stream showed up as EEG0, EEG1, ... It now reads them from the inlet. (Caught by the LSL round-trip test.)
- `IntentFilter` gained `idle_labels` (a calibrated `rest` class never becomes a command) and `refractory`.

Tests: `backend/tests/test_sim_brain.py` (16 tests: clench detection and the switch, planted alpha peak, contralateral ERD, relax/focus
alpha, frontal blinks, jaw EMG, population spread, live decoding of strong and non-responders, IntentFilter
rest/refractory, replay order and cues, LSL round trip).

## Shared autonomy: the brain picks the goal (simulation)

`suite_backend.live.autonomy` treats each decoded left/right as evidence about which goal the person wants instead of a step to take. The arm does not move while evidence builds. When one side is clearly ahead (a sequential probability ratio test at a 5% error rate, using the accuracy measured at calibration), the choice narrows like a binary search, and once one goal is left the controller drives straight to it in steps of at most 5 degrees per joint. Every step still goes through the Rust safety gate. Below 55% calibrated accuracy the selector refuses to start.

Simulated reaches to one of four targets (3,000 per row). Direct control is given every advantage: the person stops the instant the arm arrives.

| Decoder accuracy | Direct: unintended moves per reach | Goal selection: unintended moves | Goal selection: right goal | Commands, direct vs goal selection |
|---|---|---|---|---|
| 0.60 | 1.23 | 0.03 | 40% | 3.9 vs 53.2 |
| 0.65 | 0.97 | 0.07 | 88% | 3.3 vs 29.8 |
| 0.70 | 0.76 | 0.04 | 94% | 2.8 vs 18.7 |
| 0.80 | 0.39 | 0.02 | 98% | 2.1 vs 9.8 |
| 0.90 | 0.17 | 0.01 | 98% | 1.7 vs 4.9 |

Goal selection removes most unintended arm motion (0.76 to 0.04 moves per reach at 70% accuracy) and pays for it in time: about six times as many decoded commands. At 60% accuracy it is too slow to be useful within 60 commands. That matches the rest of this guide: the limit is the signal, not the software. Combined with the clench switch, the person clenches once and then steers only the choice, never the motion. These are simulations with an idealised decoder of fixed accuracy, not a user study.

Code: `backend/src/suite_backend/live/autonomy.py`. Tests: `backend/tests/test_autonomy.py` (6 tests).
