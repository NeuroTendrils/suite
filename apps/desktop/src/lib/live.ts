/** Typed wrappers for the backend `live.*` commands (live EEG for the BCI Lab). */
import { suiteCall } from "../ipc";

export type LiveKind = "simulated" | "brainflow" | "lsl";
export type LiveStatus = {
  running?: boolean;
  kind: LiveKind;
  sfreq: number;
  channels: string[];
  buffered_s: number;
  samples_total: number;
  calibration: Record<string, number>;
  trained: boolean;
  cv_accuracy: number | null;
  cue: string | null;
  decoder?: LiveDecoder;
  /** False while the ready-now decoder is still learning this person's signal from unlabelled EEG. */
  aligned?: boolean;
  /** Windows held back as blinks, movement or loose electrodes; null when rejection is off. A deliberate jaw clench
   *  for the clench switch is a control, never counted here. */
  artifacts_rejected?: number | null;
};
/** "population": ready-now model trained on 105 people (C3/Cz/C4), aligned to you from a minute of unlabelled EEG.
 *  "riemann": tangent-space decoder on your own calibration, robust to drift and headset scale. */
export type LiveDecoder = "bandpower" | "csp" | "riemann" | "population";
export type LivePrediction =
  | { ready: false; buffered_s: number; aligning?: number; aligning_needed?: number }
  | { ready: true; artifact: true; command: null; decode_ms: number; samples_total: number; sample_age_ms?: number | null; artifacts_rejected: number }
  | { ready: true; artifact?: false; label: string; confidence: number; proba: Array<{ cls: string; p: number }>; decode_ms: number; samples_total: number; sample_age_ms?: number | null; smoothed_label?: string; smoothed_confidence?: number; command?: string | null };

/** BrainFlow board ids for the boards students are most likely to have. */
export const BRAINFLOW_BOARDS: Array<{ id: number; label: string; needs: "none" | "serial" | "mac" }> = [
  { id: -1, label: "Synthetic board (no hardware)", needs: "none" },
  { id: 22, label: "Muse 2", needs: "mac" },
  { id: 21, label: "Muse S", needs: "mac" },
  { id: 1, label: "OpenBCI Ganglion", needs: "serial" },
  { id: 0, label: "OpenBCI Cyton", needs: "serial" },
];

export type LiveStartOptions = {
  kind: LiveKind;
  board_id?: number;
  serial_port?: string;
  mac_address?: string;
  channels?: number[];
  stream_name?: string;
  decoder?: LiveDecoder;
};

export const live = {
  sources: () => suiteCall<{ sources: Array<{ kind: LiveKind; available: boolean; note?: string }> }>("live.sources"),
  start: (o: LiveStartOptions) => suiteCall<LiveStatus>("live.start", o),
  status: () => suiteCall<LiveStatus>("live.status"),
  cueStart: (label: string) => suiteCall<LiveStatus>("live.cue.start", { label }),
  cueEnd: () => suiteCall<{ label: string; windows: number; total: number }>("live.cue.end"),
  train: () => suiteCall<{ classes: string[]; n_windows: number; cv_accuracy: number | null; cv_scheme?: "trial" | "window" | null; rejected_windows?: number }>("live.train"),
  predict: () => suiteCall<LivePrediction>("live.predict"),
  stop: () => suiteCall<{ running: false }>("live.stop"),
};

export { calibrationPlan } from "./calibration";
