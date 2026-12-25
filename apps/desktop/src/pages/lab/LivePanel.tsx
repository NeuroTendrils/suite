import { useEffect, useRef, useState } from "react";
import { Badge, Field } from "../../components/ui";
import { describeError } from "../../lib/errors";
import { robot } from "../../lib/robot";
import { BRAINFLOW_BOARDS, calibrationPlan, live, type LiveDecoder, type LiveKind, type LiveStatus } from "../../lib/live";

const CLASSES = ["left_hand", "right_hand"];
const CLASS_TEXT: Record<string, string> = { left_hand: "Imagine squeezing your LEFT hand", right_hand: "Imagine squeezing your RIGHT hand" };
const CUE_MS = 4000;
const REST_MS = 2000;
const POLL_MS = 500;
/** Older samples than this do not feed the arm's watchdog (the stream is stale). */
const STALE_MS = 1000;

export type LiveOutput = { label: string; confidence: number; proba: Array<{ cls: string; p: number }>; decodeMs: number };

/** Live EEG: connect a headset, run a 2-class motor-imagery calibration, then decode continuously. */
export function LivePanel({ onPrediction }: { onPrediction: (p: LiveOutput) => void }) {
  const [kind, setKind] = useState<LiveKind>("brainflow");
  const [boardId, setBoardId] = useState(-1);
  const [port, setPort] = useState("");
  const [mac, setMac] = useState("");
  const [streamName, setStreamName] = useState("");
  const [decoder, setDecoder] = useState<LiveDecoder>("population");
  const [aligning, setAligning] = useState<{ n: number; of: number } | null>(null);
  const [status, setStatus] = useState<LiveStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [reps, setReps] = useState(10);
  const [cue, setCue] = useState<{ text: string; i: number; n: number } | null>(null);
  const [decoding, setDecoding] = useState(false);
  const [lastMs, setLastMs] = useState<number | null>(null);
  const [ageMs, setAgeMs] = useState<number | null>(null);
  const [artifact, setArtifact] = useState(false);
  const abort = useRef(false);
  const cb = useRef(onPrediction);
  cb.current = onPrediction;

  useEffect(() => () => {
    abort.current = true;
    void robot.liveStopped().catch(() => {});
    void live.stop().catch(() => {});
  }, []);

  useEffect(() => {
    if (!decoding) return;
    const id = window.setInterval(async () => {
      try {
        const p = await live.predict();
        if (!p.ready && p.aligning != null) setAligning({ n: p.aligning, of: p.aligning_needed ?? 10 });
        if (p.ready) {
          setAligning(null);
          setLastMs(p.decode_ms);
          setAgeMs(p.sample_age_ms ?? null);
          if (p.sample_age_ms == null || p.sample_age_ms < STALE_MS) {
            // Feeds the arm's watchdog; it disarms if these stop while motion is enabled.
            void robot.liveHeartbeat().catch(() => {});
          }
          // A blink, movement or loose electrode: nothing reaches the gate until the signal is clean again.
          setArtifact(!!p.artifact);
          if (p.artifact) return;
          // Smoothed probabilities (backend EMA) feed the same agreement gate as other sources.
          cb.current({
            label: p.smoothed_label ?? p.label,
            confidence: p.smoothed_confidence ?? p.confidence,
            proba: p.proba,
            decodeMs: p.decode_ms,
          });
        }
      } catch (e) {
        setError(describeError(e).detail);
        setDecoding(false);
      }
    }, POLL_MS);
    return () => window.clearInterval(id);
  }, [decoding]);

  async function run<T>(fn: () => Promise<T>): Promise<T | null> {
    setBusy(true);
    setError(null);
    try {
      return await fn();
    } catch (e) {
      setError(describeError(e).detail);
      return null;
    } finally {
      setBusy(false);
    }
  }

  const connect = () => run(async () => {
    const s = await live.start({
      kind,
      board_id: boardId,
      serial_port: port,
      mac_address: mac,
      stream_name: streamName || undefined,
      decoder,
    });
    setStatus(s);
  });

  const disconnect = () => run(async () => {
    abort.current = true;
    setDecoding(false);
    void robot.liveStopped().catch(() => {});
    await live.stop();
    setStatus(null);
  });

  async function calibrate() {
    abort.current = false;
    setDecoding(false);
    const plan = calibrationPlan(CLASSES, reps);
    await run(async () => {
      for (let i = 0; i < plan.length && !abort.current; i++) {
        setCue({ text: "Relax", i, n: plan.length });
        await new Promise((r) => setTimeout(r, REST_MS));
        setCue({ text: CLASS_TEXT[plan[i]] ?? plan[i], i, n: plan.length });
        await live.cueStart(plan[i]);
        await new Promise((r) => setTimeout(r, CUE_MS));
        await live.cueEnd();
      }
      setCue(null);
      await live.train();
      setStatus(await live.status());
    });
  }

  const connected = !!status;
  const pct = (v: number) => `${Math.round(v * 100)}%`;
  const board = BRAINFLOW_BOARDS.find((b) => b.id === boardId);

  return (
    <div className="lab-live">
      {!connected ? (
        <>
          <div className="form-row">
            <Field label="Connection">
              <select value={kind} onChange={(e) => setKind(e.target.value as LiveKind)}>
                <option value="brainflow">Headset via BrainFlow (Muse, OpenBCI)</option>
                <option value="lsl">Lab Streaming Layer stream (EMOTIV, OpenViBE…)</option>
                <option value="simulated">Backend simulator (no hardware)</option>
              </select>
            </Field>
            {kind === "brainflow" && (
              <Field label="Board">
                <select value={boardId} onChange={(e) => setBoardId(Number(e.target.value))}>
                  {BRAINFLOW_BOARDS.map((b) => <option key={b.id} value={b.id}>{b.label}</option>)}
                </select>
              </Field>
            )}
            {kind === "brainflow" && board?.needs === "serial" && (
              <Field label="Serial port" hint="e.g. COM3 or /dev/ttyUSB0">
                <input value={port} onChange={(e) => setPort(e.target.value)} />
              </Field>
            )}
            {kind === "brainflow" && board?.needs === "mac" && (
              <Field label="MAC address" hint="Optional; leave empty to auto-discover">
                <input value={mac} onChange={(e) => setMac(e.target.value)} />
              </Field>
            )}
            {kind === "lsl" && (
              <Field label="Stream name" hint="Empty = first stream of type EEG">
                <input value={streamName} onChange={(e) => setStreamName(e.target.value)} />
              </Field>
            )}
            <Field label="Decoder" hint={decoder === "population" ? "Needs C3, Cz and C4. Learns your signal from about 30 s of EEG, no cues." : "You do a cued calibration first."}>
              <select value={decoder} onChange={(e) => setDecoder(e.target.value as LiveDecoder)}>
                <option value="population">Ready now (trained on 105 people)</option>
                <option value="riemann">Calibrate for me (Riemannian, most robust)</option>
                <option value="csp">Calibrate for me (CSP)</option>
                <option value="bandpower">Calibrate for me (band power)</option>
              </select>
            </Field>
            <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void connect()}>
              {busy ? "Connecting…" : "Connect headset"}
            </button>
          </div>
          <p className="help">
            Place electrodes over the motor cortex (C3 and C4) if your headset allows it. Muse sensors sit on the forehead and
            behind the ears, so expect lower accuracy than with OpenBCI.
          </p>
        </>
      ) : (
        <>
          <p role="status">
            <Badge tone="ok">{status.kind}</Badge> {status.channels.join(", ")} at {status.sfreq} Hz ·{" "}
            {status.decoder === "population" ? <>ready-now model{status.cv_accuracy != null && <> · {pct(status.cv_accuracy)} on people it never saw</>}</> : status.trained ? <>model trained{status.cv_accuracy != null && <> · calibration accuracy {pct(status.cv_accuracy)}</>}</> : "not calibrated yet"}
            {lastMs != null && <> · decode {lastMs.toFixed(1)} ms</>}
            {ageMs != null && <> · signal age {ageMs.toFixed(0)} ms</>}
          </p>
          <div className="form-row">
            <Field label={`Calibration trials per class: ${reps}`} hint={`About ${Math.round((reps * 2 * (CUE_MS + REST_MS)) / 60000)} min. Sit still, eyes open.`}>
              <input type="range" min={4} max={30} value={reps} onChange={(e) => setReps(Number(e.target.value))} />
            </Field>
            <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void calibrate()}>{status.decoder === "population" ? "Fine-tune (optional)" : "Calibrate"}</button>
            <button type="button" className="btn" disabled={busy || !status.trained} onClick={() => setDecoding(!decoding)}>
              {decoding ? "Stop decoding" : "Start decoding"}
            </button>
            <button type="button" className="btn" onClick={() => void disconnect()}>Disconnect</button>
          </div>
          {cue && (
            <div className="lab-cue" role="status" aria-live="assertive">
              <strong>{cue.text}</strong>
              <span className="help">Trial {cue.i + 1} of {cue.n}</span>
            </div>
          )}
          {decoding && aligning && <p className="help" role="status">Learning your signal: {aligning.n} of {aligning.of} windows. Relax and keep still.</p>}
          {decoding && artifact && <p className="help" role="status">Paused: that looked like a blink, a movement or a loose electrode. Decoding resumes when the signal is clean.</p>}
          {decoding && !aligning && !artifact && <p className="help" role="status">Decoding the last {status.decoder === "population" ? 3 : 2} s of EEG every {POLL_MS} ms. The safety gate below still decides every movement.</p>}
        </>
      )}
      {error && <p className="inline-error" role="alert">{error}</p>}
    </div>
  );
}
