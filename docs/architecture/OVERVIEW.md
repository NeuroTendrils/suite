# Architecture overview

NeuroTendrils Suite is a **local-first, multi-subject EEG research OS** — not an EEGLAB clone. Hierarchy:

```text
Study → Subject → Session → Run → Recording → DataStream(s)
```

## Runtime

| Layer | Role |
|-------|------|
| **Tauri (Rust)** | Window, process lifecycle, **allowlisted** `suite_call` only |
| **React (TypeScript)** | Utilitarian UI — no scientific logic in the renderer |
| **Python `suite_backend`** | Domain, NeuroFlow, NeuroStudio, MNE / sklearn I/O |

IPC is a private Unix domain socket (a named pipe on Windows). JSON request/response lines with Pydantic schemas. No free-form code execution from the UI.

## Product modules

| Module | Role |
|--------|------|
| **NeuroFlow** | Import, sync, validate, visualize, reject, plans, ICA, ERP, epochs, features, analysis |
| **NeuroStudio** | Datasets, splits, templates (EEGNet recommend placeholder), train/eval/infer/explain/report/export |
| **Hub / Teams** | Future cloud; `visibility` / quota interfaces only today |

## Science stack

- **MNE-Python** — I/O, filtering, ICA (FastICA via scikit-learn), epochs, ERP
- **scikit-learn** — ICA peer dep + utilitarian ML train/eval/explain
- **Braindecode** — optional (`pip install suite-backend[ml]`); templates catalogued; **training not wired** (recommend always EEGNet)

## Provenance rules

1. **Never mutate source raw files.**
2. Processing writes immutable artifacts (`DatasetArtifact`, FIF derivatives, joblib models) with parent links, parameters, checksums where applicable.
3. Human judgment is stored as `Annotation` + `HumanDecision` (reject masks, ICA keep/reject, epoch reject).
4. Working FIF for visualization may be **promoted** via `DataStream.sample_paths["fif"]` while `fif_original` / import sources remain.

## Workspace layout

```text
workspace/studies/{study_id}/
  study.json
  streams/ (+ samples/)
  sync/
  epochs/
  features/
  datasets/ (+ arrays/)
  plans/
  artifacts/
  experiments/
  models/
  results/
  reports/
  exports/
  logs/
```

## UI surface (desktop)

Tabs: Import · Visualizer · Sync · Validate · Events · Preprocess · Epochs · Features · Analysis · Dataset · Studio · Report · Export.

Visualizer modes: Signal · ICA · ERP · Epochs.

## Related docs

- [Pipeline phases](../pipeline/PHASES.md)
- [IPC command reference](../reference/IPC.md)
- [User guide](../guides/USER_GUIDE.md)
- [Developer guide](../guides/DEVELOPER.md)

## Live BCI loop (desktop ↔ backend ↔ robot)

```mermaid
flowchart LR
    H[EEG headset<br/>BrainFlow / LSL / simulated] -->|samples + timestamps| S[Live source<br/>ring buffer]
    subgraph Backend [Python suite_backend]
        S --> D[Decoder<br/>band-power LDA or CSP+LDA]
        D --> I[IntentFilter<br/>EMA + dwell]
    end
    I -->|live.predict over IPC| UI[React BCI Lab<br/>agreement gate]
    UI -->|robot_live_heartbeat| G
    UI -->|robot_decoder_command| G
    subgraph Rust [Tauri / Rust]
        G[Safety gate<br/>armed, confidence, cooldown,<br/>limits, live watchdog] -->|JSON over serial / HTTP| L[Link]
    end
    L --> A[RoArm-M2-S]
    A -->|feedback| G
    E[E-stop] -.latched, own handle.-> L
```

Every motion, whatever its source, goes through the same Rust gate. Live-EEG commands are also refused unless the backend produced a fresh prediction within the watchdog window (2 s by default), and the arm is disarmed if live predictions stop arriving while motion is enabled. Measured latencies for each hop are in [docs/guides/LATENCY.md](../guides/LATENCY.md).
