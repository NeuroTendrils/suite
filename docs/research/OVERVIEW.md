# An open consumer-EEG robot-arm stack where the bottleneck is the brain, not the software

**Ryan Jian** · Troy High School, Fullerton, CA · NeuroTendrils (student-led BCI nonprofit, 501(c)(3))
Research overview, December 2026. Code: github.com/NeuroTendrils/suite (branch `feat/live-eeg`)

## Summary

NeuroTendrils Suite is an open-source desktop platform that takes EEG from a headset, decodes the user's intent, and moves a robotic arm through a safety gate, with no data leaving the user's computer. This overview reports what the live loop costs in time and what limits it.

1. **Software is fast.** From the newest EEG sample to a command ready for the arm takes a median of **4.7 ms** (95th percentile 6.4 ms). This was measured with a **simulated headset** (BrainFlow's synthetic board at 250 Hz); it has not yet been measured on real hardware. The safety gate itself adds about 1.3 µs.
2. **The EEG window is the real delay.** On real EEG from 105 people, a CSP decoder is as accurate with a 0.5 s window (0.595) as with 3.5 s (0.602). The intervals all overlap, so there is no detectable gain from waiting longer, and even the shortest window costs 100 times more time than the software.
3. **Most people are hard to decode with three channels.** Only about one person in three decodes significantly above chance. That is why the system is built around a confidence gate, a dwell time, a cooldown and a watchdog rather than trusting every prediction.

## 1. Motivation

Brain-computer interfaces can give people with paralysis a way to act on the world ([Wolpaw et al. 2002](https://doi.org/10.1016/s1388-2457(02)00057-3)). Research platforms such as BCI2000 ([Schalk et al. 2004](https://doi.org/10.1109/tbme.2004.827072)) made lab BCIs reproducible. Consumer headsets and open tools such as Lab Streaming Layer ([Kothe et al. 2025](https://doi.org/10.1162/imag.a.136)) now make it possible to build one at home, but a home system that moves a physical arm needs two things a lab setup can assume: it has to be safe when the signal is bad, and it has to be honest about how well it actually decodes.

This project builds that system in the open and asks a design question: where in the loop does the time go, and is optimizing software the right priority?

Who it is for: about 5.4 million people in the US live with some form of paralysis (Christopher & Dana Reeve Foundation, 2013 survey), and implanted BCIs that let a few of them move robotic arms cost hundreds of thousands of dollars and require brain surgery. A non-invasive system will never match an implant's precision, but one that costs a few hundred dollars, runs on a laptop and is safe when the signal fails could reach people now, for simple tasks such as reaching for a cup. The honest question is how well it works for a real person, which is what the results below measure.

## 2. System

![Architecture](figures/neurotendrils_fig1_architecture.png)

**Figure 1. The live loop.** EEG samples stream into a Python backend (BrainFlow or LSL), which decodes left- vs right-hand motor imagery with CSP + LDA. An intent filter passes a command only when confidence is high enough, the same intent has held for a dwell time, and a cooldown has passed. A Rust safety gate re-checks confidence and cooldown and refuses any command unless the arm is armed and a heartbeat from live decoding arrived in the last 2 s. If heartbeats stop while the arm is enabled (headset unplugged, crashed backend, frozen stream) the arm is disarmed. The desktop app handles calibration and arming. The arm is a four-joint Waveshare RoArm-M2-S over USB serial.

Design choices:

- **Everything runs locally.** No EEG is uploaded.
- **Two independent safety layers.** The Python filter and the Rust gate check separately, so a bug in one does not move the arm.
- **Safety is tested in code.** The watchdog has automated tests for both cases: it disarms when decoding stops unexpectedly, and does not disarm when the user stops on purpose.

## 3. Methods

**Latency.** A benchmark runs the full live path on BrainFlow's synthetic board (250 Hz, 2 s window, 10 decisions per second) and timestamps each stage for 150 decisions: how old the newest sample is when decoding starts (sample age), decoding time, and the hand-off to the desktop app (IPC). The Rust gate is timed separately in a release-mode test against a mock serial link. Serial wire time is calculated from the command length (76 bytes at 115,200 baud), not measured.

**Decoding vs window length.** PhysioNet EEG Motor Movement/Imagery Dataset ([Goldberger et al. 2000](https://doi.org/10.1161/01.cir.101.23.e215)), 105 people, channels C3, Cz and C4, 45 imagery trials each. One window per trial, taken from the start of the trial, at 0.5, 1, 2 and 3.5 s. CSP + LDA ([Ramoser et al. 2000](https://doi.org/10.1109/86.895946)) and band power + LDA, scored by 5-fold cross-validation within each person with one window per trial, so no window from a test trial is in training. Chance is 0.50. A person counts as above chance when a one-sided binomial test gives p < 0.05.

## 4. Results

![Latency budget](figures/neurotendrils_fig2_latency.png)

**Figure 2. Where the time goes** (log scale, medians). On the simulated headset, a decision takes 4.7 ms from the newest sample (sample age 3.2 ms, IPC 1.5 ms, decoding 1.4 ms; the stages overlap, so they do not add exactly). The Rust gate takes 1.3 µs. Sending the command over serial takes about 6.6 ms (calculated). The shortest useful EEG window is 500 ms.

![Window length](figures/neurotendrils_fig3_window_length.png)

**Figure 3. Accuracy does not improve with longer windows.** **(a)** Each dot is one person's CSP + LDA accuracy; blue dots are significantly above chance. Black diamonds are means with 95% confidence intervals: 0.595, 0.601, 0.593 and 0.602 at 0.5, 1, 2 and 3.5 s. **(b)** The share of people above chance: 35%, 35%, 36% and 31%.

| Window | Waiting for data | Band power + LDA | CSP + LDA | People above chance (CSP) |
|---|---|---|---|---|
| 0.5 s | 500 ms | 0.532 | 0.595 | 35% |
| 1.0 s | 1,000 ms | 0.560 | 0.601 | 35% |
| 2.0 s | 2,000 ms | 0.552 | 0.593 | 36% |
| 3.5 s | 3,500 ms | 0.552 | 0.602 | 31% |

**What it means.** The software path costs about 5 ms and the EEG window at least 500 ms. Within that, a 0.5 s window is as accurate as a 3.5 s one on this data (no detectable difference, which is weaker than "equal": a small real gain could hide inside the intervals). So the most useful engineering work is on the signal side (better electrodes, more channels, better decoders, and shared control) rather than shaving milliseconds off software.

The second result matters more for real users. Two people in three cannot reliably control the arm with three channels and this decoder. A system that ignores that will move the arm on noise. NeuroTendrils treats a low-confidence prediction as "do nothing", and the user only gains motion when their own signal earns it.

## 5. Limitations

- **The latency numbers are from a simulated headset.** The full loop has not yet run end to end with a real headset and the arm.
- The decoding results are offline, from a public dataset, not from users controlling the arm.
- Three channels and one paradigm (motor imagery).
- The arm is a four-joint hobby arm; grasping and goal selection are future work.

## 6. Next steps

1. **Run the loop on real hardware** (consumer headset to arm) and repeat the latency benchmark with a hardware timestamp at both ends.
2. **A closed-loop user study**: task completion and error rate for people who do and do not decode above chance, with the confidence gate on and off.
3. **Shared autonomy**: let the decoder choose a goal and an automatic controller finish the motion, so the brain supplies intent and not fine control.
4. **More channels and better decoders**, tested with honest splits (see the LeakCheck overview).

## Code and data

All code, the latency benchmark (`python -m suite_backend.live.bench`), the window-length script and per-person results are in the repository on branch `feat/live-eeg`, with an AI-assistance disclosure (`AI_DISCLOSURE.md`).

## References

Goldberger, A. L., et al. (2000). PhysioBank, PhysioToolkit, and PhysioNet. *Circulation, 101*(23), e215–e220. https://doi.org/10.1161/01.cir.101.23.e215

Kothe, C., et al. (2025). The lab streaming layer for synchronized multimodal recording. *Imaging Neuroscience*. https://doi.org/10.1162/imag.a.136

Ramoser, H., Müller-Gerking, J., & Pfurtscheller, G. (2000). Optimal spatial filtering of single trial EEG during imagined hand movement. *IEEE Transactions on Rehabilitation Engineering, 8*(4), 441–446. https://doi.org/10.1109/86.895946

Schalk, G., et al. (2004). BCI2000: A general-purpose brain-computer interface (BCI) system. *IEEE Transactions on Biomedical Engineering, 51*(6), 1034–1043. https://doi.org/10.1109/tbme.2004.827072

Wolpaw, J. R., et al. (2002). Brain–computer interfaces for communication and control. *Clinical Neurophysiology, 113*(6), 767–791. https://doi.org/10.1016/s1388-2457(02)00057-3
