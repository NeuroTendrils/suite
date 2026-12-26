# AI use disclosure (branch feat/live-eeg)

The Suite before this branch (through the Congressional App Challenge 2026 entry) is unchanged by this disclosure.

Every commit on `feat/live-eeg` (2026-12-18 to 2026-12-20) was written with Claude (Anthropic) at the request of the project lead, Ryan Jian, and reviewed by him before merging. That covers:

- Live EEG input (BrainFlow, LSL, simulated), calibration and real-time decoding in the BCI Lab
- The CSP+LDA decoder option, intent smoothing with dwell, and the live-EEG watchdog in the Rust controller
- The latency benchmark (`python -m suite_backend.live.bench`), `docs/guides/LATENCY.md` and the window-length analysis (`docs/benchmarks/`)
- CI fixes, the security audit workflow, coverage floor, SECURITY.md, CONTRIBUTING.md, CODE_OF_CONDUCT.md, CITATION.cff, issue and PR templates, the architecture diagram and ROADMAP.md (an MIT license file was drafted and withdrawn until all contributors agree)

Competitions that limit AI-written code must be told about this. The measured numbers come from running the code, not from the AI; the latency figures are on a simulated headset until repeated on hardware.
