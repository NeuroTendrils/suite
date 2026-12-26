# NeuroTendrils Suite roadmap: 100 steps to industry grade

Checked items are done on `feat/live-eeg`. Order matters: the first block unblocks the Jan–Mar events (Neural Interfaces abstract, LLRISE, GTC, Uplink).

## A. Live loop (competition-critical)
- [x] 1. Live EEG via BrainFlow (Muse, OpenBCI, synthetic) and LSL
- [x] 2. Cue-based calibration with a reaction-time skip
- [x] 3. Live EEG goes through the same Rust safety gate as other sources
- [x] 4. Sample timestamps on every source, so signal age is measurable
- [x] 5. Latency benchmark CLI (`python -m suite_backend.live.bench`)
- [x] 6. Rust gate latency test (`decoder_gate_latency`)
- [x] 7. LATENCY.md with measured numbers and a 240 fps hardware protocol
- [ ] 8. Run the bench on a real Muse 2 and OpenBCI and commit the JSON
- [ ] 9. Film the 240 fps end-to-end test (30 commands) and add the median and p95
- [x] 10. Shorter sliding windows (0.5/1.0 s) with an accuracy vs latency table (docs/guides/LATENCY.md)

## B. Decoding quality
- [x] 11. CSP + LDA decoder option (standard MI baseline)
- [x] 12. Riemannian tangent-space decoder (in-house tangent space, no pyriemann dependency)
- [ ] 13. EEGNet template (replaces the stub) with ONNX export
- [x] 14. Probability smoothing (EMA) and a dwell requirement before commands
- [ ] 15. "Rest" class so the arm stays still when you are not imagining
- [ ] 16. Adaptive recalibration (unsupervised mean shift between sessions)
- [ ] 17. Per-user model files with metadata (date, headset, accuracy)
- [x] 18. Honest evaluation: whole-trial CV only (LeakCheck rule) in the calibration report
- [x] 19. Artifact rejection (blink/jaw thresholds) before decoding
- [ ] 20. Benchmark on BCI Competition IV 2a/2b and PhysioNet MI, with results table

## C. Shared autonomy and robot
- [ ] 21. Shared-autonomy blending: user intent × target prior
- [ ] 22. Object-target presets (cup, button) with workspace limits
- [ ] 23. Visual servoing stub with a USB camera (AprilTag)
- [ ] 24. Rust simulation backend (no arm needed) for demos and CI
- [ ] 25. 3D arm preview in the UI driven by commanded pose
- [ ] 26. Command log export (CSV) for papers
- [x] 27. Watchdog: auto-disarm if decoding stops for N seconds
- [ ] 28. Hardware E-stop button support (serial or USB HID)
- [ ] 29. Support a 6-DoF arm profile (matches the Jetson abstract)
- [ ] 30. Robot fault injection tests (unplug, garbage, slow firmware)

## D. Edge (Jetson Orin Nano)
- [ ] 31. Headless backend mode (no desktop) on Jetson
- [ ] 32. ARM64 wheels and install script
- [ ] 33. Latency and power on the Jetson (tegrastats), committed JSON
- [ ] 34. ONNX Runtime / TensorRT decoder path
- [ ] 35. Web UI served from the Jetson for a phone controller
- [ ] 36. Systemd service with auto-restart
- [ ] 37. Docker image for the Jetson
- [ ] 38. Edge vs laptop comparison table for GTC/Uplink
- [ ] 39. Offline mode (no network) verified
- [ ] 40. Submit to NVIDIA Jetson Community Projects

## E. Testing
- [x] 41. Backend pytest in CI
- [x] 42. Rust tests in CI
- [x] 43. Desktop vitest in CI
- [x] 44. Live bench smoke test in pytest
- [x] 45. Coverage reports (pytest-cov, vitest coverage) with a floor (backend 80%, CI floor 75%)
- [ ] 46. Property tests for the pose clamp and protocol (proptest)
- [ ] 47. Playwright end-to-end test of the BCI Lab with the fake backend
- [ ] 48. IPC fuzz test (random JSON at the registry)
- [ ] 49. Golden-file tests for EDF/BDF import
- [ ] 50. Nightly CI with real BrainFlow synthetic board

## F. CI/CD and packaging
- [ ] 51. Signed Windows installer (MSI) build in CI
- [ ] 52. macOS universal DMG with notarization
- [ ] 53. Linux AppImage and .deb
- [ ] 54. PyInstaller sidecar build per platform in CI
- [ ] 55. Auto-update via Tauri updater
- [ ] 56. Release workflow with changelog from conventional commits
- [ ] 57. Pin toolchains (Rust, Node, Flutter, Python) for reproducible builds
- [x] 58. Dependabot / Renovate for all ecosystems
- [ ] 59. Cache cargo/npm/pip in CI to cut build time
- [ ] 60. Pre-commit hooks (ruff, black, eslint, prettier, rustfmt, clippy)

## G. Security and privacy
- [ ] 61. Threat model doc (EEG is sensitive data; CA SB 1223)
- [ ] 62. Encrypt stored EEG at rest
- [ ] 63. Per-user normalization option from NeuroGuard before export
- [ ] 64. Consent screen and data-retention settings
- [ ] 65. Audit log of exports
- [ ] 66. CodeQL + cargo-audit + pip-audit + npm audit in CI (audit job added, report-only; triage findings)
- [ ] 67. Tauri CSP and capability review
- [ ] 68. Signed releases with checksums (SLSA provenance)
- [x] 69. SECURITY.md with a disclosure process
- [ ] 70. No network calls by default; document every endpoint

## H. UX and accessibility
- [x] 71. Signal age and decode time shown live in the Live panel
- [ ] 72. Calibration wizard with progress and quality feedback
- [ ] 73. Signal quality meter per channel (impedance proxy)
- [ ] 74. Keyboard-only operation and screen-reader labels (WCAG 2.2 AA)
- [ ] 75. Large-target mode for motor-impaired users
- [ ] 76. Dark/light themes checked for contrast
- [ ] 77. First-run tutorial with the simulated headset
- [ ] 78. Localized strings (English, Spanish, Chinese)
- [ ] 79. Error messages that say what to do next
- [ ] 80. In-app feedback/bug report export (logs, no EEG)

## I. Docs, research and community
- [x] 81. LIVE_EEG and LATENCY guides
- [x] 82. Architecture diagram (desktop ↔ backend ↔ robot)
- [ ] 83. API reference generated from the IPC registry
- [x] 84. CONTRIBUTING.md (done), CODE_OF_CONDUCT.md, issue/PR templates
- [ ] 85. Paper-ready methods section and figures from the bench
- [ ] 86. Demo video (60 s) for applications
- [ ] 87. NeuroLearn lesson: "how a BCI decides"
- [ ] 88. NeuroTendrils Labs chapter kit (hardware list, lesson plans)
- [ ] 89. Public dataset of the team's own calibration sessions (consented)
- [ ] 90. Citation file (done) and Zenodo DOI

## J. Organization and growth
- [ ] 91. Website with live demo (simulated) and download links
- [ ] 92. Metrics: downloads, chapters, students reached (monthly)
- [ ] 93. Advisor and robotics partner outreach
- [ ] 94. Grant applications with real metrics (Gloria Barron ~Apr 15)
- [ ] 95. Two pilot chapters via iExplore and Science Club
- [ ] 96. Monthly release cadence
- [ ] 97. Public roadmap board (GitHub Projects)
- [ ] 98. Good-first-issue labels for chapter students
- [ ] 99. Annual impact report
- [ ] 100. v1.0 release (license agreed by all contributors): signed installers, docs, measured latency, real-user pilot
