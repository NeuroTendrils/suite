# Security policy

NeuroTendrils Suite controls a robot arm and handles EEG, which is sensitive personal data (California SB 1223 treats neural data as sensitive personal information).

## Reporting a vulnerability

Please report it privately through GitHub's **Report a vulnerability** button on this repository's Security tab. Do not open a public issue. We aim to reply within 7 days and to fix confirmed issues within 30 days.

## Scope

In scope:

- The safety gate. Any way to move the arm while it is disarmed, after an E-stop, below the confidence threshold, or faster than the cooldown is critical.
- The IPC between the desktop and the backend, including commands outside the allowlist.
- EEG data exposure: files, logs, exports and network traffic.
- Release integrity: installers and update channels.

## Design rules

- The arm starts disarmed. Motion needs an operator confirmation, and every decoder command is re-checked in Rust.
- The backend accepts allowlisted commands only.
- The app makes no network calls unless the user connects an LSL stream or an HTTP arm.
